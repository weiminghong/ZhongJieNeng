"""Ledger views scoped to the selected plan and its authorized exercise."""
import json
from .energy_trade_scope import one,context,balance
from .energy_trade_decisions import latest,eligible
from .energy_trade_api import allowed,stamp,quantity


def month_view(c,ctx,pool,slots,effects,proofs):
    """Never infer a meter price across conflicting readings or different slots."""
    from .energy_trade_pricing import statement
    periods={}
    for e in effects:
        if e['pool']==pool['id'] and e['qty']!='0':
            periods.setdefault(slots[e['slot']][:7],[]).append(e)
    rows=[]
    for month,items in sorted(periods.items()):
        refs={}
        try:
            if pool['kind']=='financial':
                for e in items:
                    choices=[l for l in proofs if l['slot']==e['slot'] and l['kind']=='meter']
                    if not choices or len({x['price'] for x in choices})!=1:
                        raise ValueError('须核实对应时段的计量参考价')
                    refs[e['id']]=choices[0]['id']
            result=statement(c,ctx,pool['id'],month,refs)
            rows.append(dict(month=month,count=len(result['rows']),amount=result['amount_minor'],
                             monthly=result['rounding']=='month_half_up'))
        except ValueError as exc:
            from .energy_trade_execution import component
            from .energy_trade_pricing import invoice_total
            parts=[]
            for item in items:
                try:
                    if not one(c,'SELECT end_us FROM energy_trade_slot WHERE id=?',item['slot'])['end_us']<=ctx['clock_us']:
                        continue
                    parts.append(component(c,ctx,item['id'],refs.get(item['id'])))
                except ValueError:
                    continue
            shown=dict(month=month,issue=str(exc),count=len(parts),expected=len(items))
            if parts:
                try:shown['partial']=invoice_total(parts,parts[0]['rounding'])
                except ValueError:pass
            rows.append(shown)
    return rows


