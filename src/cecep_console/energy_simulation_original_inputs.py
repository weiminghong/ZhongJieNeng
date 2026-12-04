"""Project legal source values, then reuse the hash-checked original pure builder.

No retrospective feature matrix or original D-day prediction is read as input.
"""
from datetime import timedelta
from pathlib import Path
import json
import warnings

from .energy_contracts import instant, digest
from .energy_imports import checked_file
from .energy_store import source
from .energy_simulation_time import validate_policy, DA_FORECAST_FIELDS, DA_CLEARING_FIELDS


def projected_frame(c, source_id, model, cutoff, policy, baseline=None):
    import numpy as np
    import pandas as pd
    from .energy_snapshots import _load_pure_pipeline, BASELINE_COLUMNS
    validate_policy(policy); cutoff = instant(cutoff)
    src = source(c, source_id); manifest = model['manifest']; metadata = src['metadata']
    if manifest.get('source_hash') != src['content_hash']: raise ValueError('原特征工序不属于此冻结来源版本')
    if manifest.get('preprocessor', {}).get('features_dtype') != 'float32': raise ValueError('原输入数值表示未核验为既有float32合同')
    root = Path(metadata['asset_root']).resolve()
    original = checked_file(root, metadata['relative_path'], src['content_hash'])
    reference = manifest.get('feature_dictionary') or {}
    dictionary = json.loads(checked_file(root, reference.get('path',''), reference.get('sha256','')).read_text(encoding='utf-8'))
    names = manifest['feature_names']
    if len(set(names)) != len(names) or any(n not in dictionary.get('features',{}) for n in names): raise ValueError('原特征字典与模型原序不匹配')
    raw = pd.read_csv(original)
    raw.index = pd.to_datetime(raw.pop(metadata['time_column']), utc=True)
    raw = raw.sort_index()
    if raw.index.has_duplicates or any(raw.index.to_series().diff().dropna() != pd.Timedelta(hours=1)):
        raise ValueError('原工序要求连续原生小时；不补行或按行数冒充时间滞后')
    stamp = pd.Timestamp(cutoff)
    row_end = raw.index+pd.Timedelta(hours=1)
    visibility = {}
    for field in raw:
        if field in policy['static_fields']:
            if not (raw[field].dropna() == policy['static_fields'][field]).all(): raise ValueError('固定来源属性与本轮冻结合同不符')
            allowed = np.ones(len(raw), dtype=bool)
        elif field in DA_FORECAST_FIELDS or field in DA_CLEARING_FIELDS:
            batch = policy['da_forecast_batch'] if field in DA_FORECAST_FIELDS else policy['da_clearing_batch']
            hour = pd.Timestamp(batch).hour
            allowed = raw.index.normalize()-pd.Timedelta(days=1)+pd.Timedelta(hours=hour) <= stamp
        else:
            allowed = row_end <= stamp
        visibility[field] = pd.Series(allowed, index=raw.index)
    for row in c.execute("SELECT start_at,availability_json FROM energy_interval WHERE source_id=? AND availability_json<>'{}'", (source_id,)):
        at = pd.Timestamp(row['start_at'])
        if at not in raw.index: continue
        for field, timing in json.loads(row['availability_json']).items():
            if field not in visibility: continue
            late = timing.get('issued_at') and instant(timing['issued_at']) > cutoff
            if timing.get('basis') in ('verified_source','source_publication') and timing.get('available_at'):
                late = late or instant(timing['available_at']) > cutoff
            if late: visibility[field].at[at] = False
    for field in raw:
        raw[field] = raw[field].where(visibility[field], np.nan)
    # The existing loader permits only original, hash-bound pure feature code.
    namespace = _load_pure_pipeline(root, model)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', pd.errors.PerformanceWarning)
        frame = namespace['build_frame'](raw)
    if model['module'] in BASELINE_COLUMNS:
        column = BASELINE_COLUMNS[model['module']][1]
        values = (baseline or {}).get('values', {}) if baseline and instant(baseline['available_at']) <= cutoff else {}
        linked = pd.Series(values, dtype=float); linked.index = pd.to_datetime(linked.index, utc=True)
        frame[column] = linked.reindex(frame.index)
    if any(name not in frame for name in names): raise ValueError('原纯特征工序不能产生该模型的全部原序输入')
    return frame, visibility, dictionary, {'source_hash':src['content_hash'], 'dictionary':reference,
            'preprocessor':manifest['preprocessor'], 'protocol':'masked_original_pure_pipeline_v1'}


