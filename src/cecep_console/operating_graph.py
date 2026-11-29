"""Project persisted operating references into the existing policy graph."""
from . import operating_store as ledger
from .knowledge_core import get_clause
from .operating_schema import LABELS


def append_graph(store,access,versions,object_id,cutoff,nodes,edges,scope):
    if not store.db.execute("SELECT 1 FROM sqlite_master WHERE name='op_record'").fetchone():return
    queue=[]
    if object_id and store.db.execute('SELECT 1 FROM op_record WHERE record_id=?',(object_id,)).fetchone():queue.append(object_id)
    for row in store.db.execute("SELECT record_id FROM op_record WHERE kind='rule' AND created_at<=? ORDER BY rowid DESC LIMIT 100",(cutoff,)):
        try:obj=ledger.get(store,row[0],access)
        except (PermissionError,ValueError):continue
        if any(store.db.execute('SELECT version_id FROM knowledge_clause WHERE clause_id=?',(cid,)).fetchone()[0] in versions for cid in obj['payload']['clause_ids']):queue.append(row[0])
    seen=set();relations=[]
    while queue and len(seen)<100:
        oid=queue.pop(0)
        if oid in seen:continue
        seen.add(oid)
        try:obj=ledger.get(store,oid,access)
        except (PermissionError,ValueError):continue
        if obj['created_at']>cutoff:continue
        historical=[e for e in obj['history'] if e['created_at']<=cutoff]
        state=historical[-1]['state'] if historical else 'draft'
        environment='synthetic' if obj['source_kind']=='synthetic' else 'research'
        if environment not in access.environments:continue
        nodes[oid]=dict(id=oid,name=ledger.NAMES[obj['kind']]+' · '+obj['name'],type='operating_'+obj['kind'],state=state,authority='enterprise',environment=environment,visibility='internal')
        for cid in obj['payload'].get('clause_ids',[]):
            try:c=get_clause(store,cid,access,False,**scope)
            except (PermissionError,ValueError):continue
            if c['version_id'] not in versions:continue
            nodes.setdefault(cid,dict(id=cid,name=c['heading'],type='clause',authority=c['authority'],environment=c['environment'],visibility=c['visibility']))
            edges.append(dict(id='operating-clause:'+oid+':'+cid,source=oid,target=cid,relation='based_on_clause',name='绑定原文依据',status='saved_reference',evidence=dict(citation=c['citation'],known_at=obj['created_at'],reason='引用原文不等于已获业务启用授权')))
        for r in store.db.execute('SELECT * FROM op_link WHERE source_id=? OR target_id=?',(oid,oid)):
            other=r['target_id'] if r['source_id']==oid else r['source_id']
            try:neighbor=ledger.get(store,other,access)
            except (PermissionError,ValueError):continue
            if neighbor['created_at']>cutoff:continue
            queue.append(other);relations.append((dict(r),max(obj['created_at'],neighbor['created_at'])))
    existing={e['id'] for e in edges}
    for r,known_at in relations:
        eid='operating:'+r['source_id']+':'+r['target_id']+':'+r['relation']
        if r['source_id'] not in nodes or r['target_id'] not in nodes or eid in existing:continue
        existing.add(eid)
        edges.append(dict(id=eid,source=r['source_id'],target=r['target_id'],relation=r['relation'],name=LABELS.get(r['relation'],'保存的业务引用'),status='native_foreign_key',evidence=dict(known_at=known_at,reason='追加式经营账本保存的明确引用；不是推断的交易结果')))