def ledger(c,pid,access):
    edition=latest(c,pid)
    candidates=c.execute("""SELECT s.scope_id FROM energy_trade_evidence_set s
        JOIN energy_plan p ON p.bundle_id=s.bundle_id WHERE p.id=? AND (? IS NULL OR s.id=?)""",
        (pid,edition and edition['set_id'],edition and edition['set_id']))
    ids=[x[0] for x in candidates if allowed(c,x[0],access,'read')]
    if not ids:return None
    if len(ids)!=1:raise ValueError('同一预测已绑定多个交易单元，请先指定本次演练范围')
    sid=ids[0]
    ctx=context(c,sid,access)
    ops=[op for op in ('register','verify','draft','allocate','opening','reconcile','payment','close')
         if allowed(c,sid,access,op)]
    try:_,_,starts=eligible(c,ctx,pid)
    except ValueError:starts=set()
    slots=[dict(id=x['id'],start=stamp(x['start_us']),editable=x['start_us'] in starts,
                ended=x['end_us']<=ctx['clock_us']) for x in c.execute(
                    'SELECT * FROM energy_trade_slot WHERE scope_id=? ORDER BY start_us',(sid,))]
    pools=[]
    for row in c.execute("""SELECT p.id,d.external_key,d.issuer FROM energy_trade_pool p
            JOIN energy_trade_document d ON d.id=p.doc_id WHERE p.scope_id=? ORDER BY d.external_key""",(sid,)):
        lim=balance(c,sid,row['id'])
        contract=json.loads(one(c,'SELECT original_json FROM energy_trade_doc_rev WHERE id=?',lim['doc_rev_id'])['original_json'])
        pools.append(dict(contract={k:contract.get(k) for k in ('start','end','cap_mwh','terms','fixed_schedule')},
            issuer=row['issuer'],number=row['external_key'],id=row['id'],name=row['issuer']+' · '+row['external_key'],rev=lim['rev'],
            kind=lim['resource_kind'],available=quantity(lim['available_wh']),held=quantity(lim['reserved']),
            committed=quantity(lim['committed']),fulfilled=quantity(lim['fulfilled'])))
    docs=[]
    proofs=[]
    for x in c.execute("""SELECT r.*,d.kind,d.external_key,d.issuer,a.actor,s.state,
            EXISTS(SELECT 1 FROM energy_trade_doc_rev u WHERE u.doc_id=d.id AND u.rev>r.rev) newer,
            EXISTS(SELECT 1 FROM energy_trade_doc_rev u JOIN energy_trade_doc_status z ON z.doc_rev_id=u.id
                WHERE u.doc_id=d.id AND u.rev>r.rev AND z.state='approved') replaced
            FROM energy_trade_doc_rev r JOIN energy_action a ON a.id=r.event_id
            JOIN energy_trade_document d ON d.id=r.doc_id LEFT JOIN energy_trade_doc_status s ON s.doc_rev_id=r.id
            WHERE d.book_id=? AND a.object_id=? ORDER BY a.id DESC""",(ctx['book_id'],sid)):
        title=f"{x['issuer']} · {x['external_key']} · 第{x['rev']}版"
        raw=json.loads(x['original_json'])
        doc=dict(id=x['id'],name=title,kind=x['kind'],state=x['state'],replaced=bool(x['replaced']),
                 pending=not x['state'] and not x['newer'] and access.principal!=x['actor'],lines=[])
        if x['kind']=='contract':
            doc['contract']=dict(start=raw['start'],end=raw['end'],cap=raw['cap_mwh'],resource=raw['resource'],
                                 terms=raw.get('terms'))
        for l in c.execute("SELECT * FROM energy_trade_doc_line WHERE doc_rev_id=? ORDER BY line_no",(x['id'],)):
            item=dict(id=l['id'],kind=x['kind'],slot=l['slot_id'],name=title+' · 第'+str(l['line_no'])+'行',
                      qty=quantity(l['quantity_wh']) if l['quantity_wh'] is not None else None,
                      price=quantity(l['price_micro']) if l['price_micro'] is not None else None,amount=l['amount_minor'])
            doc['lines'].append(item)
            if x['state']=='approved' and not x['replaced']:proofs.append(item)
        docs.append(doc)
    effects=[dict(id=x['id'],pool=x['pool_id'],slot=x['slot_id'],qty=quantity(x['quantity_wh']))
        for x in c.execute("""SELECT e.* FROM energy_trade_effect e JOIN energy_trade_slot t ON t.id=e.slot_id
            WHERE t.scope_id=? AND e.adoption_id IS NOT NULL AND NOT EXISTS
            (SELECT 1 FROM energy_trade_effect n WHERE n.prev_id=e.id) ORDER BY t.start_us""",(sid,))]
    labels={x['id']:x['start'] for x in slots}
    for pool in pools:
        pool['statements']=month_view(c,ctx,pool,labels,effects,proofs)
    payments=[]
    known={x['id']:x for x in proofs}
    allocations=[]
    targets={x['id']:x for x in effects}
    names={p['id']:p['name'] for p in pools}
    for row in c.execute("""SELECT a.*,(SELECT coalesce(sum(r.quantity_wh),0)
            FROM energy_trade_allocation r WHERE r.reversal_of=a.id) reversed_wh
            FROM energy_trade_allocation a JOIN energy_trade_doc_line l ON l.id=a.line_id
            JOIN energy_trade_slot t ON t.id=l.slot_id WHERE t.scope_id=? AND a.reversal_of IS NULL
            ORDER BY a.event_id DESC""",(sid,)):
        effect=targets.get(row['effect_id'])
        line=known.get(row['line_id'])
        if effect and line:
            allocations.append(dict(id=row['id'],name=line['name']+' · '+names[effect['pool']],
                slot=line['slot'],line=line['id'],kind=line['kind'],effect=effect['id'],
                remaining=quantity(row['quantity_wh']+row['reversed_wh'])))
    for pay in c.execute("""SELECT l.*,(SELECT coalesce(sum(r.amount_minor),0)
            FROM energy_trade_line_link r WHERE r.reversal_of=l.id) reversed_minor
            FROM energy_trade_line_link l JOIN energy_trade_doc_line b ON b.id=l.bill_id
            JOIN energy_trade_slot t ON t.id=b.slot_id WHERE t.scope_id=? AND l.reversal_of IS NULL
            ORDER BY l.event_id DESC""",(sid,)):
        if pay['bill_id'] in known and pay['payment_id'] in known:
            payments.append(dict(id=pay['id'],bill=pay['bill_id'],payment=pay['payment_id'],
                name=known[pay['bill_id']]['name']+' · '+known[pay['payment_id']]['name'],
                original=pay['amount_minor'],remaining=pay['amount_minor']+pay['reversed_minor']))
    calculations=[]
    for x in c.execute("""SELECT a.*,(SELECT i.state FROM energy_trade_issue_event i WHERE i.calc_id=a.id
           ORDER BY rev DESC LIMIT 1) status,d.external_key,r.rev,l.amount_minor bill_amount,l.line_no,r.doc_id FROM energy_trade_calc a
           JOIN energy_trade_doc_line l ON l.id=a.bill_line JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id
           JOIN energy_trade_document d ON d.id=r.doc_id WHERE a.scope_id=? ORDER BY a.event_id DESC""",(sid,)):
        data=json.loads(x['inputs_json'])
        paid=c.execute("""SELECT coalesce(sum(a.amount_minor),0) FROM energy_trade_line_link a
            JOIN energy_trade_doc_line l ON l.id=a.bill_id JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id
            WHERE r.doc_id=? AND l.line_no=?""",(x['doc_id'],x['line_no'])).fetchone()[0]
        current=x['bill_line'] in known
        deals=[dict(qty=quantity(d['quantity_wh']),price=quantity(d['price_micro']),
                    order=known.get(d['submission'],{}).get('name'),receipt=known.get(d['trade'],{}).get('name'))
               for d in data.get('orders',[])]
        calculations.append(dict(current=current,bill=x['bill_amount'],paid=paid if current else None,
            unpaid=x['bill_amount']-paid if current else None,deals=deals,spot=quantity(data['spot_wh']),
            deviation=quantity(data['deviation_wh']),unfilled=quantity(data['unfilled_wh']),
            submitted=quantity(sum(o['quantity_wh'] for o in data['orders'])+data['unfilled_wh']),
            traded=quantity(sum(o['quantity_wh'] for o in data['orders'])),
            delivery=quantity(sum(o['quantity_wh'] for o in data['allocations'] if o['kind']=='delivery')),
            id=x['id'],slot=x['slot_id'],name=f"{x['external_key']} · 第{x['rev']}版",
            amount=x['amount_minor'],difference=x['difference_minor'],state=x['status'],
            orders=len(json.loads(x['inputs_json']).get('orders',[]))))
    from .energy_trade_api import active_schedule
    return dict(scope=sid,plan=pid,schedule=active_schedule(c,sid,pid),revision=edition['rev'] if edition else 0,ops=ops,clock=stamp(ctx['clock_us']),
                pools=pools,documents=docs,lines=proofs,slots=slots,effects=effects,calculations=calculations,payments=payments,allocations=allocations)
