"""Match approved delivery evidence, calculate a spot component and settle separately."""
from decimal import Decimal, ROUND_HALF_UP
import json
from .energy_store import ident,encoded
from .energy_trade_scope import one,scaled,move,reason,balance


def proof(c,ctx,lid,kind):
    return one(c,'''SELECT l.*,d.id AS doc,r.rev FROM energy_trade_doc_line l
        JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id JOIN energy_trade_document d ON d.id=r.doc_id
        JOIN energy_trade_doc_status s ON s.doc_rev_id=r.id JOIN energy_trade_slot t ON t.id=l.slot_id
        WHERE l.id=? AND d.kind=? AND d.book_id=? AND t.scope_id=? AND s.state='approved'
        AND NOT EXISTS(SELECT 1 FROM energy_trade_doc_rev n JOIN energy_trade_doc_status a ON a.doc_rev_id=n.id
                       WHERE n.doc_id=d.id AND n.rev>r.rev AND a.state='approved')''',
        lid,kind,ctx['book_id'],ctx['id'])


def opening(c,ctx,actor,ev,b):
    """A completed physical delivery, backed by an independently reviewed original."""
    src=proof(c,ctx,b['line'],'delivery')
    slot=one(c,'SELECT * FROM energy_trade_slot WHERE id=?',src['slot_id'])
    pool=b['pool']
    cap=balance(c,ctx['id'],pool)
    qty=src['quantity_wh']
    if (slot['end_us']>ctx['clock_us'] or cap['resource_kind']!='physical'
            or slot['start_us']<cap['start_us'] or slot['end_us']>cap['end_us']
            or not 0<qty<=cap['available_wh']):
        raise ValueError('期初凭证的期间、类型或额度不符')
    if c.execute('''SELECT 1 FROM energy_trade_item_line WHERE pool_id=? UNION ALL
        SELECT 1 FROM energy_trade_allocation a JOIN energy_trade_doc_line l ON l.id=a.line_id
        JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id WHERE r.doc_id=? AND l.line_no=? UNION ALL
        SELECT 1 FROM energy_trade_effect WHERE pool_id=? AND slot_id=?''',
        (pool,src['doc'],src['line_no'],pool,slot['id'])).fetchone():
        raise ValueError('期初已登记或已开始分配')
    eid=ident('effect')
    c.execute('INSERT INTO energy_trade_effect VALUES(?,?,?,1,NULL,?,NULL,NULL,?)',
              (eid,slot['id'],pool,qty,ev))
    move(c,pool,'fulfilled',qty,ev,effect=eid,proof=src['id'])
    c.execute('INSERT INTO energy_trade_allocation VALUES(?,?,?,?,NULL,?)',(ident('allocation'),src['id'],eid,qty,ev))
    return dict(effect=eid,fulfilled_wh=qty)


