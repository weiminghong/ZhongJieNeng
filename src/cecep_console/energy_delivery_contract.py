"""Terms copied from a selected contract. No inferred prices or rights."""
from datetime import datetime, timedelta
from decimal import Decimal
import math

from .energy_contracts import instant

PARTIES=('buyer','seller','grid','account','trading_unit','meter','node','confirmation','clause')
LIMITS=('bid_floor','bid_cap')
MODES={'financial':'差价合约','physical':'实物交付另计'}
EPS=1e-8


def nonnegative(x):
    if type(x) not in (int,float) or not math.isfinite(x) or x<0:
        raise ValueError('请填写明确非负数量，零值请写零')
    return x


def validate(body,start,end,values,details):
    annex=body.get('annex')
    if annex is None:return None
    if body['kind']!='contract' or not isinstance(annex,dict) or set(annex)-set(PARTIES+LIMITS+('mode','curve')):
        raise ValueError('交付附件只能用于对应合同')
    if annex.get('mode') not in MODES or not body.get('available_at'):
        raise ValueError('请按原件明确交付方式与可得时间')
    if not details or any(not details.get(k) for k in ('number','name','counterparty','price_mode')) or details.get('price_mode') not in ('indexed','fixed'):
        raise ValueError('交付附件须绑定合同名称、编号、对手方与计价方式')
    if any(not isinstance(annex.get(k),str) or not 1<=len(annex[k].strip())<=180 for k in PARTIES):
        raise ValueError('请补齐三方、户号、交易单元、计量点、交割点、确认单与条款位置')
    clean={k:annex[k].strip() for k in PARTIES}
    clean['mode']=annex['mode']
    if clean['buyer']==clean['seller']:raise ValueError('购售双方不能相同')
    for k in LIMITS:
        if annex.get(k) is not None:
            x=annex[k]
            if type(x) not in (float,int) or not math.isfinite(x):raise ValueError('报价边界须为有限数值')
            clean[k]=x
    if all(k in clean for k in LIMITS) and clean['bid_floor']>clean['bid_cap']:
        raise ValueError('合同报价下限高于上限')
    rows=annex.get('curve')
    if not isinstance(rows,list) or not 1<=len(rows)<=36000:raise ValueError('请导入完整合同分时曲线')
    cursor=start
    schedule=[]
    if values.get('currency') not in ('CNY','USD'):raise ValueError('交付附件须明确币种')
    for row in rows:
        if not isinstance(row,dict) or set(row) not in ({'start','end','quantity'},{'start','end','quantity','price'}):
            raise ValueError('分时曲线需要起止时间、电量及可选的分时电价')
        a,b=instant(row['start']),instant(row['end'])
        if cursor!=a or datetime.fromisoformat(b)-datetime.fromisoformat(a) not in (timedelta(minutes=15),timedelta(minutes=30),timedelta(hours=1)):
            raise ValueError('曲线须按刻钟、半小时或小时连续排列，不能重复或缺段')
        v={'start':a,'end':b,'quantity':nonnegative(row['quantity'])}
        if 'price' in row:
            if type(row['price']) not in (int,float) or not math.isfinite(row['price']):raise ValueError('分时电价必须是有效数值')
            v['price']=row['price']
        cursor=b
        schedule.append(v)
    if any('price' in r for r in schedule) and (not all('price' in r for r in schedule) or details['price_mode']!='fixed'):
        raise ValueError('分时固定价必须覆盖整条曲线，不能与指数计价混用')
    total=nonnegative(values.get('quantity'))/(1000 if details.get('quantity_unit')=='kWh' else 1)
    if cursor!=end or not math.isclose(math.fsum(r['quantity'] for r in schedule),total,rel_tol=0,abs_tol=EPS):
        raise ValueError('分时电量或覆盖期与合同原件不一致，曲线电量统一用 MWh')
    if details['price_mode']=='fixed' and 'price' not in schedule[0] and values.get('price') is None:
        raise ValueError('固定价须明确合同单价或导入完整分时价格')
    if clean['buyer']!=details['counterparty']:raise ValueError('购电方须和原件对手方一致')
    clean['curve']=schedule
    return clean


def for_period(record,start,end):
    """Exact aggregation only. A half-hour cannot be allocated to quarters."""
    from bisect import bisect_left
    rows=record['annex']['curve']
    if end<=record['start'] or start>=record['end']:return {'quantity':0.}
    i=bisect_left(rows,start,key=lambda x:x['start'])
    selected=[]
    while i<len(rows) and rows[i]['start']<end:
        selected.append(rows[i])
        i+=1
    if not selected or selected[0]['start']!=start or selected[-1]['end']!=end:
        raise ValueError('合同曲线与方案时段不对齐，请提供原生分解依据')
    q=math.fsum(r['quantity'] for r in selected)
    out={'quantity':q}
    if q and 'price' in selected[0]:
        out['price']=float(sum(Decimal(str(r['quantity']))*Decimal(str(r['price'])) for r in selected)/Decimal(str(q)))
    return out


