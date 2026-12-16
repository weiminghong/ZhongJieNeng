"""Explicit quantity steps and parent-child conservation of order receipts."""
import json
from .energy_trade_scope import scaled,one


def offer(entry,limit):
    if 'offer' not in entry:
        return None
    if limit['resource_kind']!='physical':
        raise ValueError('报量报价须绑定实物安排')
    raw=entry['offer']
    if not isinstance(raw,dict) or raw.get('currency')!='USD' or not isinstance(raw.get('bands'),list):
        raise ValueError('须核实申报币种和报价阶梯')
    qty=scaled(raw['quantity_mwh'])
    bands=[]
    for row in raw['bands']:
        volume=scaled(row['quantity_mwh'])
        price=scaled(row['price'],6,True)
        if volume<=0 or bands and price<bands[-1][1]:
            raise ValueError('阶梯须按非递减价格逐段填写正电量')
        bands.append([volume,price])
    if sum(x[0] for x in bands)!=qty:
        raise ValueError('阶梯合计与申报电量不一致')
    return dict(quantity_wh=qty,bands=bands)


def link(c,ctx,kind,line,lid):
    parent={'accepted':'submission','rejected':'submission','trade':'accepted','cancel':'accepted'}.get(kind)
    if not parent:
        return
    from .energy_trade_execution import proof
    row=proof(c,ctx,line.get('parent'),parent)
    if row['slot_id']!=line['slot']:
        raise ValueError('订单回执必须属于同一时段')
    c.execute('INSERT INTO energy_trade_order_parent VALUES(?,?)',(lid,row['id']))


def check(c,line,effect,kind,amount,ctx):
    if kind not in ('submission','accepted','rejected','trade','cancel'):
        return
    if effect['resource_kind']!='physical':
        raise ValueError('申报只能关联实物安排')
    if amount>0:
        if kind=='submission':
            start=one(c,'SELECT start_us FROM energy_trade_slot WHERE id=?',line['slot_id'])['start_us']
            if ctx['clock_us']>=start:
                raise ValueError('该时段已锁定，不能新增申报')
            raw=one(c,'SELECT * FROM energy_trade_offer WHERE line_id=?',effect['line_id'])
            total=c.execute("""SELECT coalesce(sum(a.quantity_wh),0) FROM energy_trade_allocation a
                JOIN energy_trade_doc_line l ON l.id=a.line_id JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id
                JOIN energy_trade_document d ON d.id=r.doc_id
                WHERE a.effect_id=? AND d.kind='submission' AND l.price_micro=?""",
                (effect['id'],line['price_micro'])).fetchone()[0]
            if total+amount>sum(q for q,p in json.loads(raw['bands_json']) if p==line['price_micro']):
                raise ValueError('申报超出采用的量价阶梯')
        else:
            parent=one(c,'SELECT parent_id FROM energy_trade_order_parent WHERE line_id=?',line['id'])['parent_id']
            from .energy_trade_execution import proof
            proof(c,ctx,parent,'submission' if kind in ('accepted','rejected') else 'accepted')
            if remaining(c,parent,effect['id'])<amount:
                raise ValueError('回执超过本笔可用数量，已成交量不可撤销')
    elif remaining(c,line['id'],effect['id'])+amount<0:
        raise ValueError('请先核对下游成交与受理记录')


def remaining(c,line,effect):
    return c.execute("""SELECT coalesce(sum(CASE WHEN a.line_id=? THEN a.quantity_wh ELSE -a.quantity_wh END),0)
        FROM energy_trade_allocation a LEFT JOIN energy_trade_order_parent p ON p.line_id=a.line_id
        WHERE a.effect_id=? AND (a.line_id=? OR p.parent_id=?)""",(line,effect,line,line)).fetchone()[0]
