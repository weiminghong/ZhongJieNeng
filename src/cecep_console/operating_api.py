"""Scoped operating workflow APIs; previews never fabricate or save business facts."""
import base64,binascii,hashlib,json
from datetime import date
from urllib.parse import urlsplit
from fastapi import APIRouter,Depends,HTTPException,Request,Query
from fastapi.responses import FileResponse,Response
from pydantic import Field,ValidationError
from .operating_types import Typed,NAMES,MODELS
from .operating_tasks import TaskSpec
from .knowledge_core import access_from_request,get_clause
from .learning_api import store_dep
from .storage import Store,digest
from . import operating_store as ledger,operating_imports as imports,operating_schema as descriptions,operating_rules as rules,operating_workflow as workflow,operating_settlement as settlement,learning as ml

router=APIRouter(prefix='/api/v1/operations',tags=['zhejiang-operating-workflow'])

@router.get('/prediction-data-catalog')
def prediction_data_catalog(request:Request):
    from .prediction_data_catalog import catalog
    ledger.permission(access_from_request(request),'reader')
    return catalog()

@router.get('/policy-clauses')
def policy_clauses(request:Request,version_id:str|None=None,page:int=Query(default=0,ge=0,le=10000),store:Store=Depends(store_dep)):
    from .policy_verification import catalog
    return catalog(store,access_from_request(request),version_id,page)

@router.get('/policy-readiness')
def policy_readiness(request:Request,profile_id:str|None=None,period_start:date|None=None,period_end:date|None=None,store:Store=Depends(store_dep)):
    from .policy_readiness import report
    return report(store,access_from_request(request),profile_id,period_start.isoformat() if period_start else None,period_end.isoformat() if period_end else None)

class Import(Typed):
    kind: str
    profile_id: str|None=None
    source_kind: str
    parent_id: str|None=None
    metadata: dict
    filename: str|None=None
    content_base64: str|None=Field(default=None,max_length=11184812)
    actor: str=Field(min_length=1,max_length=100)
    reason: str=Field(min_length=1,max_length=3000)
    key: str=Field(min_length=1,max_length=160)
    preview_hash: str|None=None
    confirmed: bool=False

class Action(Typed):
    action: str
    record_id: str|None=None
    input_id: str|None=None
    rule_id: str|None=None
    calculation_id: str|None=None
    bill_id: str|None=None
    calculation: settlement.Calculate|None=None
    workflow: TaskSpec|None=None
    actor: str=Field(min_length=1,max_length=100)
    reason: str=Field(min_length=1,max_length=3000)
    key: str=Field(min_length=1,max_length=160)
    confirmed: bool=False

class Batch(Typed):
    items:list[Import]=Field(min_length=1,max_length=12)
    actor:str=Field(min_length=1,max_length=100)
    reason:str=Field(min_length=1,max_length=3000)
    key:str=Field(min_length=1,max_length=160)
    preview_hash:str|None=None
    confirmed:bool=False

@router.post('/batch-preview')
def batch_preview(b:Batch,request:Request,store:Store=Depends(store_dep)):
    from . import operating_batch as batch
    guard(request);access=access_from_request(request);ledger.permission(access,'editor')
    try:items,fingerprint=batch.prepare(store,b,materialize,access)
    except ValidationError:raise ValueError('批次业务字段不符合模板，请检查必填项、日期、单位和数量范围') from None
    result=batch.preview(store,items,access,b.actor,b.reason);result['preview_hash']=fingerprint;return result

@router.post('/batch-imports')
def batch_imports(b:Batch,request:Request,store:Store=Depends(store_dep)):
    from . import operating_batch as batch
    guard(request);access=access_from_request(request);ledger.permission(access,'editor')
    try:
        items,fingerprint=batch.prepare(store,b,materialize,access)
        return batch.commit(store,b,items,fingerprint,access)
    except ValidationError:raise ValueError('批次业务字段不符合模板，整批未保存') from None


def guard(request):
    if request.headers.get('origin') and urlsplit(request.headers['origin']).netloc!=request.headers.get('host'):raise HTTPException(403,'请从本站经营业务页面操作')

def model(store,oid):
    return ml.get_object(store,oid,'model') if oid else None

