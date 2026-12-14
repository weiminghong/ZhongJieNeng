"""Freeze and compare the exact set of adopted future business intervals."""
import json
from .energy_store import digest

def incumbents(c,p):
    """Read the last explicit confirmation for each hour of this simulation."""
    if not p.get('simulation') or p.get('archive'):
        return {}
    times={x['start'] for x in p['points']}
    effective={}
    for row in c.execute("""SELECT id,detail FROM energy_action WHERE kind='simulation_adoption_confirmed_v1'
            AND json_extract(detail,'$.session_id')=? ORDER BY id""",(p['simulation']['id'],)):
        record=json.loads(row['detail'])
        for start in record['starts']:
            if start in times:
                effective[start]=(row['id'],record['plan_id'])
    by_plan={}
    result={}
    for start,(event,pid) in effective.items():
        if pid not in by_plan:
            saved=c.execute("SELECT cutoff_at,version,points_json FROM energy_plan WHERE id=?",(pid,)).fetchone()
            if not saved:
                raise ValueError('原采用方案无法读取，请核对原记录')
            by_plan[pid]=(saved,{x['start']:x for x in json.loads(saved['points_json'])})
        saved,points=by_plan[pid]
        if start not in points:
            raise ValueError('原采用时段缺少量价记录，请核对原记录')
        point=points[start]
        result[start]={'start':start,'event':event,'cutoff':saved['cutoff_at'],'version':saved['version'],
                       'pv':point.get('pv'),'price':point.get('price')}
    return result


def preview(p,draft,selection='revised_only',existing=None):
    from .energy_simulation_effects import adoption_window
    at=(p.get('simulation') or {}).get('current_business_time') or (p['cutoff_at'] if p['purpose']=='intraday' else p['coverage_start'])
    window=adoption_window(p['points'],p['purpose'],at)
    starts=window['eligible_starts'] if selection=='with_retained' else window['starts']
    rows={r['start']:r for r in (draft or {}).get('body',{}).get('rows',[])}
    values=[rows.get(s,{}).get('quantity') for s in starts]
    result={'plan_id':p['id'],'business_hash':(draft or {}).get('content_hash'),'selection':selection,'starts':starts,'count':len(starts),
            'quantity':sum(values) if values and all(v is not None for v in values) else None,
            'excluded_starts':window['excluded_starts'],'allowed':window['allowed'],'reason':window['reason']}
    result['replacements']=[existing[s] for s in starts if existing and s in existing]
    result['scope_hash']=digest(result)
    return result

def require(p,draft,body,*,connection=None):
    selection=body.get('adoption_scope','revised_only' if p['purpose']=='intraday' else 'day_ahead')
    existing=incumbents(connection,p) if connection is not None else {}
    result=preview(p,draft,selection,existing)
    if result['replacements']:
        if body.get('replacement_confirmed') is not True or body.get('adoption_scope_hash')!=result['scope_hash']:
            raise ValueError('所选时段已有生效方案，请核对逐时差异并明确确认替换')
    # Legacy workflows already carry the simulation revision guard.
    # New mapped workspaces additionally sign the exact interval/quantity set.
    if body.get('adoption_scope_hash') or (draft or {}).get('body',{}).get('object_mapping'):
        if body.get('adoption_scope_hash')!=result['scope_hash']:raise ValueError('可采用时段或数量已变化，请重新核对本版范围并确认')
    return result

