"""Freeze and compare the exact set of adopted future business intervals."""
from .energy_store import digest

def preview(p,draft,selection='revised_only'):
    from .energy_simulation_effects import adoption_window
    at=(p.get('simulation') or {}).get('current_business_time') or (p['cutoff_at'] if p['purpose']=='intraday' else p['coverage_start'])
    window=adoption_window(p['points'],p['purpose'],at)
    starts=window['eligible_starts'] if selection=='with_retained' else window['starts']
    rows={r['start']:r for r in (draft or {}).get('body',{}).get('rows',[])}
    values=[rows.get(s,{}).get('quantity') for s in starts]
    result={'plan_id':p['id'],'business_hash':(draft or {}).get('content_hash'),'selection':selection,'starts':starts,'count':len(starts),
            'quantity':sum(values) if values and all(v is not None for v in values) else None,
            'excluded_starts':window['excluded_starts'],'allowed':window['allowed'],'reason':window['reason']}
    result['scope_hash']=digest(result)
    return result

def require(p,draft,body):
    selection=body.get('adoption_scope','revised_only' if p['purpose']=='intraday' else 'day_ahead')
    result=preview(p,draft,selection)
    # Legacy workflows already carry the simulation revision guard.
    # New mapped workspaces additionally sign the exact interval/quantity set.
    if body.get('adoption_scope_hash') or (draft or {}).get('body',{}).get('object_mapping'):
        if body.get('adoption_scope_hash')!=result['scope_hash']:raise ValueError('可采用时段或数量已变化，请重新核对本版范围并确认')
    return result

