"""Explicit read-only playback of original saved four-module results.

This view never starts inference or replaces the simulation's qualified outputs.
Its observation window is independent of the prediction versions being viewed.
"""
import json
import math

from .energy_contracts import MODULES, hours, instant
from .energy_store import digest, source
from .energy_views import context, rows_for_day
from .energy_observations import observation_values
from .energy_simulation_time import make_policy, disclose


def _original_run(c, sid, day, module):
    from .energy_core_call_contract import route_issue
    for row in c.execute("SELECT * FROM energy_run WHERE source_id=? AND day=? AND module=? AND mode='reconstruction' AND origin='recorded' ORDER BY rowid", (sid, day, module)):
        run = dict(row)
        if json.loads(run['input_json']).get('session_id'):
            continue
        model = c.execute('SELECT manifest FROM energy_model WHERE id=?', (run['model_id'],)).fetchone()
        if model and not route_issue({'module':module, 'manifest':json.loads(model['manifest'])}):
            return run
    return None


def read(c, sid, day, cutoff):
    original = source(c, sid)
    policy = make_policy(day)
    observed = min(instant(cutoff), hours(day)[-1]['end'])
    if observed < policy['day_ahead_cutoff']:
        raise ValueError('观察范围早于所选日期的回放起点')
    ctx = context(c, sid, day, observed, 'reconstruction')
    runs = {m:_original_run(c, sid, day, m) for m in MODULES}
    excluded = {}
    for update, baseline in (('pv_update','pv_day'), ('price_update','price_day')):
        if runs[update] and (not runs[baseline] or runs[update]['baseline_id'] != runs[baseline]['id']):
            runs[update] = None
            excluded[update] = '原保存修订与所选日前基线不匹配，未用其他版本补齐。'
    predicted = {m:{r['start_at']:dict(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?', (run['id'],))} if run else {} for m,run in runs.items()}
    for point,raw in zip(ctx['points'], rows_for_day(c,sid,day)):
        visible = disclose(raw,observed,policy)
        raw_values = json.loads(raw['values_json'])
        identity = {f['key']:raw_values.get(f['key']) for f in original['metadata']['fields'] if f.get('role') in ('identity','location','timestamp')}
        values = observation_values(original['metadata'],{**visible['values'],**identity})['values']
        pv = values.get('solar_actual_mw')
        point.update(values=visible['values'],observation_values=values,field_availability=visible['evidence'],
                     actual_visible=any(v is not None for v in values.values()),pv_comparison=max(0,pv) if pv is not None else None,
                     predictions={m:None for m in MODULES})
        for module in MODULES:
            p = predicted[module].get(point['start'])
            if p and isinstance(p['predicted'],(int,float)) and math.isfinite(p['predicted']):
                point['predictions'][module] = {'value':p['predicted'],'raw':p['raw_prediction'],'baseline':p['baseline_value'],'correction':p['correction']}
    for item in ctx['coverage']:
        module = item['key']; run = runs[module]
        item.update(count=sum(p['predictions'][module] is not None for p in ctx['points']),run_id=run['id'] if run else None,callable=False,
                    status='已保存历史结果' if run else '该日未保存对应预测',
                    reason=excluded.get(module,'读取原保存版本，未执行新预测。' if run else '已有基础资料仍可查看，不以实际值或其他模型补造预测。'))
    refs = {m:run['id'] if run else None for m,run in runs.items()}
    ctx.update(plans=[],context_key=digest(['saved_core_playback_v1',sid,day,observed,refs]),
               history_view={'name':'历史回看 · 已保存预测与实绩','observed_until':observed,'full_day_observation':observed>=policy['end'],
                             'new_inference_performed':False,'historical_publication_verified':False,'run_ids':refs},
               publication_status='历史保存结果回看；不作为本轮新预测或严格事前效果证明。')
    return ctx
