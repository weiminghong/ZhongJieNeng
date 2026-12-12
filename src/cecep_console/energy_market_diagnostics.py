"""Revealed hourly market and weather observations for monitoring and review."""
import math
from statistics import fmean

SIGNALS = {
    'renewable_gap': ('风光出力与源预报偏差', 'renewable_gap', 'MW'),
    'net_gap': ('净负荷与源预报偏差', 'net_gap', 'MW'),
    'solar_step': ('相邻总辐射变化', 'solar_step', 'W/m²'),
    'cloud_step': ('相邻云量变化', 'cloud_step', '个百分点'),
}
PARTS = ('energy', 'congestion', 'loss')


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def valid_radiation(v):
    total, direct, diffuse = (v.get(k+'_radiation') for k in ('shortwave', 'direct', 'diffuse'))
    if not all(map(finite, (total, direct, diffuse))):
        return None
    # Horizontal components only. The three columns are reported in whole W/m².
    return min(total, direct, diffuse) >= 0 and abs(total-direct-diffuse) <= 1.5


def qualified_values(metadata, values, actuals=None):
    """Keep observed targets, reanalysis and external forecasts in their own roles."""
    if actuals is None:
        from .energy_observations import observation_values
        actuals=observation_values(metadata,values)['values']
    out=dict(actuals)
    allowed={f'{name}_da_forecast_mw':('external_forecast','MW') for name in ('solar','wind','load')}
    allowed.update({name+'_radiation':('reanalysis','W/m²') for name in ('direct','diffuse','shortwave')})
    allowed['cloud_cover']=('reanalysis','%')
    for key,spec in allowed.items():
        roles=[(f.get('role'),f.get('unit')) for f in metadata.get('fields',[]) if f.get('key')==key]
        out[key]=values.get(key) if roles==[spec] else None
    return out


def observations(v):
    out = {'radiation_ok': valid_radiation(v)}
    out['direct']=v.get('direct_radiation') if finite(v.get('direct_radiation')) else None
    out['diffuse']=v.get('diffuse_radiation') if finite(v.get('diffuse_radiation')) else None
    out['total']=v.get('shortwave_radiation') if finite(v.get('shortwave_radiation')) else None
    def gap(name):
        a, b = v.get(name+'_actual_mw'), v.get(name+'_da_forecast_mw')
        return a-b if finite(a) and finite(b) else None
    sun, wind, load = map(gap, ('solar', 'wind', 'load'))
    if sun is not None and wind is not None:
        out['renewable_gap'] = sun+wind
        if load is not None:
            out['net_gap'] = load-(sun+wind)
    if out['radiation_ok']:
        out['solar'] = v['shortwave_radiation']
    cloud = v.get('cloud_cover')
    if finite(cloud) and 0 <= cloud <= 100:
        out['cloud'] = cloud
    parts = [v.get('rt_minus_da_lmp_'+k) for k in PARTS]
    spread, day, rt = (v.get(k) for k in ('rt_minus_da_lmp', 'dam_lmp', 'rt_lmp'))
    if all(map(finite, (spread, day, rt))):
        out['spread_ok'] = math.isclose(rt-day, spread, abs_tol=1e-8, rel_tol=0.)
        if out['spread_ok'] and all(map(finite, parts)):
            out['price_parts'] = dict(zip(PARTS, parts))
            out['price_parts']['unallocated'] = spread-math.fsum(parts)
    return out


def signal(key, current, prior):
    if key.endswith('_step'):
        name = key[:-5]
        if name in current and name in prior:
            return current[name]-prior[name]
        return None
    return current.get(key)


def monitor_points(points, cutoff, target):
    eligible = sorted((p for p in points if p.get('actual_visible') and p['end'] <= cutoff), key=lambda p:p['start'])
    previous = {}
    for p in eligible:
        obs = observations(p['values'])
        value = signal(target, obs, previous.get(p['start'], {}))
        previous[p['end']] = obs
        if value is not None:
            yield {'start':p['start'], 'end':p['end'], 'error':abs(value), 'signed_change':value}


def _stats(rows):
    if not rows:
        return {'count':0, 'mean':None, 'mae':None}
    return {'count':len(rows), 'mean':fmean(rows), 'mae':fmean(map(abs, rows))}


