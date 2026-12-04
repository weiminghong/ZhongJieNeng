"""Persistent, opt-in checks of ONE fixed business window per schedule.

Host integration: call tick(path, worker_id) from the existing controller. No
browser, daemon, training or model caller lives here. A tick delegates to the
bound model service; the normal worker executes and its receipt proves success.
Calls to domain commands always happen OUTSIDE our write transactions.

Source/day/cutoff/model/bundle/baseline never advance implicitly. Ingest impact
events mark affected schedules for explicit rebinding; they do not make a child
source compatible with the parent's model. New schedules retain the old ledger.
"""
from datetime import datetime, timedelta
import json

from . import energy_model_services as models
from .energy_contracts import MODULES, hours, instant, require_actor
from .energy_store import opened, source, encoded, digest, ident, now, command_result, remember


STATES = {
    'paused': '已暂停', 'waiting_input': '等待新信息', 'checking': '正在核对输入',
    'blocked_assets': '模型资产未就绪', 'blocked_inputs': '合格输入未就绪',
    'blocked_permission': '执行授权已失效', 'input_version_changed': '新资料待重新绑定',
    'submitted': '已委托，等待执行', 'running': '模型执行中', 'completed': '真实结果已保存',
    'execution_failed': '模型执行失败', 'submission_failed': '委托待恢复',
}


def _clock(value=None):
    return datetime.fromisoformat(instant(value or now())).isoformat(timespec='microseconds')


def _later(at, seconds):
    return (datetime.fromisoformat(at)+timedelta(seconds=seconds)).isoformat(timespec='microseconds')


def _reason(value):
    if not isinstance(value, str) or not 3 <= len(value.strip()) <= 1200:
        raise ValueError('请填写具体操作理由')
    return value.strip()


def _access(actor, access, write=False):
    if access is None:
        raise PermissionError('调度操作必须提供当前登录权限')
    return models._access(access, require_actor(actor), write)


def _current_access(actor):
    from .energy_runtime import task_access
    try:
        return models._access(task_access(actor), actor, True)
    except (ValueError, PermissionError):
        raise PermissionError('计划授权已撤销或权限不足，请由原授权人重新核对') from None


def _event(c, sid, actor, kind, message, detail=None):
    c.execute('INSERT INTO energy_schedule_event(schedule_id,at,actor,kind,message,detail_json) VALUES(?,?,?,?,?,?)',
              (sid, _clock(), actor, kind, message, encoded(detail or {})))


def _owned(c, sid, actor):
    row = c.execute('SELECT * FROM energy_schedule WHERE id=? AND actor=?', (sid, actor)).fetchone()
    if not row:
        raise PermissionError('此持续计划不属于当前登录身份')
    return dict(row)


