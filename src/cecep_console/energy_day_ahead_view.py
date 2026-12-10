"""Read fixed day-ahead results without starting or depending on intraday jobs.

Original recorded predictions are research references, never proof of D-1
publication and never injected into the current simulation's model outputs.
"""
import json

from .energy_contracts import MODULES, instant
from .energy_store import digest, now, source
from .energy_views import context, rows_for_day
from .energy_simulation_time import make_policy, disclose

DAY_MODULES = ('pv_day', 'price_day')


def _selected(c, sid, day, module, session, mode, policy, bound_runs=None):
    from .energy_core_call_contract import route_issue
    from .energy_prediction_qualification import qualified_run
    from .energy_simulation import get_state
    if session:
        rid = bound_runs.get(module) if bound_runs is not None else get_state(c, session['id'])['runs'].get(module)
        row = c.execute('SELECT * FROM energy_run WHERE id=?', (rid,)).fetchone() if rid else None
        if row:
            run = dict(row)
            from .energy_intraday_forecaster import fixed_reference
            if fixed_reference(session,row):return run, 'saved_research'
            model = c.execute('SELECT manifest FROM energy_model WHERE id=?', (run['model_id'],)).fetchone()
            bound = json.loads(run['input_json'])
            if (run['source_id'], run['day'], run['module']) == (sid, day, module) and run['mode'] == mode and run['origin'] == 'inference' and bound.get('session_id') == session['id'] and instant(run['cutoff_at']) <= policy['day_ahead_cutoff'] and model and not route_issue({'module':module, 'manifest':json.loads(model['manifest'])}) and (mode != 'strict' or qualified_run(c,run,policy['day_ahead_cutoff'])):
                return run, 'fixed_model'
    if bound_runs is not None:return None,'missing'
    if session and session.get('joint_protocol'):return None,'missing'
    if mode == 'strict':
        for row in c.execute('SELECT * FROM energy_run WHERE source_id=? AND day=? AND module=? AND mode=? ORDER BY rowid', (sid, day, module, mode)):
            run = dict(row)
            if qualified_run(c, run, policy['day_ahead_cutoff']):
                return run, 'fixed_model'
        return None, 'missing'
    # The first original recorded version stays fixed even if later inference
    # or another research run is appended while the page is being viewed.
    for row in c.execute("SELECT * FROM energy_run WHERE source_id=? AND day=? AND module=? AND mode='reconstruction' AND origin='recorded' ORDER BY rowid", (sid, day, module)):
        run = dict(row)
        if json.loads(run['input_json']).get('session_id'):
            continue
        model = c.execute('SELECT manifest FROM energy_model WHERE id=?', (run['model_id'],)).fetchone()
        if model and not route_issue({'module':module, 'manifest':json.loads(model['manifest'])}):
            return run, 'saved_research'
    return None, 'missing'


def read(c, sid, day, cutoff, mode='reconstruction', *, bound_session=None, bound_runs=None,wall_at=None):
    from .energy_simulation import latest_session
    from .energy_observations import observation_values
    from .energy_wallclock import clock
    if mode not in ('reconstruction', 'strict'):
        raise ValueError('请选择历史研究或严格事前核验')
    original = source(c, sid)
    last = c.execute('SELECT max(substr(start_at,1,10)) FROM energy_interval WHERE source_id=?', (sid,)).fetchone()[0]
    session = bound_session if bound_session is not None else latest_session(c, sid) if day == last else None
    policy = session['policy'] if session and session['day'] == day else make_policy(day)
    wall = {**clock(day, wall_at or now()), 'is_current_cycle':True} if day == last else None
    observed = wall['source_batch'] if wall else min(instant(cutoff), policy['end'])
    observed = max(observed, policy['day_ahead_cutoff'])
    ctx = context(c, sid, day, observed, mode)
    selected = {m:_selected(c, sid, day, m, session, mode, policy,bound_runs) for m in DAY_MODULES}
    predictions = {m:{r['start_at']:dict(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?', (run['id'],))} if run else {} for m, (run, _) in selected.items()}
    for point, raw in zip(ctx['points'], rows_for_day(c, sid, day)):
        visible = disclose(raw, observed, policy)
        identity = {f['key']:json.loads(raw['values_json']).get(f['key']) for f in original['metadata']['fields'] if f.get('role') in ('identity', 'location', 'timestamp')}
        values = observation_values(original['metadata'], {**visible['values'], **identity})['values']
        pv = values.get('solar_actual_mw')
        if mode == 'reconstruction':
            point.update(values=visible['values'], observation_values=values, field_availability=visible['evidence'], actual_visible=any(v is not None for v in values.values()), pv_comparison=max(0,pv) if pv is not None else None)
        point['predictions'] = {m:None for m in MODULES}
        for module in DAY_MODULES:
            p = predictions[module].get(point['start'])
            if p:
                point['predictions'][module] = {'value':p['predicted'], 'raw':p['raw_prediction'], 'baseline':p['baseline_value'], 'correction':p['correction'],'lower':p['lower_value'],'upper':p['upper_value'],'interval_target':'adopted','interval_kind':'conditional_quantiles_10_90' if session and session.get('joint_protocol') else 'saved_range'}
    kinds = {m:kind for m, (_, kind) in selected.items()}
    for item in ctx['coverage']:
        module = item['key']; run, kind = selected.get(module, (None, 'intraday'))
        item.update(count=len(predictions.get(module, {})), run_id=run['id'] if run else None, callable=False,
                    status='已保存日前预测（历史研究）' if kind=='saved_research' else '本轮日前模型预测' if kind=='fixed_model' else '未保存该日日前结果' if kind=='missing' else '日内滚动结果在对应功能查看',
                    reason='固定保存版，不随日内时点重新计算；原发布时间未留存，不作为严格事前证明。' if kind=='saved_research' else '读取已固定版本，不调用预测任务。')
    baseline_key = digest({m:run['id'] if run else None for m,(run,_) in selected.items()})
    ctx.update(plans=[], context_key=digest([sid,day,observed,baseline_key]),
               day_ahead_baseline={'name':'日前固定基线 · 原保存预测（历史研究）' if 'saved_research' in kinds.values() else '本轮日前量价预测', 'information_cutoff':policy['day_ahead_cutoff'], 'observation_cutoff':observed, 'baseline_key':baseline_key, 'kinds':kinds, 'wall_clock':wall, 'new_inference_performed':False, 'current_model_inference':all(k=='fixed_model' for k in kinds.values()),'historical_publication_verified':False},
               publication_status='原保存日前预测与当前可见观测分别展示；不声明历史预测实际发布时点。')
    return ctx
