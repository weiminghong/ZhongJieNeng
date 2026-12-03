"""Persistent append-only inference jobs, hosted by the existing prediction controller."""
from contextlib import closing
from datetime import datetime,timedelta,timezone
import json
from . import foundation_engine as e,task_catalog as tc
from . import foundation_scope as scopes,foundation_prediction as prediction

MAX_ATTEMPTS=3

def event(c,tid,state,message='',result=None,retry_at=None):
 c.execute('INSERT INTO runtime_task_event VALUES(?,?,?,?,?,?,?)',(e.ident('task_event'),tid,state,message,e.enc(result or {}),retry_at,e.now()))

def last(c,tid):
 return c.execute('SELECT * FROM runtime_task_event WHERE task_id=? ORDER BY rowid DESC LIMIT 1',(tid,)).fetchone()

def enqueue(c,sid,task_ids=None,model_lookup=None,baseline_ids=None):
 scope=scopes.read(c,sid);result=[];blocked=[]
 for task in sorted(task_ids or tc.TASKS,key=lambda t:tc.spec(t)['intraday']):
  spec=tc.spec(task)
  c.execute('INSERT OR IGNORE INTO forecast_task VALUES(?,?,?,?,?,?,?)',(task,spec['name'],spec['unit'],spec['target'],int(spec['hourly']),int(spec['intraday']),len(tc.slots(task))))
  try:
   if spec['intraday'] and scope['information_cutoff'][:10]!=scope['target_date']:
    blocked.append(dict(task_id=task,name=spec['name'],reason='当前是日前信息范围，不创建日内修订任务',category='outside_stage'));continue
   model=(model_lookup or prediction.frozen_model)(c,task,scope['target_date'],validate=False)
   base=prediction.baseline(c,scope,task,(baseline_ids or {}).get(task))[0]['id'] if spec['intraday'] else None
   parameters=dict(model_id=model['id'],baseline_id=base,execution_contract='scoped_existing_model_v2',model_snapshot=e.digest(model['payload']))
   fingerprint=e.digest([sid,task,parameters]);tid='task_'+fingerprint[:28]
   if not c.execute('SELECT 1 FROM runtime_task WHERE id=?',(tid,)).fetchone():
    c.execute('INSERT INTO runtime_task VALUES(?,?,?,?,?,?,?)',(tid,sid,task,'intraday_revision' if spec['intraday'] else 'day_ahead',fingerprint,e.enc(parameters),e.now()));event(c,tid,'queued')
   result.append(dict(id=tid,task_id=task,state=last(c,tid)['state']))
  except (ValueError,AssertionError,FileNotFoundError) as exc:blocked.append(dict(task_id=task,name=spec['name'],reason=str(exc) or '缺少可执行的模型或日前基线',category='missing_input'))
 return dict(scope_id=sid,tasks=result,blocked=blocked)

def recover(c):
 """Called only after the existing controller obtains its exclusive process lock."""
 for task in c.execute('SELECT id FROM runtime_task').fetchall():
  state=last(c,task['id'])
  if state and state['state']=='running':
   attempts=c.execute("SELECT count(*) FROM runtime_task_event WHERE task_id=? AND state='running'",(task['id'],)).fetchone()[0]
   event(c,task['id'],'queued' if attempts<MAX_ATTEMPTS else 'blocked','执行进程已退出，按保存任务恢复' if attempts<MAX_ATTEMPTS else '执行中断次数已达上限，请核对后明确重试')
 c.commit()

def ready(c):
 for task in c.execute('SELECT * FROM runtime_task ORDER BY rowid').fetchall():
  state=last(c,task['id'])
  if not state:continue
  if state['state']=='failed' and state['retry_at'] and state['retry_at']<=e.now():
   attempts=c.execute("SELECT count(*) FROM runtime_task_event WHERE task_id=? AND state='running'",(task['id'],)).fetchone()[0]
   if attempts<MAX_ATTEMPTS:event(c,task['id'],'queued','按失败任务继续重试');c.commit()
   else:continue
  if last(c,task['id'])['state']=='queued':return dict(task)
 return None

def work_one(c,model_lookup=None,predict=None):
 task=ready(c)
 if not task:return None
 c.execute('BEGIN IMMEDIATE')
 if last(c,task['id'])['state']!='queued':c.rollback();return None
 event(c,task['id'],'running');c.commit()
 parameters=json.loads(task['parameters_json']);scope=scopes.read(c,task['scope_id'])
 try:
  model=(model_lookup or prediction.frozen_model)(c,task['task_id'],scope['target_date'],model_id=parameters['model_id']);c.commit()
  p=prediction.prepare(c,scope['id'],task['task_id'],model,parameters['baseline_id']);c.commit()
  result=prediction.execute(c,p,predict)
  with c:
   c.execute('INSERT OR IGNORE INTO scoped_forecast VALUES(?,?,?,?)',(scope['id'],task['task_id'],result['run_id'],task['kind']))
   event(c,task['id'],'succeeded','输入未变化，复用保存结果' if result['reused'] else '有限窗口采用曲线已保存' if result.get('revision') else '现有模型结果已保存',result)
  return dict(id=task['id'],state='succeeded',**result)
 except Exception as exc:
  c.rollback()
  attempts=c.execute("SELECT count(*) FROM runtime_task_event WHERE task_id=? AND state='running'",(task['id'],)).fetchone()[0]
  retry=(datetime.now(timezone.utc)+timedelta(seconds=30*2**(attempts-1))).isoformat().replace('+00:00','Z') if attempts<MAX_ATTEMPTS else None
  message=str(exc) if isinstance(exc,ValueError) else '模型执行未完成，请查看任务依据后重试'
  event(c,task['id'],'failed' if retry else 'blocked',message,retry_at=retry);c.commit()
  return dict(id=task['id'],state='failed' if retry else 'blocked',reason=message)

