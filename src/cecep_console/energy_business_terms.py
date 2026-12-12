"""Freeze selected contract and cleared-position inputs into a business draft."""
from .energy_business_records import _find
from .energy_business_evidence import freeze,points
from .energy_contracts import finite
from decimal import Decimal


def selection(c,p,body,name):
    ids=body.get('contract_ids',[body['contract_id']] if body.get('contract_id') else [])
    commitments=body.get('commitment_ids',[])
    for group in (ids,commitments):
        if not isinstance(group,list) or len(group)>100 or any(not isinstance(x,str) for x in group) or len(set(group))!=len(group):
            raise ValueError('请选择不重复的业务资料版本，每类最多一百项')
    if body.get('contract_id') and ids and body['contract_id']!=ids[0]:raise ValueError('主要合同须与合同列表首项一致')
    contracts=[];positions=[]
    for rid in ids:
        r=_find(c,rid,p['source_id'])
        from .energy_contract_ledger import last,LIFECYCLE,root_id
        if (last(c,LIFECYCLE,root_id(c,r)) or {}).get('state')=='terminated':raise ValueError('合同已终止，不能绑定新的业务草案')
        if r['kind']!='contract' or not r['start']<p['coverage_end'] or not r['end']>p['coverage_start']:raise ValueError('所选合同须覆盖方案时段')
        entry=freeze(c,p,r,name)
        from .energy_contract_pricing import current
        clause=current(c,rid)
        if clause:entry['pricing']=clause
        contracts.append(entry)
    for rid in commitments:
        r=_find(c,rid,p['source_id'])
        if r['kind']!='clearing' or r['values'].get('stage')!='day_ahead':raise ValueError('日前持仓须选择日前出清记录，不能拿计划申报或实时结果代替')
        if not r.get('available_at'):raise ValueError('日前出清记录缺可得时间，不能作为截止前持仓')
        if not r['start']<p['coverage_end'] or not r['end']>p['coverage_start']:raise ValueError('日前持仓与方案覆盖无重叠')
        positions.append(freeze(c,p,r,name))
    starts={}
    for item in positions:
        for r in points(item['record']):
            interval=(r['start'],r['end']);prior=starts.get(interval)
            if prior and (not prior.get('external') or not r.get('external') or prior['external']==r['external']):raise ValueError('同一时段存在多个日前出清版本，请明确唯一有效记录')
            starts[interval]=r
    return contracts,positions


def allocations(row,contracts,start,end):
    selected={x['record']['id']:x['record'] for x in contracts};rows=row.get('contract_allocations')
    if rows is None:return None
    if not isinstance(rows,list) or len(rows)>len(selected):raise ValueError('合同分解须属于已选合同')
    result=[];seen=set()
    for r in rows:
        if not isinstance(r,dict) or set(r)!={'contract_id','quantity'}:raise ValueError('每项合同分解须明确合同与分时电量')
        cid=r['contract_id'];q=finite(r['quantity'])
        if not isinstance(cid,str) or cid not in selected or cid in seen or isinstance(r['quantity'],bool) or q is None or q<0:raise ValueError('合同分解应为不重复合同与非负电量')
        if q>0 and not selected[cid]['start']<=start<end<=selected[cid]['end']:raise ValueError('合同分解超出所选合同有效期')
        seen.add(cid);result.append({'contract_id':cid,'quantity':q})
    return sorted(result,key=lambda r:r['contract_id'])


def position(draft,point):
    matches=[r for item in draft['body'].get('commitments',[]) for r in points(item['record'])
             if r['start']==point['start'] and r['end']==point['end']]
    if len(matches)>1:
        from .energy_execution_lines import aggregate
        currencies={r['values'].get('currency') for r in matches}
        available=[r.get('available_at') for r in matches]
        return {'quantity':aggregate(matches,'clearing','quantity','day_ahead'),'day_price':aggregate(matches,'clearing','price','day_ahead') if currencies=={draft['body']['quote_currency']} else None,
                'record_ids':[r['id'] for r in matches],'commitment_state':'declared_frozen','available_at':max(available) if all(available) else None}
    if not matches:return {'quantity':None,'day_price':None,'record_ids':[],'commitment_state':'missing'}
    r=matches[0];v=r['values']
    return {'quantity':v.get('quantity'),'day_price':v.get('price') if v.get('currency')==draft['body']['quote_currency'] else None,
            'record_ids':[r['id']],'commitment_state':'declared_frozen','available_at':r.get('available_at')}


def attribute_volume(draft,assigned,supply,cleared):
    modes={x['record'].get('contract_details',{}).get('attribute_pricing')
           for x in draft['body'].get('contracts',[])}
    if 'bundled' in modes and len(modes)>1:
        raise ValueError('随电计价与其他属性计价方式须分别核对')
    eligible=min(assigned,max(0.,supply))
    if 'bundled' in modes:
        if cleared is None:raise ValueError('随电属性缺对应受理或出清量')
        return min(eligible,max(0.,cleared))
    return eligible


def separate_attribute(draft):
    """Old research terms had an explicit standalone attribute price."""
    modes={x['record'].get('contract_details',{}).get('attribute_pricing')
           for x in draft['body'].get('contracts',[])}
    if 'included' in modes and len(modes)>1:
        raise ValueError('各合同的绿电属性计价口径不同，请先拆分同口径方案')
    return 'included' not in modes


def contract_difference(draft,row,day_price,rt_price=None):
    """Value a financial spread or replace the RT component of physical delivery."""
    contracts={x['record']['id']:x['record'] for x in draft['body'].get('contracts',[])}
    if not contracts and draft.get('contract'):contracts={draft['contract']['id']:draft['contract']}
    if not contracts:return {'amount':0.,'parts':[],'missing':[]}
    allocated=row.get('contract_allocations')
    if allocated is None and len(contracts)==1:allocated=[{'contract_id':next(iter(contracts)),'quantity':row.get('contract_quantity')}]
    if allocated is None or {x['contract_id'] for x in allocated}!=set(contracts):return {'amount':None,'parts':[],'missing':['逐合同分时电量（无覆盖也须明确零值）']}
    parts=[];missing=[]
    for allocation in allocated:
        r=contracts[allocation['contract_id']];details=r.get('contract_details',{});q=allocation['quantity']
        from .energy_contract_pricing import resolve
        clause=next((x.get('pricing') for x in draft['body'].get('contracts',[]) if x['record']['id']==r['id']),None)
        price,issue=resolve(r,clause,day_price,rt_price,draft['body']['quote_currency'])
        basis=day_price
        if r.get('annex'):
            item=r['annex']
            from .energy_delivery_contract import for_period
            point=next(z for z in item['curve'] if z['start']==row['start']) if q else None
            if point and 'price' in point:
                end=row.get('delivery_end')
                if not end:raise ValueError('合同核算缺时段结束时间')
                price=for_period(r,row['start'],end)['price']
                issue=None
            if item['mode']=='physical':basis=rt_price
        if q==0 and r.get('annex'):amount=0.
        elif issue or q is None or price is None or basis is None:
            missing.append((details.get('name') or r['object_name'])+'：'+(issue or '缺分时电量或日前价格依据'))
            amount=None
        else:amount=float(Decimal(str(q))*(Decimal(str(price))-Decimal(str(basis))))
        parts.append({'record_id':r['id'],'quantity':q,'price':price,'difference':amount,'reference_price':basis,'pricing_version':clause['revision'] if clause else None,'pricing_hash':clause['content_hash'] if clause else None})
    return {'amount':sum(x['difference'] for x in parts) if not missing else None,'parts':parts,'missing':missing}
