"""Explicit ledger rounding, with the unrounded research result retained."""
from decimal import Decimal,ROUND_HALF_UP,ROUND_HALF_EVEN
MODES={'half_up':ROUND_HALF_UP,'half_even':ROUND_HALF_EVEN}


def policy(data):
    if data is None:return None
    if not isinstance(data,dict) or set(data)!={'decimals','mode','scope','basis'}:raise ValueError('请明确舍入位数、方式、层级和依据')
    if type(data['decimals']) is not int or not 0<=data['decimals']<=6 or data['mode'] not in MODES or data['scope'] not in ('row','day','period'):
        raise ValueError('舍入位数须为零至六，层级选择分时、按日或整期')
    if not isinstance(data['basis'],str) or not 3<=len(data['basis'].strip())<=1200:raise ValueError('请填写金额舍入依据')
    return {**data,'basis':data['basis'].strip()}


def amounts(rows,spec):
    if spec is None:return None
    quantum=Decimal(1).scaleb(-spec['decimals'])
    def round_value(x):
        value=x.quantize(quantum,rounding=MODES[spec['mode']])
        return value if value else abs(value)
    groups={}
    for row in rows:
        key=row['start'] if spec['scope']=='row' else row['start'][:10] if spec['scope']=='day' else 'period'
        groups.setdefault(key,[]).append(row)
    result=[]
    for key,items in sorted(groups.items()):
        values={}
        for field in ('gross','cost','net_reference'):
            numbers=[x['outputs'].get(field) for x in items]
            values[field]=None if any(x is None for x in numbers) else str(round_value(sum((Decimal(str(x)) for x in numbers),Decimal(0))))
        result.append(dict(group=key,**values,count=len(items)))
    total={}
    for field in ('gross','cost','net_reference'):
        values=[x[field] for x in result]
        total[field]=None if not values or any(x is None for x in values) else str(sum((Decimal(x) for x in values),Decimal(0)))
    return dict(policy=spec,groups=result,totals=total,
                residual=None if total['net_reference'] is None else str(Decimal(total['net_reference'])-sum((Decimal(str(x['outputs']['net_reference'])) for x in rows),Decimal(0))))
