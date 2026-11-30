"""Immutable operating evidence, scoped links and explicit human decisions."""
import hashlib,json,os,re
from datetime import datetime,timedelta,timezone
from pathlib import Path
from uuid import uuid4
from .storage import encoded,digest
from .serving import now
from .knowledge_core import Access,require_role,get_clause
from .operating_types import MODELS,NAMES,STATES

TZ=timezone(timedelta(hours=8))
SOURCE_NAMES={"actual_declared":"实际资料声明，待业务核验","public_reference":"公开历史研究","synthetic":"明确合成测试"}

def permission(access,role,profile_id=None):
    require_role(access,role)
    if "internal" not in access.visibilities:raise PermissionError("当前身份不能读取经营资料")
    if not (set(access.environments)&{"research","synthetic","production"}):raise PermissionError("当前身份没有经营资料环境权限")
    if profile_id and "*" not in access.scopes and "market:zhejiang" not in access.scopes and profile_id not in access.scopes:
        raise PermissionError("当前身份无权读取该经营画像")

def root(store):
    base=store.path.parent.parent if store.path.parent.name=="data" else store.path.parent
    p=Path(os.environ.get("CECEP_OPERATING_ROOT",str(base/"private/operating"))).resolve();p.mkdir(parents=True,exist_ok=True);p.chmod(0o700);return p

def event(store,oid,state,access,actor,reason,**detail):
    store.db.execute("INSERT INTO op_event VALUES(?,?,?,?,?,?,?,?)",("ope_"+uuid4().hex,oid,state,encoded(detail),access.principal,actor,reason,now()))

def raw(store,oid):
    r=store.db.execute("SELECT * FROM op_record WHERE record_id=?",(oid,)).fetchone()
    if not r:raise ValueError("未找到所选业务记录")
    obj=dict(r);obj['payload']=json.loads(obj.pop('payload_json'))
    events=[dict(r) for r in store.db.execute("SELECT * FROM op_event WHERE record_id=? ORDER BY rowid",(oid,))]
    for e in events:e['detail']=json.loads(e.pop('detail_json'))
    obj.update(state=events[-1]['state'] if events else 'draft',history=events)
    return obj

def profile_root(store,oid):
    visited=set();obj=raw(store,oid)
    while True:
        if obj['kind']!='profile' or obj['record_id'] in visited:raise ValueError('经营画像版本链无效')
        visited.add(obj['record_id'])
        if not obj['parent_id']:return obj['record_id']
        obj=raw(store,obj['parent_id'])

def get(store,oid,access,kind=None,profile_id=None):
    obj=raw(store,oid);permission(access,'reader',obj['profile_id'] or (profile_root(store,obj['record_id']) if obj['kind']=='profile' else obj['record_id']))
    if obj['source_kind']=='synthetic' and 'synthetic' not in access.environments:raise PermissionError("当前身份无权读取合成测试资料")
    if kind and obj['kind']!=kind:raise ValueError("所选记录的业务类型不匹配")
    if profile_id and (obj['profile_id'] or profile_root(store,obj['record_id']))!=profile_root(store,profile_id):raise ValueError("业务记录不属于当前经营画像")
    for cid in obj['payload'].get('clause_ids',[]):get_clause(store,cid,access,require_published=False)
    return obj

def version_number(store,obj):
    n=1;parent=obj['parent_id'];seen={obj['record_id']}
    while parent:
        if parent in seen:raise ValueError('业务修订关系存在循环')
        seen.add(parent);prior=raw(store,parent);n+=1;parent=prior['parent_id']
    return n


