"""One append-only bridge from continuous model results into the existing business entities."""
from contextlib import closing
from datetime import datetime,timedelta
import hashlib,json,sqlite3
from . import live_prediction as live,foundation_engine as e,foundation_scope as scopes,task_catalog as tc,simulation_views as views

SQL="""
CREATE TABLE live_business_schema(version INTEGER PRIMARY KEY,checksum TEXT NOT NULL);
CREATE TABLE live_business_run(result_id TEXT PRIMARY KEY REFERENCES live_result,id TEXT NOT NULL UNIQUE REFERENCES forecast_run,tick_id TEXT NOT NULL REFERENCES live_tick,task_id TEXT NOT NULL REFERENCES forecast_task,UNIQUE(tick_id,task_id));
CREATE TABLE live_business_point(point_id TEXT PRIMARY KEY REFERENCES forecast_point,input_point_id TEXT NOT NULL REFERENCES forecast_point,origin TEXT NOT NULL);
CREATE TABLE live_business_plan(version_id TEXT PRIMARY KEY REFERENCES plan_version,tick_id TEXT NOT NULL REFERENCES live_tick);
CREATE TABLE live_business_review(review_id TEXT PRIMARY KEY REFERENCES review_record,observed_at TEXT NOT NULL);
"""

def migrate(c):
 checksum=hashlib.sha256(SQL.encode()).hexdigest()
 if c.execute("SELECT 1 FROM sqlite_master WHERE name='live_business_schema'").fetchone():
  row=c.execute('SELECT * FROM live_business_schema WHERE version=1').fetchone()
  if not row or row['checksum']!=checksum:raise ValueError('连续预测业务结构校验不一致')
  return
 c.execute('BEGIN IMMEDIATE')
 try:
  statement=''
  for line in SQL.splitlines(True):
   statement+=line
   if sqlite3.complete_statement(statement):c.execute(statement);statement=''
  for name in ['live_business_schema','live_business_run','live_business_point','live_business_plan','live_business_review']:
   for op in ['UPDATE','DELETE']:c.execute(f"CREATE TRIGGER {name}_no_{op.lower()} BEFORE {op} ON {name} BEGIN SELECT RAISE(ABORT,'append-only live business'); END")
  c.execute('INSERT INTO live_business_schema VALUES(1,?)',(checksum,));c.commit()
 except BaseException:c.rollback();raise

