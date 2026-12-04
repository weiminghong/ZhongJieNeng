"""Read-only native interval qualification; a target grid creates no observations.

UTC keys identify intervals, including repeated local hours. No resampling,
model execution, currency conversion or allocation of meter energy occurs here.
"""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import json
import math

from .energy_contracts import instant
from .energy_store import opened, source
from .knowledge_core import require_role

UTC = timezone.utc


def local_day_grid(day, zone, interval_minutes):
    if type(interval_minutes) is not int or interval_minutes < 1 or interval_minutes > 1440:
        raise ValueError('原生间隔须为1至1440的整数分钟')
    try:
        d = date.fromisoformat(day)
        tz = ZoneInfo(zone)
    except (ValueError, TypeError, ZoneInfoNotFoundError):
        raise ValueError('请选择有效业务日期与明确的IANA时区') from None
    start = datetime.combine(d, time(), tz).astimezone(UTC)
    end = datetime.combine(d + timedelta(days=1), time(), tz).astimezone(UTC)
    # Rare historical zone transitions at midnight must not silently shift dates.
    if start.astimezone(tz).date() != d or start.astimezone(tz).time() != time():
        raise ValueError('该本地日午夜不存在，须提供该市场的正式区间合同')
    duration = int((end-start).total_seconds())
    step = interval_minutes * 60
    if duration % step:
        raise ValueError('原生间隔不能完整划分该市场本地日，不生成截短区间')
    points = []
    cursor = start
    while cursor < end:
        stop = cursor + timedelta(seconds=step)
        local = cursor.astimezone(tz)
        points.append(dict(index=len(points), utc_key=cursor.isoformat(),
                           start_at=cursor.isoformat(), end_at=stop.isoformat(),
                           local_start=local.isoformat(), local_end=stop.astimezone(tz).isoformat(),
                           fold=local.fold, duration_minutes=interval_minutes))
        cursor = stop
    return dict(day=day, timezone=zone, interval_minutes=interval_minutes,
                start_at=start.isoformat(), end_at=end.isoformat(), elapsed_hours=duration/3600,
                count=len(points), is_96_point_day=interval_minutes == 15 and len(points) == 96,
                semantics='target_intervals_not_predictions', points=points)


