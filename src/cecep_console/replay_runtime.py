"""Arrival-controlled historical replay. All writes stay in a private session copy."""
from contextlib import contextmanager, closing
from datetime import datetime, timedelta, date
from pathlib import Path
import hashlib,json,math,os,random,shutil,sqlite3,time
from uuid import uuid4
from . import foundation_engine as e, foundation_scope as scope, foundation_prediction as prediction, task_catalog as tc

SCHEMA='''
CREATE TABLE replay_session(id TEXT PRIMARY KEY,owner TEXT NOT NULL,batch_id TEXT NOT NULL,target_day TEXT NOT NULL,seed INTEGER NOT NULL,start_at TEXT NOT NULL,end_at TEXT NOT NULL,model_json TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE replay_clock(seq INTEGER PRIMARY KEY AUTOINCREMENT,clock_at TEXT NOT NULL,state TEXT NOT NULL,speed INTEGER NOT NULL,wall_at REAL NOT NULL);
CREATE TABLE replay_input(seq INTEGER PRIMARY KEY AUTOINCREMENT,day TEXT NOT NULL,slot INTEGER NOT NULL,available_at TEXT NOT NULL,kind TEXT NOT NULL,values_json TEXT NOT NULL,reason TEXT NOT NULL,actor TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE replay_target(day TEXT PRIMARY KEY,quarter_points INTEGER NOT NULL,hour_points INTEGER NOT NULL);
CREATE TABLE replay_result(seq INTEGER PRIMARY KEY AUTOINCREMENT,task TEXT NOT NULL,run_id TEXT,cutoff_at TEXT NOT NULL,input_hash TEXT NOT NULL,state TEXT NOT NULL,message TEXT NOT NULL,reused INTEGER NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE replay_object(kind TEXT NOT NULL,object_id TEXT PRIMARY KEY,created_at TEXT NOT NULL);
CREATE TABLE replay_pairing(match_id TEXT PRIMARY KEY,input_hash TEXT NOT NULL,clock_at TEXT NOT NULL,source_mode TEXT NOT NULL);
CREATE TABLE replay_command(key TEXT PRIMARY KEY,actor TEXT NOT NULL,digest TEXT NOT NULL,result_json TEXT NOT NULL,created_at TEXT NOT NULL);
'''
MAP={'pv_source_forecast':'pv_forecast_mw','pv_actual':'pv_actual_mw','load_source_forecast':'load_forecast_mw','load_actual':'load_actual_mw','wind_source_forecast':'wind_forecast_mw','wind_actual':'wind_actual_mw','import_source_forecast':'import_forecast','nuclear_source_forecast':'nuclear_forecast','self_source_forecast':'self_forecast','local_source_forecast':'local_forecast'}
LABELS={'pv_actual':'光伏实际','pv_source_forecast':'光伏源参考','load_actual':'直调负荷实际','load_source_forecast':'直调负荷源参考','wind_actual':'风电实际','wind_source_forecast':'风电源参考','rt_price':'实时价格','da_price':'日前价格','import_actual':'联络线实际','pump_actual':'抽蓄实际','nuclear_actual':'核电实际','local_actual':'地方电厂实际','self_actual':'自备机组实际'}
LABELS.update(import_source_forecast='联络线源参考',nuclear_source_forecast='核电源参考',self_source_forecast='自备机组源参考',local_source_forecast='地方电厂源参考')

def root():
 p=Path(os.environ.get('CECEP_REPLAY_ROOT',str(e.DB.parent/'replay_sessions'))).resolve();p.mkdir(parents=True,exist_ok=True);return p

def path(sid):
 if len(sid)!=32 or any(c not in '0123456789abcdef' for c in sid):raise ValueError('模拟会话无效')
 p=(root()/sid).resolve()
 if not p.is_relative_to(root()) or p.is_symlink():raise ValueError('模拟会话位置无效')
 return p

