"""Atomic multi-original receipt, with the existing per-kind business validators."""
import hashlib,json,sqlite3
from pydantic import ValidationError
from . import operating_store as ledger
from .operating_schema import REFERENCES
from .storage import Store,digest,encoded


def resolve(value,aliases):
    if isinstance(value,list):return [resolve(v,aliases) for v in value]
    if isinstance(value,str) and value.startswith('batch:'):
        if value[6:] not in aliases:raise ValueError('批次内引用须先加入上游资料；不接受前向、循环或不存在的引用')
        return aliases[value[6:]]
    return value


def prepare(store,body,materialize,access):
    result=[];keys=set();total=0
    for item in body.items:
        if item.key in keys:raise ValueError('批次内存在重复的资料标记，请移除重复项')
        keys.add(item.key)
        if item.kind=='profile':raise ValueError('请先独立创建并选择经营画像，再成批接收业务资料')
        if result and (item.profile_id!=result[0]['profile_id'] or item.source_kind!=result[0]['source_kind']):raise ValueError('同一接入批次只允许同一经营画像和用途；不同来源请分别接收')
        ledger.permission(access,'editor',ledger.profile_root(store,item.profile_id) if item.profile_id else None)
        p,raw,_=materialize(store,item)
        total+=len(raw or b'')
        if total>16*1024**2:raise ValueError('单批原件合计不得超过16MiB，请拆分接收')
        result.append(dict(key=item.key,kind=item.kind,profile_id=item.profile_id,source_kind=item.source_kind,parent_id=item.parent_id,payload=p,raw=raw,filename=item.filename))
    fingerprint=digest(dict(items=[{**{k:v for k,v in p.items() if k!='raw'},'raw_sha':hashlib.sha256(p['raw']).hexdigest() if p['raw'] else None} for p in result],actor=body.actor,reason=body.reason,principal=access.principal))
    return result,fingerprint


def walk(store,items,access,actor,reason,save_originals=False):
    aliases={};records=[]
    for item in items:
        profile=resolve(item['profile_id'],aliases)
        if not profile:raise ValueError('批次资料必须明确绑定经营画像')
        ledger.permission(access,'editor',ledger.profile_root(store,profile))
        payload={k:resolve(v,aliases) if k in REFERENCES else v for k,v in item['payload'].items()}
        parent=resolve(item['parent_id'],aliases)
        p,refs=ledger.validate_payload(store,item['kind'],payload,profile,item['source_kind'],access,parent)
        original=ledger.save_original(store,item['filename'],item['raw'],access) if save_originals and item['raw'] else None
        oid=ledger.add(store,item['kind'],p,profile,item['source_kind'],access,actor,reason,parent,original)
        for target,relation,_ in refs:store.db.execute('INSERT INTO op_link VALUES(?,?,?)',(oid,target,relation))
        if parent:store.db.execute('INSERT INTO op_link VALUES(?,?,?)',(oid,parent,'revision_of'))
        aliases[item['key']]=oid
        records.append(dict(id=oid,name=p['name'],kind=item['kind'],kind_name=ledger.NAMES[item['kind']],period_start=p['period_start'],period_end=p['period_end'],row_count=len(p.get('rows',[])),has_original=bool(item['raw']),state='draft'))
    return records


def preview(store,items,access,actor,reason):
    # The independent in-memory database has identical constraints and references.
    clone=Store.__new__(Store);clone.path=store.path;clone.db=sqlite3.connect(':memory:');clone.db.row_factory=sqlite3.Row
    clone.db.execute('PRAGMA foreign_keys=ON');store.db.backup(clone.db)
    try:
        records=walk(clone,items,access,actor,reason)
        return dict(valid=True,records=[{k:v for k,v in r.items() if k!='id'} for r in records],errors=[],notice='整批字段、用途和引用已校验；主库尚无新增记录。保存后仍须人工核验原件及业务资格。')
    except ValidationError:
        return dict(valid=False,records=[],errors=['必填业务字段、日期、单位或数量范围不符合模板，请核对原件。'],notice='整批尚未写入。')
    except (ValueError,sqlite3.IntegrityError) as exc:
        return dict(valid=False,records=[],errors=[str(exc) if isinstance(exc,ValueError) else '资料关联不符合业务约束，整批未保存'],notice='整批尚未写入；请修正错误或先完成上游审批。')
    finally:clone.db.close()


def commit(store,body,items,fingerprint,access):
    if not body.confirmed or body.preview_hash!=fingerprint:raise ValueError('请先校验并明确确认同一批资料，内容或操作人变化后须重新校验')
    store.db.execute('BEGIN IMMEDIATE')
    try:
        old=store.db.execute('SELECT * FROM op_request WHERE request_key=?',(body.key,)).fetchone()
        if old:
            if old['request_hash']!=fingerprint or old['principal']!=access.principal:raise ValueError('提交标记已绑定另一批资料')
            result=json.loads(old['response_json'])
            for r in result['records']:ledger.get(store,r['id'],access)
            store.db.rollback();return result
        # Validate all related rows under the same write lock before any file write.
        store.db.execute('SAVEPOINT batch_validation')
        walk(store,items,access,body.actor,body.reason)
        store.db.execute('ROLLBACK TO batch_validation');store.db.execute('RELEASE batch_validation')
        records=walk(store,items,access,body.actor,body.reason,True)
        batch_payload=dict(name='接入'+str(len(records))+'份业务资料',period_start=min(r['period_start'] for r in records),period_end=max(r['period_end'] for r in records),received_count=len(records),records=records,notice='接收完成仅表示本批资料已保存为待核验版本；真实性、资格、规则和正式业务结果继续分别核验。')
        batch_id=ledger.add(store,'receipt_batch',batch_payload,items[0]['profile_id'],items[0]['source_kind'],access,body.actor,body.reason,state='completed')
        for r in records:store.db.execute('INSERT INTO op_link VALUES(?,?,?)',(batch_id,r['id'],'received_material'))
        result=dict(id=batch_id,records=records,count=len(records),state='draft',notice='本批资料已全部接收为待核验版本，未自动批准规则、正式申报、关账或训练。')
        store.db.execute('INSERT INTO op_request VALUES(?,?,?,?,?)',(body.key,fingerprint,access.principal,encoded(result),ledger.now()));store.db.commit();return result
    except sqlite3.IntegrityError:
        store.db.rollback();raise ValueError('本批资料关联不符合业务约束，整批未保存；请重新校验上游版本') from None
    except Exception:store.db.rollback();raise