def sync(c):
 """Materialize stored values, never re-infer or copy predictions from other contexts."""
 migrate(c)
 ticks=c.execute("SELECT t.* FROM live_tick t WHERE (SELECT state FROM live_event WHERE tick_id=t.id AND step='tick' ORDER BY seq DESC LIMIT 1)='succeeded' AND (SELECT count(*) FROM live_result WHERE tick_id=t.id)=6 AND (SELECT count(*) FROM live_business_run WHERE tick_id=t.id)<6 ORDER BY ordinal").fetchall()
 for tick in ticks:
  c.execute('BEGIN IMMEDIATE')
  try:
   for r in c.execute('SELECT * FROM live_result WHERE tick_id=? ORDER BY rowid',(tick['id'],)).fetchall():
    if c.execute('SELECT 1 FROM live_business_run WHERE result_id=?',(r['id'],)).fetchone():continue
    rid='continuous_'+e.digest(r['id'])[:28];snap=json.loads(r['input_json']);spec=tc.spec(r['task_id']);cfg=c.execute('SELECT * FROM live_config').fetchone()
    stamp=e.now();snap.update(live_result_id=r['id'],live_tick_id=tick['id'],issued_at=tick['simulated_at'],source_result_saved_at=r['created_at'])
    c.execute('INSERT INTO forecast_run VALUES(?,?,?,?,?,?,?,?,?,?)',(rid,cfg['batch_id'],'public-data-plant',r['task_id'],r['model_id'],tick['target_day'],e.digest(snap),e.enc(snap),'continuous_saved_inference_v1',stamp))
    c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(e.ident('event'),rid,'running','projecting_saved_result',e.now()))
    points=json.loads(r['points_json'])
    c.executemany('INSERT INTO forecast_point VALUES(?,?,?,?,?,?,?,?)',[(rid+':'+str(p['slot']),rid,p['slot'],p['start'],p['end'],tick['simulated_at'],p['prediction'],p['prediction']) for p in points])
    from .foundation_lineage import definition
    c.executemany('INSERT INTO feature_lineage VALUES(?,?,?,?)',[(rid,rid+':'+str(p['slot']),i+1,e.enc(definition(r['task_id'],name,tick['target_day'],p['slot']))) for p in points for i,name in enumerate(snap['features'])])
    if spec['intraday']:
     sid=scopes.ensure(scopes.BusinessScope(tick['target_day'],tick['simulated_at']),c,cfg['batch_id']);revision='continuous_revision_'+e.digest(rid)[:20]
     c.execute('INSERT INTO intraday_revision VALUES(?,?,?,?,?,?,?)',(revision,sid,r['baseline_run_id'],rid,'continuous_saved_supported_points_v1',e.enc(snap),stamp))
     for p in points:
      pid=rid+':'+str(p['slot']);origin=p['origin'];input_point=None
      if origin=='issued_prediction':
       prior=c.execute('SELECT id FROM live_business_run WHERE tick_id=? AND task_id=?',(p.get('issued_tick'),r['task_id'])).fetchone()
       if not prior:raise ValueError('此前已发预测尚未接入，不能替换成最新输入')
       input_point=prior[0]+':'+str(p['slot'])
      elif origin in ('executed_baseline','unsupported_baseline'):input_point=r['baseline_run_id']+':'+str(p['slot'])
      state='revised' if origin=='revised' else 'unsupported_baseline' if origin=='unsupported_baseline' else 'executed_baseline'
      c.execute('INSERT INTO revision_point VALUES(?,?,?,?,?)',(revision,pid,r['baseline_run_id']+':'+str(p['slot']),state,{'revised':'本轮日内模型新输出','issued_prediction':'此前已发日内预测，保留原值和原输入','unsupported_baseline':'输入不足，沿用保存的日前基线','executed_baseline':'已发生时段的日前参考'}[origin]))
      c.execute('INSERT INTO live_business_point VALUES(?,?,?)',(pid,input_point or pid,origin))
    else:
     c.executemany('INSERT INTO live_business_point VALUES(?,?,?)',[(rid+':'+str(p['slot']),rid+':'+str(p['slot']),p['origin']) for p in points])
    c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(e.ident('event'),rid,'succeeded','linked_actual_inference' if r['called'] else 'linked_baseline_no_new_call',e.now()))
    c.execute('INSERT INTO live_business_run VALUES(?,?,?,?)',(r['id'],rid,tick['id'],r['task_id']))
   c.commit()
  except BaseException:c.rollback();raise

def clock(c):
 cfg=c.execute('SELECT * FROM live_config').fetchone();last=c.execute('SELECT * FROM live_tick ORDER BY ordinal DESC LIMIT 1').fetchone();value=last['simulated_at'] if last else cfg['start_at']
 if live.state(c)['state']=='finished':value=(datetime.fromisoformat(cfg['end_day']).replace(tzinfo=e.TZ)+timedelta(days=1,hours=1)).isoformat()
 return value

def selected_tick(c,day=None,end=None,tid=None):
 where=['(SELECT count(*) FROM live_business_run WHERE tick_id=t.id)=6'];args=[]
 for key,val in [('target_day',day),('simulated_at',end),('id',tid)]:
  if val is not None:where.append('t.'+key+'=?');args.append(val)
 row=c.execute('SELECT t.* FROM live_tick t WHERE '+' AND '.join(where)+' ORDER BY ordinal DESC LIMIT 1',args).fetchone()
 if not row:raise ValueError('当前选择尚无完整的连续预测版本，请选择已生成的时段')
 return row

def runs(c,tick):return {r['task_id']:r['id'] for r in c.execute('SELECT * FROM live_business_run WHERE tick_id=?',(tick['id'],))}

