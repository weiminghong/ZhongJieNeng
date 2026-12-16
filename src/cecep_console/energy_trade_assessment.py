"""Reconstruct signed facts from an immutable plan and exact allocation lines."""

import json
from decimal import Decimal, ROUND_HALF_UP
from .energy_trade_scope import micros,one,scaled,balance


def assess(c,plan,group):
    points={micros(p['start']):p for p in plan['points']}
    results=[]
    for row in group:
        point=points[row['start_us']]
        kind=one(c,'SELECT resource_kind FROM energy_trade_pool WHERE id=?',row['pool_id'])['resource_kind']
        previous=0
        if row['prev_id']:
            previous=one(c,'SELECT quantity_wh FROM energy_trade_effect WHERE id=?',row['prev_id'])['quantity_wh']
        offer=row['offer_wh']
        if point.get('pv') is None or point.get('price') is None:
            raise ValueError('本组时段没有完整的量价参考')
        # Power cannot be converted to delivered energy without a separate assumption.
        result=dict(start=point['start'],end=point['end'],run_refs=point.get('run_refs'),
            model_mw=point.get('model_pv'),reference_mw=point['pv'],reference_price=point['price'],
            spread=point.get('spread'),resource=kind,contract_revision=row['limit_rev_id'],
            original_wh=previous,selected_wh=row['quantity_wh'],change_wh=row['quantity_wh']-previous,
            offer_wh=offer,net_amount=None,
            price_origin=point.get('price_anchor',{}).get('kind') if point.get('price_anchor') else None)
        results.append(result)
    return results


def evaluate(c,ctx,plan,rows,owner):
    """Compare the allocation component at identical output, using two frozen price references."""
    facts=assess(c,plan,rows)
    prices={p['start']:p for p in plan['points']}
    schedule=[]
    totals=[Decimal(0),Decimal(0)]
    complete=True
    charges=Decimal(0)
    fees=True
    required={}
    for row,f in zip(rows,facts,strict=True):
        p=prices[f['start']]
        pool=row['pool_id']
        limit=balance(c,ctx['id'],pool)
        required[pool]=required.get(pool,0)+f['change_wh']
        original=one(c,"""SELECT d.original_json FROM energy_trade_limit_rev r
            JOIN energy_trade_doc_rev d ON d.id=r.doc_rev_id WHERE r.id=?""",row['limit_rev_id'])
        contract=json.loads(original['original_json'])
        from .energy_trade_pricing import terms_at
        terms=terms_at(contract,row['start_us'],row['end_us'])
        available=limit['available_wh']
        if contract.get('fixed_schedule') is True and f['change_wh']:
            raise ValueError('固定合同曲线只读，不能通过调整组改变')
        refs=[p.get('model_price'),p.get('price')]
        if f['resource']!='physical' or terms.get('type')!='fixed' or None in refs:
            complete=False
        elif f['change_wh']:
            q=Decimal(f['change_wh']).scaleb(-6)
            for k,ref in enumerate(refs):
                totals[k]+=q*(Decimal(terms['price'])-Decimal(str(ref)))
            if 'allocation_fee_per_mwh' in terms:
                charges+=abs(q)*Decimal(scaled(terms['allocation_fee_per_mwh'])).scaleb(-6)
            else:fees=False
        schedule.append(dict(start=f['start'],end=f['end'],
            generation=dict(mw=f['reference_mw'],energy_mwh=None,reason='未确认区间平均功率'),
            contract=dict(resource=f['resource'],old_wh=f['original_wh'],proposal_wh=f['selected_wh'],available_wh=available),
            quotation=dict(direction='sell',bands=json.loads(row['bands_json']),quantity_wh=f['offer_wh'],
                           fallback='未受理量留待核对，不计成交') if row['bands_json'] else None,
            adjustment=dict(locks_at=f['start'],change_wh=f['change_wh'],alternative_wh=f['original_wh']),
            green=dict(root=contract['number'],quantity_wh=f['selected_wh'],delivery='待交付凭证') if f['resource']=='green' else None,
            risk=dict(owner=owner,deadline=f['start'],spread=f['spread'],change_wh=f['change_wh'],
                      trigger='negative_spread' if f['spread'] is not None and f['spread']<0 else None)))
    def cents(x):return int((x*100).to_integral_value(rounding=ROUND_HALF_UP))
    shortages=[max(0,x-balance(c,ctx['id'],pool)['available_wh']) for pool,x in required.items()]
    allowed=not any(shortages)
    values=[cents(x-charges) for x in totals] if fees and complete else None
    rank=(min(values),sum(values)) if values else None
    keep=not allowed or not rank or rank<=(0,0)
    return dict(schedule=schedule,source_mode=ctx['environment'],intent=plan['analysis']['intent'],
                recommendation='retain' if keep else 'candidate',decision_by='deterministic_tools_only',
                risk=dict(shortages_wh=shortages),comparison=dict(
                assumptions='固定出力，实物合同分配替代等量现货，分别使用模型价和业务参考价',
                exclusions='未含履约偏差、报价受理变化和未登记费用，不计正式净收益',
                gross_minor=[cents(x) for x in totals] if complete else None,
                allocation_fees_minor=cents(charges) if fees and complete else None,
                scenario_minor=values,worst_minor=min(values) if values else None,
                mean_minor=cents(Decimal(sum(values))/200) if values else None,formal_net=None))


def saved(c,gid):
    row=c.execute("SELECT detail FROM energy_action WHERE kind='trade_assessment_v1' AND object_id=? ORDER BY id LIMIT 1",(gid,)).fetchone()
    return json.loads(row[0]) if row else None
