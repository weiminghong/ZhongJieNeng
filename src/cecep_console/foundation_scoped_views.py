"""One explicit time/source context for the current business UI; no writes on GET."""
import json
from . import foundation_engine as e,simulation_views as views,foundation_scope as scopes
from . import foundation_prediction as prediction,foundation_scheduler as scheduler

def require_runtime(c):
 if not c.execute("SELECT 1 FROM sqlite_master WHERE name='workflow_scope'").fetchone():raise ValueError('业务时间与任务结构尚未升级，请联系维护人员')

def available_baselines(c,scope,task):
 result=[]
 try:
  target=prediction.PAIRS[task]
 except KeyError:return result
 for row in c.execute("SELECT r.id,m.name,r.created_at FROM forecast_run r JOIN forecast_model m ON m.id=r.model_id WHERE r.batch_id=? AND r.day=? AND r.task_id=? AND (SELECT state FROM run_event WHERE run_id=r.id ORDER BY rowid DESC LIMIT 1)='succeeded' ORDER BY r.rowid DESC",(scope['batch_id'],scope['target_date'],target)):
  try:
   run,points=prediction.baseline(c,scope,task,row['id'])
   result.append(dict(id=run['id'],name=row['name'],created_at=row['created_at'],points=[dict(id=p['id'],slot=p['slot'],target_start=p['target_start'],target_end=p['target_end'],logical_cutoff=p['logical_cutoff'],prediction=p['prediction']) for p in points]))
  except ValueError:continue
 return result

