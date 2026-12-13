"""Freeze saved forecasts and qualified observations without requiring a plan."""
import json
import math
from datetime import date, timedelta

from .energy_contracts import MODULES, instant, hours
from .energy_store import source, now
from .energy_observations import observation_values


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def _published(c,scope,session,captured_at):
    """Only runs attached to a completed step, not a partially computed graph."""
    if not session or not session.get('joint_protocol'):
        return None
    rows=c.execute("""SELECT b.id,b.purpose,m.module,m.run_id
        FROM energy_bundle b JOIN energy_action a ON a.object_id=b.id
        JOIN energy_bundle_module m ON m.bundle_id=b.id
        WHERE a.kind='simulation_bundle_bound' AND json_extract(a.detail,'$.session_id')=?
        AND json_extract(a.detail,'$.state')='ready' AND b.source_id=? AND b.day=? AND b.mode=?
        AND b.cutoff_at<=? AND b.created_at<=? AND a.at<=? AND m.state='succeeded'
        ORDER BY b.cutoff_at DESC,a.id DESC""",
        (session['id'],scope['source_id'],session['day'],scope['mode'],scope['observed_until'],captured_at,captured_at))
    bundles={}
    for r in rows:
        bundles.setdefault((r['purpose'],r['id']),{})[r['module']]=r['run_id']
    day=next((b for (stage,_),b in bundles.items() if stage=='day_ahead' and all(b.get(k) for k in ('pv_day','price_day','price_update'))),{})
    result={k:day[k] for k in ('pv_day','price_day') if k in day}
    if day:
        result['price_predeclaration']=day['price_update']
        for (stage,_),b in bundles.items():
            if (stage=='intraday' and all(b.get(m)==day[m] for m in ('pv_day','price_day'))
                    and b.get('pv_update') and b.get('price_update') and b['price_update']!=day['price_update']):
                result.update(pv_update=b['pv_update'],price_update=b['price_update'])
                break
    return result


def period_sessions(c,anchor,days,captured_at):
    """Keep the explicit round. Earlier days need a completed, compatible round."""
    from .energy_simulation import SESSION,STATE
    selected={anchor['day']:anchor}
    for row in c.execute("""SELECT object_id,detail FROM energy_action WHERE kind=? AND at<=?
            AND json_extract(detail,'$.source_id')=? ORDER BY id DESC""",(SESSION,captured_at,anchor['source_id'])):
        entry=json.loads(row['detail']);day=entry['day']
        if day not in days or day>=anchor['day'] or day in selected:continue
        if any(entry.get(k)!=anchor.get(k) for k in ('source_hash','model_ids','joint_protocol','joint_graph_key','clock_policy','rolling_window_hours')):continue
        state=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND at<=? ORDER BY id DESC LIMIT 1',
                        (STATE,row['object_id'],captured_at)).fetchone()
        if state and json.loads(state[0]).get('state') in ('ended','ended_incomplete'):
            selected[day]=entry
    return selected