def summarize(points, observed_until):
    used = [p for p in points if p['end'] <= observed_until and p.get('market_context') is not None]
    if not used:
        return {}
    context = [p['market_context'] for p in used]
    pieces = [c['price_parts'] for c in context if c.get('price_parts')]
    missing = sum(c.get('radiation_ok') is None for c in context)
    failed = sum(c.get('radiation_ok') is False for c in context)
    prior = {p['end']:p for p in used}
    # A ramp is across adjacent original intervals only. Never interpolate gaps.
    ramps = []
    for p in used:
        prev = prior.get(p['start'])
        if not prev:
            continue
        a, b = p['market_context'], prev['market_context']
        delta = signal('cloud_step', a, b)
        solar = signal('solar_step', a, b)
        if delta is not None and solar is not None:
            ramps.append({'start':p['start'], 'cloud_step':delta, 'solar_step':solar})
    groups = []
    for label, include in [('云量变化', lambda c:c!=0), ('云量持平', lambda c:c==0)]:
        hours = {x['start'] for x in ramps if include(x['cloud_step'])}
        for name, a, b, actual, unit in [
            ('功率','baseline_pv','updated_pv','raw_pv_actual','MW'),
            ('实时价','baseline_price','updated_price','rt_price_actual','美元/MWh')]:
            pairs = [p for p in used if p['start'] in hours and all(finite(p.get(k)) for k in (a,b,actual))
                     and (actual!='raw_pv_actual' or min(p[a],p[b],p[actual])>=0)]
            if not pairs:
                continue
            before, after = (fmean(abs(p[k]-p[actual]) for p in pairs) for k in (a,b))
            groups.append({'name':label+name, 'unit':unit, 'count':len(pairs), 'before':before,
                           'after':after,'reduction':1-after/before if before else None})
    return {'count':len(used), 'radiation':{'passed':len(used)-missing-failed,'missing':missing,'failed':failed},
            'spread_conflicts':sum(c.get('spread_ok') is False for c in context),
            'supply':{k:_stats([c[k] for c in context if k in c]) for k in ('renewable_gap','net_gap')},
            'parts_count':len(pieces),
            'price_parts':{k:fmean(p[k] for p in pieces) for k in (*PARTS,'unallocated')} if pieces else {},
            'ramps':ramps, 'weather_effects':groups, 'causal_claim':False}


def evidence_coverage(items, cutoff):
    """Unit = one adopted, ended plan-hour. Missing receipts stay in the denominator."""
    units = {}
    versions={item['plan_id']:item.get('plan_version') for item in items if 'plan_id' in item}
    for item in items:
        adopted = set(item.get('adopted_starts', []))
        comparison = {r['start']:r for r in item.get('comparisons', [])}
        review = item.get('reconciliation') or {}
        draft = (item.get('archive') or {}).get('draft') or {}
        checks = draft.get('body',{}).get('rule_receipts', [])
        from .energy_store import digest
        applicable = [r['report'] for r in checks if r.get('rule_id') and r.get('hash')==digest(r.get('report'))
                      and r['report'].get('basis') and r['report'].get('rule_version')
                      and r['report'].get('applicability',{}).get('state')=='applicable'
                      and r['report'].get('execution',{}).get('state')=='succeeded'
                      and r['report']['execution'].get('formula')]
        calc = next((x for x in item.get('calculations',[]) if x['phase']=='execution'
                     and x['id']==review.get('calculation_id') and x.get('program') and x.get('formula')), {})
        lines = {r['start']:r for r in calc.get('rows',[])}
        for p in item.get('points',[]):
            start = p['start']
            if start not in adopted or p['end']>cutoff:
                continue
            row = comparison.get(start,{})
            original = bool(row.get('record_ids') and not row.get('ambiguous_records')
                            and all(finite(row.get(k)) for k in ('submitted_quantity','day_ahead_cleared_quantity',
                                'day_ahead_cleared_price','real_time_cleared_price','metered_quantity','original_bill_amount')))
            line = lines.get(start,{})
            calculated = bool(original and line.get('end')==p['end']
                              and finite(line.get('outputs',{}).get('net_reference')) and not item.get('reconciliation_stale'))
            closed = calculated and review.get('status')=='closed'
            covered = any(any(x.get('start')==start and x.get('end')==p['end'] and x.get('state')=='available' and finite(x.get('value')) for x in r['execution'].get('points',[])) for r in applicable)
            units[(item['plan_id'],start)] = dict(original=original, calculated=calculated, closed=closed,
                                                   rule=covered, complete=covered and closed)
    rows=[dict(start=start,plan_version=versions[pid],**status) for (pid,start),status in sorted(units.items(),key=lambda kv:kv[0][1])]
    return {'count':len(units), 'rows':rows, **{k:sum(r[k] for r in units.values()) for k in
            ('original','calculated','closed','rule','complete')}, 'formal_acceptance':False}