def allocate(c,ctx,actor,ev,b):
    kind=b.get('kind')
    if kind not in ('delivery','green','trade','submission','cancel','meter','accepted','rejected'):
        raise ValueError('请选择分摊原件类型')
    line=proof(c,ctx,b['line'],kind)
    effect=one(c,'''SELECT e.*,p.resource_kind FROM energy_trade_effect e JOIN energy_trade_pool p ON p.id=e.pool_id
        WHERE e.id=? AND e.slot_id=? AND p.scope_id=? AND NOT EXISTS
        (SELECT 1 FROM energy_trade_effect n WHERE n.prev_id=e.id)''',b['effect'],line['slot_id'],ctx['id'])
    if not effect['adoption_id']:
        raise ValueError('期初已结转，不能当作本轮采用再次分摊')
    amount=scaled(b['quantity_mwh'])
    if amount==0:
        raise ValueError('分摊量须为正')
    prior=b.get('reversal_of')
    if prior is not None:
        first=one(c,'''SELECT * FROM energy_trade_allocation WHERE id=? AND effect_id=? AND line_id=?
            AND reversal_of IS NULL''',prior,effect['id'],line['id'])
        reversed_wh=c.execute('SELECT coalesce(sum(quantity_wh),0) FROM energy_trade_allocation WHERE reversal_of=?',(prior,)).fetchone()[0]
        if first['quantity_wh']+reversed_wh<amount:
            raise ValueError('冲正量超过有效分摊')
        amount=-amount
    used=c.execute('''SELECT coalesce(sum(a.quantity_wh),0) FROM energy_trade_allocation a
        JOIN energy_trade_doc_line l ON a.line_id=l.id JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id
        WHERE r.doc_id=? AND l.line_no=?''',(line['doc'],line['line_no'])).fetchone()[0]
    if not 0<=used+amount<=line['quantity_wh']:
        raise ValueError('分摊超过原件行数量')
    from .energy_trade_orders import check
    check(c,line,effect,kind,amount,ctx)
    if kind in ('delivery','green'):
        required='physical' if kind=='delivery' else 'green'
        if effect['resource_kind']!=required:
            raise ValueError('履约证明与合同权益类型不符')
        done=c.execute("SELECT coalesce(sum(delta_wh),0) FROM energy_trade_movement WHERE effect_id=? AND account='fulfilled'",
                       (effect['id'],)).fetchone()[0]
        if not 0<=done+amount<=effect['quantity_wh']:
            raise ValueError('本次履约超出生效分配')
        for account,delta in [('committed',-amount),('fulfilled',amount)]:
            move(c,effect['pool_id'],account,delta,ev,effect=effect['id'],proof=line['id'])
    aid=ident('allocation')
    c.execute('INSERT INTO energy_trade_allocation VALUES(?,?,?,?,?,?)',(aid,line['id'],effect['id'],amount,prior,ev))
    return dict(allocation=aid,remaining_wh=line['quantity_wh']-used-amount)


def component(c,ctx,effect,reference=None):
    row=one(c,"""SELECT e.quantity_wh,p.resource_kind,d.doc_id,d.original_json,r.rev,t.start_us,t.end_us FROM energy_trade_effect e
        JOIN energy_trade_slot t ON t.id=e.slot_id
        JOIN energy_trade_item_line l ON e.line_id=l.id JOIN energy_trade_limit_rev r ON l.limit_rev_id=r.id
        JOIN energy_trade_pool p ON r.pool_id=p.id JOIN energy_trade_doc_rev d ON d.id=r.doc_rev_id
        WHERE e.id=? AND p.scope_id=? AND NOT EXISTS(SELECT 1 FROM energy_trade_effect n WHERE n.prev_id=e.id)""",
        effect,ctx['id'])
    from .energy_trade_pricing import terms_at,month_key
    terms=terms_at(json.loads(row['original_json']),row['start_us'],row['end_us'])
    if not terms:raise ValueError('缺少本次采用绑定的合同计价依据')
    rate=scaled(terms['price'],6,True)
    if row['resource_kind']=='financial':
        src=proof(c,ctx,reference,'meter')
        one(c,'SELECT id FROM energy_trade_effect WHERE id=? AND slot_id=?',effect,src['slot_id'])
        if src['price_micro'] is None:raise ValueError('缺少约定参考价')
        rate-=src['price_micro']
        quantity=row['quantity_wh']
    else:
        quantity=c.execute("""SELECT sum(delta_wh) FROM energy_trade_movement
            WHERE effect_id=? AND account='fulfilled'""",(effect,)).fetchone()[0]
        if quantity is None:raise ValueError('缺少本时段履约依据')
    return dict(kind=row['resource_kind'],revision=row['rev'],quantity_wh=quantity,
                amount_minor=minor_units(quantity*rate) if terms['rounding']=='line_half_up' else None,
                document=row['doc_id'],effect=effect,month=month_key(row['start_us']),raw_amount=quantity*rate,
                rate_micro=rate,rounding=terms['rounding'],currency=terms['currency'])


def minor_units(amount):
    units=(abs(amount)+5_000_000_000)//10_000_000_000
    if units>2**63-1:raise ValueError('金额超过核算范围')
    return -units if amount<0 else units


