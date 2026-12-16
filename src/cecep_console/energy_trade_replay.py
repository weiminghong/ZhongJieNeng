"""Read-only comparison and a whole-book rehearsal barrier. Never posts legacy drafts."""
from .energy_trade_scope import one,context,balance,event
from .energy_store import digest,opened


def compare(c,book):
    checks=[]
    for p in c.execute("""SELECT p.* FROM energy_trade_pool p JOIN energy_trade_scope s ON s.id=p.scope_id
            JOIN energy_trade_unit u ON u.id=s.unit_id WHERE u.book_id=? ORDER BY p.id""",(book,)):
        pid=p['id']
        actual=balance(c,p['scope_id'],pid)
        split=[]
        for effect in c.execute("""SELECT e.* FROM energy_trade_effect e WHERE pool_id=? AND NOT EXISTS
                (SELECT 1 FROM energy_trade_effect n WHERE n.prev_id=e.id) ORDER BY slot_id""",(pid,)):
            done=c.execute("""SELECT coalesce(sum(a.quantity_wh),0) FROM energy_trade_allocation a JOIN energy_trade_doc_line l
                ON l.id=a.line_id JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id JOIN energy_trade_document d ON d.id=r.doc_id
                WHERE a.effect_id=? AND d.kind IN ('delivery','green')""",(effect['id'],)).fetchone()[0]
            split.append((effect['slot_id'],effect['id'],effect['quantity_wh']-done,done))
        reserved=c.execute("""SELECT coalesce(sum(max(0,h.proposed_wh-h.old_wh)),0) FROM energy_trade_hold h
            JOIN energy_trade_open o ON o.id=h.sub_group_id WHERE h.pool_id=?""",(pid,)).fetchone()[0]
        ok=(reserved==actual['reserved'] and sum(x[2] for x in split)==actual['committed']
            and sum(x[3] for x in split)==actual['fulfilled'] and all(min(x[2:])>=0 for x in split))
        checks.append(dict(pool=pid,doc=p['doc_id'],actual=actual,split=split,balanced=ok))
    docs={p['doc'] for p in checks}
    ok=all(p['balanced'] for p in checks) and all(
        sum(p['actual']['transfer_wh'] for p in checks if p['doc']==doc)==0 for doc in docs)
    return dict(balanced=ok,signature=digest(checks),pools=len(checks))


def barrier(path,sid,access,operation,expected):
    if operation not in ('freeze','activate','inspect'):
        raise ValueError('请选择整账核对操作')
    with opened(path,write=True) as c:
        root=context(c,sid,access)
        if root['environment']!='synthetic' or 'reviewer' not in access.roles or 'editor' not in access.roles:
            raise PermissionError('仅允许在隔离账簿演练')
        book=root['book_id']
        scopes=[context(c,r[0],access) for r in c.execute("""SELECT s.id FROM energy_trade_scope s
            JOIN energy_trade_unit u ON u.id=s.unit_id WHERE u.book_id=?""",(book,))]
        for x in scopes:
            if not one(c,"""SELECT allowed FROM energy_trade_grant_event WHERE scope_id=? AND principal=?
                AND permission='transition' ORDER BY event_id DESC LIMIT 1""",x['id'],access.principal)['allowed']:
                raise PermissionError('缺少整账切换权限')
        states={x['state'] for x in scopes}
        if len(states)!=1:raise ValueError('同账簿各单元状态不一致')
        state=states.pop()
        if operation=='activate' and state!='freezing' or operation=='freeze' and state not in ('active','restricted'):
            raise ValueError('须按整账冻结和复核顺序办理')
        result=compare(c,book)
        ok=result['balanced'] and expected==result['signature']
        new=('freezing' if operation=='freeze' else 'active' if operation=='activate' else state) if ok else 'restricted'
        ev=event(c,access.principal,'transition',book,dict(result,operation=operation,previous=state,state=new,expected=expected))
        for x in scopes:
            c.execute('INSERT INTO energy_trade_scope_event VALUES(?,?,?,?)',(x['id'],new,x['clock_us'],ev))
        return dict(result,state=new,units=len(scopes))


def legacy_inventory(c,source):
    """No inferred owners. Preserve both signed and unresolved historical references."""
    result=[]
    for row in c.execute("""SELECT p.id,p.family_id,p.version,p.runs_json,
            EXISTS(SELECT 1 FROM energy_archive a WHERE a.plan_id=p.id) AS signed,
            EXISTS(SELECT 1 FROM energy_action a WHERE a.object_id=p.id AND a.kind='plan_business_draft_v1') AS draft
            FROM energy_plan p WHERE source_id=? AND NOT EXISTS(
            SELECT 1 FROM energy_trade_edition e WHERE e.plan_id=p.id) ORDER BY p.id""",(source,)):
        result.append(tuple(row))
    return dict(plans=len(result),signed=sum(x[-2] for x in result),unassigned=sum(x[-1] and not x[-2] for x in result),
                signature=digest(result))