def materialize(store,b):
    raw=None
    if b.content_base64 is not None:
        try:raw=base64.b64decode(b.content_base64,validate=True)
        except (ValueError,binascii.Error):raise ValueError('文件传输内容无效，请重新选择原件') from None
        if not b.filename:raise ValueError('上传原件必须有文件名')
        if len(raw)>8388608 or not raw:raise ValueError('原件须大于零且不超过8MiB')
        from pathlib import Path
        if Path(b.filename).suffix.lower() not in {'.csv','.xlsx','.pdf','.docx','.txt','.png','.jpg','.jpeg'}:raise ValueError('不支持此原件类型')
        payload=imports.parse(b.kind,b.filename,raw,b.metadata,model(store,b.metadata.get('model_id'))) if b.kind in {*imports.HEADERS,'model_input'} else b.metadata
    else:payload=b.metadata
    fingerprint=digest(dict(kind=b.kind,profile=b.profile_id,source=b.source_kind,parent=b.parent_id,payload=payload,sha=hashlib.sha256(raw).hexdigest() if raw else None,filename=b.filename))
    return payload,raw,fingerprint

@router.get('/catalog')
def catalog(request:Request,profile_id:str|None=None,kind:str|None=None,store:Store=Depends(store_dep)):
    access=access_from_request(request);ledger.permission(access,'reader',ledger.profile_root(store,profile_id) if profile_id else None)
    objects=ledger.records(store,access,profile_id,kind)
    result=[]
    for obj in objects:
        d=ledger.display(store,obj)
        result.append({**{k:d[k] for k in ['id','kind','kind_name','name','version','profile_id','parent_id','source_kind','source_name','state','state_name','created_at','actor','has_original']},'tool':obj['payload'].get('tool') if obj['kind']=='rule' else None})
    return dict(records=result,kinds=[dict(key=k,name=v) for k,v in NAMES.items()],capabilities=dict(can_write='editor' in access.roles,can_review='reviewer' in access.roles,identity_verified=access.verified,can_activate_business_rules=access.verified and 'publisher' in access.roles,formal_submission_connected=False,training='reserved_not_connected',rsi='reserved_not_connected'),notice='实际资料、公开研究、合成测试分别管理；来源声明和本地核对不等于企业认证或平台正式受理。')

@router.get('/schema')
def form_schema(request:Request,kind:str,model_id:str|None=None,tool:str|None=None,method:str|None=None,store:Store=Depends(store_dep)):
    ledger.permission(access_from_request(request),'reader')
    return descriptions.schema(kind,model(store,model_id),tool,method)

@router.get('/models')
def existing_models(request:Request,store:Store=Depends(store_dep)):
    ledger.permission(access_from_request(request),'reader');result=[]
    for obj in ml.objects(store,'model',10000):
        p=obj['payload']
        if ml.job(store,p['job_id'])['state']!='succeeded':continue
        if any(f not in imports.FEATURE_LABELS for f in p['policy']['features']):continue
        result.append(dict(id=obj['id'],name=obj['display_name'],task=p['task'],task_name=workflow.tasks.spec(p['task'])['name'],unit=workflow.tasks.spec(p['task'])['display_unit'],point_count=len(workflow.tasks.slots(p['task'])),feature_labels=[imports.FEATURE_LABELS[f] for f in p['policy']['features']],notice='复用已有权重；导入该任务真实可用输入后运行，不新增训练或改变主版本'))
    return dict(models=result)