def create(path, body, actor, key, access):
    _access(actor, access, True)
    if not isinstance(body, dict) or set(body) != {'name', 'request', 'check_seconds', 'retry_limit', 'reason'}:
        raise ValueError('请明确填写名称、固定任务、检查周期、失败重试次数与理由')
    name = _reason(body['name'])
    if len(name) > 100 or type(body['check_seconds']) is not int or not 10 <= body['check_seconds'] <= 86400 or type(body['retry_limit']) is not int or not 0 <= body['retry_limit'] <= 3:
        raise ValueError('名称最长100字；检查周期为10至86400秒，失败自动重试为0至3次')
    reason = _reason(body['reason']); request = body['request']
    models._body(request)
    if any(not request.get(k) for k in ('model_id', 'bundle_id', 'operation', 'window_start', 'window_end')):
        raise ValueError('持续计划须明确固定模型、结果范围、执行方式及小时窗口')
    if request.get('family', 'registered_supervised') != 'registered_supervised':
        raise ValueError('当前持续执行器仅接已核验的固定监督模型服务')
    if MODULES[request['module']]['dependencies'] and not request.get('baseline_id'):
        raise ValueError('日内持续计划必须明确绑定原日前基线')
    payload = {'operation': 'schedule_create', 'body': body}
    with opened(path) as c:
        prior = command_result(c, key, actor, payload)
        if prior: return prior
        scope, _, s, model, _, baseline = models._selection(c, request)
        window = models._window(request, scope, model, baseline)
        if s['metadata'].get('interval_minutes') != 60:
            raise ValueError('当前持续计划仅支持已登记的原生小时资料')
    # Missing assets and future-input proofs may be registered as blocked plans;
    # no claim that registration or a check executes a model.
    fixed = {**request, 'cutoff': scope['cutoff'], 'model_id': model['id'],
             'bundle_id': scope['bundle_id'], 'baseline_id': baseline['id'] if baseline else None,
             'window_start': window['start'], 'window_end': window['end']}
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, payload)
        if prior: return prior
        sid = ident('schedule'); at = _clock()
        c.execute('INSERT INTO energy_schedule VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (sid, at, actor, name, s['id'], model['id'], scope['bundle_id'], fixed['baseline_id'], scope['day'], scope['cutoff'], encoded(fixed), body['check_seconds'], body['retry_limit'], reason))
        c.execute('INSERT INTO serving_energy_schedule(schedule_id,next_check_at,message,updated_at) VALUES(?,?,?,?)',
                  (sid, at, '计划已保存，须明确启用；检查周期不改变小时输出粒度', at))
        _event(c, sid, actor, 'created', reason, {'output_interval_minutes': 60})
        answer = {'schedule_id': sid, 'state': 'paused', 'state_name': STATES['paused'], 'message': '持续计划已保存，尚未启用'}
        remember(c, key, actor, payload, answer)
        return answer


def control(path, sid, body, actor, key, access):
    _access(actor, access, True)
    if not isinstance(body, dict) or set(body) != {'command', 'reason'} or body['command'] not in ('enable', 'pause', 'retry'):
        raise ValueError('请选择启用、暂停或恢复失败任务，并填写理由')
    reason = _reason(body['reason']); command = body['command']
    if command != 'pause': _current_access(actor)
    payload = {'operation': 'schedule_control', 'schedule_id': sid, 'body': body}
    with opened(path, write=True) as c:
        _owned(c, sid, actor)
        prior = command_result(c, key, actor, payload)
        if prior: return prior
        current = c.execute('SELECT * FROM serving_energy_schedule WHERE schedule_id=?', (sid,)).fetchone()
        if command == 'retry' and current['state'] not in ('execution_failed', 'submission_failed'):
            raise ValueError('仅恢复本计划明确失败的委托；不会重跑已成功任务')
        enabled = command != 'pause'; at = _clock()
        state = 'paused' if not enabled else 'waiting_input'
        c.execute('UPDATE serving_energy_schedule SET enabled=?,state=?,next_check_at=?,retry_requested=?,lease_token=NULL,lease_until=NULL,message=?,updated_at=? WHERE schedule_id=?',
                  (int(enabled), state, at, int(command == 'retry'), reason, at, sid))
        _event(c, sid, actor, command, reason)
        answer = {'schedule_id': sid, 'state': state, 'state_name': STATES[state], 'message': '暂停仅停止后续检查；已提交固定任务保留回执' if not enabled else '已启用后台检查；尚不代表调用模型'}
        remember(c, key, actor, payload, answer)
        return answer


def _manifest(c, plan, request):
    """Read only the selected day and indexed snapshot/ingest dependencies."""
    s = source(c, plan['source_id']); grid = hours(plan['day'])
    rows = c.execute('SELECT start_at,end_at,available_at,issued_at,values_json,availability_json FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<? ORDER BY start_at',
                     (plan['source_id'], grid[0]['start'], grid[-1]['end'])).fetchall()
    snapshots = c.execute("SELECT id,content_hash FROM energy_feature_snapshot WHERE source_id=? AND module=? AND cutoff_at=? AND mode=? AND start_at>=? AND end_at<=? AND json_extract(provenance_json,'$.model_id')=? AND json_extract(provenance_json,'$.baseline_run_id') IS ? ORDER BY start_at,id",
                          (plan['source_id'], request['module'], plan['cutoff_at'], request['mode'], request['window_start'], request['window_end'], plan['model_id'], plan['baseline_id'])).fetchall()
    impacts = []
    for r in c.execute("SELECT id,application_id,affected_source_id,kind,scope_json FROM energy_data_impact WHERE source_id=? AND model_id=? AND kind IN ('input','run','model_dependency') ORDER BY id", (plan['source_id'], plan['model_id'])):
        scope = json.loads(r['scope_json'])
        if plan['day'] in scope.get('dates', []) or r['kind'] == 'model_dependency':
            impacts.append({k: r[k] for k in ('id', 'application_id', 'affected_source_id', 'kind')})
    return {'source_hash': s['content_hash'], 'metadata_hash': s['meta_hash'], 'request_hash': digest(request),
            'day_rows_hash': digest([dict(r) for r in rows]), 'row_count': len(rows),
            'snapshots': [dict(r) for r in snapshots], 'ingest_impacts': impacts}


def _claim(path, worker_id, at, lease_seconds):
    if not isinstance(worker_id, str) or not worker_id.strip() or len(worker_id) > 120:
        raise ValueError('请提供明确的控制器标识')
    if type(lease_seconds) is not int or not 10 <= lease_seconds <= 3600:
        raise ValueError('控制器租期须为10至3600秒')
    with opened(path, write=True) as c:
        row = c.execute('SELECT p.*,s.active_dispatch_id,s.receipt_id,s.retry_requested FROM energy_schedule p JOIN serving_energy_schedule s ON p.id=s.schedule_id WHERE s.enabled=1 AND s.next_check_at<=? AND (s.lease_until IS NULL OR s.lease_until<=?) ORDER BY s.next_check_at,p.id LIMIT 1', (at, at)).fetchone()
        if not row: return None
        plan = dict(row); token = ident('schedule_lease')
        c.execute("UPDATE serving_energy_schedule SET lease_token=?,lease_until=?,state='checking',check_count=check_count+1,updated_at=? WHERE schedule_id=?", (token, _later(at, lease_seconds), at, plan['id']))
        _event(c, plan['id'], plan['actor'], 'check_started', '后台核对固定窗口；此记录不是模型调用', {'worker': worker_id})
        return plan, token


def _fingerprint(manifest):
    # Arrival evidence and model input identity are separate. New raw rows or
    # unrelated columns must not rerun the same prepared model input matrix.
    return digest({k: v for k, v in manifest.items() if k not in ('day_rows_hash', 'row_count')})


def _live(c, sid, token):
    return c.execute('SELECT * FROM serving_energy_schedule WHERE schedule_id=? AND enabled=1 AND lease_token=? AND lease_until>?', (sid, token, _clock())).fetchone()


def _finish(path, plan, token, at, state, message, detail=None):
    with opened(path, write=True) as c:
        if not _live(c, plan['id'], token): return {'claimed': True, 'state': 'lease_lost'}
        c.execute('UPDATE serving_energy_schedule SET state=?,message=?,next_check_at=?,lease_token=NULL,lease_until=NULL,updated_at=? WHERE schedule_id=? AND lease_token=?',
                  (state, message, _later(at, plan['check_seconds']), at, plan['id'], token))
        _event(c, plan['id'], plan['actor'], state, message, detail)
    return {'claimed': True, 'schedule_id': plan['id'], 'state': state, 'state_name': STATES[state], 'message': message}


def tick(path, worker_id, *, at=None, lease_seconds=120):
    """Claim at most ONE due plan. Safe across controllers and browser closure.

    ``at`` is a controller/test clock, never an API payload or publication time.
    Stable dispatch keys recover a crash even after submission committed but
    before our receipt link was saved. Worker lease fencing protects our state;
    model-service idempotency protects the external domain side effect.
    """
    at = _clock(at); claimed = _claim(path, worker_id, at, lease_seconds)
    if not claimed: return {'claimed': False}
    plan, token = claimed; request = json.loads(plan['request_json'])
    try:
        access = _current_access(plan['actor'])
        with opened(path) as c:
            active = c.execute('SELECT * FROM energy_schedule_dispatch WHERE id=?', (plan['active_dispatch_id'],)).fetchone()
            active = dict(active) if active else None
            # A previous controller may have committed the service command but
            # lost its lease before saving our receipt pointer.
            recovered = c.execute('SELECT result_json FROM energy_request WHERE key=? AND actor=?', (active['request_key'], plan['actor'])).fetchone() if active and not plan['receipt_id'] else None
        if recovered:
            recovered_answer = json.loads(recovered['result_json'])
            plan['receipt_id'] = recovered_answer['receipt_id']
            with opened(path, write=True) as c:
                if not _live(c, plan['id'], token): return {'claimed': True, 'state': 'lease_lost'}
                c.execute('UPDATE serving_energy_schedule SET receipt_id=? WHERE schedule_id=? AND lease_token=?', (plan['receipt_id'], plan['id'], token))
                _event(c, plan['id'], plan['actor'], 'delegated', '已找回同一固定任务回执，未重复提交', {'receipt_id': plan['receipt_id'], 'dispatch_id': active['id'], 'job_id': recovered_answer.get('job_id')})
        receipt = models.get_receipt(path, plan['receipt_id'], plan['actor'], access) if plan['receipt_id'] else None
        if receipt and receipt['state'] in ('pending', 'running'):
            return _finish(path, plan, token, at, 'running' if receipt['state'] == 'running' else 'submitted', '固定委托尚未完成，继续读取同一回执，不重复提交', {'receipt_id': receipt['receipt_id']})
        if receipt and receipt['state'] == 'succeeded':
            # Validate the exact result through the service, not a latest run.
            result = models.execution_results(path, receipt['receipt_id'], plan['actor'], access=access)
            if result.get('state') != 'available' or result.get('origin') != 'inference' or not result.get('run_id') or not result.get('points'):
                return _finish(path, plan, token, at, 'execution_failed', '执行回执尚无可核验的本次模型输出，未认定完成')
            with opened(path) as c:
                recorded = c.execute("SELECT 1 FROM energy_schedule_event WHERE schedule_id=? AND kind='completed' AND json_extract(detail_json,'$.receipt_id')=?", (plan['id'], receipt['receipt_id'])).fetchone()
            if not recorded:
                return _finish(path, plan, token, at, 'completed', '本次真实模型结果已保存；方案和归档仍由用户操作', {'receipt_id': receipt['receipt_id'], 'run_id': result['run_id']})
        with opened(path) as c:
            manifest = _manifest(c, plan, request)
        fingerprint = _fingerprint(manifest)
        if manifest['ingest_impacts']:
            return _finish(path, plan, token, at, 'input_version_changed', '已有影响本窗口的新资料版本；请固定新来源、模型与输入后另建计划，旧基线保持不变', {'fingerprint': fingerprint, 'impacts': manifest['ingest_impacts']})
        failed = receipt and receipt['state'] == 'failed'
        retry_allowed = failed and (active['attempt'] < plan['retry_limit'] or plan['retry_requested'])
        if active and active['fingerprint'] == fingerprint and receipt and receipt['state'] == 'succeeded':
            return _finish(path, plan, token, at, 'waiting_input', '固定范围没有新增输入，未重复调用模型')
        if failed and active['fingerprint'] == fingerprint and not retry_allowed:
            return _finish(path, plan, token, at, 'execution_failed', '原固定任务执行失败，已达到计划重试次数；可核对后明确恢复', {'receipt_id': receipt['receipt_id']})
        report = models.inspect(path, request, access)
        if not report['inference']['can_execute']:
            state = 'blocked_assets' if not report.get('artifact', {}).get('ready') else 'blocked_inputs'
            return _finish(path, plan, token, at, state, '模型资产未就绪，未调用模型；历史结果和输入准备仍可独立使用' if state == 'blocked_assets' else '当前固定窗口缺合格输入或执行合同，未调用模型', {'reasons': report['inference']['reasons'], 'fingerprint': fingerprint})
        # Authorization is refreshed again immediately before every delegation,
        # including recovery of an unfinished submission after controller loss.
        access = _current_access(plan['actor'])
        with opened(path, write=True) as c:
            if not _live(c, plan['id'], token): return {'claimed': True, 'state': 'lease_lost'}
            if active and receipt is None:
                fingerprint = active['fingerprint']
                attempt = active['attempt']
            elif active and receipt and receipt['state'] == 'blocked' and active['fingerprint'] == fingerprint:
                attempt = active['attempt']+1
            else:
                attempt = active['attempt']+1 if retry_allowed and active['fingerprint'] == fingerprint else 0
            dispatch = c.execute('SELECT * FROM energy_schedule_dispatch WHERE schedule_id=? AND fingerprint=? AND attempt=?', (plan['id'], fingerprint, attempt)).fetchone()
            if dispatch:
                dispatch = dict(dispatch)
            else:
                oid = ident('schedule_dispatch'); request_key = 'schedule:'+oid
                c.execute('INSERT INTO energy_schedule_dispatch VALUES(?,?,?,?,?,?,?)', (oid, plan['id'], at, fingerprint, attempt, encoded(manifest), request_key))
                dispatch = dict(c.execute('SELECT * FROM energy_schedule_dispatch WHERE id=?', (oid,)).fetchone())
            c.execute('UPDATE serving_energy_schedule SET active_dispatch_id=?,receipt_id=NULL,retry_requested=0 WHERE schedule_id=? AND lease_token=?', (dispatch['id'], plan['id'], token))
        # No scheduler transaction remains open here: the service owns its writes.
        answer = models.request_execution(path, request, plan['actor'], dispatch['request_key'], access)
        with opened(path, write=True) as c:
            if not _live(c, plan['id'], token): return {'claimed': True, 'state': 'lease_lost'}
            c.execute('UPDATE serving_energy_schedule SET receipt_id=? WHERE schedule_id=? AND lease_token=?', (answer['receipt_id'], plan['id'], token))
            _event(c, plan['id'], plan['actor'], 'delegated', '固定模型服务已返回委托回执；尚未计为模型执行', {'receipt_id': answer['receipt_id'], 'dispatch_id': dispatch['id'], 'job_id': answer.get('job_id')})
        return _finish(path, plan, token, at, 'submitted' if answer['state'] == 'pending' else 'blocked_inputs', answer['message'], {'receipt_id': answer['receipt_id']})
    except PermissionError:
        return _finish(path, plan, token, at, 'blocked_permission', '原授权身份已撤销或权限不足，停止新委托和恢复；请核对账号权限')
    except ValueError:
        return _finish(path, plan, token, at, 'blocked_inputs', '固定来源、输入或任务合同核验未通过，请回到原任务核对后恢复')
    except Exception:
        return _finish(path, plan, token, at, 'submission_failed', '后台核对或委托暂未完成，将沿同一操作标记恢复；未认定模型成功')


def detail(path, sid, actor, access, *, page=0):
    _access(actor, access)
    if type(page) is not int or page < 0: raise ValueError('请选择有效页码')
    with opened(path) as c:
        plan = _owned(c, sid, actor); runtime = dict(c.execute('SELECT * FROM serving_energy_schedule WHERE schedule_id=?', (sid,)).fetchone())
        request = json.loads(plan['request_json']); s = source(c, plan['source_id'])
        total = c.execute('SELECT count(*) FROM energy_schedule_event WHERE schedule_id=?', (sid,)).fetchone()[0]
        events = [{'at': r['at'], 'message': r['message'], 'state_name': STATES.get(r['kind'], {'check_started': '周期检查', 'delegated': '已委托', 'enable': '已启用', 'pause': '已暂停', 'created': '计划已保存', 'retry': '恢复已授权'}.get(r['kind'], '操作记录'))} for r in c.execute('SELECT * FROM energy_schedule_event WHERE schedule_id=? ORDER BY id DESC LIMIT 5 OFFSET ?', (sid, page*5))]
        completed = c.execute("SELECT count(*) FROM energy_schedule_event WHERE schedule_id=? AND kind='completed'", (sid,)).fetchone()[0]
        submissions = c.execute("SELECT count(DISTINCT json_extract(detail_json,'$.receipt_id')) FROM energy_schedule_event WHERE schedule_id=? AND kind='delegated' AND json_extract(detail_json,'$.job_id') IS NOT NULL", (sid,)).fetchone()[0]
        return {'id': sid, 'name': plan['name'], 'enabled': bool(runtime['enabled']), 'state': runtime['state'], 'state_name': STATES[runtime['state']], 'message': runtime['message'],
                'scope': {'source_name': s['metadata']['name'], 'day': plan['day'], 'cutoff': plan['cutoff_at'], 'module_name': MODULES[request['module']]['name'], 'mode_name': '历史研究复算' if request['mode'] == 'reconstruction' else '严格事前核验', 'window_start': request['window_start'], 'window_end': request['window_end']},
                'check_seconds': plan['check_seconds'], 'output_interval_minutes': 60, 'check_count': runtime['check_count'], 'delegation_count': submissions, 'completed_count': completed, 'receipt_id': runtime['receipt_id'],
                'next_check_at': runtime['next_check_at'], 'events': events, 'page': page, 'page_size': 5, 'total': total,
                'worker_attached': None, 'worker_note': '计划保存在服务器；是否持续检查须以主控制器接线和检查记录核验，页面轮询不代表模型执行'}


def listing(path, actor, access, *, source_id=None, page=0):
    _access(actor, access)
    if type(page) is not int or page < 0: raise ValueError('请选择有效页码')
    with opened(path) as c:
        where = 'actor=?'+(' AND source_id=?' if source_id else ''); args = [actor]+([source_id] if source_id else [])
        total = c.execute('SELECT count(*) FROM energy_schedule WHERE '+where, args).fetchone()[0]
        ids = [r[0] for r in c.execute('SELECT id FROM energy_schedule WHERE '+where+' ORDER BY rowid DESC LIMIT 5 OFFSET ?', (*args, page*5))]
    return {'plans': [detail(path, sid, actor, access) for sid in ids], 'page': page, 'page_size': 5, 'total': total}
