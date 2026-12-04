"""Frozen disclosure policy for the last source day; never publication proof."""
from datetime import datetime, timedelta
import json
import math

from .energy_contracts import digest, instant

PROTOCOL = 'last_day_disclosure_v1'
DA_FORECAST_FIELDS = frozenset(('solar_da_forecast_mw', 'wind_da_forecast_mw', 'load_da_forecast_mw'))
DA_CLEARING_FIELDS = frozenset(('dam_lmp', 'dam_lmp_energy', 'dam_lmp_congestion', 'dam_lmp_loss', 'dam_lmp_ghg'))


def make_policy(day, *, day_ahead_hour=12, clearing_hour=18, static_fields=None):
    """Hours are explicit simulation assumptions, not a CAISO market timetable."""
    try:
        start = datetime.fromisoformat(day+'T00:00:00+00:00')
    except (TypeError, ValueError):
        raise ValueError('请选择有效的模拟目标日期') from None
    if start.strftime('%Y-%m-%d') != day:
        raise ValueError('模拟日期格式不正确')
    if any(type(h) is not int or not 0 <= h <= 23 for h in (day_ahead_hour, clearing_hour)) or clearing_hour < day_ahead_hour:
        raise ValueError('模拟批次时刻必须为明确的UTC小时，出清批次不能早于日前截止')
    previous = start-timedelta(days=1)
    result = {'protocol': PROTOCOL, 'day': day, 'start': start.isoformat(),
              'end': (start+timedelta(days=1)).isoformat(),
              'day_ahead_cutoff': previous.replace(hour=day_ahead_hour).isoformat(),
              'da_forecast_batch': previous.replace(hour=day_ahead_hour).isoformat(),
              'da_clearing_batch': previous.replace(hour=clearing_hour).isoformat(),
              'observation_rule': 'native_interval_end',
              'intraday_forecast_rule': 'native_interval_end_conservative',
              'static_fields': dict(static_fields or {}),
              'historical_publication_verified': False,
              'assumptions': ['日前源预报按约定模拟批次揭示，非真实历史发布时间证明',
                              '日前出清按独立模拟批次揭示，发布前不能作为输入',
                              '实际、小时统计和再分析气象仅在原区间结束后揭示',
                              '其他日内源预报按小时结束保守揭示，未假设其小时均值提前已知']}
    result['policy_hash'] = digest(result)
    return result


def validate_policy(policy):
    if not isinstance(policy, dict) or policy.get('protocol') != PROTOCOL:
        raise ValueError('此模拟时点合同不存在或版本不匹配')
    body = {k: v for k, v in policy.items() if k != 'policy_hash'}
    if digest(body) != policy.get('policy_hash') or policy.get('historical_publication_verified') is not False:
        raise ValueError('模拟揭示合同已变化，不能把它升级为真实发布时间证明')


def field_release(row, field, policy):
    validate_policy(policy)
    start, end = instant(row['start_at']), instant(row['end_at'])
    if end <= start:
        raise ValueError('来源区间结束必须晚于开始')
    if field == 'timestamp_utc' or field in policy['static_fields']:
        return policy['day_ahead_cutoff'], 'known_calendar_or_verified_constant'
    # Only the verified source column identity grants the future-product role.
    # A model cannot turn an actual/weather field into a forecast by renaming it.
    previous = datetime.fromisoformat(start).replace(hour=0, minute=0, second=0)-timedelta(days=1)
    if field in DA_FORECAST_FIELDS:
        hour = datetime.fromisoformat(policy['da_forecast_batch']).hour
        return previous.replace(hour=hour).isoformat(), 'declared_simulation_forecast_batch'
    if field in DA_CLEARING_FIELDS:
        hour = datetime.fromisoformat(policy['da_clearing_batch']).hour
        return previous.replace(hour=hour).isoformat(), 'declared_simulation_clearing_batch'
    return end, 'declared_simulation_interval_end'


def disclose(row, at, policy):
    row=dict(row)
    """Return separate view/evidence objects; do not update the original row."""
    validate_policy(policy)
    at = instant(at)
    if at < policy['day_ahead_cutoff'] or at > policy['end']:
        raise ValueError('观察时点超出此轮仿真范围')
    raw = json.loads(row['values_json'])
    original_times = json.loads(row.get('availability_json') or '{}')
    values, evidence = {}, {}
    for field, value in raw.items():
        released, basis = field_release(row, field, policy)
        timing = original_times.get(field) or {}
        issued = timing.get('issued_at')
        known_available = timing.get('available_at')
        # A known original publication cannot be moved earlier by a simulation.
        original_late = bool(issued and instant(issued) > at)
        if timing.get('basis') in ('verified_source', 'source_publication') and known_available:
            original_late = original_late or instant(known_available) > at
        available = released <= at and not original_late
        if field in policy['static_fields'] and value != policy['static_fields'][field]:
            raise ValueError('已声明为固定元数据的来源字段发生变化')
        if isinstance(value, float) and not math.isfinite(value):
            value = None
        values[field] = value if available else None
        evidence[field] = {'available': available, 'basis': basis,
                           'simulated_available_at': released,
                           'original_issued_at': issued,
                           'original_available_at': known_available,
                           'historical_publication_verified': False}
    return {'interval_id': row['id'], 'start': row['start_at'], 'end': row['end_at'],
            'values': values, 'evidence': evidence}


def disclosure_version(rows, at, policy):
    """Stable within an unchanged visible batch, even if wall-clock advances."""
    visible = [disclose(dict(r), at, policy) for r in rows]
    state = [{'interval': r['interval_id'],
              'values': {f: v for f, v in r['values'].items() if r['evidence'][f]['available']}}
             for r in visible]
    return digest({'policy': policy['policy_hash'], 'visible': state})