@router.get('/template')
def download_template(request:Request,kind:str,model_id:str|None=None,store:Store=Depends(store_dep)):
    ledger.permission(access_from_request(request),'reader');content=imports.template(kind,model(store,model_id))
    return Response(content,media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="operating-template.csv"'})

@router.post('/preview')
def preview(b:Import,request:Request,store:Store=Depends(store_dep)):
    guard(request);access=access_from_request(request);ledger.permission(access,'editor',ledger.profile_root(store,b.profile_id) if b.profile_id else None)
    try:payload,raw,fingerprint=materialize(store,b)
    except (ValueError,ValidationError) as e:return dict(valid=False,errors=[str(e) if not isinstance(e,ValidationError) else '业务字段不符合模板，请检查必填项和数据类型'],row_count=0,rows=[])
    result=imports.preview(store,b.kind,payload,b.profile_id,b.source_kind,access,b.parent_id)
    result['preview_hash']=fingerprint;return result

@router.post('/imports')
def save_import(b:Import,request:Request,store:Store=Depends(store_dep)):
    guard(request);access=access_from_request(request);ledger.permission(access,'editor',ledger.profile_root(store,b.profile_id) if b.profile_id else None)
    payload,raw,fingerprint=materialize(store,b)
    if not b.confirmed or b.preview_hash!=fingerprint:raise ValueError('请先预览并明确确认同一份资料，内容变化后须重新预览')
    result=imports.preview(store,b.kind,payload,b.profile_id,b.source_kind,access,b.parent_id)
    if not result['valid']:raise ValueError('资料未通过校验：'+'；'.join(result['errors']))
    try:return ledger.create(store,b.kind,payload,b.profile_id,b.source_kind,access,b.actor,b.reason,b.key,b.parent_id,b.filename,raw)
    except ValidationError:raise ValueError('业务字段不符合类型或范围，未保存无效记录') from None

@router.get('/records/{oid}')
def detail(oid:str,request:Request,store:Store=Depends(store_dep)):
    access=access_from_request(request);obj=ledger.get(store,oid,access);result=ledger.display(store,obj)
    def visible_links(query,role):
        result=[]
        for r in store.db.execute(query,(oid,)):
            try:o=ledger.get(store,r['linked_id'],access)
            except PermissionError:continue
            result.append(dict(id=o['record_id'],name=o['name'],kind_name=NAMES.get(o['kind'],'业务对象'),relation='使用本版本' if role=='used_by' else descriptions.LABELS.get(r['relation'],'依据/关联')))
        return result
    result['links']=visible_links('SELECT target_id AS linked_id,relation FROM op_link WHERE source_id=?','links')
    result['used_by']=visible_links('SELECT source_id AS linked_id,relation FROM op_link WHERE target_id=?','used_by')
    if obj['kind']=='right':result['balance']=ledger.right_balance(store,obj,access)
    if obj['kind']=='bid':result['validation']=workflow.validate_bid(store,obj,access)
    result['citations']=[get_clause(store,cid,access,require_published=False) for cid in obj['payload'].get('clause_ids',[])]
    return result

@router.get('/records/{oid}/original')
def original(oid:str,request:Request,store:Store=Depends(store_dep)):
    obj=ledger.get(store,oid,access_from_request(request))
    if not obj['original_id']:raise ValueError('此记录没有上传原件，来源说明保留在记录中')
    info=dict(store.db.execute('SELECT * FROM op_original WHERE original_id=?',(obj['original_id'],)).fetchone());base=ledger.root(store);path=(base/info['relative_path']).resolve()
    if not path.is_relative_to(base) or not path.is_file() or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=info['sha256']:raise ValueError('原件校验失败，不提供可能损坏的文件')
    return FileResponse(path,filename=info['filename'],media_type='application/octet-stream')

@router.get('/readiness')
def readiness(request:Request,profile_id:str,period_start:date|None=None,period_end:date|None=None,store:Store=Depends(store_dep)):
    return workflow.readiness(store,profile_id,access_from_request(request),period_start.isoformat() if period_start else None,period_end.isoformat() if period_end else None)

@router.post('/commands')
def command(b:Action,request:Request,store:Store=Depends(store_dep)):
    guard(request);access=access_from_request(request)
    if not b.actor.strip() or not b.reason.strip():raise ValueError('请填写操作人与业务依据')
    if b.action=='start_workflow':
        if b.workflow is None:raise ValueError('请明确业务任务、画像、期间及所选输入')
        from .operating_tasks import create
        return create(store,b.workflow,access,b.actor,b.reason,b.key)
    if b.action in {'retry_task','cancel_task'}:
        ledger.permission(access,'editor')
        if not b.record_id:raise ValueError('请选择具体业务任务')
        old=ledger.get(store,b.record_id,access,'workflow_task')
        if b.action=='cancel_task':
            if old['state'] not in {'queued','running'}:raise ValueError('当前任务不可取消')
            with store.db:ledger.event(store,old['record_id'],'cancelled' if old['state']=='queued' else 'cancel_requested',access,b.actor,b.reason)
            return dict(id=old['record_id'],name=old['name'])
        if old['state'] not in {'failed','interrupted','waiting_data','waiting_permission','cancelled'}:raise ValueError('仅中断、待补或失败任务可明确创建新尝试')
        from .operating_tasks import create
        return create(store,TaskSpec.model_validate(old['payload']['request']),access,b.actor,b.reason,b.key,parent_id=old['record_id'])
    if b.action in {'check','approve','reject','withdraw','release','dispute','close'}:
        if not b.record_id:raise ValueError('请选择具体业务记录')
        ledger.permission(access,'reviewer');ledger.get(store,b.record_id,access)
        request_hash=digest(dict(body=b.model_dump(mode='json'),principal=access.principal))
        store.db.execute('BEGIN IMMEDIATE')
        previous=store.db.execute('SELECT * FROM op_command WHERE command_key=?',(b.key,)).fetchone()
        if previous:
            store.db.rollback()
            if previous['request_hash']!=request_hash:raise ValueError('提交标记已用于另一审核操作')
            result=store.db.execute('SELECT * FROM op_command_result WHERE command_key=?',(b.key,)).fetchone()
            if not result:raise HTTPException(409,'该审核请求已接收，完成状态尚待核验；请刷新记录，不重复执行')
            saved=json.loads(result['response_json'])
            if not result['succeeded']:raise HTTPException(saved['status'],saved['message'])
            return saved
        store.db.execute('INSERT INTO op_command VALUES(?,?,?,?,?,?)',(b.key,request_hash,b.record_id,b.action,access.principal,ledger.now()));store.db.commit()
        try:result=ledger.decide(store,b.record_id,b.action,access,b.actor,b.reason,b.confirmed)
        except (ValueError,PermissionError) as e:
            status=403 if isinstance(e,PermissionError) else 400
            with store.db:store.db.execute('INSERT INTO op_command_result VALUES(?,?,?,?)',(b.key,0,ledger.encoded(dict(status=status,message=str(e))),ledger.now()))
            raise
        with store.db:store.db.execute('INSERT INTO op_command_result VALUES(?,?,?,?)',(b.key,1,ledger.encoded(result),ledger.now()))
        return result
    if b.action=='verify_review':
        if not b.record_id:raise ValueError('请选择业务复核记录')
        return workflow.verify_review(store,b.record_id,access,b.actor,b.reason)
    if b.action=='test_rule':
        if not b.record_id:raise ValueError('请选择规则卡')
        return rules.test_rule(store,b.record_id,access,b.actor,b.reason)
    if b.action=='infer':
        if not b.input_id:raise ValueError('请选择已核对的模型输入快照；有已核准报送规格时可另行绑定')
        return workflow.infer(store,b.input_id,b.rule_id,access,b.actor,b.reason,b.key)
    if b.action=='calculate':
        if b.calculation is None:raise ValueError('请选择核算画像、期间、来源和分项适用情况')
        return settlement.calculate(store,b.calculation,access,b.actor,b.reason,b.key)
    if b.action=='reconcile':
        if not b.calculation_id or not b.bill_id:raise ValueError('请选择分项核算和独立官方账单')
        return settlement.reconcile(store,b.calculation_id,b.bill_id,access,b.actor,b.reason,b.key)
    raise ValueError('未登记该业务操作，不执行资料中自带的指令或程序')


@router.get('/records/{oid}/export')
def export_record(oid:str,request:Request,store:Store=Depends(store_dep)):
    import csv,io
    access=access_from_request(request);obj=ledger.get(store,oid,access);p=obj['payload']
    if obj['kind']=='submission':
        bid=ledger.get(store,p['bid_id'],access,'bid',obj['profile_id']);stream=io.StringIO();writer=csv.writer(stream)
        writer.writerow(['文件用途','方案名称','时段开始','时段结束','申报电量MWh','申报价元每MWh','报价段'])
        for r in bid['payload']['rows']:writer.writerow(['内容核验清单，未发送平台',bid['name'],r['start'],r['end'],r['quantity_mwh'],r['price_yuan_mwh'],r['segment']])
        return Response('\ufeff'+stream.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="bid-review.csv"'})
    if obj['kind'] not in {'calculation','reconciliation','review','forecast'}:raise ValueError('该资料可下载上传原件，此处只导出保存的业务结果')
    lines=['# '+obj['name'],'',ledger.SOURCE_NAMES[obj['source_kind']],'',p.get('notice','结果保留原始引用，不自动成为训练标签或正式平台结果。')]
    if obj['kind']=='calculation':
        for c in p['components']:
            lines += ['',c['name']+'：'+(c['amount_yuan']+'元' if c['amount_yuan'] is not None else '尚不可计算'),*c['missing'],*c['warnings']]
        lines+=['','完整暂算合计：'+(p['total_yuan']+'元' if p['total_yuan'] is not None else '尚不可用')]
    elif obj['kind']=='reconciliation':
        labels={'matched':'一致','not_applicable':'不适用','missing':'缺少输入','difference':'有差异','cross_period':'跨期项目待核'}
        for c in p['components']:lines+=['',c['name']+'：'+labels.get(c['status'],'待核')+'；本地'+str(c['calculated'] or '尚不可算')+'；账单'+str(c['billed'] or '未提供')]
    elif obj['kind']=='forecast':
        lines += ['',p['model_name'],'目标期间：'+p['period_start']+'至'+p['period_end'],'决策截止：'+p['cutoff_at']]
        lines += [r['start']+'至'+r['end']+'：'+str(r['value'])+' '+p['unit'] for r in p['rows']]
    else:lines+=['',p['evidence']]
    for cid in p.get('clause_ids',[]):
        c=get_clause(store,cid,access,require_published=False);citation=c['citation'];location=('收录文件第'+str(citation['page'])+'页；摘页完整页码见资料标题') if citation.get('page') else ('第'+str(citation.get('paragraph','待核'))+'段')
        lines += ['','依据：'+c['document_title']+' · 第'+str(citation['version'])+'版 · '+location,c['text']]
        if citation.get('source_url'):lines += ['官方原文：'+citation['source_url']]
    return Response('\n'.join(lines),media_type='text/markdown; charset=utf-8',headers={'Content-Disposition':'attachment; filename="operating-result.md"'})