def bind(p,contracts,row,start,end,currency):
    if not any(x['record'].get('annex') for x in contracts):return row
    supplied=row.get('contract_allocations') or []
    if not isinstance(supplied,list) or any(not isinstance(i,dict) for i in supplied):raise ValueError('合同分解格式不正确')
    split=list(supplied)
    for entry in contracts:
        r=entry['record']
        if not r.get('annex'):continue
        if currency!=r['values']['currency']:raise ValueError('合同曲线与报价币种不一致')
        q=for_period(r,start,end)['quantity']
        prior=next((v for v in supplied if v.get('contract_id')==r['id']),None)
        if prior is not None:
            if abs(nonnegative(prior.get('quantity'))-q)>EPS:raise ValueError('人工电量与原件曲线不同，请先补正原件')
        else:split.append({'contract_id':r['id'],'quantity':q})
    return {**row,'contract_allocations':split}


def boundary(body,row,point):
    from .energy_business_profiles import component,common_values
    from .energy_capacity import values_at
    gen=values_at(component(body,'generation').get('values',{}),point['start'])
    quote=component(body,'quotation').get('values',{})
    mapping={**body.get('object_mapping',{}).get('values',{}),**common_values(body)}
    limits=[row.get('entitled_quantity')]
    hours=(datetime.fromisoformat(point['end'])-datetime.fromisoformat(point['start'])).total_seconds()/3600
    limits.extend(gen[k]*hours for k in ('dispatch_limit','available_capacity') if k in gen)
    floors=[quote['quote_floor']] if 'quote_floor' in quote else []
    caps=[quote['quote_cap']] if 'quote_cap' in quote else []
    reserve=0.
    items=[]
    for x in body.get('contracts',[]):
        r=x['record']
        a=r.get('annex')
        if not a:continue
        if not r['start']<point['end'] or r['end']<=point['start']:continue
        if any(mapping.get(k) and mapping[k]!=a[v] for k,v in [('legal_entity','seller'),('trading_unit','trading_unit'),('market_node','node'),('metering_point','meter')]):
            raise ValueError('运行日主体、单元或交割计量点与合同不符')
        piece=for_period(r,point['start'],point['end'])
        if a['mode']=='physical':reserve+=piece['quantity']
        if a.get('bid_floor') is not None:floors.append(a['bid_floor'])
        if a.get('bid_cap') is not None:caps.append(a['bid_cap'])
        items.append({'name':r['contract_details']['name'],'mode':MODES[a['mode']],**piece})
    available=min((x for x in limits if x is not None),default=None)
    return dict(start=point['start'],items=items,reserved=reserve,available=available,
                cap=max(available-reserve,0) if available is not None else None,
                floor=max(floors) if floors else None,ceiling=min(caps) if caps else None)


def limits(p,d):
    if not d:return []
    points={r['start']:r for r in p['points']}
    return [boundary(d['body'],r,points[r['start']]) for r in d['body']['rows']]


def validate_offers(p,d,*,adopting=False):
    rows={r['start']:r for r in d['body']['rows']}
    curves={r['start']:r['segments'] for r in d['body'].get('quote_curves',[]) if not d['body'].get('quote_curve_stale')}
    for bound in limits(p,d):
        row=rows[bound['start']]
        if adopting and bound['items'] and (row.get('quantity') is None or (row.get('price') is None and not curves.get(row['start']))):
            raise ValueError('仍缺合同覆盖时段的报量或报价')
        if bound['available'] is None:
            if adopting and bound['items']:raise ValueError('关联合同后请明确各时段可售权益')
        elif bound['reserved']>bound['available']+EPS or (row.get('quantity') is not None and row['quantity']>bound['cap']+EPS):
            raise ValueError(row['start'][11:16]+' 报量超出扣除实物交付后的可用电量')
        floor,cap=bound['floor'],bound['ceiling']
        if floor is not None and cap is not None and floor>cap:raise ValueError('多份合同的报价范围没有交集')
        for v in [row.get('price')]+[x['price'] for x in curves.get(row['start'],[])]:
            if v is not None and ((floor is not None and v<floor) or (cap is not None and v>cap)):
                raise ValueError(row['start'][11:16]+' 报价超出允许区间')
