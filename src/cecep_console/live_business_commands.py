"""User actions bind immutable continuous runs; provider work stays outside write locks."""
from contextlib import closing
import json,sqlite3
from . import live_prediction as live,live_business as business,foundation_api as api,foundation_engine as e,foundation_scope as scopes

def writable():
 c=sqlite3.connect(live.location().as_uri()+'?mode=rw',uri=True,timeout=60,factory=api.AtomicConnection);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c

def command(b,user,access,main):
 if b.action in ('predict','configure_automatic','retry_task'):raise ValueError('连续预测由后台每15分钟调度，请在模拟时间栏查看执行或暂停状态')
 if not b.cutoff_at or not b.reason.strip():raise ValueError('请保留完整预测时点并填写本次操作依据')
 actor='local:'+user['user_id'];scope=scopes.BusinessScope(b.day,b.cutoff_at,b.knowledge_mode);signature=e.digest(b.model_dump(exclude={'key'}));sid=None
 with closing(writable()) as c:
  c.execute('BEGIN IMMEDIATE');cfg=c.execute('SELECT * FROM live_config').fetchone()
  if b.batch_id is not None and b.batch_id!=cfg['batch_id']:raise ValueError('当前数据版本与连续数据不一致')
  prior=c.execute('SELECT * FROM product_command WHERE request_key=?',(b.key,)).fetchone()
  if prior:
   if prior['principal']!=actor or prior['request_hash']!=signature:raise ValueError('此操作标记已用于其他内容')
   return json.loads(prior['result_json'])
  tick=business.selected_tick(c,b.day,scope.cutoff_at)
  if b.action=='plan':sid=scopes.ensure(scope,c,cfg['batch_id'])
  sqlite3.Connection.commit(c)
 prepared=points=clauses=facts=None
 if b.action=='plan':
  from .knowledge_core import search
  from .foundation_analysis import scoped_inputs
  with closing(live.open_db(True)) as c:
   info=scopes.read(c,sid);rids=list(business.runs(c,tick).values());points=[]
   if b.baseline_ids:
    expected={row['task_id']:row['baseline_run_id'] for row in c.execute('SELECT r.* FROM live_business_run m JOIN live_result r ON r.id=m.result_id WHERE m.tick_id=?',(tick['id'],))}
    if any(expected.get(k)!=v for k,v in b.baseline_ids.items()):raise ValueError('日前基线与本轮保存输入不一致')
   for rid in rids:points.extend(c.execute('SELECT p.*,r.task_id,r.site_id,r.batch_id,r.day,t.name,t.unit,t.intraday FROM forecast_point p JOIN forecast_run r ON r.id=p.run_id JOIN forecast_task t ON t.id=r.task_id WHERE r.id=? AND p.target_start>=? AND p.logical_cutoff<=? ORDER BY p.slot',(rid,scope.cutoff_at,scope.cutoff_at)).fetchall())
   if not points:raise ValueError('此版本没有剩余可用预测时段')
   hits=search(main,'光伏预测 电价 信息披露',access,region='全国',business_date=b.day,knowledge_at=info['knowledge_cutoff'],environment='research',limit=4);clauses=[]
   for hit in hits['hits']:
    local=c.execute('SELECT id FROM document_clause WHERE legacy_id=?',(hit['id'],)).fetchone()
    if local:clauses.append(dict(id=local[0],title=hit['document_title'],text=hit['text'],role='background_only_scope_not_executable'))
   facts=api.background(c,cfg['batch_id'],b.day,scope.cutoff_at,info['knowledge_cutoff'],{p['task_id'] for p in points})
   # Only experience from this same continuous campaign is eligible.
   facts['historical_experiences']=[case for case in facts['historical_experiences'] if c.execute('SELECT 1 FROM experience_case x JOIN review_record r ON r.id=x.review_id JOIN plan_archive a ON a.id=r.archive_id JOIN live_business_plan p ON p.version_id=a.version_id WHERE x.id=?',(case['id'],)).fetchone()]
   points,context=scoped_inputs(c,cfg['batch_id'],b.day,scope.cutoff_at,points,info);context.update(scenario='january_continuous_business',continuous_tick=tick['id']);prepared=e.llm_analysis(points,clauses,facts,context)
 with closing(writable()) as c:
  c.execute('BEGIN IMMEDIATE')
  prior=c.execute('SELECT * FROM product_command WHERE request_key=?',(b.key,)).fetchone()
  if prior:
   if prior['principal']!=actor or prior['request_hash']!=signature:raise ValueError('此操作标记已用于其他内容')
   return json.loads(prior['result_json'])
  try:
   if b.action=='plan':
    result=e.create_plan(c,cfg['batch_id'],b.day,scope.cutoff_at,clauses=clauses,facts=facts,scope=scopes.read(c,sid),points_override=points,prepared=prepared);c.execute('INSERT INTO live_business_plan VALUES(?,?)',(result['version_id'],tick['id']))
   else:
    vid=b.version_id;aid=b.archive_id
    if b.action=='confirm_review':
     row=c.execute('SELECT archive_id FROM review_record WHERE id=?',(b.review_id,)).fetchone()
     if not row:raise ValueError('复盘记录不存在')
     aid=row[0]
    if b.action in ('review','confirm_review'):
     row=c.execute('SELECT version_id FROM plan_archive WHERE id=?',(aid,)).fetchone()
     if not row:raise ValueError('归档记录不存在')
     vid=row[0]
    original=business.require_plan(c,vid)
    if original['id']!=tick['id']:raise ValueError('请恢复保存方案的日期和预测时点')
    api.detail(c,vid,access,main)
    if b.action=='revise':
     result=e.revise(c,vid,actor,b.reason,b.changes);c.execute('INSERT INTO live_business_plan VALUES(?,?)',(result['version_id'],tick['id']))
    elif b.action=='archive':result=dict(version_id=vid,archive_id=e.archive(c,vid,b.candidate_id,actor,b.reason))
    elif b.action=='review':result=dict(version_id=vid,review_id=business.review(c,aid))
    elif b.action=='confirm_review':result=dict(version_id=vid,case_id=e.confirm_review(c,b.review_id,actor,b.reason,b.case_kind,b.text,b.case_conditions,simulation_known_at=scopes.BusinessScope(business.clock(c)[:10],business.clock(c)).knowledge_cutoff))
    else:raise ValueError('当前业务操作不受支持')
   c.execute('INSERT INTO product_command VALUES(?,?,?,?,?)',(b.key,actor,signature,e.enc(result),e.now()));sqlite3.Connection.commit(c);return result
  except (AssertionError,sqlite3.IntegrityError):c.rollback();raise ValueError('保存对象、版本或时段不符合当前操作条件，请核对后重试') from None
