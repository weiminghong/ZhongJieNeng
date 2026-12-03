"""Typed business evidence from saved facts, rules and references, never new numeric prose."""
import json,math
from datetime import datetime
from . import foundation_engine as e

FACT_NAMES={'plan_visible_prediction_window':'本方案预测窗口','prediction_summary':'保存预测统计','human_adjustment_delta':'人工修改差量','available_supply_calendar_context':'截止内供需与日历','observation_errors':'保存观测配对误差','verified_assistant_claim':'已核对的分析事实'}
RESULT_NAMES={'pass':'检查通过','fail':'检查未通过','not_applicable':'不适用','missing_input':'缺少输入依据'}

def evidence_rows(c,vid,clause_reader):
 plan=c.execute('SELECT v.*,p.batch_id,p.day FROM plan_version v JOIN analysis_plan p ON p.id=v.plan_id WHERE v.id=?',(vid,)).fetchone()
 if not plan:raise ValueError('所选方案不存在')
 rows=[]
 for raw in c.execute('SELECT * FROM plan_evidence WHERE version_id=? ORDER BY rowid',(vid,)):
  dto=dict(id=raw['id'],explanation=raw['explanation'],scope=dict(day=plan['day'],cutoff_at=plan['logical_cutoff']),metrics=[],references=[])
  if raw['point_id']:
   p=c.execute('SELECT p.*,r.batch_id,r.day,t.name,t.unit FROM forecast_point p JOIN forecast_run r ON r.id=p.run_id JOIN forecast_task t ON t.id=r.task_id WHERE p.id=?',(raw['point_id'],)).fetchone()
   if p['batch_id']!=plan['batch_id'] or p['day']!=plan['day'] or p['logical_cutoff']>plan['logical_cutoff']:raise ValueError('保存证据的来源或时点不匹配')
   dto.update(kind='prediction',title=p['name'],point_id=p['id'],run_id=p['run_id'],slot=p['slot'],time=p['target_start'][11:16],metrics=[dict(name='保存预测',value=p['prediction'],unit=p['unit'].replace('CNY','元'))])
  elif raw['fact_id']:
   fact=c.execute('SELECT * FROM analysis_fact WHERE id=?',(raw['fact_id'],)).fetchone();value=json.loads(fact['value_json'])
   if fact['run_id']:
    run=c.execute('SELECT * FROM forecast_run WHERE id=?',(fact['run_id'],)).fetchone()
    if run['batch_id']!=plan['batch_id'] or run['day']!=plan['day']:raise ValueError('统计证据来源与方案不一致')
   dto.update(kind='statistic',title=FACT_NAMES.get(fact['kind'],'保存统计事实'),fact_id=fact['id'],sample_count=value.get('n'),window_end=value.get('observed_until') or value.get('cutoff'),formula={'plan_visible_prediction_window':'样本数为引用预测点数；最小值和最大值取这些保存预测的极值。','human_adjustment_delta':'差量＝人工参考值－原模型预测值。','available_supply_calendar_context':'均值＝截止内可用值之和／样本数；源预测平均绝对偏差＝同点绝对偏差均值。同日历比较只取目标日前28日、两项源标记相同且截止内可见的记录。','prediction_summary':'按该次保存执行的原生预测时段汇总。'}.get(fact['kind'],'按保存记录进行统计，不重新生成数值结论'))
   if fact['run_id']:
    task=c.execute('SELECT t.name FROM forecast_run r JOIN forecast_task t ON t.id=r.task_id WHERE r.id=?',(fact['run_id'],)).fetchone()
    dto['title']=(task['name']+' · ' if task else '')+dto['title']
   if fact['kind']=='price_model_comparison':
    dto.update(title='价格与价差模型对照',formula=value['definition'],comparison=value,metrics=[dict(name='完整对照小时',value=value['complete_hours'],unit='小时'),dict(name='显示分歧小时',value=value['disagreement_hours'],unit='小时'),dict(name='最大绝对分歧',value=value['max_abs_gap'],unit='元/MWh')])
   for key,label in [('n','样本数'),('minimum','最小值'),('maximum','最大值'),('mean','均值'),('model_value','模型原值'),('human_value','人工参考'),('delta','相对模型差量')]:
    if isinstance(value.get(key),(int,float)) and math.isfinite(value[key]):dto['metrics'].append(dict(name=label,value=value[key],unit='个' if key=='n' else value.get('unit','').replace('CNY','元')))
   dto['references']=[dict(point_id=pid,kind='prediction_point') for pid in value.get('point_ids',[])]
   if value.get('point_id'):dto['references'].append(dict(point_id=value['point_id'],kind='prediction_point'))
   dto['groups']=[]
   for group in value.get('supply',[]):
    unit='MW' if group['name'] in {'直调负荷','风电'} else '源值（口径待核）'
    dto['groups'].append(dict(name=group['name']+' · 实际',sample_count=group.get('n'),metrics=[dict(name='可见实际均值',value=group.get('actual_mean'),unit=unit)]))
    if group['name']!='抽蓄':
     dto['groups'].append(dict(name=group['name']+' · 源参考对照',sample_count=group.get('paired_n'),metrics=[dict(name='源预测平均绝对偏差',value=group.get('source_mae'),unit=unit)]))
   if value.get('calendar'):dto['groups'].append(dict(name='同日历历史',sample_count=value['calendar'].get('days'),metrics=[dict(name='历史平均价格',value=value['calendar'].get('mean_price'),unit='元/MWh'),dict(name='历史平均出力',value=value['calendar'].get('mean_pv'),unit='MW')]))
   if fact['kind']=='verified_assistant_claim':
    dto.update(text=value['text'],category='大模型选择 · 数据事实已核对',formula='依据固定来源、时间窗口与保存结果生成；大模型未改写事实数值。',claim_key=value['claim_key'])
    support=value['support']
    if support.get('clause_id'):dto['citation']=clause_reader(support['clause_id'])['citation']
  elif raw['rule_check_id']:
   rule=c.execute('SELECT k.*,r.name,r.kind,r.clause_id FROM rule_check k JOIN rule_version r ON r.id=k.rule_id WHERE k.id=?',(raw['rule_check_id'],)).fetchone()
   dto.update(kind='rule_check',title=rule['name'],category='技术检查' if rule['kind']=='technical' else '保存规则检查',result=RESULT_NAMES[rule['result']],check_id=rule['id'],reason=json.loads(rule['evidence_json']).get('explanation','按保存的输入核验'))
   if rule['clause_id']:dto['citation']=clause_reader(rule['clause_id'])['citation']
  elif raw['clause_id']:
   clause=clause_reader(raw['clause_id']);dto.update(kind='clause',title=clause['document_title'],text=clause['text'],citation=clause['citation'],category='原文参考，非执行证明')
  elif raw['experience_id']:
   case=c.execute('SELECT * FROM experience_case WHERE id=?',(raw['experience_id'],)).fetchone()
   dto.update(kind='experience',title='已确认经验',text=case['text'],known_at=case['known_at'],category='事后总结经验' if datetime.fromisoformat(case['known_at'].replace('Z','+00:00'))>datetime.fromisoformat(plan['logical_cutoff'].replace('Z','+00:00')) else '当时已知经验')
  rows.append(dto)
 return rows