def reconcile(c,ctx,actor,ev,b):
    if b.get('basis')!='spot_separate_usd_half_up' or b.get('meter_includes_contract') is not True:
        raise ValueError('需明确计量范围、计价分项、币种和舍入方法')
    bill=proof(c,ctx,b['bill'],'bill')
    slot=bill['slot_id']
    def documents(kind):
        value=b[kind]
        ids=value if isinstance(value,list) else [value]
        if not ids or not all(isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):
            raise ValueError('原件不可为空或重复勾选')
        required={x[0] for x in c.execute("""SELECT l.id FROM energy_trade_doc_line l
            JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id JOIN energy_trade_document d ON d.id=r.doc_id
            JOIN energy_trade_doc_status s ON s.doc_rev_id=r.id AND s.state='approved'
            WHERE l.slot_id=? AND d.kind=? AND NOT EXISTS(SELECT 1 FROM energy_trade_doc_rev n
                JOIN energy_trade_doc_status st ON st.doc_rev_id=n.id AND st.state='approved'
                WHERE n.doc_id=d.id AND n.rev>r.rev)""",(slot,kind))}
        if required!=set(ids):
            raise ValueError('请完整勾选本时段的有效申报、成交和计量原件')
        result={}
        for lid in sorted(ids):
            row=proof(c,ctx,lid,kind)
            known=c.execute('SELECT coalesce(sum(quantity_wh),0) FROM energy_trade_allocation WHERE line_id=?',(lid,)).fetchone()[0]
            if known!=row['quantity_wh'] or row['price_micro'] is None or row['currency']!=bill['currency']:
                raise ValueError('核对逐笔分摊、币种与计价依据后再核算')
            result[lid]=row
        return result
    bids,deals,meters=map(documents,('submission','trade','meter'))
    rates={m['price_micro'] for m in meters.values()}
    if len(rates)!=1:
        raise ValueError('计量参考价不一致，须先按适用价格拆分核算')
    links=[]
    for deal in deals.values():
        parent=one(c,"""SELECT p.parent_id AS accepted,u.parent_id AS submission FROM energy_trade_order_parent p
            JOIN energy_trade_order_parent u ON u.line_id=p.parent_id WHERE p.line_id=?""",deal['id'])
        if parent['submission'] not in bids:
            raise ValueError('成交回执与申报原件不一致')
        proof(c,ctx,parent['accepted'],'accepted')
        links.append(dict(**parent,trade=deal['id'],quantity_wh=deal['quantity_wh'],price_micro=deal['price_micro']))
    evidence=[dict(x) for x in c.execute("""SELECT a.id,a.effect_id,a.quantity_wh,a.line_id,d.kind
        FROM energy_trade_allocation a JOIN energy_trade_doc_line l ON a.line_id=l.id
        JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id JOIN energy_trade_document d ON d.id=r.doc_id
        WHERE l.slot_id=? AND d.kind IN ('delivery','trade','meter','submission','accepted','cancel','rejected')
        ORDER BY a.event_id,a.id""",(slot,))]
    physical=[x for x in evidence if x['kind']=='delivery']
    if not physical:
        raise ValueError('缺少独立的实物交付依据')
    delivered=sum(x['quantity_wh'] for x in meters.values())-sum(x['quantity_wh'] for x in physical)
    if delivered<0:
        raise ValueError('合同交付超过计量总电量')
    traded=sum(x['quantity_wh'] for x in links)
    delta=delivered-traded
    amount=sum(x['quantity_wh']*x['price_micro'] for x in links)+delta*next(iter(rates))
    minor=minor_units(amount)
    gap=bill['amount_minor']-minor
    if abs(gap)>2**63-1:raise ValueError('差额超过核算范围')
    cid=ident('calc')
    data=dict(lines={k:b[k] for k in ('submission','trade','meter','bill')},allocations=evidence,
              basis=b['basis'],currency=bill['currency'],spot_wh=delivered,orders=links,
              unfilled_wh=sum(x['quantity_wh'] for x in bids.values())-traded,deviation_wh=delta)
    c.execute('INSERT INTO energy_trade_calc VALUES(?,?,?,?,?,?,?,?)',
              (cid,ctx['id'],bill['slot_id'],bill['id'],minor,gap,encoded(data),ev))
    if gap:
        c.execute("INSERT INTO energy_trade_issue_event VALUES(?,1,'open',?,?,?,?)",
                  (cid,cid,actor,'账单与核算分项存在差额',ev))
    return dict(calc=cid,amount_minor=minor,difference_minor=gap,**data)