@contextmanager
def lock(name,wait=3):
 p=root()/(name+'.lock')
 with p.open('a+b') as stream:
  if os.name=='nt':
   import msvcrt
   if os.fstat(stream.fileno()).st_size==0:stream.write(b'0');stream.flush()
   deadline=time.monotonic()+wait
   while True:
    stream.seek(0)
    try:msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1);break
    except OSError:
     if time.monotonic()>=deadline:raise ValueError('模拟操作正在执行，请等待当前结果') from None
     time.sleep(.02)
  else:
   import fcntl
   deadline=time.monotonic()+wait
   while True:
    try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB);break
    except BlockingIOError:
     if time.monotonic()>=deadline:raise ValueError('模拟操作正在执行，请等待当前结果') from None
     time.sleep(.02)
  try:yield
  finally:
   if os.name=='nt':stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
   else:fcntl.flock(stream,fcntl.LOCK_UN)

def connect(sid,owner=None):
 p=path(sid)/'session.sqlite3'
 if not p.is_file():raise ValueError('模拟会话不存在')
 c=sqlite3.connect(p.as_uri()+'?mode=rw',uri=True,timeout=20);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON')
 try:s=c.execute('SELECT * FROM replay_session').fetchone()
 except sqlite3.Error:c.close();raise
 if not s or (owner is not None and s['owner']!=owner):c.close();raise PermissionError('当前身份无权查看这个模拟会话')
 return c

def session(c):return dict(c.execute('SELECT * FROM replay_session').fetchone())
def clock(c):return dict(c.execute('SELECT * FROM replay_clock ORDER BY seq DESC LIMIT 1').fetchone())
def dt(s):
 try:
  value=datetime.fromisoformat(s.replace('Z','+00:00'))
  if value.tzinfo is None:raise ValueError()
  return value.astimezone(e.TZ)
 except (ValueError,TypeError,AttributeError):raise ValueError('模拟时间须为包含时区的完整日期时间') from None

def eligible_days(c,bid,models=None):
 """One fixed model selection per task; never trains or opens sealed audit data."""
 from .storage import Store
 from . import learning as ml,automatic_prediction as auto
 dates=[r[0] for r in c.execute('SELECT DISTINCT trading_date FROM standard_interval WHERE batch_id=? ORDER BY trading_date',(bid,))]
 if not dates:return [],{}
 if models is None:
  with Store(e.MAIN,readonly=True) as main:
   all_models=ml.objects(main,'model',10000)
   selected={}
   for task in tc.TASKS:
    active=ml.active(main,task)['detail'].get('model_id')
    options=[m for m in all_models if m['payload']['task']==task]
    options.sort(key=lambda m:m['id']!=active)
    selected[task]=options
   candidates=dates+[(date.fromisoformat(dates[-1])+timedelta(days=1)).isoformat()]
   valid=[];choices={};date_set=set(dates)
   for day in candidates:
    if any((date.fromisoformat(day)-timedelta(days=k)).isoformat() not in date_set for k in range(1,8)):continue
    chosen={task:next((m['id'] for m in options if auto.eligible(main,m,day)),None) for task,options in selected.items()}
    if all(chosen.values()):valid.append(day);choices[day]=chosen
  return valid,choices
 candidates=dates+[(date.fromisoformat(dates[-1])+timedelta(days=1)).isoformat()]
 return candidates,{d:models for d in candidates}

