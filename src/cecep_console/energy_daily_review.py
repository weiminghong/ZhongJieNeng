"""Append-only review of hourly confirmed adoption, never final-plan backfill.

The native source day and the real Beijing cycle are separate coordinates.
Every comparison uses an explicitly named target and a common sample mask.
No latest-run lookup, training, market submission or settlement happens here.
"""
from datetime import date, datetime, timedelta
import json
import math

from .energy_contracts import MODULES, finite, instant, require_actor
from .energy_observations import observation_values
from .energy_simulation import get_session, get_state, _targets
from .energy_simulation_time import disclose
from .energy_store import opened, source, action, digest, ident, now, command_result, remember
from .knowledge_core import require_role

PROTOCOL = 'hourly_adoption_daily_review_v1'
CONFIRMATION = 'simulation_adoption_confirmed_v1'
WALL_POLICY = 'beijing_daily_wall_v1'
ACTUALS = {'power_actual': 'solar_actual_mw', 'day_actual': 'dam_lmp',
           'rt_actual': 'rt_lmp', 'spread_actual': 'rt_minus_da_lmp'}
COMPARISONS = (
    ('power', '功率：日前与采用', 'MW', 'power_baseline', '日前功率基线', 'power_adopted', '逐时采用功率', 'power_actual'),
    ('power', '功率：模型与采用', 'MW', 'power_model', '当时模型功率', 'power_adopted', '逐时采用功率', 'power_actual'),
    ('power', '功率：日前与修订', 'MW', 'power_baseline', '日前功率基线', 'power_updated', '日内功率修订', 'power_actual'),
    ('day_price', '日前价格独立核对', '美元/MWh', 'day_model', '日前模型价格', None, None, 'day_actual'),
    ('day_price', '日前价格：模型与采用', '美元/MWh', 'day_model', '日前模型价格', 'day_adopted', '逐时采用日前参考', 'day_actual'),
    ('rt_price', '实时价格：日前与修订', '美元/MWh', 'day_model', '日前模型参考', 'rt_model', '模型日前价＋价差', 'rt_actual'),
    ('rt_price', '实时价格：模型与出清锚', '美元/MWh', 'rt_model', '模型日前价＋价差', 'rt_anchor', '已知出清价＋价差', 'rt_actual'),
    ('rt_price', '实时价格：模型与采用', '美元/MWh', 'rt_model', '模型日前价＋价差', 'rt_adopted', '逐时采用实时参考', 'rt_actual'),
    ('spread', '价差独立核对', '美元/MWh', 'spread_model', '预测实时减日前价差', None, None, 'spread_actual'),
)
PREDICTED = ('power_baseline', 'power_updated', 'power_model', 'power_adopted',
             'day_model', 'day_adopted', 'rt_model', 'rt_anchor', 'rt_adopted', 'spread_model')


def _access(access, source_id, actor=None):
    require_role(access, 'reader')
    if 'internal' not in access.visibilities or 'research' not in access.environments or not ({'*', 'energy_project', source_id} & set(access.scopes)):
        raise PermissionError('当前身份无权查看此来源的内部全天复盘')
    if actor is not None:
        require_role(access, 'editor')
        if require_actor(actor) != access.principal:
            raise PermissionError('保存身份与当前登录身份不一致')


def _scope(c, source_id, session_id, access):
    if not isinstance(source_id, str) or not source_id or not isinstance(session_id, str) or not session_id:
        raise ValueError('请选择明确的来源与业务轮次')
    _access(access, source_id)
    session = get_session(c, session_id)
    if session['source_id'] != source_id or session['policy']['day'] != session['day']:
        raise ValueError('来源、原数据日与轮次不一致')
    original = source(c, source_id)
    if (original['metadata'].get('timezone'), original['metadata'].get('interval_minutes'), original['metadata'].get('currency')) != ('UTC', 60, 'USD'):
        raise ValueError('此来源不符合原生UTC小时与美元价格的复盘合同')
    rows = _targets(c, session)
    expected = [instant(datetime.fromisoformat(session['policy']['start']) + timedelta(hours=i)) for i in range(24)]
    if [r['start_at'] for r in rows] != expected or any(instant(r['end_at']) != instant(datetime.fromisoformat(r['start_at']) + timedelta(hours=1)) for r in rows):
        raise ValueError('本轮缺完整原生二十四小时区间，不能拼造全天复盘')
    return session, original, rows


