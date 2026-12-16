"""Reconstruct signed facts from an immutable plan and exact allocation lines."""

from .energy_trade_scope import micros,one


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
