"""Build only explicitly declared features from the frozen simulation view."""
from datetime import datetime, timedelta
import json
import math
import statistics
import struct

from .energy_contracts import digest, instant
from .energy_simulation_time import disclose, validate_policy


def _calendar(at, name):
    date = datetime.fromisoformat(instant(at))
    values = {'hour': date.hour, 'dayofweek': date.weekday(), 'month': date.month,
              'dayofyear': date.timetuple().tm_yday, 'is_weekend': int(date.weekday() >= 5)}
    if name not in values:
        raise ValueError('未登记的日历输入变换')
    return values[name]


def build_matrix(c, source_id, model, targets, cutoff, policy, *, baseline=None):
    """Preparation is not model execution or historical publication proof.

    Missing values remain missing only when the frozen native model permits them.
    Missing transformation definitions never become fabricated NaN features.
    """
    validate_policy(policy)
    cutoff = instant(cutoff)
    manifest = model['manifest']
    if manifest.get('joint_protocol'):
        raise ValueError('协同任务须沿本轮固定的上游预测统一执行，不能绕过依赖单独调用')
    if manifest.get('original_sequence_protocol') == 'original_timesfm3_causal_history_v1':
        from .energy_original_forecaster import prepare
        return prepare(c, source_id, model, targets, cutoff, policy, baseline)
    if manifest.get('original_multivariate_protocol') == 'original_timesfm3_multivariate_intraday_v1':
        from .energy_intraday_forecaster import prepare
        return prepare(c, source_id, model, targets, cutoff, policy, baseline)
    original_spec = manifest.get('preprocessor', {})
    original_dictionary = manifest.get('feature_dictionary', {})
    if not manifest.get('feature_sources') and original_spec.get('script') and original_spec.get('pipeline_hash') and original_spec.get('features_dtype') == 'float32' and original_dictionary.get('path') and original_dictionary.get('sha256'):
        from .energy_simulation_original_inputs import build_original_matrix
        return build_original_matrix(c, source_id, model, targets, cutoff, policy, baseline)
    names = manifest.get('feature_names') or []
    rules = manifest.get('feature_sources') or {}
    native_missing = manifest.get('feature_reconstruction', {}).get('native_missing_allowed') is True
    native_missing = native_missing or manifest.get('online_missing_allowed') is True
    cache, vectors, snapshots, issues = {}, [], [], []

    def rows_between(lo, hi):
        key = (lo, hi)
        if key not in cache:
            rows = [dict(r) for r in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<? ORDER BY start_at', (source_id, lo, hi))]
            cache[key] = [(r, disclose(r, cutoff, policy)) for r in rows]
        return cache[key]

    if not names:
        return {'ready': False, 'matrix': [], 'snapshots': [], 'issues': [{'name': '模型输入目录', 'reason': '原模型未登记输入顺序'}], 'policy_hash': policy['policy_hash']}
    for target in targets:
        at = instant(target['start_at'])
        start = datetime.fromisoformat(at)
        vector, evidence = [], []
        for index, name in enumerate(names):
            rule = rules.get(name)
            label = (rule or {}).get('name') or '第'+str(index+1)+'项模型输入'
            detail = {'feature': name, 'name': label, 'operation': (rule or {}).get('operation'),
                      'source_rows': [], 'simulated_available_at': None,
                      'original_publication_verified': False}
            value, problem, structural, temporal_missing = None, None, False, False
            if not isinstance(rule, dict):
                problem, structural = '未登记与原模型一致的在线来源和变换合同', True
            else:
                operation = rule.get('operation')
                if operation in ('calendar', 'cyclic'):
                    try:
                        value = _calendar(at, rule.get('component'))
                        if operation == 'cyclic':
                            period = rule.get('period')
                            offset = rule.get('offset')
                            function = rule.get('function')
                            if not isinstance(period, (int, float)) or isinstance(period, bool) or period <= 0 or not isinstance(offset, (int, float)) or function not in ('sin', 'cos'):
                                raise ValueError('周期输入缺少原周期、偏移或函数定义')
                            value = getattr(math, function)(2*math.pi*(value-offset)/period)
                        detail['simulated_available_at'] = policy['day_ahead_cutoff']
                    except ValueError as exc:
                        problem, structural = str(exc), True
                elif operation == 'baseline':
                    if baseline and at in baseline.get('values', {}):
                        value = baseline['values'][at]
                        detail.update(baseline_run_id=baseline['run_id'], simulated_available_at=baseline['available_at'])
                        if instant(baseline['available_at']) > cutoff:
                            value, problem, temporal_missing = None, '绑定日前基线尚未在本轮仿真中可用', True
                    else:
                        problem, temporal_missing = '缺少本轮同版本、同目标时段的真实日前基线', True
                elif operation in ('direct', 'lag', 'rolling'):
                    field, hours = rule.get('field'), rule.get('hours', 0)
                    if not isinstance(field, str) or type(hours) is not int or hours < 0 or operation != 'direct' and hours == 0:
                        problem, structural = '来源字段或原输入窗口未完整登记', True
                    else:
                        lo = start-timedelta(hours=hours)
                        hi = start if operation == 'rolling' else lo+timedelta(hours=1)
                        rows = rows_between(lo.isoformat(), hi.isoformat())
                        samples, times, unavailable = [], [], False
                        for row, revealed in rows:
                            timing = revealed['evidence'].get(field)
                            if not timing or not timing['available']:
                                unavailable = True
                                continue
                            raw = revealed['values'].get(field)
                            if raw is None or isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
                                continue
                            if rule.get('source_clip_min') is not None: raw = max(raw, rule['source_clip_min'])
                            if rule.get('source_clip_max') is not None: raw = min(raw, rule['source_clip_max'])
                            samples.append(raw); times.append(timing['simulated_available_at']); detail['source_rows'].append(row['id'])
                        detail.update(field=field, window_start=lo.isoformat(), window_end=hi.isoformat(), sample_count=len(samples))
                        if operation == 'rolling':
                            minimum, stat = rule.get('min_samples'), rule.get('stat')
                            if type(minimum) is not int or not 1 <= minimum <= hours:
                                problem, structural = '原滚动窗口最少样本数未登记', True
                            elif len(samples) < minimum:
                                problem = '截止前已揭示的有效窗口样本不足'
                                temporal_missing = unavailable
                            elif stat in ('mean', 'min', 'max'):
                                value = sum(samples)/len(samples) if stat == 'mean' else min(samples) if stat == 'min' else max(samples)
                            elif stat == 'std' and type(rule.get('ddof')) is int and rule['ddof'] in (0, 1):
                                if len(samples) <= rule['ddof']: problem = '原标准差自由度要求更多有效样本'
                                else: value = statistics.stdev(samples) if rule['ddof'] else statistics.pstdev(samples)
                            else:
                                problem, structural = '原统计方法未登记，不能猜测计算', True
                        elif len(rows) == 1 and len(samples) == 1:
                            value = samples[0]
                        else:
                            problem = '对应原始时段尚未揭示' if unavailable else '对应准确时段缺值或不存在'
                            temporal_missing = unavailable
                        if times: detail['simulated_available_at'] = max(times)
                else:
                    problem, structural = '此原组合变换尚无经过核验的在线合同', True
                if value is not None:
                    if rule.get('clip_min') is not None: value = max(value, rule['clip_min'])
                    if rule.get('clip_max') is not None: value = min(value, rule['clip_max'])
                    dtype = rule.get('dtype') or manifest.get('feature_dtype') or manifest.get('preprocessor', {}).get('features_dtype') or manifest.get('feature_reconstruction', {}).get('dtype')
                    if dtype == 'float32': value = struct.unpack('f', struct.pack('f', value))[0]
                    elif dtype != 'float64': problem, structural = '原输入数值表示未核验', True
            if problem:
                explicitly_optional = name in manifest.get('online_optional_features', [])
                allowed_missing = native_missing and not structural and (not temporal_missing or explicitly_optional)
                issues.append({'name': label, 'feature': name, 'target_start': at, 'reason': problem,
                               'blocking': not allowed_missing, 'native_missing_allowed': allowed_missing,
                               'future_information_withheld': temporal_missing})
            detail.update(value=value, problem=problem)
            vector.append(value); evidence.append(detail)
        vectors.append(vector)
        snapshots.append({'start': at, 'end': target['end_at'], 'feature_names': names,
                          'values': vector, 'evidence': evidence, 'policy_hash': policy['policy_hash']})
    return {'ready': bool(targets) and not any(i['blocking'] for i in issues),
            'matrix': vectors, 'snapshots': snapshots, 'issues': issues,
            'policy_hash': policy['policy_hash'], 'input_hash': digest(snapshots),
            'values_hash': digest({'targets': [s['start'] for s in snapshots], 'values': vectors}),
            'historical_publication_verified': False}