def create(base,owner,bid,day=None,seed=0,model_ids=None):
 dates,choices=eligible_days(base,bid,model_ids)
 if not dates:raise ValueError('现有模型与历史窗口没有可用的模拟日期')
 target=day or random.Random(seed).choice(dates)
 if target not in dates:raise ValueError('此日期不满足现有模型和历史窗口边界')
 start=(datetime.fromisoformat(target).replace(tzinfo=e.TZ)-timedelta(days=1)).replace(hour=9)
 end=(datetime.fromisoformat(target).replace(tzinfo=e.TZ)+timedelta(days=1,hours=1))
 with lock('creation'):
  existing=list(root().glob('*/session.sqlite3'))
  if len(existing)>=20:raise ValueError('模拟会话已达到保留上限，请维护人员核对已结束会话后再创建')
  bytes_needed=Path(base.execute('PRAGMA database_list').fetchone()[2]).stat().st_size
  if shutil.disk_usage(root()).free<bytes_needed*3+512*1024*1024:raise ValueError('模拟会话存储空间不足')
  sid=uuid4().hex;p=path(sid);p.mkdir()
  dest=sqlite3.connect(p/'session.sqlite3')
  try:
   base.backup(dest);dest.row_factory=sqlite3.Row;dest.execute('PRAGMA foreign_keys=ON')
   # A child session copies business facts, but starts its own clock, input ledger
   # and request state. Only this newly created disposable copy is initialized.
   for name in ['replay_command','replay_pairing','replay_object','replay_result','replay_target','replay_input','replay_clock','replay_session']:
    dest.execute('DROP TABLE IF EXISTS '+name)
   dest.executescript(SCHEMA)
   dest.execute('INSERT INTO replay_session VALUES(?,?,?,?,?,?,?,?,?)',(sid,owner,bid,target,seed,start.isoformat(),end.isoformat(),e.enc(choices[target]),e.now()))
   dest.execute('INSERT INTO replay_clock(clock_at,state,speed,wall_at) VALUES(?,?,?,?)',(start.isoformat(),'paused',60,time.time()))
   dest.execute('INSERT INTO replay_target VALUES(?,?,?)',(target,96,24))
   rows=base.execute('SELECT s.*,p.*,'+','.join('b.'+f for f in e.SUPPLY)+' FROM standard_interval s JOIN plant_market p ON p.interval_id=s.id JOIN supply_standard b ON b.interval_id=s.id WHERE s.batch_id=? AND s.trading_date>=? AND s.trading_date<=? ORDER BY s.trading_date,s.slot',(bid,start.date().isoformat(),target)).fetchall()
   for r in rows:
    values={f:r[f] for f in e.NUMERIC};values.update(holiday_flag=r['holiday'],weekend_rest_flag=r['weekend'])
    dest.execute('INSERT INTO replay_input(day,slot,available_at,kind,values_json,reason,actor,created_at) VALUES(?,?,?,?,?,?,?,?)',(r['trading_date'],r['slot'],(dt(r['end_at'])+timedelta(hours=1)).isoformat(),'historical',e.enc(values),'已有公开数据按一小时模拟延迟到达',owner,e.now()))
   dest.commit()
   # Day-ahead starts with no target-day actual observations in its input view.
  finally:dest.close()
 return sid

def visible_days(c,at=None,max_seq=None):
 s=session(c);at=at or clock(c)['clock_at'];first=(date.fromisoformat(s['target_day'])-timedelta(days=28)).isoformat()
 days=e.days_from_l1(c,s['batch_id'],first,s['target_day'])
 start_day=dt(s['start_at']).date().isoformat()
 for d,rows in days.items():
  if d>=start_day:
   for row in rows.values():
    for f in e.NUMERIC:row[MAP.get(f,f)]=None
    row['holiday_flag']=None;row['weekend_rest_flag']=None
 for event in c.execute('SELECT * FROM replay_input WHERE available_at<=? AND (? IS NULL OR seq<=?) ORDER BY available_at,seq',(at,max_seq,max_seq)):
  row=days.setdefault(event['day'],{}).setdefault(event['slot'],dict(slot=event['slot'],interval_end=(datetime.fromisoformat(event['day']).replace(tzinfo=e.TZ)+timedelta(minutes=(event['slot']+1)*15)).isoformat()))
  for f,value in json.loads(event['values_json']).items():row[MAP.get(f,f)]=value
 return days

