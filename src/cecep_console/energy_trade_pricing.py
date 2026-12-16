"""Immutable effective periods and exact integer settlement by original document."""
from datetime import datetime, timezone, timedelta
from .energy_trade_scope import micros, scaled


def validate(contract):
    terms=contract.get('terms')
    if terms is None:
        return
    if (not isinstance(terms,dict) or terms.get('currency')!='USD'
            or terms.get('rounding') not in ('line_half_up','month_half_up')
            or terms.get('type') not in ('fixed','difference')
            or (terms['type']=='difference')!=(contract.get('resource')=='financial')):
        raise ValueError('请核实分项计价类型、币种和舍入依据')
    if 'allocation_fee_per_mwh' in terms:
        scaled(terms['allocation_fee_per_mwh'])
    if 'periods' not in terms:
        scaled(terms.get('price'),6,True)
        return
    periods=terms['periods']
    if 'price' in terms or not isinstance(periods,list) or not periods:
        raise ValueError('分期计价须逐段列明有效范围和单价')
    cursor=micros(contract['start'])
    for p in periods:
        if not isinstance(p,dict) or set(p)!={'start','end','price'}:
            raise ValueError('每段须包含起止时点和单价')
        if micros(p['start'])!=cursor or micros(p['end'])<=cursor:
            raise ValueError('计价期间须连续，不能重叠或留空')
        scaled(p['price'],6,True)
        cursor=micros(p['end'])
    if cursor!=micros(contract['end']):
        raise ValueError('分期价格未覆盖完整合同期间')


def terms_at(contract,start,end):
    validate(contract)
    if not micros(contract['start'])<=start<end<=micros(contract['end']):
        raise ValueError('交付时段超出合同有效期间')
    terms=contract.get('terms') or {}
    if 'periods' not in terms:
        return terms
    for p in terms['periods']:
        if micros(p['start'])<=start and end<=micros(p['end']):
            return dict(terms,price=p['price'],effective_from=p['start'],effective_until=p['end'])
    raise ValueError('交付时段跨越计价分界，须先取得分段计量')


def month_key(us):
    return (datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(microseconds=us)).strftime('%Y-%m')


def invoice_total(rows,rounding):
    from .energy_trade_execution import minor_units
    if (not rows or rounding not in ('line_half_up','month_half_up')
            or any(x['currency']!='USD' or x['rounding']!=rounding for x in rows)
            or len({(x['document'],x['month']) for x in rows})!=1
            or len({x['effect'] for x in rows})!=len(rows)):
        raise ValueError('须按同合同、同币种、同月、同一舍入依据汇总不重复的有效交付')
    return (minor_units(sum(x['raw_amount'] for x in rows)) if rounding=='month_half_up'
            else sum(minor_units(x['raw_amount']) for x in rows))


def statement(c,ctx,pool,month,refs=None):
    from .energy_trade_execution import component
    refs=refs or {}
    rows=[]
    for x in c.execute("""SELECT e.id,t.start_us,t.end_us FROM energy_trade_effect e
            JOIN energy_trade_slot t ON t.id=e.slot_id JOIN energy_trade_pool p ON p.id=e.pool_id
            WHERE e.pool_id=? AND p.scope_id=? AND e.adoption_id IS NOT NULL AND e.quantity_wh>0
            AND NOT EXISTS(SELECT 1 FROM energy_trade_effect next WHERE next.prev_id=e.id)
            ORDER BY t.start_us""",(pool,ctx['id'])):
        if month_key(x['start_us'])!=month:
            continue
        if x['end_us']>ctx['clock_us']:
            raise ValueError('尚有交付时段未结束')
        rows.append(component(c,ctx,x['id'],refs.get(x['id'])))
    if not rows:
        raise ValueError('本月尚无可计价的采用记录')
    rounding=rows[0]['rounding']
    return dict(month=month,rounding=rounding,rows=rows,amount_minor=invoice_total(rows,rounding),
                currency='USD',formal_net=None,scope='仅本单元已登记的采用时段')