def build_original_matrix(c, source_id, model, targets, cutoff, policy, baseline=None):
    import numpy as np
    import pandas as pd
    frame, visibility, dictionary, proof = projected_frame(c, source_id, model, cutoff, policy, baseline)
    names = model['manifest']['feature_names']; selected = frame.reindex(pd.to_datetime([r['start_at'] for r in targets],utc=True))[names]
    if np.isinf(selected.to_numpy(dtype=float)).any(): raise ValueError('原纯特征工序产生非法无穷值')
    matrix = selected.astype(np.float32).to_numpy()
    original = dictionary['features']; native_missing = model['manifest'].get('native_missing_inputs_allowed', model['manifest'].get('feature_reconstruction',{}).get('native_missing_allowed',False)) is True
    def leaves(key, visited=None):
        visited = set(visited or ())
        if key in visibility: return {key}
        if key in visited: return set(visibility)
        visited.add(key); description = original.get(key,{})
        if description.get('transform') == 'model_baseline': return set()
        dependencies = description.get('dependencies',[])
        return set().union(*(leaves(d,visited) for d in dependencies if d != 'timestamp_utc')) if dependencies else set(visibility)
    snapshots, issues, converted = [], [], []
    for target, values in zip(targets,matrix):
        stamp = pd.Timestamp(target['start_at']); vector, evidence = [], []
        for name, raw in zip(names,values):
            description = original[name]; transform = description['transform']; hours = description.get('window_hours',0)
            lo = stamp-pd.Timedelta(hours=hours) if transform in ('lag','rolling') else stamp
            hi = stamp if transform == 'rolling' else lo+pd.Timedelta(hours=1)
            keys = leaves(description.get('base_key',name)) if transform in ('lag','rolling') else leaves(name)
            temporal = any(not visibility[k].loc[(visibility[k].index>=lo)&(visibility[k].index<hi)].all() for k in keys)
            if transform == 'model_baseline': temporal = not baseline or instant(baseline['available_at']) > instant(cutoff)
            value = None if np.isnan(raw) else float(raw)
            reason = '该输入所需来源尚未揭示，不能将未来真实值改为普通缺测放行' if temporal else '原来源缺值或原窗口有效样本不足'
            if value is None:
                allowed = native_missing and (not temporal or name in model['manifest'].get('online_optional_features',[]))
                issues.append({'name':description['name'],'feature':name,'target_start':target['start_at'],'reason':reason,'blocking':not allowed,
                               'future_information_withheld':bool(temporal),'native_missing_allowed':allowed})
            vector.append(value)
            evidence.append({'feature':name,'name':description['name'],'unit':description['unit'],'group':description['group'],
                             'operation':transform,'field':description.get('base_key',name) if description.get('base_key',name) in visibility else '',
                             'base_key':description.get('base_key',name),'window_start':lo.isoformat(),'window_end':hi.isoformat(),
                             'value':value,'source_dependencies':sorted(keys),'future_information_withheld':bool(temporal),
                             'simulated_available_at':None if temporal else instant(cutoff),'original_publication_verified':False,
                             **({'baseline_run_id':baseline['run_id']} if transform=='model_baseline' and baseline else {})})
        converted.append(vector);snapshots.append({'start':target['start_at'],'end':target['end_at'],'feature_names':names,'values':vector,
                                                 'evidence':evidence,'policy_hash':policy['policy_hash'],'original_pipeline':proof})
    return {'ready':bool(targets) and not any(i['blocking'] for i in issues),'matrix':converted,'snapshots':snapshots,'issues':issues,
            'policy_hash':policy['policy_hash'],'input_hash':digest(snapshots),'values_hash':digest({'targets':[s['start'] for s in snapshots],'values':converted}),
            'historical_publication_verified':False,'original_pure_pipeline':True}
