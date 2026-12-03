"""The main workbench contracts resolved against one continuous prediction stream."""
from contextlib import closing,contextmanager
from datetime import datetime,timedelta,date
import json,sqlite3
from fastapi import APIRouter,Request,Depends
from . import live_prediction as live,live_business as business,foundation_api as api,foundation_engine as e,foundation_scope as scopes,simulation_views as views,task_catalog as tc
from .learning_api import store_dep
from .storage import Store
from .knowledge_core import require_role
router=APIRouter(prefix='/workbench',tags=['continuous-business'])

@contextmanager
def opened(request,day=None,cutoff_at=None,batch_id=None):
 user,access=api.identity(request)
 if not live.location().is_file():raise ValueError('连续预测正在启动，请等待首轮结果')
 with closing(live.open_db(True)) as c:
  if not c.execute("SELECT 1 FROM sqlite_master WHERE name='live_business_run'").fetchone():raise ValueError('连续预测业务关联正在准备，请稍后查看')
  cfg=c.execute('SELECT * FROM live_config').fetchone()
  if batch_id is not None and batch_id!=cfg['batch_id']:raise ValueError('数据来源与当前连续预测不一致')
  end=scopes.BusinessScope(day,cutoff_at).cutoff_at if cutoff_at else None
  tick=business.selected_tick(c,day,end)
  yield c,tick,user,access

@router.get('/catalog')
def catalog(request:Request):
 with opened(request) as (c,t,_,access):
  cfg=c.execute('SELECT * FROM live_config').fetchone();latest=live.context();dates=[r[0] for r in c.execute('SELECT DISTINCT t.target_day FROM live_tick t JOIN live_business_run r ON r.tick_id=t.id ORDER BY t.target_day')]
  return dict(dates=dates,versions=[dict(id=cfg['batch_id'],name='一月连续预测数据',dates=dates,created_at=cfg['created_at'])],default_date=t['target_day'],default_batch_id=cfg['batch_id'],continuous=dict(clock_at=business.clock(c),state=latest['state'],cutoff_at=t['simulated_at'],day=t['target_day'],period_seconds=900,next_due_epoch=latest['next_due_epoch'],server_epoch=latest['server_epoch'],observed_until=latest['observed_until'],tick_state=latest['tick_state'],can_control='editor' in access.roles,history=latest['history']))

@router.get('/context')
def context(request:Request,day:str,cutoff_at:str,batch_id:str|None=None,view_mode:str='as_of',plan_version_id:str|None=None,candidate_id:str|None=None,knowledge_mode:str='as_known'):
 with opened(request,day,cutoff_at,batch_id) as (c,t,_,access):
  result=business.context(c,t,view_mode,plan_version_id,candidate_id);result['capabilities']=dict(edit='editor' in access.roles,confirm='editor' in access.roles and 'reviewer' in access.roles);return result

@router.get('/source')
def source(request:Request,day:str,cutoff_at:str,batch_id:str|None=None,view_mode:str='as_of'):
 with opened(request,day,cutoff_at,batch_id) as (c,t,_,__):
  end=business.clock(c) if view_mode=='historical' else t['simulated_at'];result=views.source_view(c,c.execute('SELECT batch_id FROM live_config').fetchone()[0],day,end,'as_of');result['metadata']['name']='公开历史连续输入';return result

@router.get('/point')
def point(request:Request,day:str,cutoff_at:str,task_id:str,slot:int,run_id:str|None=None,batch_id:str|None=None,view_mode:str='as_of'):
 with opened(request,day,cutoff_at,batch_id) as (c,t,_,__):
  rid=run_id or business.runs(c,t).get(task_id);saved=business.require_run(c,rid,day,task_id)
  if saved['simulated_at']>t['simulated_at']:raise ValueError('保存预测晚于当前查看截止')
  cfg=c.execute('SELECT * FROM live_config').fetchone();result=views.point(c,cfg['batch_id'],day,t['simulated_at'],task_id,slot,'as_of',rid)
  original=business.input_point(c,result['point']['id']);raw=views.point(c,cfg['batch_id'],day,t['simulated_at'],original['task_id'],slot,'as_of',original['run_id'])
  snap=json.loads(c.execute('SELECT input_json FROM forecast_run WHERE id=?',(original['run_id'],)).fetchone()[0]);info=snap.get('information_cutoff') or original['logical_cutoff']
  result['inputs']=dict(raw['inputs'],input_run_id=original['run_id'],input_point_id=original['id'],logical_cutoff=info,origin='original_saved_input');result['input_model_name']=raw['model_name']
  if view_mode=='historical':
   val=views.actual(c,cfg['batch_id'],day,slot,tc.spec(task_id)['target'],views.visible_end(day,business.clock(c),'as_of'));result['point'].update(actual=val,error=result['point']['prediction']-val if val is not None else None)
  return result

