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
 from . import foundation_engine as foundation,foundation_scheduler
 if foundation.DB.is_file():
  from contextlib import closing
  with closing(foundation.connect(foundation.DB)) as c:
   saved=foundation_scheduler.status(c);detail=saved['automatic'] or {};checked=saved['checked_at'];fresh=bool(checked and (datetime.now(timezone.utc)-datetime.fromisoformat(checked.replace('Z','+00:00'))).total_seconds()<120)
   task_rows=[]
   for item in detail.get('tasks',[]):
    result=item.get('result',{});run=c.execute('SELECT r.*,m.name FROM forecast_run r JOIN forecast_model m ON m.id=r.model_id WHERE r.id=?',(result.get('run_id'),)).fetchone()
    task_rows.append(dict(task=item['task_id'],name=item['name'],date=detail.get('day'),state='ready' if item['state']=='succeeded' else 'blocked',reason=item['message'],model_name=run['name'] if run else None,points=c.execute('SELECT count(*) FROM forecast_point WHERE run_id=?',(run['id'],)).fetchone()[0] if run else 0,expected_points=len(tasks.slots(item['task_id'])),cutoff_at=detail.get('cutoff_at'),predicted_at=run['created_at'] if run else None))
   return dict(backend='scoped_foundation',enabled=enabled(),healthy=enabled() and fresh and not detail.get('error'),checked_at=checked,date_end=detail.get('day'),tasks=task_rows,error=detail.get('error'),notice='持久任务队列检查当前明确范围；相同输入复用，不训练，不自动归档或确认。')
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
  from . import foundation_engine as foundation,foundation_scope,foundation_scheduler
  scoped_lock=None
  if foundation.DB.is_file():
   scoped_lock=(foundation.DB.resolve().parent/'scoped-prediction.lock').open('a+')
   try:fcntl.flock(scoped_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
   except BlockingIOError:scoped_lock.close();return
   foundation_scope.initialize()
   with foundation.connect(foundation.DB) as c:foundation_scheduler.recover(c)
  while not stopped:
   if foundation.DB.is_file():
    try:
     detail=foundation_scheduler.tick()
     from . import historical_backcasts
     with foundation.connect(foundation.DB) as c:
      historical_backcasts.step(c,detail['scope_id'] and c.execute('SELECT batch_id FROM workflow_scope WHERE id=?',(detail['scope_id'],)).fetchone()[0],24)
     with Store() as store:
      ml.event(store,SUBJECT,'checked',checked_at=ml.now(),backend='scoped_foundation',date_end=detail['day'],interval_seconds=INTERVAL,notice='同一持久队列自动执行已有模型，输入不变复用；不自动生成或确认方案');store.db.commit()
    except Exception as exc:
     with foundation.connect(foundation.DB) as c:
      c.execute('INSERT INTO automation_check VALUES(?,?,?,?,?)',(foundation.ident('auto_check'),'input_check_failed',None,foundation.enc(dict(state='failed',error='已有数据或模型检查未完成，请在任务状态核对',error_type=type(exc).__name__)),foundation.now()));c.commit()
   else:
    with Store() as store:tick(store)
   for _ in range(INTERVAL):
    if stopped:break
    # Serve already-authorized viewing tasks without waiting for the next source check.
    if foundation.DB.is_file():
     try:
      with foundation.connect(foundation.DB) as c:
       performed=False
       for _ in range(3):
        finished=foundation_scheduler.work_one(c)
        if finished is None:break
        performed=True
       if performed:
        from . import daily_predictions
        bid=c.execute('SELECT id FROM processing_batch ORDER BY rowid DESC LIMIT 1').fetchone()[0]
        with c:daily_predictions.schedule(c,bid)
       else:
        from . import historical_backcasts
        bid=c.execute('SELECT id FROM processing_batch ORDER BY rowid DESC LIMIT 1').fetchone()[0]
        historical_backcasts.step(c,bid,12)
     except Exception as exc:
      # Keep the controller alive and record a visible failure without raw exception text.
      with foundation.connect(foundation.DB) as c:
       c.execute('INSERT INTO automation_check VALUES(?,?,?,?,?)',(foundation.ident('auto_check'),'view_queue_failed',None,foundation.enc(dict(state='failed',error='所选日期预测队列未完成，请在任务状态核对',error_type=type(exc).__name__)),foundation.now()));c.commit()
    time.sleep(1)
  if scoped_lock:scoped_lock.close()

if __name__=='__main__':controller()