def bind_advice(c,vid):
 """Only attach the point's own forecast, its task statistics and shared saved context."""
 agent=c.execute('SELECT x.request_json,x.result_json FROM plan_version v JOIN agent_execution x ON x.id=v.agent_id WHERE v.id=?',(vid,)).fetchone()
 result=json.loads(agent['result_json']) if agent else {};request=json.loads(agent['request_json']) if agent else {}
 controlled=result.get('protocol')=='evidence_selection_v1';claims={x['key']:x for x in request.get('claims',[])}
 chosen={a['point_id']:set(a.get('claim_keys',[])) for a in result.get('advice',[])} if controlled else {}
 rows=c.execute('SELECT a.id,a.point_id,p.run_id,r.task_id FROM interval_advice a JOIN plan_candidate ca ON ca.id=a.candidate_id JOIN forecast_point p ON p.id=a.point_id JOIN forecast_run r ON r.id=p.run_id WHERE ca.version_id=?',(vid,)).fetchall()
 for advice in rows:
  selected=[claims[k]['support'] for k in chosen.get(advice['point_id'],set()) if k in claims]
  for ev in c.execute('SELECT e.*,f.run_id AS fact_run,f.kind AS fact_kind,f.value_json AS fact_value FROM plan_evidence e LEFT JOIN analysis_fact f ON f.id=e.fact_id WHERE version_id=?',(vid,)):
   if ev['point_id'] and ev['point_id']!=advice['point_id']:continue
   if ev['fact_run'] and ev['fact_run']!=advice['run_id']:continue
   if ev['fact_value'] and json.loads(ev['fact_value']).get('point_id') not in (None,advice['point_id']):continue
   if ev['fact_kind']=='price_model_comparison' and advice['point_id'] not in json.loads(ev['fact_value']).get('point_ids',[]):continue
   if ev['experience_id']:
    case=c.execute('SELECT conditions_json FROM experience_case WHERE id=?',(ev['experience_id'],)).fetchone()
    from .foundation_cases import paired_tasks
    task_ids=paired_tasks(json.loads(case[0]))
    if advice['task_id'] not in task_ids:continue
   if controlled:
    value=json.loads(ev['fact_value']) if ev['fact_value'] else {}
    if ev['fact_kind']=='verified_assistant_claim' and value['claim_key'] not in chosen.get(advice['point_id'],set()):continue
    if ev['clause_id'] and not any(s.get('clause_id')==ev['clause_id'] for s in selected):continue
    if ev['experience_id'] and not any(s.get('case_id')==ev['experience_id'] for s in selected):continue
    if ev['fact_kind']=='available_supply_calendar_context' and not any(s['kind']=='background' for s in selected):continue
   c.execute('INSERT OR IGNORE INTO advice_evidence VALUES(?,?,?)',(advice['id'],ev['id'],'大模型实际选中的保存依据' if controlled and (ev['fact_kind']=='verified_assistant_claim' or ev['clause_id'] or ev['experience_id']) else '保存建议的本点证据' if ev['point_id'] else '本任务统计或方案共享依据'))