def capture(c, scope, captured_at=None):
    captured_at = captured_at or now()
    original = source(c, scope['source_id'])
    session = None
    if scope.get('simulation_id'):
        from .energy_simulation import get_session
        session = get_session(c, scope['simulation_id'])
    coverage = c.execute('SELECT min(start_at),max(end_at) FROM energy_interval WHERE source_id=?', (scope['source_id'],)).fetchone()
    if not coverage[0]:
        raise ValueError('当前来源尚无资料，请先核对导入记录')
    first, last = max(scope['period_start'], coverage[0]), min(scope['period_end'], coverage[1])
    if first >= last:
        raise ValueError('请选择资料覆盖范围内的日期')
    days, day_cursor = [], date.fromisoformat(first[:10])
    while day_cursor.isoformat() < last[:10] or day_cursor.isoformat() == last[:10] and last[11:16] != '00:00':
        if day_cursor.isoformat() < scope['observed_until'][:10] or scope['observed_until'][11:16] != '00:00' and day_cursor.isoformat() == scope['observed_until'][:10]:
            days.append(day_cursor.isoformat())
        day_cursor += timedelta(days=1)
    points, references = [], []
    anchor=session
    sessions=period_sessions(c,anchor,days,captured_at) if anchor and scope.get('period') in ('week','month') else {anchor['day']:anchor} if anchor else {}
    for day in days:
        session=sessions.get(day)
        published=_published(c,scope,session,captured_at)
        if anchor and not session:published={}
        runs = {}
        for row in c.execute('SELECT * FROM energy_run WHERE source_id=? AND day=? AND mode=? ORDER BY rowid DESC', (scope['source_id'], day, scope['mode'])):
            run = dict(row)
            if published is not None and run['id']!=published.get(run['module']):
                continue
            if run['module'] not in MODULES or run['module'] in runs or instant(run['created_at']) > instant(captured_at):
                continue
            inputs = json.loads(run['input_json'])
            # The pre-declaration model shares the storage module with rolling
            # prices. It has its own deadline and must never fill an intraday gap.
            if inputs.get('stage') == 'pre_declaration' or inputs.get('forecast_use') == 'residual_history_input':
                continue
            if session:
                from .energy_intraday_forecaster import fixed_reference
                fixed=fixed_reference(session,run)
                if not fixed and (run['origin'] != 'inference' or inputs.get('session_id') != session['id']):
                    continue
                if run['model_id'] != session['model_ids'].get(run['module']):
                    continue
                if not fixed and (inputs.get('policy_hash') != session['policy']['policy_hash'] or instant(run['cutoff_at']) > scope['observed_until']):
                    continue
                if not fixed and (not inputs.get('simulated_available_at') or instant(inputs['simulated_available_at']) > scope['observed_until']):
                    continue
            elif inputs.get('session_id'):
                continue
            if scope['mode'] == 'strict':
                from .energy_prediction_qualification import qualified_run
                if not qualified_run(c, run, scope['observed_until']):
                    continue
            runs[run['module']] = run
        for update, baseline in (('pv_update', 'pv_day'), ('price_update', 'price_day')):
            if update in runs and (baseline not in runs or runs[update]['baseline_id'] != runs[baseline]['id']):
                del runs[update]
        predicted = {m: {r['start_at']: dict(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?', (run['id'],))} for m, run in runs.items()}
        references.extend({k: run[k] for k in ('id', 'source_id', 'model_id', 'module', 'day', 'mode', 'origin', 'baseline_id', 'cutoff_at', 'input_hash')} for run in runs.values())
        pre=None;pre_points={}
        if session and scope['mode']=='reconstruction':
            for r in c.execute("SELECT * FROM energy_run WHERE source_id=? AND day=? AND origin='inference' AND json_extract(input_json,'$.stage')='pre_declaration' ORDER BY rowid DESC",(scope['source_id'],day)):
                if published is not None and r['id']!=published.get('price_predeclaration'):continue
                data=json.loads(r['input_json'])
                if (data.get('session_id')==session['id'] and r['created_at']<=captured_at
                        and r['cutoff_at']==session['policy']['day_ahead_cutoff']
                        and r['mode']==scope['mode'] and r['module']=='price_update'
                        and r['baseline_id'] and r['baseline_id']==runs.get('price_day',{}).get('id')
                        and data.get('policy_hash')==session['policy']['policy_hash']
                        and data.get('simulated_available_at') and instant(data['simulated_available_at'])<=scope['observed_until']):
                    pre=dict(r);break
            if pre:
                pre_points={r['start_at']:dict(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?',(pre['id'],))}
                references.append({**{k:pre[k] for k in ('id','source_id','model_id','module','day','mode','origin','baseline_id','cutoff_at','input_hash')},'stage':'pre_declaration'})
        records = {r['start_at']: r for r in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)=? ORDER BY start_at', (scope['source_id'], day))}
        for hour in hours(day):
            start, end = hour['start'], hour['end']
            if start < first or start >= last:
                continue
            raw = records.get(start)
            values = json.loads(raw['values_json']) if raw else {}
            if session and raw:
                from .energy_simulation_time import disclose
                values = disclose(raw, scope['observed_until'], session['policy'])['values']
            elif scope['mode'] == 'strict' and raw:
                from .energy_time_policy import qualify_field
                timing = json.loads(raw['availability_json'])
                retained = {f['key']: values.get(f['key']) for f in original['metadata']['fields'] if f.get('role') in ('timestamp', 'identity', 'location')}
                values = {f['key']: qualify_field(values.get(f['key']), f, timing.get(f['key']), target_start=raw['start_at'], target_end=raw['end_at'], cutoff=scope['observed_until'])['value'] for f in original['metadata']['fields']}
                values.update(retained)
            actuals = observation_values(original['metadata'], values)['values'] if raw and end <= scope['observed_until'] else {}
            def value(module, key='predicted'):
                return number(predicted.get(module, {}).get(start, {}).get(key))
            power = number(actuals.get('solar_actual_mw'))
            point = {'start': start, 'end': end, 'purpose': 'intraday', 'sample_kind': 'forecast', 'missing_source_record': raw is None,
                'baseline_pv': value('pv_day'), 'updated_pv': value('pv_update'),
                'baseline_price': value('price_day'), 'updated_price': value('price_update'), 'spread': value('price_update', 'correction'),
                'model_pv': value('pv_update') if value('pv_update') is not None else value('pv_day'),
                'model_price': value('price_update') if value('price_update') is not None else value('price_day'),
                'pv': None, 'price': None, 'manual': {}, 'plan_version': None,
                'pv_actual': power if power is not None and power>=0 else None, 'raw_pv_actual': power,
                'power_quality':'negative_excluded' if power is not None and power<0 else 'valid' if power is not None else 'missing',
                'day_price_actual': number(actuals.get('dam_lmp')), 'rt_price_actual': number(actuals.get('rt_lmp')),
                'spread_actual': number(actuals.get('rt_minus_da_lmp')), 'price_actual': None,
                'price_error_parts': None, 'prediction_refs': {m: r['id'] for m, r in runs.items() if start in predicted[m]}}
            point['background_weather']={k:number(values.get(k)) if end<=scope['observed_until'] else None for k in ('cloud_cover','shortwave_radiation','temperature_2m')}
            if end<=scope['observed_until']:
                from .energy_market_diagnostics import observations,qualified_values
                point['market_context']=observations(qualified_values(original['metadata'],values,actuals))
                if point['market_context'].get('spread_ok') is False:
                    point['spread_actual']=None
            point['background_weather_role']='历史背景分组，不作为当时预报或因果证据'
            point['predeclaration_spread']=number(pre_points.get(start,{}).get('raw_prediction'))
            if pre and start in pre_points:point['prediction_refs']['price_predeclaration']=pre['id']
            points.append(point)
    paired_days=sorted({p['start'][:10] for p in points if paired_hours([p])})
    observed_days=sorted({p['start'][:10] for p in points if any(p.get(k) is not None for k in ('pv_actual','day_price_actual','rt_price_actual'))})
    coverage_days=dict(expected_days=days,observed_days=observed_days,paired_days=paired_days,
                       unpaired_days=sorted(set(days)-set(paired_days)),sessions={d:s['id'] for d,s in sessions.items()})
    return {'protocol': 'saved_forecast_observation_v1', 'source_id': scope['source_id'], 'captured_at': captured_at,'coverage_days':coverage_days,
            'observed_until': scope['observed_until'], 'mode': scope['mode'], 'runs': references, 'points': points}


def paired_hours(points):
    fields = (('baseline_pv', 'pv_actual'), ('updated_pv', 'pv_actual'), ('baseline_price', 'day_price_actual'), ('updated_price', 'rt_price_actual'), ('spread', 'spread_actual'))
    return sum(any(number(p.get(left)) is not None and number(p.get(right)) is not None for left, right in fields) for p in points)