def status(c,sid=None):
 tasks=[]
 for t in c.execute('SELECT q.*,f.name FROM runtime_task q JOIN forecast_task f ON f.id=q.task_id WHERE (? IS NULL OR q.scope_id=?) ORDER BY q.rowid DESC LIMIT 48',(sid,sid)):
  state=last(c,t['id'])
  parameters=json.loads(t['parameters_json']);model=c.execute('SELECT name FROM forecast_model WHERE id=?',(parameters.get('model_id'),)).fetchone()
  started=c.execute("SELECT created_at FROM runtime_task_event WHERE task_id=? AND state='running' ORDER BY rowid DESC LIMIT 1",(t['id'],)).fetchone()
  result=json.loads(state['result_json']);run=c.execute('SELECT created_at FROM forecast_run WHERE id=?',(result.get('run_id'),)).fetchone()
  called=c.execute("SELECT e.created_at FROM run_event e WHERE e.run_id=? AND e.message='existing_weights_inference' ORDER BY e.rowid DESC LIMIT 1",(result.get('run_id'),)).fetchone()
  scope=scopes.read(c,t['scope_id']);base=c.execute('SELECT m.name FROM forecast_run r JOIN forecast_model m ON m.id=r.model_id WHERE r.id=?',(parameters.get('baseline_id'),)).fetchone();attempts=c.execute("SELECT count(*) FROM runtime_task_event WHERE task_id=? AND state='running'",(t['id'],)).fetchone()[0]
  tasks.append(dict(source_name=scopes.source_name(c,scope['batch_id']),baseline_name=base[0] if base else None,attempts=attempts,model_called_at=called[0] if called else None,model_name=model[0] if model else None,started_at=started[0] if started else None,result_saved_at=run[0] if run else None,id=t['id'],task_id=t['task_id'],name=t['name'],state=state['state'],message=state['message'],result=json.loads(state['result_json']),updated_at=state['created_at'],retry_at=state['retry_at']))
 check=c.execute('SELECT * FROM automation_check ORDER BY rowid DESC LIMIT 1').fetchone()
 config=c.execute('SELECT * FROM automation_scope ORDER BY rowid DESC LIMIT 1').fetchone()
 return dict(tasks=tasks,automatic=json.loads(check['result_json']) if check else None,checked_at=check['created_at'] if check else None,configuration=dict(config) if config else None)

def tick(model_lookup=None,predict=None,source_sync=True):
 if not e.DB.is_file():return None
 from .foundation_inputs import ingest
 with closing(e.connect(e.DB)) as c:
  scopes.migrate(c)
  if source_sync:bid,changed=ingest(c)
  else:bid=c.execute('SELECT id FROM processing_batch ORDER BY rowid DESC LIMIT 1').fetchone()[0];changed=False
  config=c.execute('SELECT * FROM automation_scope ORDER BY rowid DESC LIMIT 1').fetchone()
  latest=c.execute('SELECT max(trading_date) FROM standard_interval WHERE batch_id=?',(bid,)).fetchone()[0]
  day=latest if not config or config['follow_latest'] else config['target_date']
  clock=config['information_cutoff'] if config else day+'T12:00:00+08:00'
  if config and config['follow_latest']:
   offset=(datetime.fromisoformat(clock).date()-datetime.fromisoformat(config['target_date']).date()).days
   clock=(datetime.fromisoformat(day)+timedelta(days=offset)).date().isoformat()+clock[10:]
  scope=scopes.BusinessScope(day,clock);sid=scopes.ensure(scope,c,bid);c.commit()
  outcome=dict(day=day,cutoff_at=scope.cutoff_at,source_changed=changed,enabled=not config or bool(config['enabled']),scope_id=sid)
  daily_history=outcome['enabled'] and model_lookup is None and predict is None
  if daily_history:
   from . import daily_predictions
   with c:outcome['daily_history']=daily_predictions.schedule(c,bid)
  performed=[]
  for _ in range(2):
   if outcome['enabled']:
    with c:outcome.update(enqueue(c,sid,model_lookup=model_lookup))
   for _ in range(6):
    completed=work_one(c,model_lookup,predict)
    if completed is None:break
    performed.append(completed)
   if daily_history:
    with c:outcome['daily_history']=daily_predictions.schedule(c,bid)
  outcome['tasks']=status(c,sid)['tasks'];outcome['input_state']='results_saved' if any(p.get('state')=='succeeded' and not p.get('reused') for p in performed) else 'input_unchanged' if not changed else 'input_version_changed'
  issues=[b for b in outcome.get('blocked',[]) if b.get('category')!='outside_stage']
  states={t['state'] for t in outcome['tasks']}
  if states & {'failed','blocked'}:outcome['input_state']='partially_ready' if 'succeeded' in states else 'blocked'
  elif states & {'queued','running'}:outcome['input_state']='processing' if 'running' in states else 'queued'
  elif issues:outcome['input_state']='partially_ready' if 'succeeded' in states else 'blocked'
  elif not outcome['enabled']:outcome['input_state']='automatic_disabled'
  elif not states:outcome['input_state']='no_results'
  c.execute('INSERT INTO automation_check VALUES(?,?,?,?,?)',(e.ident('auto_check'),e.digest([bid,day,clock]),sid,e.enc(outcome),e.now()));c.commit()
  return outcome
