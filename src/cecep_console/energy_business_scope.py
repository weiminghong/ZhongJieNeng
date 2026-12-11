"""One source of interval and quantity scope for drafts, adoption and accounting."""
import json
from .energy_store import digest


def scope(c,p,draft,event_max=None):
    boundary=event_max if event_max is not None else c.execute('SELECT coalesce(max(id),0) FROM energy_action').fetchone()[0]
    rows=draft['body']['rows'] if draft else []
    points={x['start']:x for x in p['points']}
    confirmed=[];revised=[];retained=[]
    if p.get('archive'):
        if p.get('simulation'):
            r=c.execute("SELECT detail FROM energy_action WHERE kind='simulation_adoption_confirmed_v1' AND object_id=? AND id<=? ORDER BY id LIMIT 1",(p['id'],boundary)).fetchone()
            a=json.loads(r['detail']) if r else {}
            confirmed=a.get('starts',[]);revised=a.get('revised_starts',[])
            retained=[x['start'] for x in p['points'] if x.get('updated_pv') is None and x.get('updated_price') is None and not x.get('manual')] if p['purpose']=='intraday' else []
        else:confirmed=[x['start'] for x in p['points']]
        from .energy_plan_business import _adopted_starts
        effective=_adopted_starts(c,p,boundary)
    else:
        effective=[]
        window=(p.get('simulation') or {}).get('adoption_window')
        if window:revised=window['revised_starts'];retained=window['retained_starts']
        else:
            revised=[x['start'] for x in p['points'] if x.get('updated_pv') is not None or x.get('updated_price') is not None or x.get('manual')]
            retained=[s for s in points if s not in revised]
    def group(name,starts):
        starts=sorted(set(starts));selected=[r for r in rows if r['start'] in starts]
        known=[r['quantity'] for r in selected if r.get('quantity') is not None]
        return {'name':name,'starts':starts,'count':len(starts),'quantity':sum(known) if len(known)==len(starts) and starts else None,
                'known_quantity':sum(known) if known else None,'quantity_count':len(known),'missing_quantity_count':len(starts)-len(known),'unit':'MWh'}
    result={'draft':group('完整草案',[r['start'] for r in rows]),'revised':group('本轮修订',revised),
            'retained':group('沿用参考',retained),'confirmed':group('本版确认采用',confirmed),
            'effective':group('本版当前生效',effective),'protocol':'business_interval_scope_v2'}
    result['hash']=digest(result)
    return result


def starts_for(c,p,draft,phase,event_max=None):
    view=scope(c,p,draft,event_max)
    key='effective' if p.get('archive') else 'draft'
    return view[key]['starts'],key,view['hash']
