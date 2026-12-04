"""Qualification of persisted inference results at a particular decision cutoff."""
import json

from .energy_contracts import digest,instant
from .energy_store import source


def qualified_run(c, run, cutoff):
    """Never infer availability from target time or import/recorded timestamps."""
    if run['mode']!='strict' or run['origin']!='inference':return False
    bound=instant(cutoff)
    if instant(run['created_at'])>bound or instant(run['cutoff_at'])>bound:return False
    try:
        model=c.execute('SELECT * FROM energy_model WHERE id=? AND source_id=? AND module=?',
            (run['model_id'],run['source_id'],run['module'])).fetchone()
        if not model:return False
        model={**dict(model),'manifest':json.loads(model['manifest'])}
        inputs=json.loads(run['input_json']);ids=inputs.get('snapshots')
        if digest(inputs)!=run['input_hash'] or not isinstance(ids,list) or not ids or any(not isinstance(x,str) for x in ids) or len(ids)!=len(set(ids)):return False
        snapshots=[];content=source(c,run['source_id'])['content_hash']
        for oid in ids:
            row=c.execute('SELECT * FROM energy_feature_snapshot WHERE id=?',(oid,)).fetchone()
            if not row or (row['source_id'],row['module'],row['mode'])!=(run['source_id'],run['module'],'strict'):return False
            if instant(row['cutoff_at'])>instant(run['cutoff_at']):return False
            provenance=json.loads(row['provenance_json'])
            if provenance.get('source_hash')!=content or provenance.get('baseline_run_id')!=run['baseline_id']:return False
            snapshots.append(dict(row))
        from .energy_model_services import _validate_snapshots
        _validate_snapshots(model,snapshots,run['cutoff_at'],'strict',c=c)
        predicted={(p['start_at'],p['end_at']) for p in c.execute('SELECT start_at,end_at FROM energy_prediction WHERE run_id=?',(run['id'],))}
        supported={(s['start_at'],s['end_at']) for s in snapshots}
        if not predicted or not predicted.issubset(supported):return False
        if run['baseline_id']:
            base=c.execute('SELECT * FROM energy_run WHERE id=?',(run['baseline_id'],)).fetchone()
            expected='pv_day' if run['module']=='pv_update' else 'price_day' if run['module']=='price_update' else None
            if not base or (base['source_id'],base['day'],base['module'])!=(run['source_id'],run['day'],expected):return False
            if not qualified_run(c,base,run['cutoff_at']):return False
        elif run['module'].endswith('update'):return False
        return True
    except (ValueError,TypeError,KeyError):
        return False
