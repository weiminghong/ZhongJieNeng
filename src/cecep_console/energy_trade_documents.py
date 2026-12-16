"""Original document revision and independent confirmation."""
import json
from .energy_store import digest,encoded,ident
from .energy_trade_scope import scaled,micros,one,reason,balance


def register(c,ctx,actor,ev,body):
    kind=body.get('kind')
    if kind not in ('contract','submission','trade','meter','delivery','bill','payment','green','cancel','accepted','rejected'):
        raise ValueError('请核对单据类型')
    if any(not isinstance(body.get(k),str) or not body[k].strip() for k in ('issuer','number')):
        raise ValueError('请填写原件出具方和编号')
    if kind=='contract' and body.get('terms') is not None:
        terms=body['terms']
        if (not isinstance(terms,dict) or terms.get('currency')!='USD'
                or terms.get('rounding')!='line_half_up' or terms.get('type') not in ('fixed','difference')
                or (terms['type']=='difference')!=(body.get('resource')=='financial')):
            raise ValueError('请核实分项计价类型、币种和舍入依据')
        scaled(terms['price'],6,True)
        if 'allocation_fee_per_mwh' in terms:
            scaled(terms['allocation_fee_per_mwh'])
    key=(ctx['book_id'],kind,body['issuer'],body['number'])
    c.execute('INSERT INTO energy_trade_document VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING',(ident('doc'),*key))
    doc=one(c,'SELECT id FROM energy_trade_document WHERE book_id=? AND kind=? AND issuer=? AND external_key=?',*key)['id']
    prev=c.execute('SELECT * FROM energy_trade_doc_rev WHERE doc_id=? ORDER BY rev DESC LIMIT 1',(doc,)).fetchone()
    rev=body.get('revision')
    if type(rev)!=int or rev<1:
        raise ValueError('请指定原件修订号')
    old=c.execute('SELECT * FROM energy_trade_doc_rev WHERE doc_id=? AND rev=?',(doc,rev)).fetchone()
    fingerprint=digest(body)
    if old:
        if old['content_hash']!=fingerprint:
            raise ValueError('同一原件版本内容冲突，须核实后补正')
        return dict(document=doc,revision=old['id'])
    if rev!=(prev['rev']+1 if prev else 1):
        raise ValueError('原件版本须连续')
    reason(body)
    rid=ident('doc_rev')
    c.execute('INSERT INTO energy_trade_doc_rev VALUES(?,?,?,?,?,?,?)',
              (rid,doc,rev,prev['id'] if prev else None,fingerprint,encoded(body),ev))
    if kind=='contract':
        if body.get('resource') not in ('physical','green','financial') or micros(body['end'])<=micros(body['start']):
            raise ValueError('请核对合同类型及有效期间')
        scaled(body['cap_mwh'])
        if prev and json.loads(prev['original_json'])['resource']!=body['resource']:
            raise ValueError('补正不能改变原合同的权益类型')
    else:
        if not isinstance(body.get('lines'),list) or not body['lines']:
            raise ValueError('请登记原件行')
        for i,line in enumerate(body['lines'],1):
            slot=one(c,'SELECT * FROM energy_trade_slot WHERE scope_id=? AND id=?',ctx['id'],line['slot'])
            if kind in ('delivery','green','meter','bill','payment') and slot['end_us']>ctx['clock_us']:
                raise ValueError('交付时段尚未结束，暂不能登记履约或对账凭证')
            money=kind in ('bill','payment')
            priced=kind in ('trade','submission','meter') and 'price' in line
            currency=line.get('currency')
            if (money or priced) and currency!='USD':
                raise ValueError('当前演练只支持明确标明美元的同币种原件')
            lid=ident('proof')
            c.execute('INSERT INTO energy_trade_doc_line VALUES(?,?,?,?,?,?,?,?)',
                      (lid,rid,i,line['slot'],None if money else scaled(line['quantity_mwh']),
                       scaled(line['price'],6,True) if priced else None,
                       scaled(line['amount'],2,True) if money else None,currency))
            from .energy_trade_orders import link
            link(c,ctx,kind,line,lid)
    return dict(document=doc,revision=rid)


