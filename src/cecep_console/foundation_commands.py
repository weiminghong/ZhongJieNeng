"""Scoped commands: durable intent, external inference/provider work outside business locks."""
from contextlib import closing
from datetime import datetime,timezone,timedelta
from uuid import uuid4
import json,sqlite3
from fastapi import HTTPException
from . import foundation_engine as e,foundation_scope as scopes,foundation_scheduler as jobs

INSTANCE=uuid4().hex

def run_command(b,user,access,main):
 from . import foundation_api as api
 actor='local:'+user['user_id'];scope=scopes.BusinessScope(b.day,b.cutoff_at,b.knowledge_mode)
 canonical=b.model_dump(exclude={'key'});canonical['cutoff_at']=scope.cutoff_at
 if not b.case_conditions:canonical.pop('case_conditions',None)
 signature=e.digest(dict(protocol='scoped_command_v2',**canonical))
 with closing(api.connect(True)) as c:
  c.execute('BEGIN IMMEDIATE')
  previous=c.execute('SELECT * FROM product_command WHERE request_key=?',(b.key,)).fetchone()
  if previous:
   if previous['principal']!=actor or previous['request_hash']!=signature:raise ValueError('该操作标记已用于其他请求')
   result=json.loads(previous['result_json'])
   if result.get('version_id'):api.detail(c,result['version_id'],access,main)
   return result
  operation=c.execute('SELECT * FROM product_operation WHERE request_key=?',(b.key,)).fetchone()
  if operation:
   if operation['principal']!=actor or operation['request_hash']!=signature:raise ValueError('该操作标记已用于其他请求')
   state=c.execute('SELECT * FROM product_operation_event WHERE request_key=? ORDER BY rowid DESC LIMIT 1',(b.key,)).fetchone()
   if state and state['state']=='claimed' and state['instance_id']==INSTANCE:raise HTTPException(409,'本次操作仍在处理，请等待当前结果')
  else:c.execute('INSERT INTO product_operation VALUES(?,?,?,?)',(b.key,actor,signature,e.now()))
  c.execute('INSERT INTO product_operation_event VALUES(?,?,?,?,?)',(e.ident('operation'),b.key,'claimed',INSTANCE,e.now()))
  bid=api.owned_batch(c,b.batch_id,b.day)
  if b.action=='retry_task':
   task=c.execute('SELECT q.scope_id,s.* FROM runtime_task q JOIN workflow_scope s ON s.id=q.scope_id WHERE q.id=?',(b.task_id,)).fetchone()
   if not task or task['batch_id']!=bid or task['target_date']!=b.day or task['information_cutoff']!=scope.cutoff_at:raise ValueError('所选任务不属于当前业务范围')
   sid=task['scope_id']
  else:sid=scopes.ensure(scope,c,bid) if b.action in {'predict','plan','configure_automatic'} else None
  sqlite3.Connection.commit(c)
 try:
  # Provider text is prepared against fixed immutable inputs without holding a write lock.
  prepared=None;points=None;clauses=None;facts=None
  if b.action=='plan':
   from .foundation_scoped_views import eligible_points
   from .knowledge_core import search
   with closing(api.connect()) as read_c:
    saved=scopes.read(read_c,sid);points=eligible_points(read_c,bid,scope,b.baseline_ids)
    if not points:raise ValueError('所选信息时点没有可用于方案的保存预测，请先执行已有模型')
    policy=search(main,'光伏预测 电价 信息披露',access,region='全国',business_date=b.day,knowledge_at=saved['knowledge_cutoff'],environment='research',limit=4)
    clauses=[]
    for hit in policy['hits']:
     local=read_c.execute('SELECT id FROM document_clause WHERE legacy_id=?',(hit['id'],)).fetchone()
     if local:clauses.append(dict(id=local[0],title=hit['document_title'],text=hit['text'],role='background_only_scope_not_executable'))
    facts=api.background(read_c,bid,b.day,scope.cutoff_at,saved['knowledge_cutoff'],{p['task_id'] for p in points})
    from .foundation_analysis import scoped_inputs
    points,analysis_context=scoped_inputs(read_c,bid,b.day,scope.cutoff_at,points,saved)
    analysis_context['retrieval']=dict(status=policy['status'],trace=policy.get('retrieval_trace'),semantic_status=policy.get('semantic',{}).get('status'),matched_clauses=len(clauses))
    prepared=e.llm_analysis(points,clauses,facts,analysis_context)
  with closing(api.connect(True)) as c:
   c.execute('BEGIN IMMEDIATE');saved=scopes.read(c,sid) if sid else None
   # A completed retry wins before any second domain write.
   previous=c.execute('SELECT * FROM product_command WHERE request_key=?',(b.key,)).fetchone()
   if previous:return json.loads(previous['result_json'])
   if b.action=='predict':result=jobs.enqueue(c,sid,b.task_ids or None,baseline_ids=b.baseline_ids)
   elif b.action=='configure_automatic':
    c.execute('INSERT INTO automation_scope VALUES(?,?,?,?,?,?,?)',(e.ident('automatic_scope'),b.day,scope.cutoff_at,int(b.follow_latest),int(b.automatic_enabled),actor,e.now()))
    result=dict(scope_id=sid,configured=True)
   elif b.action=='retry_task':
    task=c.execute('SELECT * FROM runtime_task WHERE id=? AND scope_id=?',(b.task_id,sid)).fetchone()
    if not task:raise ValueError('所选任务不属于当前业务范围')
    state=jobs.last(c,b.task_id)
    if state['state'] not in {'failed','blocked'}:raise ValueError('当前任务不需要重试')
    jobs.event(c,b.task_id,'queued','用户明确要求重试现有任务');result=dict(task_id=b.task_id,scope_id=sid)
   elif b.action=='plan':result=e.create_plan(c,bid,b.day,scope.cutoff_at,clauses=clauses,facts=facts,scope=saved,points_override=points,prepared=prepared)
   else:
    version_id=b.version_id
    if b.action in {'review','confirm_review'}:
     archive_id=b.archive_id
     if b.action=='confirm_review':
      row=c.execute('SELECT archive_id FROM review_record WHERE id=?',(b.review_id,)).fetchone()
      if not row:raise ValueError('所选复盘不存在')
      archive_id=row[0]
     row=c.execute('SELECT version_id FROM plan_archive WHERE id=?',(archive_id,)).fetchone()
     if not row:raise ValueError('所选归档不存在')
     version_id=row[0]
    detail=api.detail(c,version_id,access,main)
    if b.batch_id is not None and detail['version']['batch_id']!=bid:raise ValueError('所选来源版本与保存对象不一致，请恢复原方案的数据版本')
    if detail['version']['day']!=b.day or detail['version']['logical_cutoff']!=scope.cutoff_at:raise ValueError('请恢复保存对象的目标日期与完整截止后操作')
    if b.action=='revise':
     if not b.changes:raise ValueError('请填写至少一个时段的修改与依据')
     result=e.revise(c,version_id,actor,b.reason,b.changes)
    elif b.action=='archive':result=dict(archive_id=e.archive(c,version_id,b.candidate_id,actor,b.reason),version_id=version_id)
    elif b.action=='review':result=dict(review_id=e.review(c,archive_id),version_id=version_id)
    else:result=dict(case_id=e.confirm_review(c,b.review_id,actor,b.reason,b.case_kind,b.text,b.case_conditions),version_id=version_id)
   c.execute('INSERT INTO product_command VALUES(?,?,?,?,?)',(b.key,actor,signature,e.enc(result),e.now()))
   c.execute('INSERT INTO product_operation_event VALUES(?,?,?,?,?)',(e.ident('operation'),b.key,'completed',INSTANCE,e.now()))
   sqlite3.Connection.commit(c);return result
 except BaseException as exc:
  with closing(api.connect(True)) as failure:
   failure.execute('BEGIN IMMEDIATE');failure.execute('INSERT INTO product_operation_event VALUES(?,?,?,?,?)',(e.ident('operation'),b.key,'failed',INSTANCE,e.now()));sqlite3.Connection.commit(failure)
  if isinstance(exc,(AssertionError,sqlite3.IntegrityError)):raise ValueError('对象版本、时段、修改值或状态不符合操作条件，请核对后重试') from None
  raise