def components(c,vid,evidence_id):
 ev=c.execute('SELECT e.*,p.batch_id,p.day,v.logical_cutoff FROM plan_evidence e JOIN plan_version v ON v.id=e.version_id JOIN analysis_plan p ON p.id=v.plan_id WHERE e.id=? AND e.version_id=?',(evidence_id,vid)).fetchone()
 if not ev or not ev['fact_id']:raise ValueError('所选条目没有统计组成')
 fact=c.execute('SELECT * FROM analysis_fact WHERE id=?',(ev['fact_id'],)).fetchone();value=json.loads(fact['value_json']);rows=[]
 for pid in value.get('point_ids',[]) or ([value['point_id']] if value.get('point_id') else []):
  p=c.execute('SELECT p.*,r.batch_id,r.day FROM forecast_point p JOIN forecast_run r ON r.id=p.run_id WHERE p.id=?',(pid,)).fetchone()
  if not p or p['batch_id']!=ev['batch_id'] or p['day']!=ev['day'] or p['logical_cutoff']>ev['logical_cutoff']:raise ValueError('统计组成来源或时点不匹配')
  rows.append(dict(time=p['target_start'],prediction=p['prediction'],point_id=p['id'],slot=p['slot']))
 if value.get('observed_until'):
  end=value['observed_until']
  for row in c.execute('SELECT s.start_at,s.slot,r.source_line_no,p.pv_actual,p.pv_source_forecast,p.rt_price,p.da_price,'+','.join('b.'+key for key in e.SUPPLY)+' FROM standard_interval s JOIN raw_interval r ON r.interval_id=s.raw_interval_id JOIN plant_market p ON p.interval_id=s.id JOIN supply_standard b ON b.interval_id=s.id WHERE s.batch_id=? AND s.trading_date=? AND s.end_at<=? ORDER BY s.slot',(ev['batch_id'],value.get('observed_date',ev['day']),end)):
   rows.append(dict(row))
 calendar_rows=[]
 if value.get('calendar'):
  target=c.execute('SELECT holiday,weekend FROM standard_interval WHERE batch_id=? AND trading_date=? LIMIT 1',(ev['batch_id'],ev['day'])).fetchone()
  from datetime import date,timedelta
  start=(date.fromisoformat(ev['day'])-timedelta(days=28)).isoformat()
  if target:
   calendar_rows=[dict(r) for r in c.execute('SELECT s.trading_date,s.start_at,p.rt_price,p.pv_actual FROM standard_interval s JOIN plant_market p ON p.interval_id=s.id WHERE s.batch_id=? AND s.trading_date>=? AND s.trading_date<? AND s.end_at<=? AND s.holiday IS ? AND s.weekend IS ? ORDER BY s.start_at',(ev['batch_id'],start,ev['day'],value['observed_until'],target['holiday'],target['weekend']))]
 return dict(title=FACT_NAMES.get(fact['kind'],'保存统计组成'),rows=rows,calendar_rows=calendar_rows,source='固定方案来源版本',cutoff_at=ev['logical_cutoff'],comparison=value if fact['kind']=='price_model_comparison' else None)

def selected_summary(c,vid,result):
 """Resolve selected assertions to their saved primary evidence, not newly retrieved context."""
 evidence=[dict(r) for r in c.execute('SELECT e.*,f.kind AS fact_kind,f.value_json FROM plan_evidence e LEFT JOIN analysis_fact f ON f.id=e.fact_id WHERE e.version_id=?',(vid,))]
 claims={json.loads(e['value_json'])['claim_key']:e for e in evidence if e['fact_kind']=='verified_assistant_claim'}
 out=[]
 for key in result.get('summary_claim_keys',[]):
  claim=claims.get(key)
  if not claim:continue
  value=json.loads(claim['value_json']);support=value['support'];ids=[claim['id']]
  for ev in evidence:
   if support.get('point_id') and ev['point_id']==support['point_id']:ids.append(ev['id'])
   if support.get('clause_id') and ev['clause_id']==support['clause_id']:ids.append(ev['id'])
   if support.get('case_id') and ev['experience_id']==support['case_id']:ids.append(ev['id'])
   if support['kind']=='background' and ev['fact_kind']=='available_supply_calendar_context':ids.append(ev['id'])
   if support['kind']=='coverage' and ev['fact_kind']=='plan_visible_prediction_window':ids.append(ev['id'])
   if support['kind']=='rule' and ev['rule_check_id']:ids.append(ev['id'])
  out.append(dict(key=key,text=value['text'],evidence_ids=list(dict.fromkeys(ids))))
 return out
