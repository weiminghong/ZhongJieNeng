"""Frozen feature dependencies and same-version raw rows, distinct from model attribution."""
from datetime import date,timedelta,datetime
import json,re,math
import numpy as np
from . import task_catalog as tc,foundation_engine as e

FIELD_MAP={'pv_actual_mw':('pv_actual','光伏源实际','MW'),'load_actual_mw':('load_actual','直调负荷源实际','MW'),'wind_actual_mw':('wind_actual','风电源实际','MW'),'rt_price':('rt_price','实时价格原值','元/MWh'),'da_price':('da_price','日前价格原值','元/MWh')}

def feature_group(name):
 if any(x in name for x in ('sin','cos','fraction')):return '日期与周期'
 if name in tc.INTRADAY_FEATURES:return '近期可见观测'
 if any(x in name for x in ('load_','wind_','rt_price','da_price')):return '负荷、风电与价格历史'
 return '目标历史与统计'

def definition(task,name,day,slot):
 d=date.fromisoformat(day);deps=[];formula='按已有模型冻结定义计算'
 def add(n,positions=None,field='own_target'):
  deps.append(dict(day=(d-timedelta(days=n)).isoformat(),slots=list(positions if positions is not None else [slot]),field=field))
 match=re.fullmatch(r'target_lag_(\d+)d',name) or re.fullmatch(r'own_lag_(\d+)d',name) or re.fullmatch(r'rt_lag_(\d+)d_same_slot',name)
 if match:add(int(match[1]));formula='历史同一时段值'
 elif match:=re.fullmatch(r'(?:target|rt)_(mean|min|max)_d(\d+)',name):add(int(match[2]),tc.slots(task));formula={'mean':'历史日完整时段的可用值均值','min':'历史日可用值最小值','max':'历史日可用值最大值'}[match[1]]
 elif match:=re.fullmatch(r'(pv_actual_mw|load_actual_mw|wind_actual_mw|rt_price|da_price)_lag_(\d+)d',name):add(int(match[2]),field=match[1]);formula='历史同一时段源字段'
 elif match:=re.fullmatch(r'(pv_actual_mw|load_actual_mw|wind_actual_mw|rt_price|da_price)_daily_mean_d2',name):add(2,tc.slots(task),match[1]);formula='两日前可用历史字段均值'
 elif name in {'last_released_reference','earlier_released_reference','recent_released_mean'}:
  lag=8 if tc.spec(task)['hourly'] else 5;step=4 if tc.spec(task)['hourly'] else 1
  offsets=[0] if name=='last_released_reference' else [step] if name=='earlier_released_reference' else [i*step for i in range(4)]
  for offset in offsets:
   absolute=slot-lag-offset;deps.append(dict(day=(d+timedelta(days=absolute//96)).isoformat(),slots=[absolute%96],field='own_target'))
  formula='截止内延迟观测的既有窗口；均值仅使用可用记录'
 elif match:=re.fullmatch(r'early_d1_(.+)_(mean|last|min|max|std|change)',name):
  add(1,[s for s in tc.slots(task) if s<32],match[1]);formula='前一日08:00前的冻结早间统计：'+{'mean':'均值','last':'最后可用值','min':'最小值','max':'最大值','std':'总体标准差','change':'末值减首值'}[match[2]]
 elif name in {'own_median_d2_d7','own_mean_d2_d7'}:
  for n in range(2,8):add(n)
  formula='两至七日前同一时段的中位数' if 'median' in name else '两至七日前同一时段的均值'
 elif name in {'own_d2_minus_d3','own_d2_minus_d7'}:
  add(2);add(3 if name.endswith('d3') else 7);formula='两日前同一时段减对应历史时段'
 elif name=='own_d2_relative_peak':add(2);add(2,tc.slots(task));formula='两日前同一时段值除以该日峰值与1中较大者'
 elif any(token in name for token in ('sin','cos','fraction')):formula='由目标日期、星期或原生时段位置计算的周期特征，无观测值贡献含义'
 return dict(protocol='frozen_feature_dependencies_v1',formula=formula,dependencies=deps)

def rows(c,run_id,point_id,position,known_end,input_days=None,raw_reader=None):
 run=c.execute('SELECT * FROM forecast_run WHERE id=?',(run_id,)).fetchone();point=c.execute('SELECT * FROM forecast_point WHERE id=? AND run_id=?',(point_id,run_id)).fetchone()
 if not run or not point:raise ValueError('所选模型输入不属于当前预测')
 snapshot=json.loads(run['input_json']);names=snapshot.get('features',[])
 if not 1<=position<=len(names):raise ValueError('所选输入位置无效')
 saved=c.execute('SELECT definition_json FROM feature_lineage WHERE run_id=? AND point_id=? AND feature_position=?',(run_id,point_id,position)).fetchone()
 source=json.loads(saved[0]) if saved else definition(run['task_id'],names[position-1],run['day'],point['slot'])
 if not source['dependencies'] and feature_group(names[position-1])!='日期与周期':return dict(formula='此保存输入未记录可核验的历史组成，保留原值，不补造来源',rows=[],verified=False)
 # Definitions are allowed only when the saved matrix can be reconstructed from this same batch.
 policy=snapshot.get('policy') or json.loads(c.execute('SELECT payload_json FROM forecast_model WHERE id=?',(run['model_id'],)).fetchone()[0]).get('policy')
 if not policy:return dict(formula='旧快照未记录可核验的特征合同',rows=[],verified=False)
 from .research_workflow import cutoff_inputs
 cutoff=snapshot.get('information_cutoff') or point['logical_cutoff']
 first=(date.fromisoformat(run['day'])-timedelta(days=28)).isoformat()
 days=input_days if input_days is not None else e.days_from_l1(c,run['batch_id'],first,run['day'])
 data,_,availability=cutoff_inputs(days,run['day'],run['task_id'],policy,cutoff)
 i=snapshot['slots'].index(point['slot']);actual=snapshot['x'][i][position-1];rebuilt=data['x'][i,position-1]
 if not (actual is None and not np.isfinite(rebuilt) or actual is not None and np.isfinite(rebuilt) and math.isclose(actual,float(rebuilt),rel_tol=1e-10,abs_tol=1e-10)):return dict(formula='保存输入与可重建值不一致，未补造源引用',rows=[],verified=False)
 end=min(known_end,availability['observed_until']);result=[];seen=set()
 output='source_plant_output' if c.execute("SELECT 1 FROM sqlite_master WHERE name='source_plant_output'").fetchone() else 'plant_output'
 for dep in source['dependencies']:
  for slot in dep['slots']:
   fields=['pv_actual_mw'] if tc.spec(run['task_id'])['target']=='pv_actual_mw' else ['da_price'] if tc.spec(run['task_id'])['target']=='da_price' else ['rt_price','da_price'] if tc.spec(run['task_id'])['target']=='spread' else ['rt_price']
   if dep['field']!='own_target':fields=[dep['field']]
   for field in fields:
    raw_field,label,unit=FIELD_MAP[field]
    positions=range(slot//4*4,slot//4*4+4) if tc.spec(run['task_id'])['hourly'] or field=='da_price' else [slot]
    table=output if field=='pv_actual_mw' else 'market_price' if field in {'da_price','rt_price'} else 'market_supply_background'
    for q in positions:
     key=(dep['day'],q,field)
     if key in seen:continue
     seen.add(key)
     row=raw_reader(dep['day'],q,field) if raw_reader else c.execute('SELECT s.start_at,s.end_at,r.source_line_no,v.'+raw_field+' AS original FROM standard_interval s JOIN raw_interval r ON r.interval_id=s.raw_interval_id JOIN '+table+' v ON v.interval_id=r.interval_id WHERE s.batch_id=? AND s.trading_date=? AND s.slot=?',(run['batch_id'],dep['day'],q)).fetchone()
     visible=bool(row and row['end_at']<=end)
     synthetic=bool(raw_reader and row and row.get('source_mode')=='synthetic')
     result.append(dict(day=dep['day'],start=row['start_at'] if row else None,end=row['end_at'] if row else None,name='人工模拟 · '+label if synthetic else label,unit=unit,value=row['original'] if visible else None,source_line=row['source_line_no'] if visible else None,visible=visible))
 components=[]
 for dep in source['dependencies']:
  historical=days.get(dep['day'],{})
  for slot in dep['slots']:
   row=historical.get(slot,{})
   value=tc.target(run['task_id'],historical,slot) if dep['field']=='own_target' else tc.hour_value(historical,slot,dep['field']) if tc.spec(run['task_id'])['hourly'] or dep['field']=='da_price' else row.get(dep['field'])
   if not row or row['interval_end']>end:value=None
   if any(p['day']==dep['day'] and p['slot']==slot and p['field']==dep['field'] for p in components):continue
   time=row.get('interval_start')
   if time and tc.spec(run['task_id'])['hourly']:time=(datetime.fromisoformat(time)-timedelta(minutes=45)).isoformat()
   components.append(dict(day=dep['day'],slot=slot,time=time,value=value,field=dep['field']))
 components.sort(key=lambda p:(p['time'] or p['day'],p['field']))
 unit=FIELD_MAP[source['dependencies'][0]['field']][2] if source['dependencies'] and source['dependencies'][0]['field'] in FIELD_MAP else tc.spec(run['task_id'])['display_unit']
 return dict(formula=source['formula'],rows=result,verified=True,input_value=actual,observed_until=end,components=components,group=feature_group(names[position-1]),target_date=run['day'],target_start=point['target_start'],unit=unit)
