"""Authenticated simulation sessions, isolated from default business and statistics."""
from contextlib import closing
import json,math
from fastapi import APIRouter,Request,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from typing import Literal
from . import foundation_api as api,replay_runtime as replay,foundation_engine as e
from .learning_api import store_dep
from .storage import Store
from .knowledge_core import require_role

router=APIRouter(prefix='/api/v1/replay',tags=['arrival-simulation'])
from .live_prediction_api import router as live_router
router.include_router(live_router)

class Create(BaseModel):
 model_config=ConfigDict(extra='forbid')
 day:str|None=None
 seed:int=Field(default=0,ge=0,le=2147483647)
 key:str=Field(min_length=8,max_length=100)

class Command(BaseModel):
 model_config=ConfigDict(extra='forbid')
 action:Literal['advance','next_event','play','pause','run','next_day','inject','plan','revise','archive','review','confirm_review']
 key:str=Field(min_length=8,max_length=100)
 expected_clock:str|None=None
 minutes:int=Field(default=15,ge=15,le=1440)
 speed:Literal[15,60,240]=60
 day:str|None=None
 slot:int=Field(default=0,ge=0,le=95)
 field:str|None=None
 value:float|None=Field(default=None,allow_inf_nan=False)
 arrival:str|None=None
 reason:str=Field(default='',max_length=4000)
 version_id:str=''
 candidate_id:str=''
 archive_id:str=''
 review_id:str=''
 changes:list[dict]=Field(default_factory=list,max_length=96)
 case_kind:Literal['supported','counterexample','uncertain']='uncertain'
 text:str=Field(default='',max_length=4000)
 conditions:str=Field(default='',max_length=4000)
 knowledge_mode:Literal['as_known','retrospective_learning']='as_known'

def identity(request,write=False):
 user,access=api.identity(request,write)
 if write:
  origin=request.headers.get('origin')
  if origin:
   from urllib.parse import urlsplit
   if urlsplit(origin).netloc!=request.headers.get('host'):raise HTTPException(403,'请从本站模拟页面操作')
 return user['user_id'],access

@router.get('/catalog')
def catalog(request:Request):
 owner,access=identity(request)
 with closing(api.connect()) as c:
  bid=api.owned_batch(c);dates,_=replay.eligible_days(c,bid)
 sessions=[]
 for item in replay.root().glob('*/session.sqlite3'):
  try:
   with closing(replay.connect(item.parent.name,owner)) as db:
    s=replay.session(db);cl=replay.clock(db);sessions.append(dict(id=s['id'],day=s['target_day'],seed=s['seed'],clock=cl['clock_at'],state=cl['state'],created_at=s['created_at']))
  except (ValueError,PermissionError):continue
 return dict(capabilities=dict(write='editor' in access.roles,confirm='editor' in access.roles and 'reviewer' in access.roles),dates=dates,sessions=sorted(sessions,key=lambda x:x['created_at'],reverse=True),fields=[dict(key=f,name=replay.LABELS.get(f,'源数据'),unit='元/MWh' if 'price' in f else 'MW' if f.startswith(('pv_','load_','wind_')) else '源值（口径待核）') for f in e.NUMERIC])

@router.post('/sessions')
def create(body:Create,request:Request):
 owner,_=identity(request,True)
 # Idempotency belongs to the requesting identity, not an editable display name.
 with replay.lock('create-request'):
  for item in replay.root().glob('*/create.json'):
   x=json.loads(item.read_text())
   if x['owner']==owner and x['key']==body.key:
    if x['digest']!=e.digest(body.model_dump()):raise ValueError('同一创建请求不能更换日期或种子')
    return dict(id=item.parent.name)
  with closing(api.connect()) as c:sid=replay.create(c,owner,api.owned_batch(c),body.day,body.seed)
  receipt=replay.path(sid)/'create.pending'
  receipt.write_text(e.enc(dict(owner=owner,key=body.key,digest=e.digest(body.model_dump()))));receipt.replace(replay.path(sid)/'create.json')
 with replay.lock(sid),closing(replay.connect(sid,owner)) as c:replay.run(c)
 return dict(id=sid)

@router.get('/sessions/{sid}')
def view(sid:str,request:Request):
 owner,_=identity(request)
 with closing(replay.connect(sid,owner)) as c:return replay.view(c)

@router.get('/sessions/{sid}/plans/{vid}')
def detail(sid:str,vid:str,request:Request,main:Store=Depends(store_dep)):
 owner,access=identity(request)
 with closing(replay.connect(sid,owner)) as c:
  replay.require_object(c,'plan',vid)
  return api.detail(c,vid,access,main)

@router.get('/sessions/{sid}/inputs')
def inputs(sid:str,request:Request,task:str,slot:int):
 owner,_=identity(request)
 with closing(replay.connect(sid,owner)) as c:return replay.input_view(c,task,slot)

@router.post('/sessions/{sid}/commands')
def command(sid:str,body:Command,request:Request,main:Store=Depends(store_dep)):
 owner,access=identity(request,True)
 if body.action in {'archive','review','confirm_review'}:require_role(access,'reviewer')
 if body.minutes%15:raise ValueError('模拟推进必须为15分钟整数倍')
 with replay.lock(sid),closing(replay.connect(sid,owner)) as c:
  signature=e.digest(body.model_dump());old=c.execute('SELECT * FROM replay_command WHERE key=?',(body.key,)).fetchone()
  if old:
   if old['actor']!=owner or old['digest']!=signature:raise ValueError('操作请求已用于其他内容')
   result=json.loads(old['result_json'])
   if result.get('_pending'):raise HTTPException(409,'前次操作尚未确认完成，请核对时钟与结果，不自动重复推进')
   return result
  if body.action!='pause' and body.expected_clock and body.expected_clock!=replay.clock(c)['clock_at']:raise ValueError('模拟时钟已变化，请核对最新时点后操作')
  if body.action not in {'pause','play'} and replay.clock(c)['state']=='playing':raise ValueError('请先暂停，再录入或处理业务对象')
  c.execute('INSERT INTO replay_command VALUES(?,?,?,?,?)',(body.key,owner,signature,e.enc({'_pending':True}),e.now()));c.commit()
  action=body.action
  if action in {'play','pause'}:replay.control(c,'playing' if action=='play' else 'paused',body.speed);result={}
  elif action in {'advance','next_event'}:
   if replay.clock(c)['state']=='playing':raise ValueError('请先暂停，再手动推进模拟时钟')
   replay.advance(c,body.minutes,action=='next_event');replay.run(c);result={}
  elif action=='run':replay.run(c);result={}
  elif action=='inject':replay.inject(c,body.day or '',body.slot,body.field or '',body.value,body.arrival or '',body.reason,owner);replay.run(c);result={}
  elif action=='next_day':
   if replay.clock(c)['state']=='playing':raise ValueError('请先暂停再开始下一业务日')
   result=dict(session_id=replay.next_day(c))
  else:result=replay.business(c,action,'local:'+owner,body.reason,body.model_dump(),main,access)
  c.execute('UPDATE replay_command SET result_json=? WHERE key=?',(e.enc(result),body.key));c.commit()
  return result
