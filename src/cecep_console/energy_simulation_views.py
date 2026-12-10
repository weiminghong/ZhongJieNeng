"""Decision data and input details for one simulation; no archive fallback."""
import json
import math

from .energy_contracts import MODULES, instant
from .energy_store import source
from .energy_simulation import get_session, get_state, _targets
from .energy_simulation_time import disclose
from .energy_simulation_inputs import build_matrix


def raw_detail(c, session_id, start, cutoff=None, *, input_run_id=None, target_start=None):
    from .energy_views import raw_detail as archive_detail
    session, state = get_session(c, session_id), get_state(c, session_id)
    from .energy_wallclock import metadata as wall_metadata
    from .energy_simulation import now
    real=wall_metadata(session,now())
    at=instant(cutoff) if cutoff else (real['source_batch'] if real['is_current_cycle'] else session['policy']['end']) if real else state['business_time']
    start = instant(start)
    rows = _targets(c, session)
    if input_run_id:
        run=c.execute('SELECT module FROM energy_run WHERE id=?',(input_run_id,)).fetchone()
        if not run or not target_start: raise ValueError('来源窗口须绑定原预测及目标时段')
        _, _, snapshot, at, _, _ = _input(c,session_id,run['module'],target_start,input_run_id)
        if not snapshot: raise ValueError('该预测没有保存所选输入窗口')
        if not any(p.get('window_start','~')<=start<p.get('window_end','') for p in snapshot.get('evidence',[])):
            raise ValueError('所选原值不属于此预测的固定输入窗口')
    elif start[:10] != session['day']: raise ValueError('原值时段不属于此轮模拟目标日')
    row = c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at=?',(session['source_id'],start)).fetchone()
    if not row: raise ValueError('此轮没有对应原生区间')
    result = archive_detail(c, session['source_id'], start)
    revealed = disclose(row, at, session['policy'])
    for field in result['fields']:
        field['value'] = revealed['values'].get(field['key'])
        if not revealed['evidence'].get(field['key'], {}).get('available'):
            field.update(original='', publication='尚未揭示')
    visible = [disclose(r, at, session['policy']) for r in rows]
    result['quality'] = []
    for metadata in source(c, session['source_id'])['metadata']['fields']:
        key = metadata['key']
        if metadata.get('role') in ('timestamp', 'identity', 'location'): continue
        samples, missing, hidden, invalid = [], 0, 0, 0
        for item in visible:
            if not item['evidence'].get(key, {}).get('available'): hidden += 1; continue
            value = item['values'].get(key)
            if value is None: missing += 1
            elif isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value): samples.append(value)
            else: invalid += 1
        result['quality'].append({'name': metadata['name'], 'unit': metadata.get('unit', ''), 'valid': len(samples), 'missing': missing,
                                  'hidden': hidden, 'invalid': invalid, 'negative': sum(v < 0 for v in samples),
                                  'min': min(samples) if samples else None, 'max': max(samples) if samples else None})
    result['quality_scope'] = {'rows': len(rows), 'start': session['policy']['start'], 'end': session['policy']['end'],
                               'label': '本轮目标日已揭示质量', 'observed_intervals': sum(r['end_at'] <= at for r in rows)}
    result['simulation_id'] = session_id
    return result


def _input(c, session_id, module, start, run_id=None):
    if module not in MODULES: raise ValueError('请选择四项核心任务之一')
    session, state = get_session(c, session_id), get_state(c, session_id)
    start = instant(start)
    target = next((r for r in _targets(c, session) if r['start_at'] == start), None)
    if not target: raise ValueError('输入目标不属于本轮原生时段')
    rid = run_id or state['runs'].get(module)
    selected_model_id = session['model_ids'].get(module)
    if module=='price_update' and rid:
        candidate=c.execute('SELECT r.*,m.manifest FROM energy_run r JOIN energy_model m ON m.id=r.model_id WHERE r.id=?',(rid,)).fetchone()
        if candidate:
            manifest=json.loads(candidate['manifest']);inputs=json.loads(candidate['input_json'])
            if (manifest.get('joint_role')=='price_predeclaration' and manifest.get('joint_graph_key')==session.get('joint_graph_key')
                and inputs.get('stage')=='pre_declaration' and inputs.get('session_id')==session_id
                and candidate['source_id']==session['source_id'] and candidate['cutoff_at']==session['policy']['day_ahead_cutoff']):
                selected_model_id=candidate['model_id']
    model_row = c.execute('SELECT * FROM energy_model WHERE id=?', (selected_model_id,)).fetchone()
    if not model_row: raise ValueError('本轮没有冻结此任务的模型')
    model = {**dict(model_row), 'manifest': json.loads(model_row['manifest'])}
    snapshot, cutoff, seen = None, session['policy']['day_ahead_cutoff'] if module.endswith('day') else state['business_time'], set()
    used_run=None
    while rid:
        if rid in seen: raise ValueError('输入来源版本链异常')
        seen.add(rid)
        run = c.execute('SELECT * FROM energy_run WHERE id=?', (rid,)).fetchone()
        if not run or run['origin'] != 'inference' or (run['source_id'],run['model_id'],run['module']) != (session['source_id'],selected_model_id,module):
            raise ValueError('所选运行不是此轮固定模型的真实输出')
        data = json.loads(run['input_json'])
        if data.get('session_id') != session_id: raise ValueError('不能用历史保存曲线或另一轮输入替代本轮输入')
        snapshot = next((s for s in data.get('snapshots',[]) if s['start'] == start), None)
        if snapshot:
            cutoff = run['cutoff_at']; used_run=dict(run); break
        rid = data.get('retained_run_id')
    base_id=(used_run or {}).get('baseline_id') or state['runs'].get('pv_day' if module=='pv_update' else 'price_day') if module.endswith('update') else None
    baseline=None
    if base_id:
        from .energy_intraday_forecaster import baseline_data
        baseline=baseline_data(c,session,base_id)
    if snapshot is None:
        prepared = build_matrix(c, session['source_id'], model, [target], cutoff, session['policy'],baseline=baseline)
        snapshot = prepared['snapshots'][0] if prepared['snapshots'] else {'values': [], 'feature_names': [], 'evidence': []}
    return session, model, snapshot, cutoff, baseline, used_run