def _available_until(c, session, stamp):
    if session.get('clock_policy') == WALL_POLICY:
        from .energy_wallclock import metadata
        clock = metadata(session, stamp)
        try:
            cycle = date.fromisoformat(session['cycle_day']).isoformat()
        except (ValueError, TypeError, KeyError):
            raise ValueError('轮次缺有效的北京时间日期') from None
        if cycle != session['cycle_day'] or cycle > clock['running_cycle_day']:
            raise ValueError('未来北京时间轮次尚不可复盘')
        return session['policy']['end'] if cycle < clock['running_cycle_day'] else min(instant(clock['source_now']), session['policy']['end'])
    # Historical accelerated rounds retain their own persisted disclosure limit.
    if session.get('clock_policy') not in (None, 'accelerated_replay_v1'):
        raise ValueError('此轮时钟合同尚不支持全天复盘')
    return min(instant(get_state(c, session['id'])['business_time']), session['policy']['end'])


def _plan(c, session, pid):
    row = c.execute('SELECT * FROM energy_plan WHERE id=?', (pid,)).fetchone()
    if not row:
        raise ValueError('采用记录关联的方案不存在')
    p = dict(row)
    for k in ('points', 'runs', 'analysis', 'evidence'):
        p[k] = json.loads(p[k + '_json'])
    archive = c.execute('SELECT * FROM energy_archive WHERE plan_id=?', (pid,)).fetchone()
    if not archive or archive['snapshot_hash'] != digest({k: p[k] for k in ('points', 'runs', 'evidence', 'analysis')}):
        raise ValueError('采用方案缺原归档或归档内容校验不一致')
    if (p['source_id'], p['day'], p['mode']) != (session['source_id'], session['day'], 'reconstruction') or p['purpose'] not in ('day_ahead', 'intraday') or p['analysis'].get('counterfactual') or p['analysis'].get('material_excluded'):
        raise ValueError('采用方案不属于本轮可核对范围')
    bundle = c.execute('SELECT * FROM energy_bundle WHERE id=?', (p['bundle_id'],)).fetchone()
    bindings = c.execute("SELECT detail FROM energy_action WHERE kind='simulation_bundle_bound' AND object_id=?", (p['bundle_id'],)).fetchall()
    if not bundle or len(bindings) != 1:
        raise ValueError('采用方案缺唯一的本轮固定输入关联')
    bound = json.loads(bindings[0]['detail'])
    if (bundle['source_id'], bundle['day'], instant(bundle['cutoff_at'])) != (session['source_id'], session['day'], instant(p['cutoff_at'])) or bound.get('session_id') != session['id'] or bound.get('source_id') != session['source_id'] or bound.get('day') != session['day'] or instant(bound.get('cutoff')) != instant(p['cutoff_at']):
        raise ValueError('采用方案与固定输入的来源、轮次或截止不一致')
    refs = {r['module']: r['run_id'] for r in c.execute('SELECT * FROM energy_bundle_module WHERE bundle_id=?', (p['bundle_id'],))}
    if set(refs) != set(MODULES) or any(p['runs'].get(m) != refs[m] for m in MODULES):
        raise ValueError('采用方案的四项运行关联与固定输入不一致')
    runs = {}
    for module, rid in refs.items():
        if rid is None:
            continue
        run = c.execute('SELECT * FROM energy_run WHERE id=?', (rid,)).fetchone()
        if not run:
            raise ValueError('采用方案关联的运行不存在')
        run = dict(run)
        inputs = json.loads(run['input_json'])
        model = c.execute('SELECT * FROM energy_model WHERE id=?', (run['model_id'],)).fetchone()
        protocol='last_day_online_v1'
        expected_model=session['model_ids'].get(module)
        pre=module=='price_update' and inputs.get('stage')=='pre_declaration'
        if inputs.get('joint_protocol'):
            from .energy_joint_contract import PROTOCOL as current_joint_protocol,READABLE_PROTOCOLS,contract_issue
            joint_protocol=inputs.get('joint_protocol')
            spec={**dict(model),'manifest':json.loads(model['manifest'])} if model else None
            stages={'pv_day':'day_power_feedback','price_day':'day_price_final','pv_update':'intraday_power','price_update':'intraday_price'}
            if joint_protocol==current_joint_protocol:stages['pv_day']='day_power_physical'
            role=module
            if pre:
                if p['purpose']!='day_ahead' or run['cutoff_at']!=session['policy']['day_ahead_cutoff']:
                    raise ValueError('申报前价差仅可核对同一日前起报')
                role='price_predeclaration'
                stages[module]='pre_declaration'
                if not spec or spec['manifest'].get('joint_role')!=role or spec['manifest'].get('joint_graph_key')!=session.get('joint_graph_key'):
                    raise ValueError('独立价差登记不属于本次协同图')
                expected_model=spec['id']
            if joint_protocol not in READABLE_PROTOCOLS or not spec or contract_issue(spec) or session.get('joint_protocol')!=joint_protocol or inputs.get('joint_graph_key')!=session.get('joint_graph_key') or inputs.get('joint_role')!=role or inputs.get('stage')!=stages[module]:raise ValueError('采用模型的协同图、角色或最终阶段不一致')
            protocol=joint_protocol
        if not model or (run['source_id'], run['day'], run['module'], run['origin'], run['mode']) != (session['source_id'], session['day'], module, 'inference', 'reconstruction') or model['source_id'] != session['source_id'] or model['module'] != module or expected_model != run['model_id'] or inputs.get('session_id') != session['id'] or inputs.get('model_id') != run['model_id'] or inputs.get('protocol') != protocol or inputs.get('policy_hash') != session['policy']['policy_hash'] or instant(inputs.get('simulated_available_at')) != instant(run['cutoff_at']) or instant(run['cutoff_at']) > instant(p['cutoff_at']):
            raise ValueError('采用模型运行与本轮来源、冻结模型或输入截止不一致')
        if module.endswith('update') and (not refs[module.replace('update', 'day')] or run['baseline_id'] != refs[module.replace('update', 'day')] or inputs.get('baseline_run_id') != run['baseline_id']):
            raise ValueError('日内修订没有绑定本版同一日前基线')
        run['pre_declaration']=pre
        run['model_name'] = model['name']
        run['predictions'] = {r['start_at']: dict(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?', (rid,))}
        runs[module] = run
    p.update(archive=dict(archive), validated_runs=runs)
    return p


def _adoptions(c, session, rows, observed, stamp):
    targets = {r['start_at']: r for r in rows}
    mapping = {start: None for start in targets}
    plans = {}
    records = c.execute('SELECT * FROM energy_action WHERE kind=? AND json_extract(detail,\'$.session_id\')=? ORDER BY id', (CONFIRMATION, session['id']))
    for action_row in records:
        r = json.loads(action_row['detail'])
        pid = r.get('plan_id')
        if not isinstance(pid, str) or action_row['object_id'] != pid:
            raise ValueError('采用回执的方案关联不一致')
        if pid not in plans:
            plans[pid] = _plan(c, session, pid)
        p = plans[pid]
        simulated, actual = instant(r.get('simulated_confirmed_at')), instant(r.get('actual_confirmed_at'))
        starts = r.get('starts')
        if not isinstance(starts, list) or not starts or any(not isinstance(x, str) or instant(x) not in targets for x in starts) or len(starts) != len({instant(x) for x in starts}):
            raise ValueError('采用回执的目标时段不属于本轮原生范围')
        by = {instant(x['start']): x for x in p['points']}
        if len(by) != len(p['points']) or any(instant(x) not in by or instant(by[instant(x)]['end']) != targets[instant(x)]['end_at'] for x in starts):
            raise ValueError('采用时段与原归档区间不一致')
        if simulated < instant(p['cutoff_at']) or actual < instant(p['archive']['created_at']) or actual > instant(action_row['at']) or action_row['actor'] != p['archive']['actor'] or any(instant(run['created_at']) > actual for run in p['validated_runs'].values()):
            raise ValueError('采用确认时刻、操作身份或模型生成顺序不一致')
        effective = simulated
        if session.get('clock_policy') == WALL_POLICY:
            from .energy_wallclock import clock
            wall = clock(session['day'], actual)
            if wall['cycle_day'] != session['cycle_day'] or actual < instant(session['created_at']):
                raise ValueError('采用确认不属于所选北京时间轮次')
            # A batch stamped at 09:00 but confirmed at 09:20 cannot adopt 09:00.
            projected = datetime.fromisoformat(instant(wall['source_now'])).replace(microsecond=datetime.fromisoformat(actual).microsecond).isoformat()
            effective = max(simulated, projected)
        if actual > instant(stamp) or effective > observed:
            continue
        for raw_start in starts:
            start = instant(raw_start)
            if effective > start:
                continue
            previous = mapping[start]
            if previous and (effective, action_row['id']) <= (previous['effective_at'], previous['confirmation_id']):
                continue
            mapping[start] = {'plan_id': pid, 'plan_version': p['version'], 'bundle_id': p['bundle_id'],
                              'confirmation_id': action_row['id'], 'purpose': p['purpose'],
                              'simulated_confirmed_at': simulated, 'actual_confirmed_at': actual,
                              'effective_at': effective, 'reason': r.get('reason') or p['archive']['reason'],
                              'archive_hash': p['archive']['snapshot_hash']}
    return mapping, plans


def _number(value):
    try:
        return finite(value) if value is not None else None
    except ValueError:
        return None


def _equal(a, b):
    return a is not None and b is not None and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-7)


def _predictions(p, point, row, metadata, policy):
    values = dict.fromkeys(PREDICTED)
    gaps, refs = [], []
    fields = {'pv_day': 'baseline_pv', 'pv_update': 'updated_pv', 'price_day': 'baseline_price', 'price_update': 'updated_price'}
    qualified = {}
    for module, field in fields.items():
        run = p['validated_runs'].get(module)
        prediction = run['predictions'].get(row['start_at']) if run else None
        if run and run.get('pre_declaration'):
            field='pre_declaration_price_reference'
        saved = _number(point.get(field))
        valid = bool(prediction and prediction['end_at'] == row['end_at'] and _equal(saved, _number(prediction['predicted'])))
        qualified[module] = saved if valid else None
        if saved is not None and not valid:
            gaps.append(MODULES[module]['name'] + '缺同点运行依据或原值不一致')
        elif saved is None and (module.endswith('day') or p['purpose'] == 'intraday'):
            gaps.append(MODULES[module]['name'] + '缺本版同点输出，未借用其他版本')
        if run:
            refs.append({'module': module, 'name': run['model_name'], 'run_id': run['id'], 'model_id': run['model_id'],
                         'baseline_run_id': run['baseline_id'], 'input_cutoff': run['cutoff_at'], 'created_at': run['created_at'], 'point_available': valid})
    values.update(power_baseline=qualified['pv_day'], power_updated=qualified['pv_update'], day_model=qualified['price_day'], rt_model=qualified['price_update'])
    power_run = p['validated_runs'].get('pv_update')
    power_point = power_run['predictions'].get(row['start_at']) if power_run else None
    if qualified['pv_update'] is not None:
        residual = _number(power_point['correction']) if power_point else None
        base = qualified['pv_day']
        if not power_point or not _equal(_number(power_point['baseline_value']), base) or residual is None or base is None or not _equal(qualified['pv_update'], max(0, base + residual)):
            qualified['pv_update'] = values['power_updated'] = None
            gaps.append('日内功率修订与本版日前基线、残差不能对应')
    model_power = qualified['pv_update'] if point.get('updated_pv') is not None else qualified['pv_day']
    values['power_model'] = model_power if _equal(_number(point.get('model_pv')), model_power) else None
    values['power_adopted'] = _number(point.get('pv'))
    values['day_adopted' if p['purpose'] == 'day_ahead' else 'rt_adopted'] = _number(point.get('price'))
    spread_run = p['validated_runs'].get('price_update')
    prediction = spread_run['predictions'].get(row['start_at']) if spread_run else None
    spread = _number(point.get('spread'))
    if prediction and _equal(spread, _number(prediction['correction'])) and _equal(_number(prediction['baseline_value']), values['day_model']) and _equal(values['rt_model'], values['day_model'] + spread if values['day_model'] is not None and spread is not None else None):
        values['spread_model'] = spread
    elif spread is not None or values['rt_model'] is not None:
        values['rt_model'] = None
        gaps.append('实时模型价与同点日前基线、价差不能对应')
    if spread_run and spread_run.get('pre_declaration'):
        values['predeclaration_spread']=values['spread_model']
        values['predeclaration_reference']=values['rt_model']
        values['spread_model']=values['rt_model']=None
    anchor = point.get('price_anchor') or {}
    anchor_info = {'state': 'missing', 'value': None, 'reason': '本采用版本未保存已知出清锚点'}
    if anchor.get('kind') == 'cleared_day_ahead':
        at_decision = observation_values(metadata, disclose(row, p['cutoff_at'], policy)['values'])['values'].get('dam_lmp')
        anchored = at_decision + values['spread_model'] if at_decision is not None and values['spread_model'] is not None else None
        if _equal(_number(anchor.get('value')), at_decision) and _equal(_number(anchor.get('business_value')), anchored):
            values['rt_anchor'] = anchored
            anchor_info = {'state': 'available', 'value': at_decision, 'reason': '原方案截止时已揭示的合格日前出清价，与本版价差相加'}
        else:
            anchor_info['reason'] = '原出清锚在决策截止未揭示、角色不合格或与原派生值不一致'
            gaps.append(anchor_info['reason'])
    manual = point.get('manual') or {}
    return values, gaps, refs, anchor_info, {k: v.get('reason', '') for k, v in manual.items() if isinstance(v, dict)}


def _stats(errors):
    if not errors:
        return {'count': 0, 'mae': None, 'rmse': None, 'bias': None}
    return {'count': len(errors), 'mae': finite(math.fsum(abs(x) for x in errors) / len(errors)),
            'rmse': finite(math.sqrt(math.fsum(x*x for x in errors) / len(errors))), 'bias': finite(math.fsum(errors) / len(errors))}


def _comparisons(points):
    result = []
    for i, (target, name, unit, left, left_name, right, right_name, actual) in enumerate(COMPARISONS):
        paired = [p for p in points if p['values'][actual] is not None and p['values'][left] is not None and (right is None or p['values'][right] is not None)]
        a = _stats([p['values'][left] - p['values'][actual] for p in paired])
        b = _stats([p['values'][right] - p['values'][actual] for p in paired]) if right else None
        result.append({'key': str(i), 'target': target, 'name': name, 'unit': unit, 'left': left, 'left_name': left_name,
                       'right': right, 'right_name': right_name, 'actual': actual, 'count': len(paired),
                       'starts': [p['start'] for p in paired], 'left_metrics': a, 'right_metrics': b,
                       'mae_change': finite(b['mae'] - a['mae']) if b and paired else None})
    return result


def preview(path, source_id, session_id, observed_until, access):
    with opened(path) as c:
        return _preview(c, source_id, session_id, observed_until, access)


def _preview(c, source_id, session_id, observed_until, access):
    session, original, rows = _scope(c, source_id, session_id, access)
    stamp = now()
    available = _available_until(c, session, stamp)
    observed = instant(observed_until)
    if observed < session['policy']['start'] or observed > available:
        raise ValueError('观察截止须在本轮目标日内，且不能晚于服务器核验的实际可得时刻')
    mapping, plans = _adoptions(c, session, rows, observed, stamp)
    points = []
    for row in rows:
        visible = disclose(row, observed, session['policy'])
        observations = observation_values(original['metadata'], visible['values'])
        adoption = mapping[row['start_at']]
        values = dict.fromkeys((*PREDICTED, *ACTUALS))
        actual_status = {}
        for label, field in ACTUALS.items():
            qualification = observations['qualifications'][field]
            revealed = row['end_at'] <= observed and visible['evidence'].get(field, {}).get('available') is True
            values[label] = observations['values'].get(field) if revealed else None
            state = 'not_revealed' if not revealed else 'available' if qualification['eligible'] else 'missing' if qualification['code'] == 'missing_value' else 'ineligible'
            actual_status[label] = {'state': state, 'reason': '原区间尚未结束或原值尚未揭示' if not revealed else qualification['reason'], 'role_name': qualification['role_name']}
        gaps, refs, anchor, manual = [], [], None, {}
        if adoption:
            plan = plans[adoption['plan_id']]
            point = next(p for p in plan['points'] if instant(p['start']) == row['start_at'])
            predicted, gaps, refs, anchor, manual = _predictions(plan, point, row, original['metadata'], session['policy'])
            values.update(predicted)
        else:
            gaps.append('此时段开始前没有本轮有效采用确认，未用末版回填')
        forecast = None
        declarations = [f for f in original['metadata'].get('fields', []) if f.get('key') == 'solar_da_forecast_mw']
        if len(declarations) == 1 and declarations[0].get('role') == 'external_forecast' and declarations[0].get('unit') == 'MW':
            forecast = _number(visible['values'].get('solar_da_forecast_mw'))
        points.append({'start': row['start_at'], 'end': row['end_at'], 'adoption': adoption, 'values': values,
                       'actual_status': actual_status, 'model_refs': refs, 'price_anchor': anchor,
                       'manual_reasons': manual, 'source_forecast_power': forecast, 'gaps': gaps})
    comparisons = _comparisons(points)
    paired_starts = {start for item in comparisons for start in item['starts']}
    elapsed = sum(r['end_at'] <= observed for r in rows)
    complete = elapsed == 24 and len(paired_starts) == 24 and all(mapping.values()) and all(
        all(p['values'][key] is not None for key in ACTUALS) and
        all(p['values'][key] is not None for key in ('power_baseline', 'power_model', 'power_adopted', 'day_model')) and
        (p['adoption']['purpose'] != 'intraday' or all(p['values'][key] is not None for key in ('power_updated', 'spread_model', 'rt_model', 'rt_adopted')))
        for p in points)
    return {'protocol': PROTOCOL, 'id': None, 'source_id': source_id, 'source_hash': original['content_hash'],
            'source_metadata_hash': original['meta_hash'], 'source_mode': original['metadata'].get('source_mode', 'public_reference'),
            'session_id': session_id, 'source_day': session['day'], 'cycle_day': session.get('cycle_day'), 'round': session['round'],
            'clock_policy': session.get('clock_policy', 'accelerated_replay_v1'), 'observed_until': observed, 'available_until': available,
            'computed_at': stamp, 'created_at': None, 'reason': None, 'state': 'complete' if complete else 'partial' if paired_starts else 'empty',
            'coverage': {'expected': 24, 'elapsed': elapsed, 'adopted': sum(bool(x) for x in mapping.values()),
                         'paired': len(paired_starts), 'versions': len({x['plan_id'] for x in mapping.values() if x})},
            'points': points, 'comparisons': comparisons, 'can_save': bool(paired_starts),
            'net_revenue': None, 'estimated_energy_mwh': None, 'formal_settlement': False, 'physical_execution_confirmed': False,
            'notice': '逐时工作台采用履历与已揭示实绩的研究核对；不同于单一固定方案复盘，不证明真实交易执行。功率未当作计量电量，未计算费用、净收益或多轮累计金额。'}


def save(path, body, actor, key, access):
    if not isinstance(body, dict) or set(body) != {'source_id', 'session_id', 'observed_until', 'reason'}:
        raise ValueError('全天复盘只接受来源、轮次、观察截止与保存说明')
    from .energy_workflow import reason
    body = {**body, 'observed_until': instant(body['observed_until']), 'reason': reason(body['reason'])}
    _access(access, body['source_id'], actor)
    payload = {'operation': PROTOCOL, 'body': body}
    with opened(path, write=True) as c:
        _scope(c, body['source_id'], body['session_id'], access)
        prior = command_result(c, key, actor, payload)
        if prior:
            return _saved(c, prior['id'], body['source_id'], body['session_id'], access)
        report = _preview(c, body['source_id'], body['session_id'], body['observed_until'], access)
        if not report['can_save']:
            raise ValueError('没有同目标的采用参考或模型与合格实绩共同样本，不能保存成功复盘')
        report.update(id=ident('daily_review'), created_at=now(), reason=body['reason'])
        report['snapshot_hash'] = digest(report)
        action(c, actor, PROTOCOL, body['session_id'], report)
        remember(c, key, actor, payload, {'id': report['id']})
        return report


def _saved(c, snapshot_id, source_id, session_id, access):
    session, original, _ = _scope(c, source_id, session_id, access)
    row = c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,\'$.id\')=?', (PROTOCOL, session_id, snapshot_id)).fetchone()
    if not row:
        raise ValueError('此快照不属于所选来源和轮次')
    report = json.loads(row['detail'])
    if report.get('protocol') != PROTOCOL or report.get('source_id') != source_id or report.get('session_id') != session_id or report.get('source_hash') != original['content_hash'] or report.get('source_metadata_hash') != original['meta_hash'] or digest({k: v for k, v in report.items() if k != 'snapshot_hash'}) != report.get('snapshot_hash'):
        raise ValueError('保存快照的范围或内容校验失败')
    checked = {}
    for point in report['points']:
        adopted = point['adoption']
        if adopted:
            pid = adopted['plan_id']
            if pid not in checked:
                checked[pid] = _plan(c, session, pid)
            if checked[pid]['archive']['snapshot_hash'] != adopted['archive_hash']:
                raise ValueError('原采用版本的归档关联校验失败')
            confirmation = c.execute('SELECT object_id,detail FROM energy_action WHERE id=? AND kind=?', (adopted['confirmation_id'], CONFIRMATION)).fetchone()
            original_adoption = json.loads(confirmation['detail']) if confirmation else {}
            if not confirmation or confirmation['object_id'] != pid or original_adoption.get('session_id') != session_id or original_adoption.get('plan_id') != pid or point['start'] not in [instant(x) for x in original_adoption.get('starts', [])] or instant(original_adoption.get('actual_confirmed_at')) != adopted['actual_confirmed_at'] or instant(original_adoption.get('simulated_confirmed_at')) != adopted['simulated_confirmed_at']:
                raise ValueError('原快照与逐时采用确认的关联校验失败')
    return report


def detail(path, snapshot_id, source_id, session_id, access):
    with opened(path) as c:
        return _saved(c, snapshot_id, source_id, session_id, access)


def listing(path, source_id, session_id, page, access):
    if type(page) is not int or page < 0:
        raise ValueError('页码须为非负整数')
    with opened(path) as c:
        _scope(c, source_id, session_id, access)
        total = c.execute('SELECT count(*) FROM energy_action WHERE kind=? AND object_id=?', (PROTOCOL, session_id)).fetchone()[0]
        rows = c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 5 OFFSET ?', (PROTOCOL, session_id, page*5)).fetchall()
        items = []
        for row in rows:
            report = _saved(c, json.loads(row['detail'])['id'], source_id, session_id, access)
            items.append({k: report[k] for k in ('id', 'session_id', 'source_id', 'source_day', 'cycle_day', 'round', 'observed_until', 'created_at', 'state', 'coverage', 'reason')})
        return {'items': items, 'total': total, 'page': page, 'page_size': 5}
