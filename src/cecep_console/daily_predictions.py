"""Persist canonical daily predictions through the existing single-owner queue."""
from datetime import date,timedelta
from functools import lru_cache
from pathlib import Path
import json,os
from . import foundation_engine as e,foundation_scope as scopes,foundation_scheduler as jobs,foundation_prediction as prediction,task_catalog as tc

PROTOCOL='daily_existing_weights_v1'
DAY_AHEAD=[task for task,spec in tc.TASKS.items() if not spec['intraday']]
INTRADAY=list(prediction.PAIRS)

def build_plan(c,bid):
 from . import learning as ml,automatic_prediction as automatic
 from .storage import Store
 days=[r[0] for r in c.execute('SELECT DISTINCT trading_date FROM standard_interval WHERE batch_id=? ORDER BY trading_date',(bid,))]
 plan=dict(protocol=PROTOCOL,batch_id=bid,day_ahead_time='D-1 09:00',intraday_time='D 12:00',days=[],models={},created_at=e.now())
 with Store(e.MAIN,readonly=True) as store:
  models=ml.objects(store,'model',10000);active={task:ml.active(store,task)['detail'].get('model_id') for task in tc.TASKS}
  for day in days:
   selected={}
   for task in tc.TASKS:
    eligible=[m for m in models if m['payload']['task']==task and automatic.eligible(store,m,day)]
    model=next((m for m in eligible if m['id']==active[task]),None) or next(iter(eligible),None)
    if model:
     selected[task]=model['id'];plan['models'][model['id']]=dict(task=task,name=model['display_name'],snapshot=e.digest(model['payload']))
   plan['days'].append(dict(day=day,models=selected,missing=[task for task in tc.TASKS if task not in selected],reason='' if selected else '当前日期没有符合边界的已有训练模型，不使用后来权重冒充当时预测'))
 return plan

@lru_cache(maxsize=8)
def load_plan(path,bid):
 file=Path(path)
 if not file.is_file():raise ValueError('每日预测任务清单尚未保存')
 plan=json.loads(file.read_text(encoding='utf-8'))
 if plan['protocol']!=PROTOCOL or plan['batch_id']!=bid:raise ValueError('每日预测清单与来源不一致')
 return plan

def manifest(c,bid):
 from . import learning as ml
 root=Path(os.environ.get('CECEP_PREDICTION_ROOT',str(ml.root().parent/'prediction')))/'daily-manifests';root.mkdir(parents=True,exist_ok=True)
 path=root/(e.digest([bid,PROTOCOL])+'.json')
 if not path.exists():
  plan=build_plan(c,bid)
  # The controller owns the prediction lock; the immutable plan survives restarts.
  with path.open('x',encoding='utf-8') as file:json.dump(plan,file,ensure_ascii=False)
 return load_plan(str(path),bid)

def daily_cutoff(day,intraday):
 return (day if intraday else (date.fromisoformat(day)-timedelta(days=1)).isoformat())+('T12:00:00+08:00' if intraday else 'T09:00:00+08:00')

def schedule(c,bid,plan=None,model_lookup=None,max_targets=2):
 plan=plan or manifest(c,bid)
 if plan['batch_id']!=bid:raise ValueError('每日预测清单与来源不一致')
 rows=c.execute('''SELECT s.id AS scope_id,s.target_date,s.information_cutoff,q.task_id,q.parameters_json,
 (SELECT state FROM runtime_task_event WHERE task_id=q.id ORDER BY rowid DESC LIMIT 1) AS state
 FROM runtime_task q JOIN workflow_scope s ON s.id=q.scope_id WHERE s.batch_id=? AND s.knowledge_mode='as_known' ''',(bid,)).fetchall()
 states={(r['target_date'],r['information_cutoff'],r['task_id'],json.loads(r['parameters_json'])['model_id'],json.loads(r['parameters_json']).get('baseline_id')):r['state'] for r in rows}
 waiting=sum(r['state'] in ('queued','running','failed') for r in rows)
 bases={}
 planned={item['day']:item['models'] for item in plan['days']}
 for r in c.execute('''SELECT s.target_date,s.information_cutoff,f.task_id,f.run_id,r.model_id FROM scoped_forecast f JOIN workflow_scope s ON s.id=f.scope_id JOIN forecast_run r ON r.id=f.run_id WHERE s.batch_id=? AND f.kind='day_ahead' ORDER BY f.rowid''',(bid,)):
  if r['information_cutoff']==daily_cutoff(r['target_date'],False) and planned.get(r['target_date'],{}).get(r['task_id'])==r['model_id']:bases[(r['target_date'],r['task_id'])]=r['run_id']
 admitted=0;completed=0;eligible_days=0;unavailable=0
 def lookup(conn,task,day,**_):
  mid=selected[task]
  if model_lookup:return model_lookup(conn,task,day,model_id=mid)
  model=prediction.frozen_model(conn,task,day,validate=False,model_id=mid)
  if e.digest(model['payload'])!=plan['models'][mid]['snapshot']:raise ValueError('已有模型内容与每日预测清单不一致')
  return model
 for item in plan['days']:
  day=item['day'];selected=item['models'];expected=set(selected)
  if not expected:unavailable+=1;continue
  eligible_days+=1
  def state_key(task,clock):return (day,clock,task,selected[task],bases.get((day,prediction.PAIRS[task])) if task in prediction.PAIRS else None)
  if all(states.get(state_key(task,daily_cutoff(day,tc.spec(task)['intraday'])))=='succeeded' for task in expected):completed+=1
  for intraday,tasks in [(False,DAY_AHEAD),(True,INTRADAY)]:
   clock=daily_cutoff(day,intraday);missing=[task for task in tasks if task in selected and state_key(task,clock) not in states]
   if not missing or admitted>=max_targets or waiting>=12:continue
   baseline_ids={task:bases.get((day,prediction.PAIRS[task])) for task in missing} if intraday else {}
   if intraday and not all(baseline_ids.values()):continue
   sid=scopes.ensure(scopes.BusinessScope(day,clock),c,bid)
   out=jobs.enqueue(c,sid,task_ids=missing,model_lookup=lookup,baseline_ids=baseline_ids)
   admitted+=1;waiting+=sum(t['state'] in ('queued','running','failed') for t in out['tasks'])
 return dict(protocol=PROTOCOL,source_days=len(plan['days']),eligible_days=eligible_days,completed_days=completed,unavailable_days=unavailable,pending_days=eligible_days-completed,admitted_targets=admitted,missing_tasks=sum(len(item['missing']) for item in plan['days']))