def close(c,ctx,actor,ev,b):
    old=one(c,'''SELECT a.*,d.doc_id,l.line_no,i.actor FROM energy_trade_calc a
        JOIN energy_trade_doc_line l ON l.id=a.bill_line JOIN energy_trade_doc_rev d ON d.id=l.doc_rev_id
        JOIN energy_trade_issue_event i ON i.calc_id=a.id WHERE a.id=? AND a.scope_id=? ORDER BY i.rev DESC LIMIT 1''',
        b['calc'],ctx['id'])
    new=one(c,'SELECT * FROM energy_trade_calc WHERE id=? AND scope_id=?',b['corrected'],ctx['id'])
    fixed=proof(c,ctx,new['bill_line'],'bill')
    if old['actor']==actor:
        raise PermissionError('请由另一位复核人确认差异')
    if (old['slot_id']!=new['slot_id'] or old['doc_id']!=fixed['doc'] or old['line_no']!=fixed['line_no']
            or new['difference_minor'] or old['event_id']>=new['event_id']
            or c.execute('SELECT 1 FROM energy_trade_issue_event WHERE calc_id=? AND rev>1',(old['id'],)).fetchone()):
        raise ValueError('须核对同笔账单的有效更正与最新差额')
    c.execute("INSERT INTO energy_trade_issue_event VALUES(?,2,'closed',?,?,?,?)",
              (old['id'],new['id'],actor,reason(b),ev))
    return dict(state='closed')


def payment(c,ctx,actor,ev,b):
    bill=proof(c,ctx,b['bill'],'bill')
    pay=proof(c,ctx,b['payment'],'payment')
    if bill['slot_id']!=pay['slot_id'] or pay['currency']!=bill['currency']:
        raise ValueError('收付必须与账单时段和币种一致')
    amount=scaled(b['amount'],2,True)
    prior=b.get('reversal_of')
    if not amount or amount*pay['amount_minor']<=0 or amount*bill['amount_minor']<=0:
        raise ValueError('收付方向不一致')
    if prior is not None:
        first=one(c,'''SELECT * FROM energy_trade_line_link WHERE id=? AND bill_id=? AND payment_id=?
            AND reversal_of IS NULL''',prior,bill['id'],pay['id'])
        reversed_minor=c.execute('SELECT coalesce(sum(amount_minor),0) FROM energy_trade_line_link WHERE reversal_of=?',(prior,)).fetchone()[0]
        if abs(first['amount_minor']+reversed_minor)<abs(amount):
            raise ValueError('超出可冲回金额')
        amount=-amount
    for col,row in [('payment_id',pay),('bill_id',bill)]:
        used=c.execute(f'''SELECT coalesce(sum(a.amount_minor),0) FROM energy_trade_line_link a
            JOIN energy_trade_doc_line l ON l.id=a.{col} JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id
            WHERE r.doc_id=? AND l.line_no=?''',(row['doc'],row['line_no'])).fetchone()[0]
        if abs(used+amount)>abs(row['amount_minor']) or (used+amount)*row['amount_minor']<0:
            raise ValueError('超过有效收付或账单金额')
    link=ident('link')
    c.execute('INSERT INTO energy_trade_line_link VALUES(?,?,?,?,?,?)',(link,pay['id'],bill['id'],amount,prior,ev))
    return dict(link=link,unpaid_minor=bill['amount_minor']-used-amount)


EXECUTION=dict(opening=opening,allocate=allocate,reconcile=reconcile,close=close,payment=payment)