def require_plan(c,vid):
 row=c.execute('SELECT t.* FROM live_business_plan p JOIN live_tick t ON t.id=p.tick_id WHERE p.version_id=?',(vid,)).fetchone()
 if not row:raise ValueError('方案不属于连续预测数据范围')
 return row

def require_run(c,rid,day,task):
 row=c.execute('SELECT f.*,t.simulated_at FROM live_business_run b JOIN forecast_run f ON f.id=b.id JOIN live_tick t ON t.id=b.tick_id WHERE b.id=? AND f.day=? AND f.task_id=?',(rid,day,task)).fetchone()
 if not row:raise ValueError('预测不属于所选连续数据、日期或任务')
 return row

def context(c,tick,view='as_of',vid=None,candidate=None):
 cfg=c.execute('SELECT * FROM live_config').fetchone();end=tick['simulated_at'];day=tick['target_day']
 if vid:
  original=require_plan(c,vid)
  if original['id']!=tick['id']:raise ValueError('请恢复方案保存的连续预测时点')
 result=views.context(c,cfg['batch_id'],day,end,'as_of',vid,candidate,None if vid else runs(c,tick))
 known=views.visible_end(day,clock(c) if view=='historical' else end,'as_of')
 for task in result['tasks']:
  spec=tc.spec(task['id']);task['execution_method']='baseline_revision' if spec['intraday'] else 'saved_day_ahead'
  mapped=c.execute('SELECT r.* FROM live_business_run b JOIN live_result r ON r.id=b.result_id WHERE b.id=?',(task['run_id'],)).fetchone() if task['run_id'] else None
  if mapped:task['created_at']=mapped['created_at'];task['execution']['saved_at']=mapped['created_at']
  for point in task['points']:
   point['actual']=views.actual(c,cfg['batch_id'],day,point['slot'],spec['target'],known)
   point['error']=point['prediction']-point['actual'] if point['actual'] is not None else None
   point['quality']='paired' if point['actual'] is not None else 'missing' if point['target_end']<=known else 'pending'
   if spec['intraday']:
    v=c.execute('SELECT x.*,b.prediction AS baseline_prediction,k.origin FROM revision_point x JOIN forecast_point b ON b.id=x.baseline_point_id JOIN live_business_point k ON k.point_id=x.point_id WHERE x.point_id=?',(point['id'],)).fetchone()
    point.update(baseline_prediction=v['baseline_prediction'],revision_status='issued_prediction' if v['origin']=='issued_prediction' else v['status'],revision_reason=v['reason'],generated_prediction=point['prediction'] if v['origin']=='revised' else None)
  errors=[p['error'] for p in task['points'] if p['error'] is not None];task.update(paired=len(errors),mae=sum(abs(v) for v in errors)/len(errors) if errors else None)
  if spec['intraday'] and mapped:
   base=c.execute('SELECT r.*,m.name AS model_name FROM forecast_run r JOIN forecast_model m ON m.id=r.model_id WHERE r.id=?',(mapped['baseline_run_id'],)).fetchone()
   basepoints=[dict(p) for p in c.execute('SELECT * FROM forecast_point WHERE run_id=? ORDER BY slot',(base['id'],))]
   for p in basepoints:p['actual']=views.actual(c,cfg['batch_id'],day,p['slot'],spec['target'],known)
   task['baseline']=dict(options=[dict(id=base['id'],name=base['model_name'],created_at=base['created_at'])],selected=dict(id=base['id'],name=base['model_name'],created_at=base['created_at'],points=basepoints))
   task['revision']=dict(id=task['run_id'],baseline_run_id=base['id'],cutoff_at=end,revised_points=mapped['new_points'])
  task['inputs']['notice']='读取本轮真实调用时保存的输入；沿用值追到原轮次或日前基线。'
 result['plans']=[dict(p,source_name='连续预测 · 固定版本') for p in result['plans'] if c.execute('SELECT 1 FROM live_business_plan WHERE version_id=?',(p['id'],)).fetchone()]
 result['summary'].update(pending_plans=sum(not p['archived'] and p['is_latest'] for p in result['plans']),pending_reviews=sum(p['archived'] and not p['reviews'] for p in result['plans']),confirmed_experiences=sum(p['experiences'] for p in result['plans']))
 result.update(day=day,until=end[11:16],cutoff_at=end,observed_until=known,view_mode=view,source_mode='public_reference',scenario_mode='january_continuous_business',scope=dict(id=None,batch_id=cfg['batch_id'],target_date=day,information_cutoff=end,knowledge_mode='as_known',knowledge_cutoff=end,source_name='一月公开历史连续输入'),runtime=runtime(c,tick),notice='一月公开历史数据按模拟时钟到达，沿用主工作台完成预测、方案和复盘。')
 from .forecast_diagnostics import context_diagnostics
 return context_diagnostics(result)

