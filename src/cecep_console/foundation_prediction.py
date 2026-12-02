"""Existing-weight, point-in-time execution and explicitly limited baseline revisions."""
from datetime import datetime,timedelta,date
import json,math
import numpy as np
from . import foundation_engine as e,task_catalog as tc
from .foundation_scope import read

PAIRS={'pv_intraday_reference':'pv_day_ahead_reference','intraday_spread_reference':'prebid_spread_reference'}

def frozen_model(c,task,day,validate=True,model_id=None):
 from . import learning as ml
 from .automatic_prediction import eligible
 from .storage import Store
 with Store(e.MAIN,readonly=True) as store:
  active=model_id or ml.active(store,task)['detail'].get('model_id')
  candidates=[m for m in ml.objects(store,'model',10000) if m['payload']['task']==task and eligible(store,m,day)]
  model=next((m for m in candidates if m['id']==active),None) or next(iter(candidates),None)
  if model_id and (not model or model['id']!=model_id):raise ValueError('所选模型已不符合当前执行边界')
  if not model:raise ValueError('当前日期没有符合边界的已有训练模型，不自动训练或启封评估')
  if not c.execute("SELECT 1 FROM source_version v JOIN simulation_source s ON s.source_version_id=v.source_version_id WHERE v.content_sha256=? AND s.site_id='public-data-plant' AND s.protocol='existing_public21'",(model['source_hash'],)).fetchone():raise ValueError('模型训练来源不属于已有公开数据族')
  payload=model['payload']
  if validate:ml.validate_payload(payload)
  registered=c.execute('SELECT payload_json FROM forecast_model WHERE id=?',(model['id'],)).fetchone()
  if registered and registered[0]!=e.enc(payload):raise ValueError('模型版本内容与已登记快照不一致，请登记新版本，不覆盖旧模型')
  c.execute('INSERT OR IGNORE INTO forecast_model VALUES(?,?,?,?,?,?,?,?,?)',(model['id'],task,model['id'],model['display_name'],payload['algorithm'],payload['weights']['sha256'],e.enc(payload),'eligible_existing_weights_no_training',e.now()))
 return dict(id=model['id'],payload=payload)

def baseline(c,scope,task,run_id=None):
 target=PAIRS[task]
 rows=c.execute("SELECT r.* FROM forecast_run r WHERE batch_id=? AND day=? AND task_id=? AND site_id='public-data-plant' AND (? IS NULL OR id=?) AND (SELECT state FROM run_event WHERE run_id=r.id ORDER BY rowid DESC LIMIT 1)='succeeded' ORDER BY rowid DESC",(scope['batch_id'],scope['target_date'],target,run_id,run_id)).fetchall()
 for row in rows:
  points=c.execute('SELECT * FROM forecast_point WHERE run_id=? ORDER BY slot',(row['id'],)).fetchall()
  if [p['slot'] for p in points]==tc.slots(target) and all(p['logical_cutoff']<=scope['information_cutoff'] for p in points):return dict(row),[dict(p) for p in points]
 raise ValueError('缺少同来源、同目标日且在截止前可用的完整日前基线')

