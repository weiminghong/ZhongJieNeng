"""Persisted clause decisions and source provenance; no enterprise authority claims."""
import json,hashlib
from uuid import uuid4
from .knowledge_core import get_version,get_clause,require_role
from .serving import now

DECISIONS={'executable':'已落实计算规则','implemented_check':'已落实业务校验','evidence':'已核验，作为解释依据','external':'已核验，缺外部资料','conflict':'已核验，发现口径差异','structure':'标题、页码或签发信息'}


def record(store,version_id,clause_id,decision,explanation,phases,access,rule_id=None):
    require_role(access,'reviewer')
    c=get_clause(store,clause_id,access,require_published=True)
    if c['version_id']!=version_id or c['authority']!='official':raise ValueError('逐条核验须绑定同一官方原文版本')
    if decision not in DECISIONS or not explanation.strip() or not phases:raise ValueError('须明确核验结论、原因和影响环节')
    if rule_id:
        from .operating_store import get
        rule=get(store,rule_id,access,'rule')
        if clause_id not in rule['payload']['clause_ids']:raise ValueError('核验条款不是规则引用依据')
    row=store.db.execute('SELECT * FROM policy_clause_review WHERE version_id=? AND clause_id=? ORDER BY rowid DESC LIMIT 1',(version_id,clause_id)).fetchone()
    fingerprint=hashlib.sha256(c['text'].encode()).hexdigest()
    values=(rule_id,decision,explanation,json.dumps(phases,ensure_ascii=False),fingerprint)
    if row and tuple(row[k] for k in ['rule_id','decision','explanation','phases_json','clause_hash'])==values:return
    with store.db:store.db.execute('INSERT INTO policy_clause_review VALUES(?,?,?,?,?,?,?,?,?,?)',(uuid4().hex,version_id,clause_id,*values,access.principal,now()))


def catalog(store,access,version_id=None,page=0):
    require_role(access,'reader')
    versions=[]
    for r in store.db.execute('SELECT DISTINCT version_id FROM policy_clause_review ORDER BY created_at DESC'):
        try:v=get_version(store,r[0],access)
        except (ValueError,PermissionError):continue
        versions.append(dict(id=v['id'],name=v['title'],issuer=v['issuer'],source_url=v['source_url'],document_number=v['document_number']))
    if version_id and not any(v['id']==version_id for v in versions):raise PermissionError('核验版本不存在或无权访问')
    selected=version_id or (versions[0]['id'] if versions else None)
    rows=list(store.db.execute('SELECT r.* FROM policy_clause_review r JOIN knowledge_clause c USING(clause_id) WHERE r.version_id=? AND r.rowid=(SELECT MAX(x.rowid) FROM policy_clause_review x WHERE x.clause_id=r.clause_id) ORDER BY c.ordinal',(selected,)))
    items=[]
    for row in rows[page*12:page*12+12]:
        c=get_clause(store,row['clause_id'],access,False)
        items.append(dict(heading=c['heading'],text=c['text'],page=c['citation'].get('page'),decision=DECISIONS[row['decision']],explanation=row['explanation'],phases=json.loads(row['phases_json']),has_rule=bool(row['rule_id'])))
    counts={label:sum(r['decision']==key for r in rows) for key,label in DECISIONS.items()}
    return dict(versions=versions,selected=selected,total=len(rows),page=page,items=items,counts=counts,notice='这是基于已存官方原件的技术逐条核验；不冒称企业审批、场站资格确认或已覆盖所有现行配套政策。')


def phase_bindings(store,profile,start,end,access,phase):
    result=[]
    for row in store.db.execute("SELECT r.* FROM policy_clause_review r WHERE decision IN ('implemented_check','executable','evidence') AND r.rowid=(SELECT MAX(x.rowid) FROM policy_clause_review x WHERE x.clause_id=r.clause_id)"):
        if phase not in json.loads(row['phases_json']):continue
        try:
            c=get_clause(store,row['clause_id'],access,True,region=profile['payload']['region'],business_date=start)
            get_clause(store,row['clause_id'],access,True,region=profile['payload']['region'],business_date=end)
        except (ValueError,PermissionError):continue
        if c['environment']!='research' or profile['source_kind']=='synthetic':continue
        result.append(dict(clause_id=c['id'],title=c['document_title'],heading=c['heading'],citation=c['citation'],impact=row['explanation'],decision=DECISIONS[row['decision']]))
    return result


def retrieval_conflicts(store,clause_ids,access,knowledge_at=None):
    if not store.db.execute("SELECT 1 FROM sqlite_master WHERE name='policy_clause_review'").fetchone():return []
    result=[]
    from .storage import instant
    cutoff=instant(knowledge_at) if knowledge_at else now()
    for cid in clause_ids:
        row=store.db.execute('SELECT * FROM policy_clause_review WHERE clause_id=? AND created_at<=? ORDER BY rowid DESC LIMIT 1',(cid,cutoff)).fetchone()
        if not row or row['decision']!='conflict':continue
        c=get_clause(store,cid,access,False,knowledge_at=cutoff)
        result.append(dict(type='reviewed_clause_difference',version_ids=[c['version_id']],titles=[c['document_title']],notice=row['explanation'],citation=c['citation']))
    return result