def diagnose_intervals(rows, grid, *, source_id, field=None, expected_unit=None, field_unit=None):
    """Check actual interval boundaries, never infer cadence from row count."""
    expected = {p['start_at']: p['end_at'] for p in grid['points']}
    seen = {}; issues = []; previous = None; valid = set()
    def issue(code, index=None, **detail):
        issues.append(dict(code=code, row_index=index, **detail))
    if field is not None and expected_unit != field_unit:
        issue('unit_mismatch', expected=expected_unit, actual=field_unit)
    for index, raw in enumerate(rows):
        row = dict(raw)
        if row.get('source_id', source_id) != source_id:
            issue('cross_source', index); continue
        try:
            start, end = instant(row['start_at']), instant(row['end_at'])
            seconds = (datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()
        except (ValueError, KeyError, TypeError):
            issue('invalid_time', index); continue
        if previous is not None and start < previous: issue('out_of_order', index)
        previous = start
        seen[start] = seen.get(start, 0) + 1
        if seen[start] > 1: issue('duplicate', index, start_at=start)
        if seconds != grid['interval_minutes']*60:
            issue('native_width_mismatch', index, actual_minutes=seconds/60)
        if start not in expected or expected.get(start) != end:
            issue('not_target_interval', index, start_at=start, end_at=end); continue
        if field is not None:
            values = row.get('values')
            if values is None:
                try: values = json.loads(row.get('values_json', '{}'))
                except (ValueError, TypeError): values = {}
            v = values.get(field)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                issue('missing_or_nonfinite_value', index, start_at=start); continue
        valid.add(start)
    duplicates = {k for k,v in seen.items() if v > 1}
    valid -= duplicates
    missing = [p['start_at'] for p in grid['points'] if p['start_at'] not in valid]
    return dict(expected_count=grid['count'], received_count=len(rows), matched_count=len(valid),
                missing_starts=missing, issues=issues, complete=not missing and not issues,
                interpolation_performed=False, values_changed=False)


def model_qualification(model, grid, start, end, cutoff=None):
    """Only registered manifest facts qualify a window; requests supply no claims."""
    manifest = json.loads(model['manifest']) if isinstance(model['manifest'], str) else model['manifest']
    contract = manifest.get('inference_contract') or {}
    native = contract.get('interval_minutes')
    horizon = contract.get('max_horizon_hours')
    problems = []
    if type(native) is not int or native <= 0: problems.append('native_interval_unregistered')
    elif native != grid['interval_minutes']: problems.append('model_native_interval_mismatch')
    requested = (datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()/3600
    if isinstance(horizon, bool) or not isinstance(horizon,(int,float)) or not math.isfinite(horizon) or horizon <= 0:
        problems.append('native_horizon_unregistered'); horizon = None
    elif requested > horizon: problems.append('window_exceeds_native_horizon')
    lead = None
    if cutoff is None:
        problems.append('decision_cutoff_required')
    else:
        cutoff=instant(cutoff)
        lead=(datetime.fromisoformat(end)-datetime.fromisoformat(cutoff)).total_seconds()/3600
        if start < cutoff:problems.append('window_precedes_decision_cutoff')
        if horizon is not None and lead > horizon:problems.append('target_exceeds_native_horizon')
    if contract.get('future_inputs_verified') is not True: problems.append('future_inputs_not_verified')
    if model['status'] != 'callable_verified': problems.append('model_not_callable_verified')
    return dict(model_id=model['id'], native_interval_minutes=native, native_horizon_hours=horizon,
                requested_hours=requested, target_lead_hours=lead, cutoff_at=cutoff, eligible=not problems, problems=problems,
                execution_performed=False, qualification_scope='grid_and_registered_window_only',
                execution_requires='fixed_inputs_artifact_baseline_and_model_service_admission')


def inspect(path, body, access):
    require_role(access, 'reader')
    if 'internal' not in access.visibilities: raise PermissionError('当前身份无权核对内部研究资料')
    allowed={'source_id','day','timezone','interval_minutes','field','expected_unit','spatial_scope','model_id','run_id','bundle_id','window_start','window_end','cutoff'}
    if not isinstance(body,dict) or set(body)-allowed: raise ValueError('预检不接受自由声明模型能力、文件或变换参数')
    if not all(isinstance(body.get(k),str) and body[k].strip() for k in ('source_id','day','timezone','field','expected_unit')):
        raise ValueError('请明确来源、业务日期、时区、核对字段及单位')
    grid=local_day_grid(body['day'],body['timezone'],body.get('interval_minutes'))
    start=instant(body.get('window_start',grid['start_at']));end=instant(body.get('window_end',grid['end_at']))
    boundaries={p['start_at'] for p in grid['points']}|{grid['end_at']}
    if start not in boundaries or end not in boundaries or start>=end:raise ValueError('窗口起止须落在所选本地日的原生区间边界')
    with opened(path) as c:
        s=source(c,body['source_id']);meta=s['metadata']
        fields=[f for f in meta.get('fields',[]) if f.get('key')==body['field']]
        if len(fields)!=1:raise ValueError('所选字段不属于该来源的唯一登记字段')
        f=fields[0]
        if body.get('spatial_scope') is not None and body['spatial_scope']!=f.get('spatial_scope'):
            raise ValueError('所选字段不属于指定空间对象；不能混用区域、节点或场站')
        # julianday compares instants even if stored offsets differ. Include overlaps
        # to diagnose coarse or shifted source intervals rather than hide them.
        rows=[dict(r) for r in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND julianday(start_at)<julianday(?) AND julianday(end_at)>julianday(?) ORDER BY julianday(start_at),source_row',(s['id'],grid['end_at'],grid['start_at']))]
        data=diagnose_intervals(rows,grid,source_id=s['id'],field=body['field'],expected_unit=body['expected_unit'],field_unit=f.get('unit'))
        if meta.get('interval_minutes')!=grid['interval_minutes']:
            data['issues'].append(dict(code='source_native_interval_mismatch',declared_minutes=meta.get('interval_minutes')));data['complete']=False
        model=None; run=None; mid=body.get('model_id');rid=body.get('run_id')
        if body.get('bundle_id'):
            bundle=c.execute('SELECT * FROM energy_bundle WHERE id=?',(body['bundle_id'],)).fetchone()
            if not bundle or bundle['source_id']!=s['id']:raise ValueError('固定结果不属于此来源')
            if not rid:raise ValueError('核对固定结果时须明确其中的运行，不自动选择最新运行')
            if not c.execute('SELECT 1 FROM energy_bundle_module WHERE bundle_id=? AND run_id=?',(body['bundle_id'],rid)).fetchone():raise ValueError('运行不属于所选固定结果')
        if rid:
            run=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone()
            if not run or run['source_id']!=s['id']:raise ValueError('运行不属于此来源')
            if mid and mid!=run['model_id']:raise ValueError('模型与所选运行不一致')
            mid=run['model_id']
        if mid:
            m=c.execute('SELECT * FROM energy_model WHERE id=?',(mid,)).fetchone()
            if not m or m['source_id']!=s['id']:raise ValueError('模型不属于此来源')
            cutoff=body.get('cutoff')
            if run and cutoff is not None and instant(cutoff)!=instant(run['cutoff_at']):raise ValueError('信息截止与固定运行不同')
            model=model_qualification(dict(m),grid,start,end,run['cutoff_at'] if run else cutoff)
        predictions=None
        if run:
            points=[dict(p) for p in c.execute('SELECT * FROM energy_prediction WHERE run_id=? AND julianday(start_at)<julianday(?) AND julianday(end_at)>julianday(?) ORDER BY julianday(start_at)',(rid,grid['end_at'],grid['start_at']))]
            predictions=diagnose_intervals([{**p,'values':{'prediction':p['predicted']}} for p in points],grid,source_id=s['id'],field='prediction')
        return dict(schema_version='native_grid_v1',source_id=s['id'],source_mode=meta.get('source_mode'),
                    field=body['field'],unit=f.get('unit'),spatial_scope=f.get('spatial_scope'),
                    source_label_semantics=f.get('native_time_semantics'),source_timezone=meta.get('timezone'),
                    target_grid=grid,data=data,model=model,predictions=predictions,
                    native_96_data_ready=grid['is_96_point_day'] and data['complete'],
                    native_96_model_ready=grid['is_96_point_day'] and bool(model and model['eligible']),
                    saved_results_are_new_inference=False,read_only=True,
                    value_semantics='original_values_no_interpolation_no_meter_energy_allocation')