def prepare(c,sid,task,model=None,baseline_id=None,input_days=None):
 from .research_workflow import cutoff_inputs
 scope=read(c,sid);day=scope['target_date'];cutoff=datetime.fromisoformat(scope['information_cutoff']);spec=tc.spec(task)
 if spec['intraday'] and cutoff.date().isoformat()!=day:raise ValueError('日内修订截止须在目标业务日内')
 earliest=(datetime.fromisoformat(day).replace(tzinfo=e.TZ)-timedelta(days=1)).replace(hour=9)
 if not spec['intraday'] and cutoff<earliest:raise ValueError('当前模型日前输入合同尚未满足，最早为目标日前一日09:00')
 model=model or frozen_model(c,task,day)
 days=input_days if input_days is not None else e.days_from_l1(c,scope['batch_id'],(date.fromisoformat(day)-timedelta(days=28)).isoformat(),day)
 data,eligible,availability=cutoff_inputs(days,day,task,model['payload']['policy'],scope['information_cutoff'])
 base,base_points=baseline(c,scope,task,baseline_id) if spec['intraday'] else (None,[])
 snapshot=dict(features=model['payload']['policy']['features'],x=[[float(v) if np.isfinite(v) else None for v in row] for row in data['x']],slots=data['slots'].tolist(),input_batch=scope['batch_id'],policy=model['payload']['policy'],availability=availability,baseline_run_id=base['id'] if base else None,information_cutoff=scope['information_cutoff'],method='baseline_bound_supported_window_v2' if base else 'existing_day_ahead_pit_v2')
 statuses=[];allowed=[]
 for i,slot in enumerate(tc.slots(task)):
  start=datetime.fromisoformat(day).replace(tzinfo=e.TZ)+timedelta(minutes=(slot-3 if spec['hourly'] else slot)*15)
  state='executed_baseline' if spec['intraday'] and start<cutoff else 'unsupported_baseline' if spec['intraday'] and not eligible[i] else 'revised'
  statuses.append(state)
  if state=='revised':allowed.append(i)
 snapshot['revision_states']=statuses
 model_key=e.digest(dict(model=model['id'],features=snapshot['features'],x=[snapshot['x'][i] for i in allowed],slots=[snapshot['slots'][i] for i in allowed],method=snapshot['method']))
 snapshot['model_input_hash']=model_key
 computation=e.digest(dict(model_input_hash=model_key,baseline=[(p['slot'],p['prediction']) for p in base_points],states=statuses,method=snapshot['method']))
 snapshot['computation_hash']=computation
 return dict(scope=scope,model=model,data=data,snapshot=snapshot,baseline=base,base_points=base_points,allowed=allowed,task=task)

