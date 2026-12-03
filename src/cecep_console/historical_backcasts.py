"""Explicit retrospective inference, isolated from forecasting, plans and model evaluation."""
from datetime import date,timedelta
from functools import lru_cache
from pathlib import Path
import json,os
import numpy as np
from . import foundation_engine as e,daily_predictions as daily,task_catalog as tc

def classification(day,payload):
 for key,label in [('train','训练样本回算'),('tune','调参样本回算')]:
  start,end=payload['splits'][key]
  if start<=day<=end:return label
 return '时间隔离期回算' if day>=payload['splits']['train'][0] else '数据起始期回算'

def numerical_columns(names):
 return [i for i,name in enumerate(names) if not any(k in name for k in ['sin','cos','fraction'])]

def calculate(days,day,task,payload,predict):
 from .research_workflow import cutoff_inputs
 cutoff=daily.daily_cutoff(day,tc.spec(task)['intraday'])
 data,eligible,availability=cutoff_inputs(days,day,task,payload['policy'],cutoff)
 x=data['x'];columns=numerical_columns(payload['policy']['features']);grid=tc.slots(task)
 positions=[i for i,slot in enumerate(grid) if (slot//4*4>=48 and eligible[i] if tc.spec(task)['intraday'] else np.isfinite(x[i,:7]).any()) and np.isfinite(x[i,columns]).any()]
 output=predict(payload,{k:v[positions] for k,v in data.items()}) if positions else []
 if len(output)!=len(positions) or not np.isfinite(output).all():raise ValueError('已有模型回算输出无效')
 values={grid[i]:float(v) for i,v in zip(positions,output)}
 points=[dict(slot=slot,time=f'{(slot//4*4 if tc.spec(task)["hourly"] else slot)//4:02d}:{(0 if tc.spec(task)["hourly"] else slot%4*15):02d}',predicted=values.get(slot),actual=tc.target(task,days.get(day,{}),slot),missing_features=int((~np.isfinite(x[i])).sum())) for i,slot in enumerate(grid)]
 status='computed' if len(positions)==len(grid) else 'partial' if positions else 'missing_input'
 reason='已有模型计算完成' if status=='computed' else '仅保存截止时点真正可计算的未来点；其他时段未填基线' if tc.spec(task)['intraday'] and positions else '目标量的前2、3、7天历史均不可用；现有数据不足以构成该模型的历史参照' if not tc.spec(task)['intraday'] else '截止时点尚无齐备的近期目标观测，不能生成日内回算点'
 inputs=dict(features=payload['policy']['features'],x=[[float(v) if np.isfinite(v) else None for v in row] for row in x],availability=availability,missing_cells=int((~np.isfinite(x)).sum()),total_cells=int(x.size),finite_history_cells=int(np.isfinite(x[:,columns]).sum()),imputation='沿用权重内保存的缺值处理与缺失标记，未补写原始记录',supported_points=len(positions))
 return dict(cutoff=cutoff,status=status,reason=reason,points=points,inputs=inputs)

@lru_cache(maxsize=2)
def source_days(path,bid):
 with e.connect(Path(path)) as c:return e.days_from_l1(c,bid,None,None)

def step(c,bid,limit=12):
 from .storage import Store
 from . import learning as ml
 plan=daily.manifest(c,bid)
 first=next((item for item in plan['days'] if len(item['models'])==len(tc.TASKS)),None)
 if not first:return dict(pending=0,reason='没有可核验的已有六类模型')
 selected=first['models'];models={}
 with Store(e.MAIN,readonly=True) as store:
  for task,mid in selected.items():
   m=ml.get_object(store,mid,'model');p=m['payload']
   if m['state']=='rejected' or ml.job(store,p['job_id'])['state']!='succeeded' or not ml.is_trained_algorithm(p['algorithm']):raise ValueError('回算只允许已有成功训练模型')
   if e.digest(p)!=plan['models'][mid]['snapshot']:raise ValueError('回算模型快照发生变化')
   models[task]=m
 done={(r['day'],r['task_id'],r['model_id']) for r in c.execute('SELECT day,task_id,model_id FROM historical_model_result WHERE batch_id=?',(bid,))}
 todo=[(item['day'],task,mid) for item in plan['days'] for task,mid in selected.items() if task in item['missing'] and (item['day'],task,mid) not in done]
 if not todo:return dict(pending=0)
 days=source_days(str(e.DB.resolve()),bid)
 for day,task,mid in todo[:limit]:
  m=models[task];p=m['payload'];window=(date.fromisoformat(day)-timedelta(days=28)).isoformat();rows={key:days[key] for key in days if window<=key<=day}
  try:r=calculate(rows,day,task,p,ml.predict_payload)
  except (ValueError,OSError) as exc:
   r=dict(cutoff=daily.daily_cutoff(day,tc.spec(task)['intraday']),status='failed',reason='现有权重回算未完成，需核对输入或权重文件',points=[],inputs=dict(error_type=type(exc).__name__))
  rid='backcast_'+e.digest([bid,day,task,mid,r['cutoff']])[:28]
  snapshot=dict(model_created_at=m['created_at'],weights=p['weights'],features=p['policy']['features'],splits=p['splits'],selection_end=p['selection_end'],payload_sha=e.digest(p),kind='retrospective_existing_weights',independent_evaluation=False)
  with c:c.execute('INSERT OR IGNORE INTO historical_model_result VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(rid,bid,day,task,mid,m['display_name'],e.enc(snapshot),r['cutoff'],classification(day,p),r['status'],r['reason'],e.enc(r['inputs']),e.enc(r['points']),e.now()))
 return dict(pending=max(0,len(todo)-limit),processed=min(limit,len(todo)))

def view(c,bid,day):
 if not c.execute("SELECT 1 FROM sqlite_master WHERE name='historical_model_result'").fetchone():return dict(tasks=[],pending=True)
 rows=c.execute('SELECT * FROM historical_model_result WHERE batch_id=? AND day=? ORDER BY rowid',(bid,day)).fetchall();tasks=[]
 for r in rows:
  p=json.loads(r['model_snapshot_json']);inputs=json.loads(r['input_json']);points=json.loads(r['points_json']);names=inputs.get('features',[])
  tasks.append(dict(task_id=r['task_id'],name=tc.spec(r['task_id'])['name'],unit=tc.spec(r['task_id'])['display_unit'],hourly=tc.spec(r['task_id'])['hourly'],model_name=r['model_name'],model_created_at=p['model_created_at'],classification=r['classification'],status=r['status'],reason=r['reason'],cutoff_at=r['cutoff_at'],computed_at=r['created_at'],splits=p['splits'],selection_end=p['selection_end'],feature_count=len(names),input_summary={k:v for k,v in inputs.items() if k not in ['features','x']},points=points))
 return dict(tasks=tasks,pending=len(tasks)<6,notice='事后回算：使用后来训练的现有权重，不能作为独立预测效果、事前方案或正式经营依据。')