def display(store,obj):
    version=version_number(store,obj)
    profile_version=raw(store,obj['profile_version_id']) if obj.get('profile_version_id') else None
    return dict(id=obj['record_id'],kind=obj['kind'],kind_name=NAMES.get(obj['kind'],'业务记录'),name=obj['name'],version=version,profile_id=obj['profile_id'],profile_version_id=obj.get('profile_version_id'),profile_version_name=(profile_version['name']+' · 第'+str(version_number(store,profile_version))+'版') if profile_version else None,parent_id=obj['parent_id'],source_kind=obj['source_kind'],source_name=SOURCE_NAMES[obj['source_kind']],state=obj['state'],state_name=('请求任务已完成' if obj['kind']=='workflow_task' and obj['state']=='completed' else STATES.get(obj['state'],'待核验')),payload=obj['payload'],created_at=obj['created_at'],actor=obj['actor'],reason=obj['reason'],has_original=bool(obj['original_id']),identity_mode='intranet_declared' if obj['principal']=='intranet' else 'configured_identity',history=[dict(state=e['state'],state_name=STATES.get(e['state'],'处理记录'),actor=e['actor'],reason=e['reason'],created_at=e['created_at'],**e['detail']) for e in obj['history']])

def records(store,access,profile_id=None,kind=None):
    permission(access,'reader',profile_root(store,profile_id) if profile_id else None)
    sql='SELECT record_id FROM op_record WHERE 1=1';args=[]
    if profile_id:
        scope=profile_root(store,profile_id);sql+=" AND (profile_id=? OR record_id=? OR (kind='rule' AND profile_id IS NULL AND source_kind='public_reference'))";args += [scope,scope]
    if kind:sql+=' AND kind=?';args.append(kind)
    result=[]
    for r in store.db.execute(sql+' ORDER BY rowid DESC LIMIT 2000',args):
        try:obj=get(store,r[0],access)
        except PermissionError:continue
        result.append(obj)
    return result

def _scope_reference(store,access,oid,kind,profile_id,source_kind):
    obj=get(store,oid,access,kind,None if kind=='rule' else profile_id)
    if kind=='rule' and obj['profile_id'] not in (None,profile_root(store,profile_id)):raise ValueError('规则不属于当前经营画像')
    if obj['source_kind']!=source_kind:
        from .operating_rules import shared_official
        if not shared_official(store,obj,source_kind,access):raise ValueError("合成、公开研究和实际资料不能交叉绑定")
    if obj['state'] in {'rejected','withdrawn','released'}:raise ValueError("引用记录已退回、撤回或释放，请选择有效版本")
    return obj

def references(store,kind,p,profile_id,source_kind,access):
    refs=[]
    def add(field,target_kind,many=False):
        ids=p.get(field) or ([] if many else None)
        for oid in (ids if many else [ids]):
            if oid:
                obj=_scope_reference(store,access,oid,target_kind,profile_id,source_kind);refs.append((oid,field,obj))
    mapping={'right_use':[('right_id','right',False),('contract_id','contract',False),('reservation_id','reservation',False)],'contract':[('rights_id','right',False)],'reservation':[('right_id','right',False)],'bid':[('forecast_id','forecast',False),('contract_ids','contract',True),('reservation_ids','reservation',True),('rule_ids','rule',True)],'submission':[('bid_id','bid',False)],'receipt':[('submission_id','submission',False)],'clearing':[('submission_id','submission',False)],'bill':[('meter_id','meter',False),('correction_of','bill',False)],'review':[('target_id',None,False),('comparison_id',None,False)],'assessment':[('rule_id','rule',False)]}
    for field,k,many in mapping.get(kind,[]):add(field,k,many)
    return refs

