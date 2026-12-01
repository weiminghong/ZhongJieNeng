"""Source-driven inference of existing weights. Never submits training or changes seals."""
import os
for _name in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_name,"4")
from datetime import date,timedelta,datetime,timezone
from pathlib import Path
from fastapi import APIRouter,Depends
from . import learning as ml,task_catalog as tasks,public_data,data_flow
from .storage import Store
from .learning_api import store_dep
router=APIRouter(prefix='/api/v1/workspace',tags=['automatic-prediction'])
SUBJECT='automatic-prediction'
INTERVAL=30

def enabled():return os.environ.get('CECEP_PREDICTION_WORKER',os.environ.get('CECEP_ML_WORKER','0'))=='1'

def eligible(store,obj,day):
 p=obj['payload']
 if not ml.is_trained_algorithm(p['algorithm']) or p.get('selected_recipe',{}).get('kind')=='reference':return False
 if obj['state']=='rejected' or ml.job(store,p['job_id'])['state']!='succeeded':return False
 if day<p['splits']['tune'][0] or date.fromisoformat(day)<=date.fromisoformat(p['selection_end'])+timedelta(days=1):return False
 if p['splits']['final_audit'][0]<=day<=p['splits']['final_audit'][1]:
  seal=ml.state(store,tasks.seal(obj))
  if seal['state']!='consumed' or seal['detail'].get('model_id')!=obj['id']:return False
 return True

def tick(store):
 previous=ml.state(store,SUBJECT)['detail'];results=[]
 try:
  meta,dates,_=public_data.dataset();day=dates[-1];sha=meta['source_hash']
  data_flow.archive_current(store,sha)
  all_models=ml.objects(store,'model',10000)
  for task,spec in tasks.TASKS.items():
   candidates=[m for m in all_models if m['payload']['task']==task and eligible(store,m,day)]
   active=ml.active(store,task)['detail'].get('model_id')
   selected=next((m for m in candidates if m['id']==active),None) or next(iter(candidates),None)
   item=dict(task=task,name=spec['name'],date=day,expected_points=len(tasks.slots(task)),state='blocked',reason='没有满足当前日期边界的已训练模型；不启封最终评估、不借参考基线冒充模型',model_name=None,record_id=None)
   if selected:
    mid=selected['id'];key=ml.digest(dict(source=sha,model=mid,date=day));item.update(model_id=mid,model_name=selected['display_name'])
    prior=ml.state(store,'auto-attempt:'+key)
    try:
     row=store.db.execute("SELECT object_id FROM ml_object WHERE kind='prediction' AND source_hash=? AND json_extract(payload_json,'$.model_id')=? AND json_extract(payload_json,'$.date')=? AND coalesce(json_extract(payload_json,'$.validation_only'),0)=0 ORDER BY rowid DESC LIMIT 1",(sha,mid,day)).fetchone()
     if row:pred=ml.get_object(store,row[0],'prediction');status='reused'
     else:pred=ml.prediction(store,mid,day,input_source_hash=sha);status='created'
     item.update(state='ready',reason='已有同版本预测，等待新数据' if status=='reused' else '新预测已保存',record_id=pred['id'],predicted_at=pred['created_at'],points=len(pred['payload']['points']),action=status)
     if not row:ml.event(store,'auto-attempt:'+key,'succeeded',record_id=pred['id']);store.db.commit()
    except (ValueError,OSError) as exc:
     store.db.rollback();item.update(state='blocked',reason=str(exc));
     if prior['state']!='blocked' or prior['detail'].get('reason')!=str(exc):ml.event(store,'auto-attempt:'+key,'blocked',reason=str(exc));store.db.commit()
   results.append(item)
  matches=data_flow.reconcile(store,sha)
  detail=dict(checked_at=ml.now(),source_hash=sha,date_end=day,source_rows=meta['row_count'],changed=previous.get('source_hash')!=sha,tasks=results,interval_seconds=INTERVAL,observation_matches_added=matches,source_kind='public_reference',notice='自动检查既有公开文件并对数据最新日推理；不等于接入场站实时流。源版本或模型变化后生成新结果；相同输入复用，不训练、不生成经营金额。')
  ml.event(store,SUBJECT,'checked',**detail);ml.event(store,'monitor','checked',**detail);store.db.commit();return detail
 except (ValueError,OSError) as exc:
  store.db.rollback();detail=dict(checked_at=ml.now(),error=str(exc),tasks=results,interval_seconds=INTERVAL,notice='自动预测未完成，请核对数据源或模型；旧结果保留。');ml.event(store,SUBJECT,'failed',**detail);ml.event(store,'monitor','failed',**detail);store.db.commit();return detail

@router.get('/automatic-prediction')
def status(store:Store=Depends(store_dep)):
 state=ml.state(store,SUBJECT);detail=state['detail'];checked=detail.get('checked_at');fresh=False
 if checked:
  try:fresh=(datetime.now(timezone.utc)-datetime.fromisoformat(checked.replace('Z','+00:00'))).total_seconds()<max(120,INTERVAL*4)
  except ValueError:pass
 return dict(**detail,enabled=enabled(),healthy=enabled() and fresh and state['state']=='checked',state=state['state'])

def controller():
 import fcntl,signal,time
 root=Path(os.environ.get('CECEP_PREDICTION_ROOT',str(ml.root().parent/'prediction')));root.mkdir(parents=True,exist_ok=True)
 stopped=False
 def stop(*_):
  nonlocal stopped
  stopped=True
 signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
 with (root/'controller.lock').open('a+') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return
  while not stopped:
   with Store() as store:tick(store)
   for _ in range(INTERVAL):
    if stopped:break
    time.sleep(1)

if __name__=='__main__':controller()