def make_scope(c,knowledge_mode='as_known'):
 s=session(c);cl=clock(c);known=e.now() if knowledge_mode=='retrospective_learning' else dt(cl['clock_at']).astimezone(e.timezone.utc).isoformat()
 sid='replay_scope_'+e.digest([s['id'],cl['clock_at'],knowledge_mode,known])[:28]
 c.execute('INSERT OR IGNORE INTO workflow_scope VALUES(?,?,?,?,?,?,?)',(sid,s['batch_id'],s['target_day'],cl['clock_at'],knowledge_mode,known,e.now()));c.commit();return sid

def run(c,model_lookup=None,predict=None):
 s=session(c);cl=clock(c);sid=make_scope(c);days=visible_days(c);models=json.loads(s['model_json']);results=[]
 ahead=dt(cl['clock_at']).date().isoformat()<s['target_day']
 for task,spec in tc.TASKS.items():
  if spec['intraday'] and dt(cl['clock_at']).date().isoformat()!=s['target_day']:continue
  # Preserve the first session baseline, only intraday tasks update on later ticks.
  previous=c.execute("SELECT * FROM replay_result WHERE task=? AND state='succeeded' ORDER BY seq DESC LIMIT 1",(task,)).fetchone()
  if not spec['intraday'] and previous:continue
  if previous and previous['cutoff_at']==cl['clock_at'] and not c.execute('SELECT 1 FROM replay_input WHERE kind=\'manual\' AND available_at<=? AND created_at>?',(cl['clock_at'],previous['created_at'])).fetchone():continue
  try:
   model=(model_lookup or prediction.frozen_model)(c,task,s['target_day'],model_id=models[task])
   base_task=prediction.PAIRS.get(task);base=c.execute("SELECT run_id FROM replay_result WHERE task=? AND state='succeeded' ORDER BY seq LIMIT 1",(base_task,)).fetchone() if base_task else None
   if base_task and not base:raise ValueError('本会话尚无对应日前基线，请先生成日前预测')
   prepared=prediction.prepare(c,sid,task,model,base[0] if base else None,input_days=days)
   prepared['snapshot']['replay_session']=s['id']
   prepared['snapshot']['replay_event_seq']=c.execute('SELECT coalesce(max(seq),0) FROM replay_input').fetchone()[0]
   prepared['snapshot']['released_input_hash']=e.digest(days)
   prepared['snapshot']['source_mode']='synthetic' if c.execute("SELECT 1 FROM replay_input WHERE kind='manual' AND available_at<=?",(cl['clock_at'],)).fetchone() else 'public_reference'
   c.commit()
   result=prediction.execute(c,prepared,predict)
   c.execute('INSERT OR IGNORE INTO scoped_forecast VALUES(?,?,?,?)',(sid,task,result['run_id'],'intraday_revision' if spec['intraday'] else 'day_ahead'))
   c.execute('INSERT INTO replay_result(task,run_id,cutoff_at,input_hash,state,message,reused,created_at) VALUES(?,?,?,?,?,?,?,?)',(task,result['run_id'],cl['clock_at'],prepared['snapshot']['model_input_hash'],'succeeded','复用已有数值' if result['reused'] else '已调用现有权重' if prepared['allowed'] else '当前窗口不支持新推理，保留基线',int(result['reused']),e.now()));c.commit();results.append(result)
  except (ValueError,AssertionError,OSError,RuntimeError):
   c.rollback();c.execute('INSERT INTO replay_result(task,run_id,cutoff_at,input_hash,state,message,reused,created_at) VALUES(?,?,?,?,?,?,?,?)',(task,None,cl['clock_at'],'','blocked','现有输入或模型条件不足，请核对历史窗口和基线',0,e.now()));c.commit()
 return results

def advance(c,minutes=15,next_event=False):
 s=session(c);cl=clock(c)
 if next_event:
  event=c.execute('SELECT min(available_at) FROM replay_input WHERE available_at>?',(cl['clock_at'],)).fetchone()[0]
  to=dt(event) if event else dt(s['end_at'])
 else:to=dt(cl['clock_at'])+timedelta(minutes=minutes)
 to=min(to,dt(s['end_at']));state='finished' if to>=dt(s['end_at']) else cl['state']
 c.execute('INSERT INTO replay_clock(clock_at,state,speed,wall_at) VALUES(?,?,?,?)',(to.isoformat(),state,cl['speed'],time.time()));c.commit()

