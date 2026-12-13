"""Versioned research ledger over exact saved plan and execution intervals.

The program is deterministic. It neither supplies missing fees nor certifies a
market rule. Expected, observed research and original bill amounts stay apart.
"""
from datetime import datetime
import json
import math
from decimal import Decimal

from .energy_store import action, command_result, digest, ident, now, opened, remember, source
from .energy_contracts import instant

KIND = 'business_calculation_v1'
PROGRAM = 'two_settlement_scoped_terms_v6'
FORMULA = 'Q×D + (A−Q)×R + Σ Cᵢ×(Kᵢ−D) + G×P_G − 明确费用分项'


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def ledger(q, actual, day_price, rt_price, *, contract_q=None, contract_price=None,
           contract_applies=False, fee_per_mwh=None, fixed_fee=None):
    """No tolerance band, penalty percentage or fee is implicitly selected."""
    required={'日前电量依据':q,'目标电量':actual,'日前价格依据':day_price,'实时价格':rt_price}
    missing=[name for name,value in required.items() if number(value) is None]
    if missing:
        return {'state':'missing','missing':missing,'day_ahead':None,'real_time_difference':None,
                'contract_difference':None,'gross':None,'cost':actual*fee_per_mwh+fixed_fee if all(number(x) is not None for x in (actual,fee_per_mwh,fixed_fee)) else None,'net_reference':None}
    dec=lambda v:Decimal(str(v))
    day=float(dec(q)*dec(day_price))
    rt=float((dec(actual)-dec(q))*dec(rt_price))
    contract=0. if not contract_applies else float(dec(contract_q)*(dec(contract_price)-dec(day_price))) if number(contract_q) is not None and number(contract_price) is not None else None
    if contract is None:missing.append('合同分时电量或固定价格')
    gross=float(dec(day)+dec(rt)+dec(contract)) if contract is not None else None
    cost=float(dec(actual)*dec(fee_per_mwh)+dec(fixed_fee)) if number(fee_per_mwh) is not None and number(fixed_fee) is not None else None
    return {'state':'partial' if missing or cost is None else 'calculated','missing':missing+(['完整费用假设'] if cost is None else []),
            'day_ahead':day,'real_time_difference':rt,'contract_difference':contract,'gross':gross,
            'cost':cost,'net_reference':gross-cost if gross is not None and cost is not None else None}


def saved(c,pid,event_max=None):
    boundary=event_max if event_max is not None else c.execute('SELECT coalesce(max(id),0) FROM energy_action').fetchone()[0]
    return [{**json.loads(r['detail']),'event_id':r['id']} for r in c.execute(
        'SELECT id,detail FROM energy_action WHERE kind=? AND object_id=? AND id<=? ORDER BY id DESC', (KIND,pid,boundary))]


def _observations(c,p,observed,point):
    if point['end']>observed:return None
    row=c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at=? AND end_at=?',
                  (p['source_id'],point['start'],point['end'])).fetchone()
    if not row:return None
    if p.get('simulation'):
        from .energy_simulation import get_session
        from .energy_simulation_time import disclose
        values=disclose(dict(row),observed,get_session(c,p['simulation']['id'])['policy'])['values']
    elif p['mode']=='strict':
        raise ValueError('严格经营核算须使用已核验的执行原件；原型历史发布时间尚未证实')
    else:values=json.loads(row['values_json'])
    from .energy_observations import observation_values
    values=observation_values(source(c,p['source_id'])['metadata'],values)['values']
    return {'power':number(values.get('solar_actual_mw')),'day_price':number(values.get('dam_lmp')),
            'rt_price':number(values.get('rt_lmp')),'source_interval_id':row['id']}