def execute(c,prepared,predict=None):
 from .learning import predict_payload
 p=prepared;scope=p['scope'];task=p['task'];spec=tc.spec(task);snap=p['snapshot'];model=p['model'];grid=tc.slots(task)
 input_hash=e.digest(snap);rid='run_'+e.digest([scope['batch_id'],model['id'],scope['target_date'],input_hash])[:28]
 saved=c.execute("SELECT 1 FROM forecast_run r WHERE id=? AND (SELECT state FROM run_event WHERE run_id=r.id ORDER BY rowid DESC LIMIT 1)='succeeded'",(rid,)).fetchone()
 if saved:return dict(run_id=rid,reused=True,revision=bool(p['baseline']))
 prior=c.execute("SELECT r.id FROM forecast_run r WHERE r.model_id=? AND r.task_id=? AND r.day=? AND json_extract(r.input_json,'$.computation_hash')=? AND (SELECT state FROM run_event WHERE run_id=r.id ORDER BY rowid DESC LIMIT 1)='succeeded' ORDER BY rowid DESC LIMIT 1",(model['id'],task,scope['target_date'],snap['computation_hash'])).fetchone()
 values={};model_prior=None
 if not prior:
  model_prior=c.execute("SELECT r.id FROM forecast_run r WHERE r.model_id=? AND r.task_id=? AND r.day=? AND json_extract(r.input_json,'$.model_input_hash')=? AND (SELECT state FROM run_event WHERE run_id=r.id ORDER BY rowid DESC LIMIT 1)='succeeded' ORDER BY r.rowid DESC LIMIT 1",(model['id'],task,scope['target_date'],snap['model_input_hash'])).fetchone()
 if not prior and not p['baseline']:
  for old in c.execute("SELECT r.id,r.input_json FROM forecast_run r WHERE r.model_id=? AND r.task_id=? AND r.day=? AND (SELECT state FROM run_event WHERE run_id=r.id ORDER BY rowid DESC LIMIT 1)='succeeded' ORDER BY r.rowid DESC",(model['id'],task,scope['target_date'])):
   old_input=json.loads(old['input_json'])
   if all(old_input.get(k)==snap[k] for k in ('features','x','slots')):
    prior=old;break
 if prior:values={r['slot']:r['prediction'] for r in c.execute('SELECT slot,prediction FROM forecast_point WHERE run_id=?',(prior[0],))}
 else:
  if p['allowed']:
   indices=p['allowed'];data={k:v[indices] for k,v in p['data'].items()}
   if model_prior:
    cached={r['slot']:r['prediction'] for r in c.execute('SELECT slot,prediction FROM forecast_point WHERE run_id=?',(model_prior[0],))}
    outputs=np.array([cached[grid[i]] for i in indices])
   else:outputs=(predict or predict_payload)(model['payload'],data)
   if len(outputs)!=len(indices) or not np.isfinite(outputs).all():raise ValueError('现有模型输出无效，未保存预测')
   values={grid[i]:float(value) for i,value in zip(indices,outputs)}
  if p['baseline']:
   for i,point in enumerate(p['base_points']):
    if snap['revision_states'][i]!='revised':values[point['slot']]=point['prediction']
 if set(values)!=set(grid):raise ValueError('采用曲线缺少原生时段，未保存')
 # Inference completed before the bounded append-only write transaction.
 c.execute('BEGIN IMMEDIATE')
 try:
  if c.execute('SELECT 1 FROM forecast_run WHERE id=?',(rid,)).fetchone():
   state=c.execute('SELECT state FROM run_event WHERE run_id=? ORDER BY rowid DESC LIMIT 1',(rid,)).fetchone()
   if state and state[0]=='succeeded':c.rollback();return dict(run_id=rid,reused=True,revision=bool(p['baseline']))
   if c.execute('SELECT 1 FROM forecast_point WHERE run_id=?',(rid,)).fetchone():raise ValueError('存在未完整确认的预测执行，请由任务恢复处理')
  else:c.execute('INSERT INTO forecast_run VALUES(?,?,?,?,?,?,?,?,?,?)',(rid,scope['batch_id'],'public-data-plant',task,model['id'],scope['target_date'],input_hash,e.enc(snap),'baseline_bound_revision_v2' if p['baseline'] else 'day_ahead_pit_v2',e.now()))
  c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(e.ident('event'),rid,'running','',e.now()))
  rows=[];day=datetime.fromisoformat(scope['target_date']).replace(tzinfo=e.TZ)
  for slot in grid:
   start=day+timedelta(minutes=(slot-3 if spec['hourly'] else slot)*15);end=start+timedelta(minutes=60 if spec['hourly'] else 15)
   logical=scope['information_cutoff']
   rows.append((rid+':'+str(slot),rid,slot,start.isoformat(),end.isoformat(),logical,values[slot],values[slot]))
  c.executemany('INSERT INTO forecast_point VALUES(?,?,?,?,?,?,?,?)',rows)
  from .foundation_lineage import definition
  lineage=[]
  for point in rows:
   for j,name in enumerate(snap['features']):lineage.append((rid,point[0],j+1,e.enc(definition(task,name,scope['target_date'],point[2]))))
  c.executemany('INSERT INTO feature_lineage VALUES(?,?,?,?)',lineage)
  if p['baseline']:
   revision='revision_'+e.digest([scope['id'],rid])[:28]
   c.execute('INSERT INTO intraday_revision VALUES(?,?,?,?,?,?,?)',(revision,scope['id'],p['baseline']['id'],rid,snap['method'],e.enc(snap),e.now()))
   for i,point in enumerate(p['base_points']):
    status=snap['revision_states'][i];reason={'revised':'截止内延迟观测满足现有模型输入合同','executed_baseline':'已发生时段保留日前基线','unsupported_baseline':'本未来时段所需观测尚不可用，未修订，延续日前基线'}[status]
    c.execute('INSERT INTO revision_point VALUES(?,?,?,?,?)',(revision,rid+':'+str(point['slot']),point['id'],status,reason))
  c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(e.ident('event'),rid,'succeeded','reused_numeric_input' if prior or model_prior else 'existing_weights_inference' if p['allowed'] else 'baseline_only_no_model_call',e.now()))
  c.commit()
 except BaseException:c.rollback();raise
 return dict(run_id=rid,reused=bool(prior or model_prior),revision=bool(p['baseline']),revised_points=sum(s=='revised' for s in snap['revision_states']))