def validate_payload(store,kind,payload,profile_id,source_kind,access,parent_id=None):
    if kind not in MODELS:raise ValueError("没有登记这种业务资料类型")
    if source_kind not in SOURCE_NAMES:raise ValueError("请选择真实资料声明、公开研究或明确合成测试")
    if source_kind=='synthetic' and 'synthetic' not in access.environments:raise PermissionError("当前身份没有合成资料权限")
    if kind=='profile':
        if profile_id:raise ValueError("创建经营画像时不能绑定其他画像")
    elif kind!='rule' or profile_id:
        if not profile_id:raise ValueError("请先选择经营画像")
        profile=get(store,profile_id,access,'profile')
        if profile['source_kind']!=source_kind:raise ValueError("资料用途与经营画像不一致")
    p=MODELS[kind].model_validate(payload).model_dump(mode='json')
    if parent_id:
        parent=get(store,parent_id,access,kind)
        if parent['profile_id']!=(profile_root(store,profile_id) if profile_id else None) or parent['source_kind']!=source_kind:raise ValueError("修订必须属于同一业务类型、画像和用途")
    rows=p.get('rows',[]);seen=set();intervals=[]
    for row in rows:
        if 'start' not in row:continue
        key=(row['start'],row['end'],row.get('segment',0))
        if key in seen:raise ValueError("同一业务批次内存在重复时段或报价段")
        seen.add(key)
        start=datetime.fromisoformat(row['start'].replace('Z','+00:00')).astimezone(TZ)
        end=datetime.fromisoformat(row['end'].replace('Z','+00:00')).astimezone(TZ)
        if start.date().isoformat()<p['period_start'] or (end-timedelta(microseconds=1)).date().isoformat()>p['period_end']:raise ValueError("资料时段超出声明业务期间")
        intervals.append((row['start'],row['end'],row.get('segment',0)))
    ordered=sorted(set((a,b) for a,b,_ in intervals))
    for a,b in zip(ordered,ordered[1:]):
        if b[0]<a[1]:raise ValueError("同一资料批次内存在重叠时段，不自动聚合")
    if kind=='model_input':
        from . import learning as ml
        m=ml.get_object(store,p['model_id'],'model')['payload']
        if p['feature_names']!=m['policy']['features']:raise ValueError("特征顺序或语义与所选模型合同不一致")
        if any(len(r['features'])!=len(p['feature_names']) for r in rows):raise ValueError("每个时段的输入数量必须与模型合同一致")
    if kind=='rule':
        from .operating_rules import validate_definition
        validate_definition(store,p,source_kind,access)
    refs=references(store,kind,p,profile_id,source_kind,access)
    if kind=='submission':
        bid=next(o for _,role,o in refs if role=='bid_id')
        if any(p[k]!=bid['payload'][k] for k in ('period_start','period_end')):raise ValueError('申报记录与所绑定报价必须属于同一业务期间')
        if p['channel']=='file_export':
            if bid['state']!='approved':raise ValueError('只有内容已审核的报价方案可以准备核验清单')
            if p.get('submitted_at') or p.get('platform_ref'):raise ValueError('仅文件准备不能填写平台已提交时间或受理凭据')
        elif not p.get('submitted_at') or not p.get('platform_ref'):raise ValueError('实际平台记录须有真实提交时间和平台凭据')
    if kind=='receipt':
        submission=next(o for _,role,o in refs if role=='submission_id');sp=submission['payload']
        if sp['channel']!='platform_record':raise ValueError('文件准备记录不能绑定平台回执，须单独登记真实提交记录')
        if any(p[k]!=sp[k] for k in ('period_start','period_end')):raise ValueError('回执与实际申报必须属于同一业务期间')
        if p['received_at']<sp['submitted_at']:raise ValueError('回执接收时间不能早于对应提交时间')
        if p['effective_submission'] and p['result'] not in {'accepted','sealed'}:raise ValueError('未知、拒绝或撤回的回执不能声明为采用版本')
    if kind=='clearing' and p.get('submission_id'):
        sp=next(o for _,role,o in refs if role=='submission_id')['payload']
        if sp['channel']!='platform_record' or any(p[k]!=sp[k] for k in ('period_start','period_end')):raise ValueError('出清所绑定的申报须为同一期间的实际平台记录')
    return p,refs

def save_original(store,filename,content,access):
    if not content or len(content)>8388608:raise ValueError("原始文件必须大于零且不超过8MiB")
    name=Path(filename.replace('\\','/')).name[:180]
    if not name:raise ValueError("文件名为空")
    checksum=hashlib.sha256(content).hexdigest();relative=checksum+'.bin';path=root(store)/relative
    try:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=checksum:raise ValueError("原件存储校验失败")
    else:
        with os.fdopen(fd,'wb') as f:f.write(content);f.flush();os.fsync(f.fileno())
    oid='opo_'+uuid4().hex
    store.db.execute('INSERT INTO op_original VALUES(?,?,?,?,?,?,?)',(oid,name,relative,checksum,len(content),access.principal,now()))
    return oid