def runtime(c,tick):
 rows=[]
 for r in c.execute('SELECT r.* FROM live_business_run b JOIN live_result r ON r.id=b.result_id WHERE b.tick_id=?',(tick['id'],)):
  rows.append(dict(id=r['id'],task_id=r['task_id'],name=tc.spec(r['task_id'])['name'],state='succeeded',message='已实际调用权重并保存' if r['called'] else '输入不足，保留参考；本轮未调用权重',model_called_at=r['created_at'] if r['called'] else None,result_saved_at=r['created_at'],updated_at=r['created_at'],retry_at=None,result=dict(revised_points=r['new_points']),source_name='连续预测'))
 return dict(enabled=True,tasks=rows,automatic=dict(day=tick['target_day'],cutoff_at=tick['simulated_at'],input_state='input_unchanged',enabled=True,tasks=rows),checked_at=max((r['updated_at'] for r in rows),default=None),continuous=True)

def input_point(c,pid):
 row=c.execute('SELECT input_point_id FROM live_business_point WHERE point_id=?',(pid,)).fetchone()
 if not row:raise ValueError('该预测点没有连续输入关联')
 return c.execute('SELECT p.*,r.task_id FROM forecast_point p JOIN forecast_run r ON r.id=p.run_id WHERE p.id=?',(row[0],)).fetchone()

def review(c,aid):
 archive=c.execute('SELECT * FROM plan_archive WHERE id=?',(aid,)).fetchone()
 if not archive:raise ValueError('归档记录不存在')
 require_plan(c,archive['version_id']);known=views.visible_end('',clock(c),'as_of');matches={};total=0
 for run in c.execute('SELECT DISTINCT r.* FROM interval_advice a JOIN forecast_point p ON p.id=a.point_id JOIN forecast_run r ON r.id=p.run_id WHERE a.candidate_id=?',(archive['candidate_id'],)).fetchall():
  mid='live_match_'+e.digest([run['id'],known])[:28];matches[run['id']]=mid
  if not c.execute('SELECT 1 FROM observation_batch WHERE id=?',(mid,)).fetchone():
   c.execute('INSERT INTO observation_batch VALUES(?,?,?,?,?)',(mid,run['id'],run['batch_id'],'continuous_as_of:'+known,e.now()))
   for p in c.execute('SELECT * FROM forecast_point WHERE run_id=?',(run['id'],)).fetchall():
    val=views.actual(c,run['batch_id'],run['day'],p['slot'],tc.spec(run['task_id'])['target'],known);err=p['prediction']-val if val is not None else None
    c.execute('INSERT INTO observation_point VALUES(?,?,?,?,?,?,?,?,?)',(e.ident('obs'),mid,p['id'],None,None,val,err,abs(err) if err is not None else None,'paired' if val is not None else 'missing'))
  total+=c.execute('SELECT count(*) FROM observation_point o JOIN interval_advice a ON a.point_id=o.point_id WHERE o.match_id=? AND a.candidate_id=? AND o.actual IS NOT NULL',(mid,archive['candidate_id'])).fetchone()[0]
 if not total:raise ValueError('模拟时钟尚未揭示本方案的实际值，请等待后续数据到达再复盘')
 rid=e.review(c,aid,matches=matches);c.execute('INSERT INTO live_business_review VALUES(?,?)',(rid,known));return rid
