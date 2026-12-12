"""Offline NP15 direction challenger. No model fitting or price substitution.

The market series is hourly UTC. D-1 12:00 is a reconstruction policy, not
proof of the original publication timestamp. All comparable days end by D-2.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import numpy as np

VERSION = 'np15_predeclaration_direction_v1'
DAYS = 556
SUPPLY = ('load_da_forecast_mw', 'solar_da_forecast_mw', 'wind_da_forecast_mw')


def _prior_median(values, window=14):
    windows = np.lib.stride_tricks.sliding_window_view(values, window, axis=0)
    return np.median(windows[:-1], axis=-1)


def _day_peer(load, solar, wind, half_day):
    """On a one-sided day compare 64 similar daily profiles over 540 days."""
    total = solar.sum(axis=1)
    avg = load.mean(axis=1)
    profiles = np.column_stack((
        total[14:] / np.maximum(1., _prior_median(total)),
        wind[14:].mean(axis=1),
        avg[14:] - _prior_median(avg),
        (half_day[13:] < 0).mean(axis=1),
        np.diff(load.sum(axis=1))[13:],
        np.diff(total)[13:],
    ))
    past = profiles[:-2]
    q25, q75 = np.quantile(past, [.25, .75], axis=0)
    scale = np.maximum(q75 - q25, np.maximum(np.std(past, axis=0) * .35, .001))
    dist = np.minimum(np.abs((past - profiles[-1]) / scale), 4.).mean(axis=1)
    distance = dist + .15 * np.arange(541, 1, -1) / 540
    return np.argsort(distance, kind='stable')[:64]


def _hour_sign(load, solar, wind, half_day, signs):
    """Conditional sign departures from the 365-day same-hour frequency."""
    hour = np.arange(24)
    prior = signs.mean(axis=0)

    def lift(x):
        entries = np.broadcast_to(x[-367:], (367, 24))
        past, target = entries[:-2], entries[-1]
        equal = (past == target)
        rank = (past < target).mean(axis=0) + .5 * equal.mean(axis=0)
        order = np.argsort(past, axis=0, kind='stable')
        position = np.argsort(order, axis=0) / len(past)
        dist = np.where(equal, 0., np.abs(position - rank))
        selected = np.argsort(dist, axis=0, kind='stable')[:91]
        result = signs[selected, hour].mean(axis=0) - prior
        return np.where(equal.sum(axis=0) > 91, 0., result)

    def average(x):
        return x.mean(axis=1, keepdims=True)

    def deviation(x):
        return x[14:] - _prior_median(x)

    def relative(x):
        return deviation(x) / (np.abs(_prior_median(x)) + 50.)

    sun = (lift(relative(average(solar))) + lift(relative(solar)) +
           lift(deviation(solar)) + lift(np.diff(solar, axis=0))) / 4
    demand = (lift(deviation(load)) + lift(deviation(average(load))) +
              lift(np.diff(load, axis=0))) / 3
    breeze = (lift(deviation(wind)) + lift(relative(average(wind))) + lift(np.diff(wind, axis=0))) / 3
    recent = (lift(np.sign(half_day).mean(axis=1, keepdims=True)) +
              lift(np.median(half_day, axis=1, keepdims=True))) / 2
    return sun + demand + breeze + recent


def _daily_sign(load, solar, wind, signs):
    """Compare ranks of public day-ahead supply and demand, not actual output."""
    def rank(v):
        w = np.lib.stride_tricks.sliding_window_view(v, 29)
        return (w[:, :-1] <= w[:, [-1]]).mean(axis=1)[-367:]

    def lift(v):
        dist = np.abs(v[-367:-2] - v[-1]) + .01 * np.arange(366, 1, -1) / 366
        return signs[np.argsort(dist, kind='stable')[:64]].mean(axis=0) - signs.mean(axis=0)

    l, s, w = (x.sum(axis=1) for x in (load, solar, wind))
    sun_top = np.quantile(np.lib.stride_tricks.sliding_window_view(s, 28)[:-1], .9, axis=1)
    if np.min(sun_top[-367:]) <= 0:
        raise ValueError('历史日前光伏预报缺少有效幅度')
    ls, ss, ws = rank(l), rank(s), rank(w)
    dl, ds, dw = (rank(np.diff(v)) for v in (l, s, w))
    light = (lift(s[28:] / sun_top) + lift(ss) + lift(ds)) / 3
    demand = (lift(rank(l-s-w)) + lift(ls) + lift(dl)) / 3
    breeze = (lift(ws) + lift(dw)) / 2
    scarcity = (lift(ls-rank(s+w)) + lift(dl-ds) + lift(1-ss+ws)) / 3
    return .5 * (light + demand + breeze) + scarcity

def forecast(day, cutoff, da_forecasts, observed, raw, lower, upper):
    """Return a direction per hour using pre-cutoff observations only.

    da_forecasts is day-major through D inclusive, in SUPPLY order. observed is
    RT minus DA, from the same start through D-1 11:00 UTC inclusive. Raw and
    bounds must be forecasts for the spread itself, never the added RT price.
    """
    start = datetime.strptime(day, '%Y-%m-%d').replace(tzinfo=timezone.utc)
    if cutoff != (start - timedelta(hours=12)).isoformat():
        raise ValueError('仅支持前一日十二时的原生申报前截止')
    da = np.asarray(da_forecasts, dtype=float)
    earlier = np.asarray(observed, dtype=float)
    values, lo, hi = (np.asarray(v, dtype=float) for v in (raw, lower, upper))
    if da.shape != (DAYS, 24, 3) or earlier.shape != ((DAYS-2)*24 + 12,):
        raise ValueError('申报前历史范围不完整，或带入截止后的观测')
    if any(x.shape != (24,) for x in (values, lo, hi)):
        raise ValueError('须提供同轮完整的二十四点申报前价差及分位')
    if not all(np.isfinite(v).all() for v in (da, earlier, values, lo, hi)):
        raise ValueError('量价条件或历史样本缺失，不补造信号')
    if np.any(lo > values) or np.any(hi < values):
        raise ValueError('申报前原始分位次序异常')
    load, solar, wind = (da[:, :, i].copy() for i in range(3))
    history = earlier[:-12].reshape(-1, 24)
    half_day = np.vstack([history[:, :12], earlier[-12:]])
    one_sided = bool((values > 0).all() or (values < 0).all())
    if one_sided:
        indices = _day_peer(load, solar, wind, half_day)
        scores = np.sign(history[-540:][indices]).mean(axis=0)
        method = 'similar_day'
    else:
        signs = np.sign(history[-365:])
        base = .5*(signs.mean(axis=0) + signs[-180:].mean(axis=0))
        hourly = base + _hour_sign(load, solar, wind, half_day, signs)
        # Resolve an exactly tied hourly vote with the normalized frozen signal.
        scaled = np.clip(1.8 * values / np.maximum(hi-lo, .001), -1, 1)
        hourly = np.where(np.abs(hourly) > 1e-9, hourly, scaled)
        daily = base + _daily_sign(load, solar, wind, signs)
        scores = .5*(hourly + daily)
        method = 'hour_and_day'
    gate = (lo <= 0) & (hi >= 0) & (np.abs(scores) > 1e-9)
    directions = np.sign(np.where(gate, scores, values)).astype(int)
    return {'version': VERSION, 'day': day, 'cutoff': cutoff, 'method': method,
            'signals': directions.tolist(), 'scores': scores.tolist(),
            'uses_history': gate.tolist(), 'native_direction': np.sign(values).astype(int).tolist(),
            'strict_pit': False, 'quantity_or_price_changed': False}


def from_inputs(day, native_input, future_points, da_forecasts, observed):
    """Check the deployed forecast role and the native time axis before scoring."""
    from .energy_joint_contract import PROTOCOL
    from .energy_simulation_time import make_policy
    policy = make_policy(day)
    origin = datetime.fromisoformat(policy["day_ahead_cutoff"])
    if (native_input.get("role") != "price_predeclaration" or native_input.get("protocol") != PROTOCOL
            or native_input.get("indices") != list(range(12, 36))
            or native_input.get("horizon_start") != origin.isoformat()
            or native_input.get("horizon") != 36 or len(future_points) != 36):
        raise ValueError('仅接受当前同一轮的申报前价差原始输出')
    if any((origin + timedelta(hours=i)).isoformat() != row.get('start')
           for i, row in enumerate(future_points)):
        raise ValueError('价差时段错位或缺失')
    if len(observed) != (DAYS-2)*24+12:
        raise ValueError('历史实绩长度不匹配')
    native_history = np.asarray(native_input.get("target_context", []), dtype=np.float32)
    from .energy_joint_contract import DAY_CONTEXT
    if len(native_history) != DAY_CONTEXT or not np.array_equal(native_history, np.asarray(observed[-DAY_CONTEXT:], dtype=np.float32)):
        raise ValueError('价差目标历史与本次模型输入不一致')
    rows = future_points[12:]
    return forecast(day, origin.isoformat(), da_forecasts, observed,
                    *([r[k] for r in rows] for k in ('raw', 'raw_lower', 'raw_upper')))


def for_saved_run(c, run_id):
    """Read-only research comparison. No replacement of saved prices or strategies."""
    import json
    from pathlib import Path
    import pandas as pd
    from .energy_store import source
    from .energy_joint_contract import PROTOCOL
    from .energy_intraday_forecaster import _file
    from .energy_simulation_time import make_policy, field_release
    from .energy_contracts import instant

    row = c.execute("SELECT * FROM energy_run WHERE id=?", (run_id,)).fetchone()
    if not row or row['origin'] != 'inference' or row['mode'] != 'reconstruction' or row['module'] != 'price_update':
        raise ValueError('需要独立申报前真实推理记录')
    data = json.loads(row['input_json'])
    src = source(c, row['source_id'])
    policy = make_policy(row['day'])
    if (data.get('stage') != 'pre_declaration' or data.get('joint_protocol') != PROTOCOL
            or data.get('joint_role') != 'price_predeclaration'
            or data.get('source_hash') != src['content_hash'] or data.get('source_id') != src['id']
            or row['cutoff_at'] != policy['day_ahead_cutoff'] or data.get('policy_hash') != policy['policy_hash']):
        raise ValueError('来源、运行阶段或揭示口径与模型记录不匹配')
    meta = src['metadata']
    path = _file(Path(meta['asset_root']), {'path':meta['relative_path'], 'sha256':src['content_hash']})
    table = pd.read_csv(path, usecols=[meta['time_column'], 'rt_minus_da_lmp','rt_lmp','dam_lmp','node',*SUPPLY])
    table.index = pd.to_datetime(table.pop(meta['time_column']), utc=True)
    end = pd.Timestamp(policy['end'])
    first = end - pd.Timedelta(days=DAYS)
    grid = pd.date_range(first, end, freq='h', inclusive='left')
    table = table.loc[(table.index >= first) & (table.index < end)].sort_index()
    if not table.index.equals(grid) or not (table.node=='TH_NP15_GEN-APND').all():
        raise ValueError('缺少同一节点的连续逐时输入')
    past = table.loc[table.index < pd.Timestamp(row['cutoff_at'])]
    if not np.allclose(past.rt_lmp - past.dam_lmp, past.rt_minus_da_lmp, rtol=0, atol=1e-9):
        raise ValueError('历史实际价差与同一小时的价格原值不符')
    checked = c.execute("""SELECT start_at,end_at,availability_json FROM energy_interval
        WHERE source_id=? AND start_at>=? AND start_at<? ORDER BY start_at""",
        (row['source_id'], first.isoformat(), end.isoformat())).fetchall()
    if len(checked) != len(grid):
        raise ValueError('来源记录无法覆盖候选的完整历史')
    for t, interval in zip(grid, checked):
        if t.isoformat()!=interval['start_at'] or (t+pd.Timedelta(hours=1)).isoformat()!=interval['end_at']:
            raise ValueError('来源记录与原生时段不符')
        availability = json.loads(interval['availability_json'])
        required = SUPPLY
        if interval['end_at'] <= row['cutoff_at']:
            required += ('rt_lmp','dam_lmp','rt_minus_da_lmp')
        for key in required:
            declared = availability.get(key) or {}
            if (field_release(interval,key,policy)[0] > row['cutoff_at']
                    or any(instant(declared[k]) > row['cutoff_at'] for k in ('issued_at','available_at') if declared.get(k))):
                raise ValueError('候选所需字段在原始截止时未到达')
    result = from_inputs(row['day'], data['native_input'], data['native_output']['future_points'],
                         table[list(SUPPLY)].to_numpy().reshape(-1,24,3), past.rt_minus_da_lmp.to_numpy())
    result.update(run_id=run_id, source_hash=src['content_hash'], model_input_hash=row['input_hash'])
    return result