def calculate(c,p,state,body):
    from .energy_amount_policy import policy as amount_policy,amounts,bill_groups
    rounding=amount_policy(body.get('rounding'))
    draft=state['draft']
    if not draft or draft['id']!=body.get('business_draft_id'):raise ValueError('请先保存并固定本版合同与申报草案')
    if c is not None:
        from .energy_business_rules import issues
        problems=issues(c,draft)
        if problems:raise ValueError('、'.join(problems))
    if body.get('phase')!='execution' and draft['body']['average_power_assumption'] is not True:raise ValueError('请明确区间平均功率假设；不把功率直接当电量')
    phase=body.get('phase')
    currency=draft['body']['quote_currency']
    if currency not in ('USD','CNY') or phase!='execution' and currency!='USD':raise ValueError('预测及公开实绩采用原来源美元口径；执行原件可按同币种核对，不能自动换汇')
    intent=body.get('intent','current')
    if intent not in ('current','candidate'):raise ValueError('请选择本版核算或独立比较候选')
    if phase not in ('expected','observed','execution'):raise ValueError('请选择方案预估、已揭示研究核对或执行原件核对')
    observed=instant(body['observed_until']) if phase!='expected' and body.get('observed_until') else None
    if phase!='expected' and not observed:raise ValueError('请固定本次观察截止')
    if p.get('simulation') and observed and observed>p['simulation']['current_business_time']:raise ValueError('观察截止不能超过本轮已揭示时刻')
    if phase=='execution' and not p['archive']:raise ValueError('请先确认采用本版方案，再核对执行原件')
    fee=body.get('fee_per_mwh');fixed=body.get('fixed_fee')
    for v in (fee,fixed):
        if v is not None and (number(v) is None or v<0):raise ValueError('费用须为空或明确非负数值；明确零值可以保留')
    if (fee is None)!=(fixed is None):raise ValueError('计算费用时请同时明确单位费用和固定费用；否则两项留空只算毛额')
    from .energy_business_costs import fees,allocate
    fee_items=fees(body,currency)
    if fee_items is None and fee is not None:
        allocation=body.get('fixed_fee_allocation')
        if fixed and allocation not in ('by_energy','equal_intervals'):raise ValueError('请明确固定费用按电量或按所选区间分配')
        fee_items=[{'name':'单位费用','basis':'per_mwh','rate':fee,'allocation':'by_energy','currency':currency,'evidence':body.get('reason','明确费用假设')},
                   {'name':'固定费用','basis':'fixed','rate':fixed,'allocation':allocation or 'equal_intervals','currency':currency,'evidence':body.get('reason','明确费用假设')}]
    from .energy_business_terms import position,contract_difference
    applies=bool(draft['body'].get('contracts') or draft.get('contract'))
    planned={r['start']:r for r in draft['body']['rows']}
    if c is not None:
        from .energy_business_scope import starts_for
        starts,scope_kind,scope_hash=starts_for(c,p,draft,phase)
    else:starts,scope_kind,scope_hash=list(planned),'draft',digest(list(planned))
    if phase=='execution' or phase=='observed' and p['archive']:
        from .energy_plan_business import reconcile,_adopted_starts
        maximum=c.execute('SELECT coalesce(max(id),0) FROM energy_action').fetchone()[0]
        starts=_adopted_starts(c,p,maximum)
        if phase=='execution':
            from .energy_business_evidence import eligible_execution
            eligible_execution(c,state['executions'],observed,p['mode'],maximum,require_all=True)
        executions={r['start']:r for r in reconcile(p,draft,state['executions'],observed,starts)} if phase=='execution' else {}
    else:executions={}
    if phase=='expected' or (phase=='observed' and p['purpose']=='intraday'):
        from .energy_business_basis import require
        require(p,draft,starts)
    option=draft['body'].get('optimization') or {}
    frozen=option.get('center_rows') if option.get('pricing_version')==2 and p['purpose']=='day_ahead' and phase!='execution' else None
    if frozen:
        starts=[s for s in starts if s in frozen]
        if not starts:raise ValueError('本次范围没有已冻结的寻优时段')
        scope_hash=digest([scope_hash,starts,option['search_hash']])
        scope_kind='optimized_'+scope_kind
        if fee_items is None:
            fee_items=option['fee_items']
        if any(x['basis']=='fixed' and x['rate'] and x.get('inclusion','deduct')=='deduct' for x in fee_items) and (set(starts)!=set(frozen)
                or observed and any(x['end']>observed for x in p['points'] if x['start'] in starts)):
            raise ValueError('观察范围已变化，不能重复分摊候选整期固定费用')
    rows=[]
    for point in p['points']:
        if point['start'] not in starts or phase!='expected' and point['end']>observed:continue
        plan=planned.get(point['start'],{})
        hours=(datetime.fromisoformat(point['end'])-datetime.fromisoformat(point['start'])).total_seconds()/3600
        inputs={'quantity':plan.get('quantity'),'contract_quantity':plan.get('contract_quantity'),
                'day_price':point.get('baseline_price'),'rt_price':point.get('pre_declaration_price_reference') if p['purpose']=='day_ahead' else point.get('price') if point.get('updated_price') is not None or point.get('manual',{}).get('price') else None,
                'target_quantity':point['pv']*hours if number(point.get('pv')) is not None else None,
                'origin':'selected_plan_forecasts','record_ids':[]}
        if p['purpose']=='intraday':
            inputs.update(position(draft,point),origin='frozen_day_ahead_position_and_intraday_forecast')
        if phase=='observed':
            data=_observations(c,p,observed,point)
            if data:
                inputs.update(raw_power=data['power'],target_quantity=data['power']*hours if data['power'] is not None and data['power']>=0 else None,
                              rt_price=data['rt_price'],origin='disclosed_public_research',source_interval_id=data['source_interval_id'])
                if p['purpose']=='day_ahead':inputs['day_price']=data['day_price']
                elif number(inputs['day_price']) is not None and number(data['day_price']) is not None and not math.isclose(inputs['day_price'],data['day_price'],abs_tol=1e-8,rel_tol=0):
                    raise ValueError('已揭示日前价与固定持仓价格不一致，请核对同点原件')
            else:inputs.update(target_quantity=None,rt_price=None,origin='missing_observation')
        elif phase=='execution':
            data=executions.get(point['start'],{})
            currency_ok=data.get('day_ahead_currency')==currency and data.get('real_time_currency')==currency
            inputs.update(quantity=data.get('day_ahead_cleared_quantity'),target_quantity=data.get('metered_quantity'),
                          day_price=data.get('day_ahead_cleared_price') if currency_ok else None,
                          rt_price=data.get('real_time_cleared_price') if currency_ok else None,origin='linked_execution_declarations',record_ids=data.get('record_ids',[]))
        penalty=None
        if frozen:
            from .energy_dispatch_search import filled
            from .energy_strategy import deviation_cost
            center=frozen[point['start']]
            if phase=='expected':
                inputs.update(target_quantity=center['target'],day_price=center['day'],rt_price=center['rt'])
            inputs.update(offered_quantity=center['quantity'],segments=center['segments'],fill_assumption=option['fill_assumption'])
            inputs['quantity']=filled(center['segments'],inputs['day_price'],option['fill_assumption']) if inputs['day_price'] is not None else None
        terms=contract_difference(draft,{**plan,'delivery_end':point['end']},inputs['day_price'],inputs['rt_price'])
        inputs['contract_parts']=terms['parts']
        if any(x['record'].get('annex') for x in draft['body'].get('contracts',[])):
            from .energy_delivery_contract import boundary
            inputs['physical_delivery']=boundary(draft['body'],plan,point)['reserved']
        inputs['record_ids']=sorted(set(inputs['record_ids']+[x['record_id'] for x in terms['parts']]))
        output=ledger(inputs['quantity'],inputs['target_quantity'],inputs['day_price'],inputs['rt_price'],fee_per_mwh=fee,fixed_fee=None if fixed is None else 0.)
        if frozen and all(inputs[k] is not None for k in ('quantity','target_quantity','day_price','rt_price')):
            penalty=deviation_cost(inputs['quantity'],max(0.,inputs['target_quantity']-inputs.get('physical_delivery',0.)),
                                   inputs['day_price'],inputs['rt_price'],option['deviation_terms'])
        output['deviation_cost']=penalty
        output['contract_difference']=terms['amount'];output['missing']+=terms['missing']
        if inputs.get('raw_power') is not None and inputs['raw_power']<0:
            output['missing'].append('原始功率为负，不能当作零上网电量')
        exposure=None
        if all(number(inputs[k]) is not None for k in ('target_quantity','quantity','day_price','rt_price')):
            delta=Decimal(str(inputs['target_quantity']))-Decimal(str(inputs['quantity']))-Decimal(str(inputs.get('physical_delivery',0)))
            spread=Decimal(str(inputs['rt_price']))-Decimal(str(inputs['day_price']))
            exposure={'quantity':float(delta),'spread':float(spread),'amount':float(delta*spread)}
        output['deviation_exposure']=exposure
        if output['gross'] is not None:output['gross']=output['gross']+terms['amount'] if terms['amount'] is not None else None
        from .energy_business_profiles import component
        profile=component(draft['body'],'green');green=profile.get('values',{}) if profile else None
        output['green_attribute']=0. if green is None else None
        output['green_applicability']='not_selected' if green is None else 'applies'
        if green is not None:
            quantity=next((r['quantity'] for r in green.get('green_rows',[]) if r['start']==point['start']),None);price=green.get('attribute_price')
            from .energy_business_terms import attribute_volume
            if (frozen or phase=='execution') and quantity is not None and inputs['target_quantity'] is not None and inputs['quantity'] is not None:
                inputs['attribute_planned']=quantity
                quantity=attribute_volume(draft,quantity,inputs['target_quantity'],inputs['quantity'])
                inputs['attribute_shortfall']=inputs['attribute_planned']-quantity
            if number(quantity) is not None and number(price) is not None and inputs['target_quantity'] is not None and quantity<=max(0.,inputs['target_quantity'])+1e-8:output['green_attribute']=quantity*price
            else:output['missing'].append('属性分时量、价格或同点目标电量支持不足')
            from .energy_business_terms import separate_attribute
            if not separate_attribute(draft):
                output['green_applicability']='included_in_contract'
                output['green_attribute']=0.
            inputs['green_attribute']={'quantity':quantity,'price':price,'batch':green.get('attribute_batch'),'rights_owner':green.get('rights_owner')}
            output['gross']=output['gross']+output['green_attribute'] if output['gross'] is not None and output['green_attribute'] is not None else None
        output['net_reference']=output['gross']-output['cost'] if output['gross'] is not None and output['cost'] is not None else None
        if output['missing']:output['state']='partial' if output['gross'] is not None else 'missing'
        comparisons=[]
        for key,label,power in ([] if p['purpose']=='intraday' else [('day_ahead','日前出力参考',point.get('baseline_pv')),('adopted','本版采用参考',point.get('pv'))]):
            candidate=ledger(power*hours if number(power) is not None else None,inputs['target_quantity'],inputs['day_price'],inputs['rt_price'],
                             contract_applies=False)
            comparisons.append({'key':key,'name':label,'gross':candidate['gross']+terms['amount']+output['green_attribute'] if candidate['gross'] is not None and terms['amount'] is not None and output['green_attribute'] is not None else None})
        bill=executions.get(point['start'],{})
        bill_qualified=phase=='execution' and bill.get('bill_currency')==currency and bill.get('bill_basis')=='gross' and output['gross'] is not None
        rows.append({'start':point['start'],'end':point['end'],'inputs':inputs,'outputs':output,'comparisons':comparisons,
                     'bill_comparison':{'amount':bill.get('original_bill_amount'),'basis':bill.get('bill_basis'),
                        'difference':bill['original_bill_amount']-output['gross'] if bill_qualified and bill.get('original_bill_amount') is not None else None,
                        'qualification':'研究毛额与声明毛额同口径核对' if bill_qualified else '缺同币种同口径原件；净额须先明确费用归属，未比较'}})
    valid=[r for r in rows if r['outputs']['gross'] is not None]
    quantities=[r['inputs']['target_quantity'] for r in rows]
    if phase=='execution' and any(x is not None and x<0 for x in quantities):
        if any(x['basis']=='per_mwh' and x['rate'] or x['basis']=='fixed' and x['allocation']=='by_energy' and x['rate'] for x in fee_items or []):
            raise ValueError('含反向计量时须先按购售方向拆分费用，不能自动抵扣')
        quantities=[abs(x) if x is not None else None for x in quantities]
    costs=allocate(fee_items,quantities)
    for row,cost in zip(rows,costs):
        if cost is not None:cost+=row['outputs']['deviation_cost'] or 0.
        row['outputs']['cost']=cost;row['outputs']['net_reference']=row['outputs']['gross']-cost if row['outputs']['gross'] is not None and cost is not None else None
        row['outputs']['missing']=[x for x in row['outputs']['missing'] if x!='完整费用假设']+(['完整费用假设或固定费分配依据'] if cost is None else [])
        row['outputs']['state']='missing' if row['outputs']['gross'] is None else 'partial' if row['outputs']['missing'] else 'calculated'
        bill=row['bill_comparison'];data=executions.get(row['start'],{})
        target=row['outputs']['gross'] if bill['basis']=='gross' else row['outputs']['net_reference'] if bill['basis']=='net' else None
        qualified=data.get('bill_currency')==currency and target is not None and bill['amount'] is not None
        bill.update(difference=bill['amount']-target if qualified else None,qualification='同币种同口径研究核对' if qualified else '缺同币种同口径原件或完整费用依据，未比较')
    rounded=amounts(rows,rounding)
    rounded_bills=bill_groups(rows,rounded,executions,currency) if phase=='execution' else []
    gross=float(sum((Decimal(str(r['outputs']['gross'])) for r in valid),Decimal(0))) if valid else None
    complete=bool(rows) and len(valid)==len(rows)
    cost=math.fsum(r['outputs']['cost'] for r in rows) if rows and all(v is not None for v in costs) else None
    matched=[r for r in valid if len(r['comparisons'])==2 and all(x['gross'] is not None for x in r['comparisons'])]
    totals={'gross':gross,'cost':cost,'net_reference':gross-cost if complete and gross is not None and cost is not None else None,
            'covered':len(valid),'expected':len(rows),'complete':complete,
            'comparison_count':len(matched),'comparisons':[{'name':label,'gross':sum(r['comparisons'][i]['gross'] for r in matched) if matched else None}
                  for i,label in enumerate(('日前出力参考','本版采用参考'))]}
    formula=FORMULA
    if any(x['record'].get('annex',{}).get('mode')=='physical' for x in draft['body'].get('contracts',[])):
        formula='日前收入 + 实时差量 + 差价合同量×(合同价−日前价) + 另计实物量×(合同价−实时价) + 环境属性 − 明确费用'
    if frozen:formula+='。按冻结的分段报价与受理假设计量，偏差费用按原条款另扣'
    return {'program':PROGRAM,'formula':formula,'phase':phase,'intent':intent,'observed_until':observed,'rows':rows,'totals':totals,
            'scope':{'kind':scope_kind,'hash':scope_hash,'starts':[r['start'] for r in rows]},
            'parameters':{'rounding':rounding,'pricing':{k:option[k] for k in ('pricing_version','fill_assumption','deviation_terms','search_hash')} if frozen else None,'rule_receipts':[{'receipt_id':r['receipt_id'],'hash':r['hash']} for r in draft['body'].get('rule_receipts',[])],'average_power_assumption':draft['body']['average_power_assumption'],'fee_per_mwh':fee,'fixed_fee':fixed,'fee_items':fee_items,'contract_applies':applies,
                          'position_basis':'frozen_clearing' if p['purpose']=='intraday' else 'proposed_quantity',
                          'comparison_basis':'日内固定日前持仓，不以改变预测功率虚构交易收益差异' if p['purpose']=='intraday' else '同目标实际或预测量下的不同申报量研究假设'},
            'plan_id':p['id'],'plan_version':p['version'],'business_draft_id':draft['id'],'business_hash':draft['content_hash'],
            'source_id':p['source_id'],'source_hash':source(c,p['source_id'])['content_hash'],'currency':currency,
            'execution_record_hash':digest(state['executions']) if phase=='execution' else None,
            'research_only':True,'formal_net':None,'qualification':'当前原型研究公式；权益、适用市场规则和原件核验未齐，不是正式净收益',
            'rounded_amounts':rounded,'rounded_bill_comparisons':rounded_bills,'input_record_ids':sorted({rid for r in rows for rid in r['inputs']['record_ids']})}


def execute(path,pid,body,actor,key):
    allowed={'business_draft_id','phase','intent','observed_until','fee_per_mwh','fixed_fee','fixed_fee_allocation','fee_items','reason','program','rounding'}
    if not isinstance(body,dict) or set(body)-allowed or body.get('program')!=PROGRAM:raise ValueError('请明确选用已登记的研究核算程序')
    why=body.get('reason')
    if not isinstance(why,str) or not 3<=len(why.strip())<=1200:raise ValueError('请说明本次计算假设和用途')
    payload={'operation':KIND,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        from .energy_plan_business import current,_plan
        p=_plan(c,pid);state=current(c,pid)
        result=calculate(c,p,state,body)
        receipt={'id':ident('calculation'),'created_at':now(),'reason':why.strip(),**result}
        receipt['input_hash']=digest({k:receipt[k] for k in ('program','phase','observed_until','parameters','rows','business_hash','source_hash')})
        receipt['content_hash']=digest(receipt)
        action(c,actor,KIND,pid,receipt)
        remember(c,key,actor,payload,receipt)
        return receipt