def add(store,kind,payload,profile_id,source_kind,access,actor,reason,parent_id=None,original_id=None,state='draft'):
    oid='opr_'+uuid4().hex;name=payload.get('name') or NAMES.get(kind,'业务记录')
    scope=profile_root(store,profile_id) if profile_id else None
    store.db.execute('INSERT INTO op_record VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(oid,kind,scope,profile_id,parent_id,source_kind,name,encoded(payload),original_id,access.principal,actor,reason,now()))
    if profile_id:store.db.execute('INSERT INTO op_link VALUES(?,?,?)',(oid,profile_id,'profile_version'))
    event(store,oid,state,access,actor,reason)
    return oid

def create(store,kind,payload,profile_id,source_kind,access,actor,reason,key,parent_id=None,filename=None,content=None):
    permission(access,'editor',profile_root(store,profile_id) if profile_id else None)
    if kind=='profile' and '*' not in access.scopes and 'market:zhejiang' not in access.scopes and not parent_id:raise PermissionError('新建资产范围须有浙江区域建档授权；单站授权可修订本范围资料')
    if not actor.strip() or not reason.strip() or not key.strip():raise ValueError("请填写操作人、依据及提交标记")
    fingerprint=digest(dict(kind=kind,payload=payload,profile=profile_id,source=source_kind,parent=parent_id,file=hashlib.sha256(content).hexdigest() if content else None,filename=filename,actor=actor,reason=reason,principal=access.principal))
    store.db.execute('BEGIN IMMEDIATE')
    try:
        prior=store.db.execute('SELECT * FROM op_request WHERE request_key=?',(key,)).fetchone()
        if prior:
            if prior['request_hash']!=fingerprint:raise ValueError("提交标记已用于另一操作")
            result=json.loads(prior['response_json']);get(store,result['id'],access);store.db.rollback();return result
        p,refs=validate_payload(store,kind,payload,profile_id,source_kind,access,parent_id)
        original=save_original(store,filename,content,access) if content else None
        oid=add(store,kind,p,profile_id,source_kind,access,actor,reason,parent_id,original)
        for target,relation,_ in refs:store.db.execute('INSERT INTO op_link VALUES(?,?,?)',(oid,target,relation))
        if parent_id:store.db.execute('INSERT INTO op_link VALUES(?,?,?)',(oid,parent_id,'revision_of'))
        result=dict(id=oid,name=p.get('name',NAMES[kind]),state='draft')
        store.db.execute('INSERT INTO op_request VALUES(?,?,?,?,?)',(key,fingerprint,access.principal,encoded(result),now()));store.db.commit()
    except Exception:store.db.rollback();raise
    return result

def decide(store,oid,action,access,actor,reason,confirmed=False):
    permission(access,'reviewer')
    if not actor.strip() or not reason.strip():raise ValueError("请填写核验人和依据")
    if not confirmed:raise ValueError("请明确确认已核对所选版本、来源原件和业务范围")
    store.db.execute('BEGIN IMMEDIATE')
    try:
        obj=get(store,oid,access);old=obj['state'];kind=obj['kind'];p=obj['payload']
        transitions={'check':({'draft'},'checked'),'approve':({'checked'},'approved'),'reject':({'draft','checked'},'rejected'),'withdraw':({'checked','approved'},'withdrawn'),'release':({'checked','approved'},'released'),'dispute':({'completed','checked'},'disputed'),'close':({'completed','disputed'},'closed')}
        if action not in transitions or old not in transitions[action][0]:raise ValueError("当前阶段不能执行该业务操作，请刷新记录")
        if action=='release' and kind!='reservation':raise ValueError("只有在途占用可以释放")
        if action in {'approve'} and kind not in {'bid','rule'}:raise ValueError("审批只用于报价内容或业务规则")
        if action=='check' and kind=='profile' and obj['parent_id']:
            prior=raw(store,obj['parent_id'])['payload']
            if p['station']!=prior['station']:raise ValueError('不同资产场站须独立建档，不能通过画像修订更换资产归属')
            if p['effective_from']<prior['effective_from']:raise ValueError('提前修正历史生效区间需业务核验，当前草稿和原件保留，不自动启用')
        if action=='check':
            identity_keys={'contract':['confirmation_ref','counterparty','product','period_start','period_end'],'clearing':['stage','node','result_ref','period_start','period_end'],'meter':['meter_point','boundary','period_start','period_end'],'reference':['reference_type','node','period_start','period_end'],'bill':['bill_ref','period_start','period_end']}.get(kind)
            if identity_keys:
                for prior in active_matching(store,access,obj,identity_keys):
                    if prior['record_id']==oid or prior['state'] not in {'checked','approved'}:continue
                    if all(prior['payload'].get(k)==p.get(k) for k in identity_keys):
                        if obj['parent_id']!=prior['record_id']:raise ValueError('同一业务凭据已有有效版本，请通过修订关联核验，不能重复计算')
                        event(store,prior['record_id'],'withdrawn',access,actor,'已核对修订取代旧版；原值与历史快照保留',replacement_id=oid)
        if action=='close' and obj['source_kind']=='actual_declared' and not access.verified:raise PermissionError('实际资料对账归档须使用企业已授权身份；当前可保留核验和差异记录')
        if kind=='rule' and action=='approve':
            if obj['source_kind']=='actual_declared' and (not access.verified or 'publisher' not in access.roles):raise PermissionError('实际业务规则启用须由已核验且有发布授权的身份确认；当前可收录、核对和运行算例，不冒充正式规则已生效')
            test=next((e['detail'].get('test') for e in reversed(obj['history']) if e['detail'].get('test')),None)
            if not test or not test['passed']:raise ValueError("规则须实际执行独立算例并通过测试")
            from .operating_rules import validate_definition
            validate_definition(store,p,obj['source_kind'],access)
        if kind=='right' and action=='check':
            for other in active_matching(store,access,obj,['eligibility_ref','right_type']):
                z=other['payload']
                if other['record_id']!=oid and other['state']=='checked' and z['eligibility_ref']==p['eligibility_ref'] and z['right_type']==p['right_type'] and z['period_start']<=p['period_end'] and p['period_start']<=z['period_end']:
                    raise ValueError('同一权益来源及重叠期间已有有效台账，须先核实修订和历史占用，不能复制额度')
        if kind in {'reservation','right_use'} and action=='check':
            from decimal import Decimal
            right=get(store,p['right_id'],access,'right',obj['profile_id']);rp=right['payload']
            if right['state']!='checked':raise ValueError('权益原始额度须先完成资料核验')
            if not rp['period_start']<=p['period_start']<=p['period_end']<=rp['period_end']:raise ValueError('权益有效期不覆盖占用或履约期间')
            balances=right_balance(store,right,access,exclude=oid)
            if kind=='reservation':
                if Decimal(p['quantity'])>Decimal(balances['available']):raise ValueError('可用权益余额不足，包含已核对履约及在途占用，不重复分配')
            elif p.get('reservation_id'):
                reservation=get(store,p['reservation_id'],access,'reservation',obj['profile_id'])
                if reservation['state']!='checked' or reservation['payload']['right_id']!=right['record_id']:raise ValueError('履约引用的占用记录不一致或已释放')
                if Decimal(p['quantity'])>Decimal(balances['reservations'].get(reservation['record_id'],'0')):raise ValueError('本次履约超过该占用剩余额')
            elif Decimal(p['quantity'])>Decimal(balances['available']):raise ValueError('未绑定占用的履约超出当前可用权益')
        if action in {'withdraw','reject'} and kind=='right':
            b=right_balance(store,obj,access)
            if b['active_references']:raise ValueError('权益仍有关联履约或在途占用，须先核实转移与修订，不直接撤销')
        if action=='check' and kind=='receipt' and p['result'] in {'accepted','sealed'}:
            sub=get(store,p['submission_id'],access,'submission',obj['profile_id'])
            if sub['payload']['channel']!='platform_record':raise ValueError("仅导出文件的记录不能确认平台已受理；请导入实际提交记录")
        if action=='close':
            if kind!='reconciliation' or not p.get('can_close'):raise ValueError("只有完整、独立且已匹配的最终账单对账可以关账")
            calculation=get(store,p['calculation_id'],access,'calculation');bill=get(store,p['bill_id'],access,'bill')
            from .operating_settlement import validate_current_inputs
            validate_current_inputs(store,calculation,access)
            if bill['state']!='checked':raise ValueError('账单版本已经撤回或修订，请重新核对')
            for target in calculation['payload']['data_ids']:
                if get(store,target,access)['state']!='checked':raise ValueError('核算来源已撤回或修订，请用明确的新版本重新核算对账')
        detail=dict(identity_verification='verified' if access.verified else 'intranet_declared',confirmed=confirmed)
        if kind=='bid' and action=='approve':
            from .operating_workflow import validate_bid
            check=validate_bid(store,obj,access)
            if check['blockers']:raise ValueError('报价内容尚未通过校验：'+'；'.join(check['blockers'][:5]))
            detail['validation']=check
        if kind=='reservation' and action=='release':
            live=[raw(store,r[0]) for r in store.db.execute("SELECT DISTINCT l.source_id FROM op_link l JOIN op_record r ON r.record_id=l.source_id WHERE l.target_id=? AND r.kind='bid' AND (SELECT e.state FROM op_event e WHERE e.record_id=r.record_id ORDER BY e.rowid DESC LIMIT 1)='approved'",(oid,))]
            if live:raise ValueError("该占用已关联审核通过的方案，先核实实际申报与权益状态，不自动释放")
        event(store,oid,transitions[action][1],access,actor,reason,**detail);store.db.commit()
    except Exception:store.db.rollback();raise
    return display(store,get(store,oid,access))


def right_balance(store,right,access,exclude=None):
    from decimal import Decimal
    p=right['payload'];permission(access,'reader',right['profile_id']);all_records=[raw(store,r[0]) for r in store.db.execute("SELECT r.record_id FROM op_record r WHERE r.profile_id=? AND r.source_kind=? AND r.kind IN ('right_use','reservation') AND json_extract(r.payload_json,'$.right_id')=? AND (SELECT e.state FROM op_event e WHERE e.record_id=r.record_id ORDER BY e.rowid DESC LIMIT 1) IN ('checked','approved')",(right['profile_id'],right['source_kind'],right['record_id']))]
    uses=[o for o in all_records if o['kind']=='right_use' and o['record_id']!=exclude and o['state']=='checked' and o['payload']['right_id']==right['record_id']]
    reservations=[o for o in all_records if o['kind']=='reservation' and o['record_id']!=exclude and o['state'] in {'checked','approved'} and o['payload']['right_id']==right['record_id']]
    settled=sum((Decimal(o['payload']['quantity']) for o in uses),Decimal(0));remaining={}
    for obj in reservations:
        done=sum((Decimal(o['payload']['quantity']) for o in uses if o['payload'].get('reservation_id')==obj['record_id']),Decimal(0))
        remaining[obj['record_id']]=str(max(Decimal(0),Decimal(obj['payload']['quantity'])-done))
    held=sum((Decimal(v) for v in remaining.values()),Decimal(0));available=Decimal(p['granted_quantity'])-Decimal(p['used_quantity'])-settled-held
    return dict(unit=p['unit'],granted=p['granted_quantity'],opening_used=p['used_quantity'],confirmed_delivery=str(settled),in_transit=str(held),available=str(available),reservations=remaining,active_references=len(uses)+sum(Decimal(v)>0 for v in remaining.values()))


def active_matching(store,access,obj,fields):
    # Fields are supplied only by the fixed kind definitions above; values are bound.
    allowed={'confirmation_ref','counterparty','product','period_start','period_end','stage','node','result_ref','meter_point','boundary','reference_type','bill_ref','eligibility_ref','right_type'}
    if set(fields)-allowed:raise ValueError('业务唯一性字段未登记')
    sql="SELECT r.record_id FROM op_record r WHERE r.profile_id IS ? AND r.kind=? AND r.source_kind=? AND (SELECT e.state FROM op_event e WHERE e.record_id=r.record_id ORDER BY e.rowid DESC LIMIT 1) IN ('checked','approved')"
    args=[obj['profile_id'],obj['kind'],obj['source_kind']]
    for field in fields:sql+=" AND json_extract(r.payload_json,'$."+field+"') IS ?";args.append(obj['payload'].get(field))
    return [get(store,r[0],access) for r in store.db.execute(sql,args)]