def input_detail(c, session_id, module, start, run_id=None, index=None):
    start=instant(start)
    session,model,snapshot,cutoff,baseline,used_run=_input(c,session_id,module,start,run_id)
    target=next(r for r in _targets(c,session) if r['start_at']==start)
    rules = model['manifest'].get('feature_sources') or {}
    if model['manifest'].get('joint_protocol') and used_run:
        from .energy_joint_views import input_detail as joint_detail
        data=json.loads(used_run['input_json'])
        result=joint_detail(model,snapshot,data,start,cutoff,index)
        result.update(simulation_id=session_id,run_id=used_run['id'])
        return result
    if model['manifest'].get('original_multivariate_protocol') and snapshot.get('native_input'):
        from .energy_intraday_forecaster import input_detail as multivariate_detail
        result=multivariate_detail(model,snapshot,start,cutoff,index)
        result.update(simulation_id=session_id,run_id=used_run['id'] if used_run else None)
        return result
    if model['manifest'].get('original_sequence_protocol') == 'original_timesfm3_causal_history_v1' and snapshot and snapshot.get('values'):
        from .energy_original_forecaster import input_detail as original_detail
        result=original_detail(c, model, snapshot, start, cutoff, index)
        result.update(simulation_id=session_id,run_id=used_run['id'] if used_run else None)
        return result
    metadata = {f['key']: f for f in source(c, session['source_id'])['metadata']['fields']}
    items = []
    for i, (name, value) in enumerate(zip(snapshot['feature_names'], snapshot['values'])):
        proof = next((p for p in snapshot.get('evidence',[]) if p.get('feature')==name),{})
        rule = rules.get(name) or (proof if snapshot.get('original_pipeline') else None)
        if not rule: continue
        field = metadata.get(rule.get('field'), {})
        items.append({'index': i, 'name': rule.get('name') or field.get('name') or '日历与模型输入',
                      'group': rule.get('group_name') or rule.get('group') or {'calendar':'时间与日历','cyclic':'时间与日历','baseline':'绑定日前基线'}.get(rule.get('operation'),'来源与历史窗口'),
                      'unit': rule.get('unit') or field.get('unit',''), 'value': value,
                      'transform': {'kind': rule.get('operation'), 'hours': rule.get('hours'), 'stat': rule.get('stat')}})
    result = {'name': model['name'], 'start': start, 'feature_count': len(model['manifest'].get('feature_names',[])), 'items': items,
              'status': '本轮实际执行输入' if used_run else '本轮截止下的输入准备；未代表模型已经执行',
              'dependencies': MODULES[module]['dependencies'], 'groups': list(dict.fromkeys(i['group'] for i in items)), 'window': None,
              'simulation_id': session_id, 'input_cutoff': cutoff, 'run_id':used_run['id'] if used_run else None}
    if not items: result['status'] = '当前模型未登记可核对的在线来源合同，未改读原D日事后矩阵'
    if index is not None:
        item = next((i for i in items if i['index'] == index), None)
        if not item: raise ValueError('此模型输入项不属于本轮原输入')
        proof = snapshot['evidence'][index]
        points = []
        if snapshot.get('original_pipeline'):
            from .energy_simulation_original_inputs import projected_frame
            frame,_,dictionary,_=projected_frame(c,session['source_id'],model,cutoff,session['policy'],baseline)
            import pandas as pd
            description=dictionary['features'][snapshot['feature_names'][index]]
            item['formula']=description.get('formula')
            base_key=description.get('base_key',snapshot['feature_names'][index])
            if base_key in frame:
                series=frame.loc[(frame.index>=pd.Timestamp(proof['window_start']))&(frame.index<pd.Timestamp(proof['window_end'])),base_key]
                points=[{'start':at.isoformat(),'value':None if pd.isna(v) else float(v)} for at,v in series.items()]
        elif proof.get('field') and proof.get('window_start'):
            for row in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<? ORDER BY start_at', (session['source_id'],proof['window_start'],proof['window_end'])):
                revealed = disclose(dict(row), cutoff, session['policy'])
                points.append({'start': row['start_at'], 'value': revealed['values'].get(proof['field'])})
        result['window'] = {'item': item, 'start': proof.get('window_start', start), 'end': proof.get('window_end', target['end_at']),
                            'points': points, 'sample_count': sum(p['value'] is not None for p in points), 'source_available': bool(points),
                            'source_field': proof.get('field',''), 'source_kind': 'raw' if proof.get('field') else 'baseline' if proof.get('baseline_run_id') else 'derived',
                            'baseline_run_id': proof.get('baseline_run_id'), 'note': '按本轮冻结截止揭示来源；未知和未到时点的值保持为空，不作近邻替代。'}
    return result