def context(c,bid,scope,view,plan_version_id=None,candidate_id=None,task_id=None,baseline_id=None):
 require_runtime(c)
 if not c.execute('SELECT 1 FROM standard_interval WHERE batch_id=? AND trading_date=?',(bid,scope.day)).fetchone():raise ValueError('目标业务日期不在所选来源版本内')
 saved_scope=None
 if plan_version_id:
  saved=c.execute('SELECT v.*,p.batch_id,p.day FROM plan_version v JOIN analysis_plan p ON p.id=v.plan_id WHERE v.id=?',(plan_version_id,)).fetchone()
  if not saved or saved['day']!=scope.day:raise ValueError('保存方案不属于当前目标业务日期')
  if saved['logical_cutoff']!=scope.cutoff_at:raise ValueError('请恢复保存方案的完整信息截止后查看')
  bid=saved['batch_id'];saved_scope=c.execute('SELECT s.* FROM plan_scope p JOIN workflow_scope s ON s.id=p.scope_id WHERE p.version_id=?',(plan_version_id,)).fetchone()
 record=saved_scope or scopes.existing(c,bid,scope)
 info=dict(record) if record else dict(id=None,batch_id=bid,target_date=scope.day,information_cutoff=scope.cutoff_at,knowledge_mode=scope.knowledge_mode,knowledge_cutoff=scope.knowledge_cutoff)
 if plan_version_id and not saved_scope:info.update(knowledge_mode='legacy_saved',knowledge_cutoff=saved['knowledge_cutoff'])
 info['source_name']=scopes.source_name(c,bid)
 run_map={};baselines={}
 for t in c.execute('SELECT * FROM forecast_task ORDER BY id'):
  if t['intraday']:
   options=available_baselines(c,info,t['id']);selected=next((b for b in options if b['id']==baseline_id and t['id']==task_id),None) or (options[0] if options else None)
   if baseline_id and t['id']==task_id and not any(b['id']==baseline_id for b in options):raise ValueError('日前基线不属于当前来源、目标日或截止')
   if selected:
    known=views.visible_end(scope.day,scope.cutoff_at,view)
    for point in selected['points']:
     value=views.actual(c,bid,scope.day,point['slot'],t['target'],known)
     point.update(actual=value,error=point['prediction']-value if value is not None else None,source_reference=None,quality='paired' if value is not None else 'pending')
   baselines[t['id']]=dict(options=[{k:v for k,v in option.items() if k!='points'} for option in options],selected=selected)
   requested=baseline_id if t['id']==task_id else None
   run=c.execute("SELECT r.id FROM scoped_forecast f JOIN workflow_scope s ON s.id=f.scope_id JOIN forecast_run r ON r.id=f.run_id JOIN intraday_revision v ON v.run_id=r.id WHERE s.batch_id=? AND s.target_date=? AND s.information_cutoff=? AND f.task_id=? AND (? IS NULL OR v.baseline_run_id=?) ORDER BY f.rowid DESC LIMIT 1",(bid,scope.day,scope.cutoff_at,t['id'],requested,requested)).fetchone()
  else:
   run=c.execute("SELECT r.id FROM forecast_run r WHERE r.batch_id=? AND r.day=? AND r.task_id=? AND (SELECT state FROM run_event WHERE run_id=r.id ORDER BY rowid DESC LIMIT 1)='succeeded' AND EXISTS(SELECT 1 FROM forecast_point p WHERE p.run_id=r.id AND p.logical_cutoff<=?) ORDER BY r.rowid DESC LIMIT 1",(bid,scope.day,t['id'],scope.cutoff_at)).fetchone()
  run_map[t['id']]=run[0] if run else ''
 result=views.context(c,bid,scope.day,scope.cutoff_at,view,plan_version_id,candidate_id,run_map=None if plan_version_id else run_map)
 for t in result['tasks']:
  if t['id'] in baselines:t['baseline']=baselines[t['id']]
  rev=c.execute('SELECT * FROM intraday_revision WHERE run_id=?',(t['run_id'],)).fetchone() if t['run_id'] else None
  t['execution_method']='baseline_revision' if rev else 'saved_day_ahead' if not t['intraday'] else 'legacy_independent' if plan_version_id and t['points'] else 'needs_revision'
  if rev:
   if t['id'] in baselines:
    t['baseline']['selected']=next((b for b in available_baselines(c,info,t['id']) if b['id']==rev['baseline_run_id']),None)
   mapping={r['point_id']:r for r in c.execute('SELECT r.*,p.prediction AS baseline_prediction FROM revision_point r JOIN forecast_point p ON p.id=r.baseline_point_id WHERE r.revision_id=?',(rev['id'],))}
   for p in t['points']:
    r=mapping[p['id']];p.update(baseline_prediction=r['baseline_prediction'],revision_status=r['status'],revision_reason=r['reason'],generated_prediction=p['prediction'] if r['status']=='revised' else None)
   t['revision']=dict(id=rev['id'],baseline_run_id=rev['baseline_run_id'],cutoff_at=info['information_cutoff'],revised_points=sum(p['revision_status']=='revised' for p in t['points']))
 result.update(scope=info,cutoff_at=scope.cutoff_at,until=scope.cutoff_at[11:16],day=scope.day,runtime=scheduler.status(c,info['id']) if info['id'] else dict(tasks=[],automatic=scheduler.status(c)['automatic'],checked_at=scheduler.status(c)['checked_at']))
 return result

def eligible_points(c,bid,scope,baseline_ids=None):
 view=context(c,bid,scope,'as_of')
 runs={t['id']:t['run_id'] for t in view['tasks'] if t['run_id']}
 for task,baseline_id in (baseline_ids or {}).items():
  if task not in prediction.PAIRS:raise ValueError('所选基线任务无效')
  view2=context(c,bid,scope,'as_of',task_id=task,baseline_id=baseline_id)
  runs[task]=next(t['run_id'] for t in view2['tasks'] if t['id']==task)
 rows=[]
 for rid in runs.values():
  if not rid:continue
  rows.extend(c.execute('SELECT p.*,r.task_id,r.site_id,r.batch_id,r.day,t.name,t.unit,t.intraday FROM forecast_point p JOIN forecast_run r ON r.id=p.run_id JOIN forecast_task t ON t.id=r.task_id WHERE r.id=? AND p.logical_cutoff<=? AND p.target_start>=? ORDER BY p.slot',(rid,scope.cutoff_at,scope.cutoff_at)).fetchall())
 return rows