def control(c,state,speed=60):
 cl=clock(c)
 if cl['state']=='finished' and state=='playing':raise ValueError('此会话已到结束时刻，请新建会话，不重写旧记录')
 c.execute('INSERT INTO replay_clock(clock_at,state,speed,wall_at) VALUES(?,?,?,?)',(cl['clock_at'],state,speed,time.time()));c.commit()

def poll_playing(c):
 cl=clock(c)
 if cl['state']!='playing':return
 # Each durable step is a model-native quarter, never a display-only moving line.
 due=(time.time()-cl['wall_at'])*cl['speed']
 if due>=15:
  advance(c,min(240,int(due//15)*15));run(c)

def tick():
 from . import live_prediction
 live_prediction.tick()
 for item in root().glob('*/session.sqlite3'):
  try:
   with lock(item.parent.name,wait=0),closing(connect(item.parent.name)) as c:poll_playing(c)
  except (ValueError,PermissionError,sqlite3.Error):continue

def inject(c,day,slot,field,value,arrival,reason,actor):
 s=session(c);at=dt(arrival);end=datetime.fromisoformat(day).replace(tzinfo=e.TZ)+timedelta(minutes=(slot+1)*15)
 if at.minute%15 or at.second or at.microsecond:raise ValueError('模拟到达时间须为15分钟边界')
 if field not in e.NUMERIC or not 0<=slot<96 or day not in {dt(s['start_at']).date().isoformat(),s['target_day']}:raise ValueError('注入字段或业务区间不在本次模拟范围')
 if at<end+timedelta(hours=1) or at<dt(clock(c)['clock_at']) or at>dt(s['end_at']):raise ValueError('模拟到达不能早于区间结束及既定一小时延迟，也不能回写已过去时点')
 if value is not None and (type(value) not in (int,float) or not math.isfinite(value)):raise ValueError('输入数值无效')
 if not reason.strip():raise ValueError('请填写注入依据')
 c.execute('INSERT INTO replay_input(day,slot,available_at,kind,values_json,reason,actor,created_at) VALUES(?,?,?,?,?,?,?,?)',(day,slot,at.isoformat(),'manual',e.enc({field:value,'source_mode':'synthetic'}),reason,actor,e.now()));c.commit()

def actual(c,task,slot,days):
 s=session(c);day=days.get(s['target_day'],{})
 return tc.target(task,day,slot)

def view(c):
 s=session(c);cl=clock(c);days=visible_days(c);tasks=[]
 for task,spec in tc.TASKS.items():
  row=c.execute('SELECT * FROM replay_result WHERE task=? ORDER BY seq DESC LIMIT 1',(task,)).fetchone()
  saved=c.execute("SELECT * FROM replay_result WHERE task=? AND state='succeeded' ORDER BY seq DESC LIMIT 1",(task,)).fetchone()
  reference=saved
  if not reference and task in prediction.PAIRS:reference=c.execute("SELECT * FROM replay_result WHERE task=? AND state='succeeded' ORDER BY seq LIMIT 1",(prediction.PAIRS[task],)).fetchone()
  points=[]
  if reference:
   for p in c.execute('SELECT * FROM forecast_point WHERE run_id=? ORDER BY slot',(reference['run_id'],)):
    point=dict(p);point['actual']=actual(c,task,p['slot'],days);point['error']=p['prediction']-point['actual'] if point['actual'] is not None else None
    revision=c.execute('SELECT status,reason FROM revision_point WHERE point_id=?',(p['id'],)).fetchone()
    point.update(revision_status=revision['status'] if revision else 'baseline',revision_reason=revision['reason'] if revision else '日前参考保留');points.append(point)
  tasks.append(dict(id=task,name=spec['name'],unit=spec['display_unit'],expected=len(tc.slots(task)),hourly=spec['hourly'],intraday=spec['intraday'],points=points,new_points=sum(p['revision_status']=='revised' for p in points),state=row['state'] if row else 'waiting',message=row['message'] if row else '等待日前准备或目标日内输入',run_id=reference['run_id'] if reference else None))
 events=[dict(r) for r in c.execute('SELECT seq,day,slot,available_at,kind,values_json,reason FROM replay_input WHERE available_at<=? ORDER BY available_at DESC,seq DESC LIMIT 16',(cl['clock_at'],))]
 for event in events:
  event['source_mode']='synthetic' if event['kind']=='manual' else 'public_reference'
  event['values']=[dict(name=LABELS.get(f,'源数据'),field=f,value=v,unit='元/MWh' if 'price' in f else 'MW' if f.startswith(('pv_','load_','wind_')) else '源值（口径待核）') for f,v in json.loads(event.pop('values_json')).items() if f in e.NUMERIC]
 objects=[dict(r) for r in c.execute('SELECT * FROM replay_object ORDER BY created_at DESC')]
 total=c.execute('SELECT count(*) FROM replay_input').fetchone()[0];released=c.execute('SELECT count(*) FROM replay_input WHERE available_at<=?',(cl['clock_at'],)).fetchone()[0]
 return dict(session=dict(id=s['id'],target_day=s['target_day'],source_name='已有公开数据隔离回放',seed=s['seed'],start_at=s['start_at'],end_at=s['end_at']),clock=cl,stage='日前准备' if dt(cl['clock_at']).date().isoformat()<s['target_day'] else '日内跟踪' if dt(cl['clock_at']).date().isoformat()==s['target_day'] else '实际复盘',tasks=tasks,events=events,objects=objects,released=released,total_events=total,notice='历史场景逐步到达；预测由现有权重计算。所有注入、方案和确认只保存在本隔离会话。')

def next_day(c):
 """A new target is a new session; only confirmed simulation cases may be carried."""
 s=session(c)
 if clock(c)['state']!='finished':raise ValueError('本会话尚未结束，请完成当日回放后再进入下一日')
 target=(date.fromisoformat(s['target_day'])+timedelta(days=1)).isoformat()
 child=create(c,s['owner'],s['batch_id'],target,s['seed'])
 with closing(connect(child,s['owner'])) as dest:
  allowed={r[0] for r in c.execute("SELECT object_id FROM replay_object WHERE kind='experience'")}
  for case in c.execute('SELECT * FROM experience_case').fetchall():
   if case['id'] not in allowed:continue
   # Clone already preserves fixed facts. Register only this family's confirmed cases.
   register(dest,'experience',case['id'])
  for event in c.execute("SELECT day,slot,available_at,kind,values_json,reason,actor,created_at FROM replay_input WHERE kind='manual'"):
   dest.execute('INSERT INTO replay_input(day,slot,available_at,kind,values_json,reason,actor,created_at) VALUES(?,?,?,?,?,?,?,?)',tuple(event))
  dest.commit()
 return child

def register(c,kind,oid):c.execute('INSERT OR IGNORE INTO replay_object VALUES(?,?,?)',(kind,oid,e.now()));c.commit()

def input_view(c,task,slot):
 from .operating_imports import FEATURE_LABELS
 from .foundation_lineage import feature_group
 tc.spec(task)
 if slot not in tc.slots(task):raise ValueError('所选区间不属于此任务')
 latest=c.execute("SELECT run_id FROM replay_result WHERE task=? AND state='succeeded' ORDER BY seq DESC LIMIT 1",(task,)).fetchone()
 if not latest and task in prediction.PAIRS:latest=c.execute("SELECT run_id FROM replay_result WHERE task=? AND state='succeeded' ORDER BY seq DESC LIMIT 1",(prediction.PAIRS[task],)).fetchone()
 if not latest:raise ValueError('本会话没有该任务的保存参考')
 point=c.execute('SELECT * FROM forecast_point WHERE run_id=? AND slot=?',(latest[0],slot)).fetchone()
 origin='本会话实际模型输入'
 revision=c.execute('SELECT * FROM revision_point WHERE point_id=?',(point['id'],)).fetchone()
 if revision and revision['status']!='revised':
  point=c.execute('SELECT * FROM forecast_point WHERE id=?',(revision['baseline_point_id'],)).fetchone();origin='此点未运行新模型，展示固定日前基线实际输入'
 run=c.execute('SELECT r.*,m.name FROM forecast_run r JOIN forecast_model m ON m.id=r.model_id WHERE r.id=?',(point['run_id'],)).fetchone();snap=json.loads(run['input_json']);slots=snap.get('slots',[])
 if slot not in slots:raise ValueError('此记录没有可核对的输入矩阵')
 values=snap['x'][slots.index(slot)]
 return dict(origin=origin,model=run['name'],cutoff=point['logical_cutoff'],target_start=point['target_start'],features=[dict(name=FEATURE_LABELS.get(name,'保存历史输入第'+str(i+1)+'项'),group=feature_group(name),value=values[i]) for i,name in enumerate(snap['features'])],notice='保存特征值来自本次权重调用的输入快照；不是因果贡献或自动归因。')
def require_object(c,kind,oid):
 if not c.execute('SELECT 1 FROM replay_object WHERE kind=? AND object_id=?',(kind,oid)).fetchone():raise ValueError('对象不属于当前模拟会话')

def business(c,action,actor,reason,extra,main=None,access=None):
 if not reason.strip():raise ValueError('请填写业务操作依据')
 s=session(c);sid=make_scope(c,extra.get('knowledge_mode','as_known'));info=scope.read(c,sid)
 if action=='plan':
  points=[]
  for task,spec in tc.TASKS.items():
   r=c.execute("SELECT run_id FROM replay_result WHERE task=? AND state='succeeded' ORDER BY seq DESC LIMIT 1",(task,)).fetchone()
   if r:points.extend(c.execute('SELECT p.*,r.task_id,r.site_id,r.batch_id,r.day,t.name,t.unit,t.intraday FROM forecast_point p JOIN forecast_run r ON r.id=p.run_id JOIN forecast_task t ON t.id=r.task_id WHERE p.run_id=? AND p.target_start>=? AND p.logical_cutoff<=?',(r[0],info['information_cutoff'],info['information_cutoff'])).fetchall())
  if not points:raise ValueError('此时点没有可用于剩余窗口方案的预测')
  clauses=[]
  if main is not None and access is not None:
   from .knowledge_core import search
   for hit in search(main,'光伏预测 电价 信息披露',access,region='全国',business_date=s['target_day'],knowledge_at=info['knowledge_cutoff'],environment='research',limit=4)['hits']:
    local=c.execute('SELECT id FROM document_clause WHERE legacy_id=?',(hit['id'],)).fetchone()
    if local:clauses.append(dict(id=local[0],title=hit['document_title'],text=hit['text'],role='background_only_scope_not_executable'))
  # Replay statistics come only from released messages, never a full-history SQL view.
  days=visible_days(c);released=[r for r in days.get(s['target_day'],{}).values() if r.get('pv_actual_mw') is not None]
  market=[]
  target_rows=list(days.get(s['target_day'],{}).values())
  for label,key in [('直调负荷','load'),('风电','wind'),('联络线','import'),('核电','nuclear'),('自备机组','self'),('地方电厂','local')]:
   af=MAP.get(key+'_actual',key+'_actual');rf=MAP.get(key+'_source_forecast',key+'_source_forecast')
   observed=[row[af] for row in target_rows if row.get(af) is not None]
   pairs=[abs(row[af]-row[rf]) for row in target_rows if row.get(af) is not None and row.get(rf) is not None]
   market.append(dict(name=label,n=len(observed),paired_n=len(pairs),actual_mean=sum(observed)/len(observed) if observed else None,source_mae=sum(pairs)/len(pairs) if pairs else None))
  facts=dict(replay=True,source_mode='synthetic' if c.execute("SELECT 1 FROM replay_input WHERE kind='manual' AND available_at<=?",(info['information_cutoff'],)).fetchone() else 'public_reference',information_cutoff=info['information_cutoff'],observed_until=(dt(info['information_cutoff'])-timedelta(hours=1)).isoformat(),observed_date=s['target_day'],replay_event_seq=c.execute('SELECT coalesce(max(seq),0) FROM replay_input').fetchone()[0],visible_actual_points=len(released),supply=market,historical_experiences=[],replay_input_hash=e.digest(days))
  from .foundation_cases import candidates
  allowed_cases={r[0] for r in c.execute("SELECT object_id FROM replay_object WHERE kind='experience'")}
  facts['historical_experiences']=[case for case in candidates(c,s['batch_id'],'public-data-plant',s['target_day'],info['knowledge_cutoff'],{p['task_id'] for p in points}) if case['id'] in allowed_cases]
  out=e.create_plan(c,s['batch_id'],s['target_day'],info['information_cutoff'],clauses=clauses,facts=facts,scope=info,points_override=points)
  register(c,'plan',out['version_id']);return out
 if action=='revise':
  require_object(c,'plan',extra['version_id']);out=e.revise(c,extra['version_id'],actor,reason,extra['changes']);register(c,'plan',out['version_id']);return out
 if action=='archive':
  require_object(c,'plan',extra['version_id']);aid=e.archive(c,extra['version_id'],extra['candidate_id'],actor,reason);register(c,'archive',aid);return dict(archive_id=aid)
 if action=='review':
  require_object(c,'archive',extra['archive_id'])
  if dt(clock(c)['clock_at'])<dt(s['end_at']):raise ValueError('请先推进到全部实绩可见的结束时刻，再对固定归档配对复盘')
  # Build the observations from the replay layer, including manual injections.
  days=visible_days(c);archive=c.execute('SELECT candidate_id FROM plan_archive WHERE id=?',(extra['archive_id'],)).fetchone()
  for r in c.execute('SELECT DISTINCT p.run_id FROM interval_advice a JOIN forecast_point p ON p.id=a.point_id WHERE a.candidate_id=?',(archive[0],)).fetchall():
   rid=r[0];run=c.execute('SELECT task_id,batch_id FROM forecast_run WHERE id=?',(rid,)).fetchone();mid='match_'+e.digest([rid,run['batch_id'],'native-v1'])[:28]
   if not c.execute('SELECT 1 FROM observation_batch WHERE id=?',(mid,)).fetchone():
    c.execute('INSERT INTO observation_batch VALUES(?,?,?,?,?)',(mid,rid,run['batch_id'],'replay_released_input_v1',e.now()))
    c.execute('INSERT INTO replay_pairing VALUES(?,?,?,?)',(mid,e.digest(days),clock(c)['clock_at'],'isolated_replay_with_explicit_overrides'))
    for p in c.execute('SELECT * FROM forecast_point WHERE run_id=?',(rid,)).fetchall():
     value=actual(c,run['task_id'],p['slot'],days);error=p['prediction']-value if value is not None else None
     c.execute('INSERT INTO observation_point VALUES(?,?,?,?,?,?,?,?,?)',(e.ident('obs'),mid,p['id'],None,None,value,error,abs(error) if error is not None else None,'paired' if value is not None else 'missing'))
    c.commit()
  out=e.review(c,extra['archive_id']);register(c,'review',out);return dict(review_id=out)
 if action=='confirm_review':
  require_object(c,'review',extra['review_id']);out=e.confirm_review(c,extra['review_id'],actor,reason,extra['case_kind'],extra['text'],extra.get('conditions',''));register(c,'experience',out);return dict(case_id=out)
 raise ValueError('业务操作无效')