def verify(c,ctx,actor,ev,body):
    r=one(c,'''SELECT r.*,a.actor,d.kind FROM energy_trade_doc_rev r JOIN energy_trade_document d ON d.id=r.doc_id
        JOIN energy_action a ON a.id=r.event_id WHERE r.id=? AND d.book_id=?
        AND NOT EXISTS(SELECT 1 FROM energy_trade_doc_rev n WHERE n.doc_id=d.id AND n.rev>r.rev)''',
        body['revision'],ctx['book_id'])
    if r['actor']==actor:
        raise PermissionError('原件登记者不能复核本人登记的资料')
    if body.get('decision') not in ('approved','rejected'):
        raise ValueError('请明确复核结论')
    if c.execute('SELECT 1 FROM energy_trade_doc_status WHERE doc_rev_id=?',(r['id'],)).fetchone():
        raise ValueError('该版原件已复核，请查看已保存的结论')
    c.execute('INSERT INTO energy_trade_doc_status VALUES(?,?,?,?,?)',
              (r['id'],actor,body['decision'],reason(body),ev))
    if r['rev']>1 and body['decision']=='approved' and r['kind'] not in ('contract','bill','payment'):
        if c.execute("""SELECT 1 FROM energy_trade_doc_rev v JOIN energy_trade_doc_line l ON v.id=l.doc_rev_id
                JOIN energy_trade_allocation a ON l.id=a.line_id WHERE v.doc_id=?
                GROUP BY a.line_id,a.effect_id HAVING sum(a.quantity_wh)>0""",(r['doc_id'],)).fetchone():
            raise ValueError('旧版仍有生效分摊，须先按原凭证冲正')
    if body['decision']=='rejected':
        return dict(state='rejected')
    if r['kind']!='contract':
        return dict(lines=[x[0] for x in c.execute('SELECT id FROM energy_trade_doc_line WHERE doc_rev_id=? ORDER BY line_no',(r['id'],))])
    data=json.loads(r['original_json'])
    c.execute("INSERT INTO energy_trade_pool VALUES(?,?,?,?,'root') ON CONFLICT DO NOTHING",
              (ident('pool'),ctx['id'],r['doc_id'],data['resource']))
    pool=one(c,"SELECT id FROM energy_trade_pool WHERE doc_id=? AND scope_id=? AND bucket_key='root'",r['doc_id'],ctx['id'])['id']
    children=list(c.execute('SELECT * FROM energy_trade_pool WHERE doc_id=? AND id<>?',(r['doc_id'],pool)))
    for child in children:
        status=one(c,'SELECT state FROM energy_trade_scope_event WHERE scope_id=? ORDER BY event_id DESC LIMIT 1',child['scope_id'])
        if status['state']!='active':
            raise ValueError('分解单元已冻结，无法单独补正')
        for op in ('read','verify'):
            grant=one(c,"""SELECT allowed FROM energy_trade_grant_event WHERE scope_id=? AND principal=?
                AND permission=? ORDER BY event_id DESC LIMIT 1""",child['scope_id'],actor,op)
            if not grant['allowed']:raise PermissionError('请由拥有全部分解单元权限的复核人统一确认')
    c.execute('INSERT INTO energy_trade_limit_rev VALUES(?,?,?,?,?,?,?,?)',
              (ident('limit'),pool,r['rev'],r['id'],micros(data['start']),micros(data['end']),scaled(data['cap_mwh']),ev))
    from .energy_trade_decisions import expire
    expire(c,ctx,actor,ev,pool)
    from .energy_trade_dispatch import enqueue
    for child in children:
        c.execute('INSERT INTO energy_trade_limit_rev VALUES(?,?,?,?,?,?,0,?)',
            (ident('limit'),child['id'],r['rev'],r['id'],micros(data['start']),micros(data['end']),ev))
        expire(c,dict(ctx,id=child['scope_id']),actor,ev,child['id'])
        enqueue(c,child['scope_id'],ev,dict(contract_revision=r['id']))
    return dict(pool=pool,available_wh=balance(c,ctx['id'],pool)['available_wh'])