@router.get('/input-lineage')
def lineage(request:Request,day:str,cutoff_at:str,task_id:str,slot:int,run_id:str,position:int):
 from .foundation_lineage import rows
 with opened(request,day,cutoff_at) as (c,t,_,__):
  saved=business.require_run(c,run_id,day,task_id)
  if saved['simulated_at']>t['simulated_at']:raise ValueError('输入记录晚于当前截止')
  p=c.execute('SELECT id FROM forecast_point WHERE run_id=? AND slot=?',(run_id,slot)).fetchone()
  if not p:raise ValueError('所选输入时段不存在')
  original=business.input_point(c,p[0]);snap=json.loads(c.execute('SELECT input_json FROM forecast_run WHERE id=?',(original['run_id'],)).fetchone()[0]);at=snap.get('information_cutoff') or original['logical_cutoff']
  return rows(c,original['run_id'],original['id'],position,views.visible_end(day,at,'as_of'))

@router.get('/calendar')
def calendar(request:Request,day:str,cutoff_at:str,task_id:str,month:str,batch_id:str|None=None,view_mode:str='as_of'):
 with opened(request,day,cutoff_at,batch_id) as (c,t,_,__):
  dates=[r[0] for r in c.execute('SELECT DISTINCT target_day FROM live_tick WHERE simulated_at<=? ORDER BY target_day',(business.clock(c),))];items=[];cursor=date.fromisoformat(month+'-01');stop=(cursor.replace(day=28)+timedelta(days=4)).replace(day=1)
  while cursor<stop:
   d=cursor.isoformat();value=dict(day=d,state='unavailable',mae=None,paired=0,predicted=0,expected=len(tc.slots(task_id)))
   if d in dates:
    try:
     tick=business.selected_tick(c,d,t['simulated_at'] if d==day else None);task=next(x for x in business.context(c,tick,view_mode)['tasks'] if x['id']==task_id);value.update(state='paired' if task['paired'] else 'pending_actual',mae=task['mae'],paired=task['paired'],predicted=len(task['points']))
    except ValueError:pass
   items.append(value);cursor+=timedelta(days=1)
  return dict(month=month,task_id=task_id,metric_kind='adopted_reference_mae' if tc.spec(task_id)['intraday'] else 'prediction_mae',unit=tc.spec(task_id)['display_unit'],days=items,scale_max=max((x['mae'] or 0 for x in items),default=0),first=min(dates),last=max(dates))

@router.get('/tasks')
def tasks(request:Request,day:str,cutoff_at:str,batch_id:str|None=None):
 with opened(request,day,cutoff_at,batch_id) as (c,t,_,__):return business.runtime(c,t)

@router.get('/historical-backcasts')
def backcasts(request:Request):
 api.identity(request);return dict(tasks=[],notice='当前范围只读取连续调度的保存预测，不另做事后回算')

@router.get('/plans/{vid}')
def plan(vid:str,request:Request,main:Store=Depends(store_dep)):
 with opened(request) as (c,_,__,access):
  t=business.require_plan(c,vid);result=api.detail(c,vid,access,main)
  result['continuous_tick']=t['simulated_at']
  for r in result['reviews']:
   at=c.execute('SELECT observed_at FROM live_business_review WHERE review_id=?',(r['id'],)).fetchone();r['observed_until']=at[0] if at else None
  return result

@router.get('/plans/{vid}/evidence/{eid}/components')
def evidence(vid:str,eid:str,request:Request,main:Store=Depends(store_dep)):
 from .foundation_evidence import components
 with opened(request) as (c,_,__,access):business.require_plan(c,vid);api.detail(c,vid,access,main);return components(c,vid,eid)

@router.post('/commands')
def command(b:api.Command,request:Request,main:Store=Depends(store_dep)):
 from .live_business_commands import command as execute
 user,access=api.identity(request,True)
 from urllib.parse import urlsplit
 if request.headers.get('origin') and urlsplit(request.headers['origin']).netloc!=request.headers.get('host'):raise PermissionError('请从本站业务页面操作')
 if b.action in ('archive','review','confirm_review'):require_role(access,'reviewer')
 return execute(b,user,access,main)
