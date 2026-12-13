"""Append-only last-day sessions. Each job advances one disclosed business event."""
from datetime import datetime, timedelta
import json
import math

from .energy_contracts import MODULES, instant, require_actor
from .energy_store import opened, source, action, encoded, digest, ident, now, command_result, remember
from .energy_simulation_time import make_policy, validate_policy, disclosure_version, disclose
from .energy_wallclock import POLICY as WALL_POLICY, clock as wall_clock, metadata as wall_metadata

PROTOCOL = 'last_day_online_v1'
SESSION = 'last_day_session_created_v1'
STATE = 'last_day_session_state_v1'
CONTROL = 'last_day_session_control_v1'
ORDER = ('pv_day', 'price_day', 'pv_update', 'price_update')


def _time(value): return datetime.fromisoformat(instant(value))


def _save_state(c,session,state,actor=None):
    action(c,actor or session['actor'],STATE,session['id'],state)
    from .energy_site_bindings import capture_state
    capture_state(c,session,state)


def get_session(c, session_id):
    row = c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id LIMIT 1', (SESSION, session_id)).fetchone()
    if not row: raise ValueError('所选仿真轮次不存在')
    session = json.loads(row['detail'])
    validate_policy(session['policy'])
    original = source(c, session['source_id'])
    if original['content_hash'] != session['source_hash']: raise ValueError('仿真来源版本已变化')
    return session


def get_state(c, session_id):
    get_session(c, session_id)
    row = c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1', (STATE, session_id)).fetchone()
    if not row: raise ValueError('此仿真轮次缺少持久状态')
    return json.loads(row['detail'])


def latest_session(c, source_id):
    source(c, source_id)
    row = c.execute("SELECT object_id FROM energy_action WHERE kind=? AND json_extract(detail,'$.source_id')=? ORDER BY id DESC LIMIT 1", (SESSION, source_id)).fetchone()
    return get_session(c, row['object_id']) if row else None


def paused(c, session_id):
    row = c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1', (CONTROL, session_id)).fetchone()
    return bool(json.loads(row['detail'])['paused']) if row else False


def control(path, session_id, body, actor, key):
    if not isinstance(body, dict) or set(body) != {'paused', 'expected_revision'} or type(body['paused']) is not bool or type(body['expected_revision']) is not int:
        raise ValueError('请选择明确的暂停或继续操作及当前轮次状态')
    payload = {'operation': CONTROL, 'session_id': session_id, 'body': body}
    with opened(path, write=True) as c:
        previous = command_result(c, key, actor, payload)
        if previous: return previous
        state = get_state(c, session_id)
        if state['revision'] != body['expected_revision']: raise ValueError('仿真时点已变化，请核对当前状态后操作')
        action(c, actor, CONTROL, session_id, {'paused': body['paused'], 'revision': state['revision']})
        result = {'paused': body['paused'], 'message': '当前任务完成后暂停推进' if body['paused'] else '已继续推进本轮模拟时钟'}
        remember(c, key, actor, payload, result)
        return result


def retry(path, session_id, body, actor, key):
    if not isinstance(body, dict) or set(body) != {'expected_revision'} or type(body['expected_revision']) is not int:
        raise ValueError('重试必须绑定当前固定事件')
    payload = {'operation': 'retry_simulation_event', 'session_id': session_id, 'body': body}
    with opened(path, write=True) as c:
        previous = command_result(c, key, actor, payload)
        if previous: return previous
        session, state = get_session(c, session_id), get_state(c, session_id)
        if state['revision'] != body['expected_revision']: raise ValueError('事件已推进，未改用另一个时点重试')
        job = c.execute('SELECT * FROM energy_job WHERE id=?', (state.get('job_id'),)).fetchone()
        if not job or json.loads(job['payload_json']).get('session_id') != session_id: raise ValueError('当前事件的原任务不完整')
        if job['state'] == 'failed' and state['state'] == 'queued':
            c.execute("UPDATE energy_job SET state='pending',updated_at=?,error=NULL,lease_until=NULL WHERE id=?", (now(), job['id']))
            c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)', (job['id'], now(), 'pending', '沿原模型、输入截止和轮次恢复；旧失败事件保留'))
            result = {'job_id': job['id'], 'same_delegation': True}
        elif state['state'] == 'blocked':
            new_state = _enqueue(c, session, state, state['business_time'], state['phase'])
            result = {'job_id': new_state['job_id'], 'same_scope': True}
        else:
            raise ValueError('当前事件正在执行或已经完成，无需重复提交')
        remember(c, key, actor, payload, result)
        return result


def _targets(c, session):
    return [dict(r) for r in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)=? ORDER BY start_at', (session['source_id'], session['day']))]


def prediction_coverage(c,targets,runs,rolling):
    """Compare exact hours. A pre-declaration spread cannot count as a revision."""
    starts={row['start_at'] for row in targets}
    result={}
    for module in ORDER:
        required=starts-{min(starts)} if starts and module in rolling else starts
        rid=runs.get(module)
        actual={x[0] for x in c.execute("""SELECT p.start_at FROM energy_prediction p
            JOIN energy_run r ON r.id=p.run_id WHERE r.id=? AND r.module=?
            AND coalesce(json_extract(r.input_json,'$.stage'),'')!='pre_declaration'
            AND p.predicted IS NOT NULL""",(rid,module))} if rid else set()
        result[module]=dict(expected=len(required),covered=len(required&actual),
                            missing=sorted(required-actual),excluded=sorted(starts-required),
                            reason='零点前无本日滚动起报' if required!=starts else None)
    return result


def _visible_version(c, session, at):
    # Older intervals are already revealed at the first cutoff. Their immutable
    # values are bound by source_hash, so only later intervals need projection.
    rows = c.execute('SELECT * FROM energy_interval WHERE source_id=? AND end_at>? AND start_at<? ORDER BY start_at', (session['source_id'], session['policy']['day_ahead_cutoff'], session['policy']['end'])).fetchall()
    return disclosure_version(rows, at, session['policy'])


def _enqueue(c, session, state, at, phase):
    revision = state['revision']+1
    visible = _visible_version(c, session, at)
    request = {'kind': PROTOCOL, 'session_id': session['id'], 'revision': revision, 'at': at, 'phase': phase, 'visible_version': visible}
    if session.get('joint_protocol'):request['joint_protocol']=session['joint_protocol']
    if phase=='intraday':
        from .energy_monitor_policy import before_prediction
        admission=before_prediction(c,session,state,at)
        request['admission']={'event_id':admission.get('id'),'event_ids':[e['id'] for e in admission.get('events',[admission]) if e.get('id')],'state':admission['state'],'triggered':admission['triggered'],'forecast_schedule_preserved':True}
        from .energy_intraday_forecaster import ROLLING_PROTOCOL
        from .energy_simulation_effects import ADVICE_PROTOCOL
        request.update(rolling_protocol=session.get('joint_protocol') or ROLLING_PROTOCOL,rolling_window_hours=session.get('rolling_window_hours',4),advice_protocol=ADVICE_PROTOCOL)
    key = 'last-day-step:'+digest(request)
    prior = c.execute('SELECT id FROM energy_job WHERE request_key=?', (key,)).fetchone()
    job_id, stamp = (prior['id'] if prior else ident('job')), now()
    if not prior:
        c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'pending',NULL,NULL,0,NULL)", (job_id, stamp, stamp, session['actor'], key, encoded(request)))
        c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)', (job_id, stamp, 'pending', '已固定本轮揭示范围，等待专业预测工具执行'))
    state = {**state, 'revision': revision, 'business_time': at, 'phase': phase,
             'state': 'queued', 'visible_version': visible, 'job_id': job_id,
             'queued_at': stamp, 'prediction_complete': False}
    if phase=='intraday':state.update(rolling_protocol=request['rolling_protocol'],rolling_window_hours=request['rolling_window_hours'],advice_protocol=request['advice_protocol'])
    _save_state(c,session,state)
    return state


def start(path, body, actor, key, *, model_ids=None):
    actor = require_actor(actor)
    if not isinstance(body, dict) or set(body)-{'source_id', 'restart', 'step_seconds','rolling_window_hours','day'} or not isinstance(body.get('source_id'), str):
        raise ValueError('仿真只接受既有来源和明确的新轮次操作，不接受模型输出或任意截止')
    if 'restart' in body and type(body['restart']) is not bool: raise ValueError('新轮次选项格式不正确')
    seconds = body.get('step_seconds', 3600)
    window=body.get('rolling_window_hours',4)
    if type(window) is not int or window not in (1,4):raise ValueError('当前原生小时窗口只支持一小时或四小时')
    if type(seconds) is not int or not 1 <= seconds <= 3600: raise ValueError('模拟时钟推进间隔必须为一至三千六百秒')
    payload = {'operation': PROTOCOL, 'body': body}
    if model_ids is not None:payload['internal_models']=dict(model_ids)
    with opened(path, write=True) as c:
        old = command_result(c, key, actor, payload)
        if old: return old
        src = source(c, body['source_id'])
        prior = latest_session(c, src['id'])
        stamp=now()
        accelerated='step_seconds' in body
        day=c.execute('SELECT max(substr(start_at,1,10)) FROM energy_interval WHERE source_id=?',(src['id'],)).fetchone()[0]
        if not day:raise ValueError('来源没有可用的原生区间')
        if 'day' in body:
            requested=body['day']
            from datetime import date
            try:valid_day=date.fromisoformat(requested).isoformat()==requested
            except (TypeError,ValueError):valid_day=False
            if not valid_day or requested>day or not c.execute('SELECT 1 FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)=?',(src['id'],requested)).fetchone():
                raise ValueError('请选择该来源已有原生资料的日期')
            if not accelerated:raise ValueError('历史业务日须明确选择研究回放间隔')
            day=requested
        cycle=wall_clock(day,stamp)['cycle_day']
        reusable=prior and prior['day']==day and ((accelerated and prior.get('clock_policy')=='accelerated_replay_v1') or (not accelerated and prior.get('clock_policy')==WALL_POLICY and prior.get('cycle_day')==cycle))
        if reusable and not body.get('restart'):
            if 'rolling_window_hours' in body and prior.get('rolling_window_hours',4)!=window:raise ValueError('改变预测窗口须明确创建新轮次，旧轮次及结果保留')
            result = {'session_id': prior['id'], 'reused': True}
            remember(c, key, actor, payload, result); return result
        models = {}
        for row in c.execute('SELECT id,module,status FROM energy_model WHERE source_id=? ORDER BY rowid', (src['id'],)):
            if row['module'] not in models or row['status'] == 'callable_verified': models[row['module']] = row['id']
        from .energy_joint_registry import current as current_joint
        configured=current_joint(c,src['id'])
        if model_ids is not None:
            if set(model_ids)!=set(ORDER):raise ValueError('内部资格验证须固定四项同源模型')
            models=dict(model_ids)
        elif configured:models=configured['models']
        from .energy_joint_contract import active as joint_active,PROTOCOL as JOINT_PROTOCOL
        joint=joint_active(c,models)
        from .energy_intraday_forecaster import session_references
        fixed_day_ahead_runs=None if joint else session_references(c,models)
        session_id = ident('simulation')
        static = {}
        for field in src['metadata'].get('fields', []):
            if field['key'] not in ('hub','node','weather_latitude','weather_longitude') or field.get('role') not in ('identity','location'): continue
            values = c.execute('SELECT DISTINCT json_extract(values_json,?) AS value FROM energy_interval WHERE source_id=? LIMIT 2', ('$.'+field['key'],src['id'])).fetchall()
            if len(values) == 1 and values[0]['value'] is not None: static[field['key']] = values[0]['value']
        session = {'protocol': PROTOCOL, 'id': session_id, 'actor': actor, 'created_at': stamp,
                   'source_id': src['id'], 'source_hash': src['content_hash'], 'day': day,
                   'model_ids': models, 'policy': make_policy(day, static_fields=static), 'step_seconds': seconds,
                   'rolling_window_hours':window,
                   'previous_session_id':prior['id'] if prior and prior['source_hash']==src['content_hash'] and prior['day']==day else None,
                   'clock_policy':'accelerated_replay_v1' if accelerated else WALL_POLICY, 'cycle_day':cycle,
                   'round': c.execute("SELECT count(*) FROM energy_action WHERE kind=? AND json_extract(detail,'$.source_id')=?", (SESSION, src['id'])).fetchone()[0]+1}
        if fixed_day_ahead_runs:session['fixed_day_ahead_runs']=fixed_day_ahead_runs
        if joint:session.update(joint_protocol=JOINT_PROTOCOL,joint_graph_key=json.loads(c.execute('SELECT manifest FROM energy_model WHERE id=?',(models['pv_day'],)).fetchone()[0])['joint_graph_key'])
        targets = _targets(c, session)
        if len(targets) != 24 or any(_time(r['end_at'])-_time(r['start_at']) != timedelta(hours=1) for r in targets):
            raise ValueError('当前仿真合同要求原生UTC二十四小时，不能插值或复制时段适配')
        action(c, actor, SESSION, session_id, session)
        state = {'session_id': session_id, 'revision': 0, 'runs': {}, 'modules': {},
                 'successful_model_calls': 0, 'business_time': session['policy']['day_ahead_cutoff'],
                 'phase': 'day_ahead', 'state': 'created'}
        state = _enqueue(c, session, state, state['business_time'], 'day_ahead')
        result = {'session_id': session_id, 'job_id': state['job_id'], 'reused': False}
        remember(c, key, actor, payload, result)
        return result


def _bootstrap(path):
    import os
    from pathlib import Path
    from .energy_runtime import task_access
    config = Path(os.environ.get('CECEP_ONLINE_SOURCE_CONFIG', str(Path(__file__).resolve().parents[2]/'runtime/private/online-source.json')))
    if not config.is_file(): return
    selected = json.loads(config.read_text(encoding='utf-8'))
    if selected.get('enabled') is not True: return
    actor, source_id = selected.get('actor'), selected.get('source_id')
    if not isinstance(actor, str) or not isinstance(source_id, str): return
    access = task_access(actor)
    if 'internal' not in access.visibilities or not ({'*','energy_project',source_id} & set(access.scopes)): raise PermissionError('自动仿真身份无权访问所选来源')
    with opened(path) as c:
        original = source(c, source_id)
        if latest_session(c, source_id): return
    start(path, {'source_id':source_id}, actor, 'simulation-bootstrap:'+digest([PROTOCOL,source_id,original['content_hash']]))


def _window_upgrade_due(c,session,state,at):
    from .energy_intraday_forecaster import PROTOCOL,ROLLING_PROTOCOL
    from .energy_simulation_effects import ADVICE_PROTOCOL
    if state['phase']!='intraday' or state['business_time']!=at:return False
    window=session.get('rolling_window_hours',4)
    if session.get('joint_protocol'):return state.get('rolling_protocol')!=session['joint_protocol'] or state.get('advice_protocol')!=ADVICE_PROTOCOL
    if state.get('rolling_protocol')==ROLLING_PROTOCOL and state.get('rolling_window_hours')==window:return state.get('advice_protocol')!=ADVICE_PROTOCOL
    native=[]
    for module in ('pv_update','price_update'):
        row=c.execute('SELECT manifest FROM energy_model WHERE id=?',(session['model_ids'].get(module),)).fetchone()
        if row and json.loads(row['manifest']).get('original_multivariate_protocol')==PROTOCOL:native.append(module)
    if not native:return False
    return state.get('advice_protocol')!=ADVICE_PROTOCOL or not all((state.get('modules',{}).get(module,{}).get('rolling_contract') or {}).get('protocol')==ROLLING_PROTOCOL for module in native)


def tick(path, *, bootstrap=False):
    """Real Beijing hourly batches and midnight cycles; no elapsed-speed replay."""
    if bootstrap: _bootstrap(path)
    from .energy_runtime import task_access
    with opened(path) as c:
        latest={}
        for row in c.execute('SELECT detail FROM energy_action WHERE kind=? ORDER BY id',(SESSION,)):
            item=json.loads(row['detail']);latest[item['source_id']]=item
    # Migration and midnight rollover retain the already-authorized owner; no
    # new human identity or grant is manufactured by the controller.
    for session in list(latest.values()):
        real=wall_clock(session['day'],now())
        if session.get('clock_policy')=='accelerated_replay_v1':continue
        if session.get('clock_policy')!=WALL_POLICY or session.get('cycle_day')!=real['cycle_day']:
            task_access(session['actor'])
            result=start(path,{'source_id':session['source_id']},session['actor'],
                         'beijing-cycle:'+digest([session['source_id'],session['source_hash'],real['cycle_day'],WALL_POLICY]))
            with opened(path) as c:latest[session['source_id']]=get_session(c,result['session_id'])
    # Activating an admitted graph starts a new immutable round. Running work
    # and explicitly paused rounds are preserved until they can safely yield.
    for session in list(latest.values()):
        with opened(path) as c:
            from .energy_joint_registry import current as current_joint
            selected=current_joint(c,session['source_id']);state=get_state(c,session['id'])
            task=c.execute('SELECT state FROM energy_job WHERE id=?',(state.get('job_id'),)).fetchone()
            ready=bool(selected and (session.get('joint_graph_key')!=selected['graph_key'] or session['model_ids']!=selected['models']) and not paused(c,session['id']) and not (task and task['state'] in ('pending','running')))
        if ready:
            result=start(path,{'source_id':session['source_id'],'restart':True},session['actor'],'joint-graph-round:'+digest([session['id'],selected['graph_key']]))
            with opened(path) as c:latest[session['source_id']]=get_session(c,result['session_id'])
    submitted=0
    with opened(path,write=True) as c:
        # End the old cycle only after its own outstanding task terminates.
        # Its final observations do not flow into the new day's input context.
        for row in list(c.execute("SELECT detail FROM energy_action WHERE kind=? AND json_extract(detail,'$.clock_policy')=?",(SESSION,WALL_POLICY))):
            old=json.loads(row['detail']);real=wall_clock(old['day'],now())
            if old['cycle_day']>=real['cycle_day']:continue
            state=get_state(c,old['id'])
            if state['phase']=='review':continue
            task=c.execute('SELECT state FROM energy_job WHERE id=?',(state.get('job_id'),)).fetchone()
            if state['state']=='queued' and task and task['state'] in ('pending','running'):continue
            _enqueue(c,old,state,old['policy']['end'],'review');submitted+=1
        for session in latest.values():
            if paused(c,session['id']):continue
            state=get_state(c,session['id'])
            if state['state']=='queued':continue
            if session.get('clock_policy')==WALL_POLICY:
                at=wall_clock(session['day'],now())['source_batch']
                if state['phase']!='day_ahead' and state['business_time']>=at and not _window_upgrade_due(c,session,state,at):continue
            else:
                if state['business_time']>=session['policy']['end']:continue
                if (_time(now())-_time(state.get('processed_at') or session['created_at'])).total_seconds()<session['step_seconds']:continue
                at=session['policy']['start'] if state['phase']=='day_ahead' else min((_time(state['business_time'])+timedelta(hours=1)).isoformat(),session['policy']['end'])
            _enqueue(c,session,state,at,'intraday' if at<session['policy']['end'] else 'review');submitted+=1
    return {'submitted':submitted,'active':bool(latest)}


def _lease(c, job, lease):
    row = c.execute('SELECT state,lease_until FROM energy_job WHERE id=?', (job['id'],)).fetchone()
    if not row or row['state'] != 'running' or row['lease_until'] != lease: raise ValueError('仿真任务执行租期已变化')


def run_step(path, job, lease):
    """Called by the existing durable worker, never by a page refresh."""
    from .energy_runtime import native_predict, task_access
    from .energy_simulation_inputs import build_matrix
    request = json.loads(job['payload_json'])
    if request.get('joint_protocol'):
        from .energy_joint_engine import run_event
        return run_event(path,job,lease)
    task_access(job['actor'])
    with opened(path) as c:
        _lease(c, job, lease)
        session, state = get_session(c, request['session_id']), get_state(c, request['session_id'])
        if state['revision'] != request['revision'] or state['job_id'] != job['id']: raise ValueError('仿真回执不属于当前固定事件')
        if _visible_version(c, session, request['at']) != request['visible_version']: raise ValueError('固定揭示范围与原任务不一致')
        targets = _targets(c, session)
        at, runs, outcomes = request['at'], dict(state['runs']), dict(state['modules'])
    active = ('pv_day', 'price_day') if request['phase'] == 'day_ahead' else ('pv_update', 'price_update') if request['phase'] == 'intraday' else ()
    if request['phase']=='day_ahead' and session.get('fixed_day_ahead_runs'):
        from .energy_intraday_forecaster import baseline_data
        with opened(path) as c:
            for module,rid in session['fixed_day_ahead_runs'].items():
                ref=baseline_data(c,session,rid);runs[module]=rid
                outcomes[module]={'state':'succeeded','run_id':rid,'execution_kind':'fixed_saved_reference','new_inference':False,'input_qualified':False,'reference_points':len(ref['values'])}
        active=()
    new_calls = 0
    for module in active:
        with opened(path) as c:
            _lease(c, job, lease)
            model_row = c.execute('SELECT * FROM energy_model WHERE id=?', (session['model_ids'].get(module),)).fetchone()
            if not model_row:
                outcomes[module] = {'state': 'blocked', 'reasons': ['本轮没有绑定此项原模型']}; continue
            model = {**dict(model_row), 'manifest': json.loads(model_row['manifest'])}
            if (model['source_id'], model['module']) != (session['source_id'], module): raise ValueError('固定模型跨来源或任务')
            from .energy_core_call_contract import route_issue
            issue=route_issue(model)
            if issue:
                outcomes[module]={'state':'blocked','reasons':[issue['reason']], 'input_qualified':False,
                                  'input_issues':[{'feature':'original_task_contract','name':issue['name'],'reason':issue['reason'],'blocking':True}],
                                  'input_issue_count':1,'execution_contract':issue}
                continue
            selected = targets if module.endswith('day') else [r for r in targets if r['start_at'] == at]
            from .energy_intraday_forecaster import ROLLING_PROTOCOL,future_targets
            if model['manifest'].get('original_multivariate_protocol') and request.get('rolling_protocol')==ROLLING_PROTOCOL:
                selected=future_targets(targets,at,request['rolling_window_hours'])
                if not selected:
                    outcomes[module]={'state':'succeeded','run_id':runs.get(module),'execution_kind':'no_future_window','new_inference':False,'native_points':0,'target_starts':[]}
                    continue
            reasons = []
            baseline_id = runs.get('pv_day' if module == 'pv_update' else 'price_day') if module.endswith('update') else None
            if module.endswith('update') and not baseline_id: reasons.append('本轮缺少真实计算的日前基线，未借历史曲线')
            baseline = None
            if baseline_id:
                from .energy_intraday_forecaster import baseline_data
                baseline = baseline_data(c,session,baseline_id)
            try:
                prepared = build_matrix(c, session['source_id'], model, selected, at, session['policy'], baseline=baseline)
            except (ValueError, OSError, ImportError) as exc:
                explanation = str(exc) if isinstance(exc, ValueError) else '原输入工序的既有资产或依赖未就绪'
                prepared = {'ready':False,'issues':[{'name':'原输入工序','feature':'','target_start':selected[0]['start_at'] if selected else '',
                              'reason':explanation,'blocking':True}], 'matrix':[], 'snapshots':[]}
            from .energy_model_services import _artifact
            try:
                asset = _artifact(c, source(c, session['source_id']), model)
            except ValueError as exc:
                asset = {'ready':False,'reason':str(exc)}
            if not asset['ready']: reasons.append(asset['reason'] or '未绑定经核验的可加载原权重')
            manifest = model['manifest']
            dtypes = [(manifest.get('feature_sources', {}).get(name) or {}).get('dtype') or manifest.get('feature_dtype') or manifest.get('preprocessor', {}).get('features_dtype') or manifest.get('feature_reconstruction', {}).get('dtype') for name in manifest.get('feature_names', [])]
            if dtypes and any(dtype != 'float32' for dtype in dtypes): reasons.append('输入数值表示与现有原生调用的float32合同尚未对齐，未静默改写输入')
            if not prepared['ready']:
                missing_contract = len({i['feature'] for i in prepared['issues'] if i['blocking']})
                reasons.append(str(missing_contract)+'项输入缺在线来源合同或本时点合法值')
            if reasons:
                outcomes[module] = {'state': 'blocked', 'reasons': reasons, 'input_issues': prepared['issues'], 'input_issue_count': len(prepared['issues']), 'input_qualified':prepared['ready']}; continue
            key = 'last-day-model:'+digest([session['id'], module, model['id'], baseline_id, prepared['values_hash']])
            prior = c.execute('SELECT id FROM energy_run WHERE request_key=?', (key,)).fetchone()
            if prior:
                runs[module] = prior['id']; outcomes[module] = {'state': 'succeeded', 'run_id': prior['id'], 'reused': True,'native_points':len(selected),'target_starts':[r['start_at'] for r in selected],'rolling_contract':prepared.get('rolling_contract')}; continue
            root = source(c, session['source_id'])['metadata']['asset_root']
            retained = [dict(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?', (runs.get(module),)) if r['start_at'] not in {t['start_at'] for t in selected}] if module.endswith('update') else []
        # File/hash/feature order are verified by the original native caller.
        task_access(job['actor'])
        from .energy_prediction_skill import execute_timed_skill
        started=now()
        raw_output = execute_timed_skill(path,job,lease,session,model,prepared,root,runs,native_predict)
        if len(raw_output) != len(selected) or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in raw_output): raise ValueError('模型输出长度或数值与本轮目标区间不一致')
        task_access(job['actor'])
        with opened(path, write=True) as c:
            _lease(c, job, lease)
            rid, stamp = ident('run'), now()
            inputs = {'protocol': PROTOCOL, 'session_id': session['id'], 'model_id': model['id'],
                      'simulated_available_at': at, 'actual_started_at':started, 'actual_finished_at': stamp,
                      'policy_hash': session['policy']['policy_hash'], 'snapshots': prepared['snapshots'],
                      'baseline_run_id': baseline_id, 'native_call_points': len(selected),
                      'rolling_contract':prepared.get('rolling_contract'),
                      'native_output': model.get('_native_output'), 'clock_policy':session.get('clock_policy'), 'wall_cycle_day':session.get('cycle_day'),
                      'retained_run_id': runs.get(module) if module.endswith('update') else None}
            c.execute('INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (rid, stamp, session['source_id'], model['id'], module, session['day'], at, 'reconstruction', 'inference', baseline_id, prepared['input_hash'], encoded(inputs), encoded(['本轮仿真输入政策，不证明真实历史发布时间']), key))
            for row in retained:
                c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)', (rid, *[row[k] for k in ('start_at','end_at','raw_prediction','baseline_value','correction','predicted','lower_value','upper_value')]))
            for point_index, (row, raw) in enumerate(zip(selected, raw_output)):
                b = baseline['values'].get(row['start_at']) if baseline else None
                if baseline and b is None: raise ValueError('本轮基线缺同目标小时')
                value = b+raw if baseline else raw
                clip = model['manifest'].get('output', {}).get('adopted_clip_min')
                if module == 'pv_update': clip = 0 if clip is None else clip
                if clip is not None: value = max(clip, value)
                bounds = (model.get('_native_output') or {}).get('bounds', [])
                lower, upper = bounds[point_index] if point_index < len(bounds) else (None, None)
                c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)', (rid, row['start_at'], row['end_at'], raw, b, raw if baseline else None, value, lower, upper))
            runs[module] = rid; new_calls += 1
            outcomes[module] = {'state': 'succeeded', 'run_id': rid, 'native_points': len(selected), 'input_qualified':True,
                                'input_issues':prepared['issues'],'input_issue_count':len(prepared['issues']),'target_starts':[r['start_at'] for r in selected],'rolling_contract':prepared.get('rolling_contract')}
    with opened(path, write=True) as c:
        _lease(c, job, lease)
        current = get_state(c, session['id'])
        if current['revision'] != request['revision']: raise ValueError('仿真事件已切换，未把回执贴到另一轮次')
        counts = {m: c.execute('SELECT count(*) FROM energy_prediction WHERE run_id=?', (rid,)).fetchone()[0] for m, rid in runs.items()}
        rolling=set()
        for m in ('pv_update','price_update'):
            model=c.execute('SELECT manifest FROM energy_model WHERE id=?',(session['model_ids'].get(m),)).fetchone()
            if model and json.loads(model[0]).get('original_multivariate_protocol'):rolling.add(m)
        coverage=prediction_coverage(c,targets,runs,rolling)
        complete = all(not coverage[m]['missing'] and outcomes.get(m,{}).get('state')=='succeeded' for m in ORDER)
        calls = c.execute("SELECT count(*) FROM energy_run WHERE origin='inference' AND json_extract(input_json,'$.session_id')=?", (session['id'],)).fetchone()[0]
        final = {**current, 'revision': current['revision']+1, 'runs': runs, 'modules': outcomes,
                 'state': ('ended' if complete else 'ended_incomplete') if request['phase'] == 'review' else 'ready' if all(outcomes.get(m, {}).get('state') == 'succeeded' for m in active) else 'blocked',
                 'successful_model_calls': calls, 'output_counts': counts,
                 'processed_at': now(), 'prediction_coverage':coverage, 'prediction_complete': complete, 'historical_outputs_used': False}
        final['new_predictions']=new_calls>0
        final['current_window_complete']=all(outcomes.get(m,{}).get('state')=='succeeded' for m in active)
        final['forecast_window_changed']=runs!=current.get('runs',{}) and any(any(start>at for start in outcomes.get(m,{}).get('target_starts',[])) for m in active)
        _save_state(c,session,final,job['actor'])
        c.execute("UPDATE energy_job SET state='succeeded',updated_at=?,result_json=?,lease_until=NULL WHERE id=?", (now(), encoded({'session_id': session['id'], 'revision': final['revision'], 'model_results_complete': complete}), job['id']))
        c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)', (job['id'], now(), 'succeeded', '本轮揭示与资格处理已保存；预测是否完成按各模型实际回执判断'))
    from .energy_simulation_effects import finish_event
    finish_event(path, session, final['revision'])
    return True


def current_context(c, session_id, *, wall_at=None):
    """Only this round's native outputs, and only the currently disclosed data."""
    from .energy_views import context
    from .energy_auto_plan import read as auto_plan_setting
    from .energy_intraday_forecaster import reference_metadata
    session, state = get_session(c, session_id), get_state(c, session_id)
    state = dict(state)
    if state.get('bundle_id'):
        from .energy_context import bundle_context
        fixed = bundle_context(c, state['bundle_id'])
        fixed['simulation'].update(current_state=state['state'], pending_business_time=state['business_time'] if state['state']=='queued' else None)
        fixed['simulation']['wall_clock']=wall_metadata(session,wall_at or now())
        from .energy_core_call_contract import qualify_context
        return qualify_context(c,session,_live_wall_context(c,session,state,fixed,wall_at))
    if state['state'] == 'queued':
        job = c.execute('SELECT state,error FROM energy_job WHERE id=?', (state['job_id'],)).fetchone()
        if job and job['state'] == 'failed': state.update(state='failed', error=job['error'])
    ctx = context(c, session['source_id'], session['day'], state['business_time'], 'reconstruction')
    targets = _targets(c, session)
    predictions = {m: {r['start_at']: dict(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?', (rid,))} for m, rid in state['runs'].items()}
    for point, raw in zip(ctx['points'], targets):
        revealed = disclose(raw, state['business_time'], session['policy'])
        point['values'] = revealed['values']
        point['observation_values'] = {k: v if revealed['evidence'].get(k, {}).get('available') else None for k, v in point['observation_values'].items()}
        pv = point['observation_values'].get('solar_actual_mw')
        point.update(actual_visible=any(point['observation_values'].get(k) is not None for k in ('solar_actual_mw','dam_lmp','rt_lmp','rt_minus_da_lmp')), pv_comparison=max(0,pv) if pv is not None else None,
                     field_availability=revealed['evidence'], predictions={})
        for module in MODULES:
            p = predictions.get(module, {}).get(raw['start_at'])
            point['predictions'][module] = {'value': p['predicted'], 'raw': p['raw_prediction'], 'baseline': p['baseline_value'], 'correction': p['correction'],
                                             'lower':p['lower_value'],'upper':p['upper_value'],'interval_target':'adopted','interval_kind':'conditional_quantiles_10_90' if session.get('joint_protocol') else 'saved_range'} if p else None
    for coverage in ctx['coverage']:
        module = coverage['key']; outcome = state['modules'].get(module, {})
        coverage.update(run_id=state['runs'].get(module), count=len(predictions.get(module, {})), status='已固定日前基线（历史研究）' if outcome.get('execution_kind')=='fixed_saved_reference' else '本轮真实推理结果' if module in state['runs'] else '本轮尚无新预测',
                        callable=outcome.get('state') == 'succeeded' and outcome.get('execution_kind')!='fixed_saved_reference', reason='；'.join(outcome.get('reasons', [])) or '本轮模型及输入条件正在独立核验')
    # Historical plans remain available in the historical view; never present
    # an unrelated saved D-day plan as this session's current adopted version.
    valid_bundles = {r['object_id'] for r in c.execute("SELECT object_id FROM energy_action WHERE kind='simulation_bundle_bound' AND json_extract(detail,'$.session_id')=?", (session_id,))}
    ctx['plans'] = [p for p in ctx['plans'] if c.execute('SELECT bundle_id FROM energy_plan WHERE id=?', (p['id'],)).fetchone()['bundle_id'] in valid_bundles]
    ctx.update(context_key=digest([PROTOCOL, session_id, state['revision'], state['visible_version'], state['runs']]),
               simulation={'id': session_id, 'round': session['round'], 'state': state['state'], 'revision': state['revision'], 'paused': paused(c, session_id), 'auto_plan': auto_plan_setting(c,session['source_id']),
                           'business_time': state['business_time'], 'phase': state['phase'], 'step_seconds': session['step_seconds'], 'problem': state.get('error'),
                           'actual_processed_at': state.get('processed_at'), 'model_results': state['modules'],
                           'successful_model_calls': state['successful_model_calls'], 'policy_hash': session['policy']['policy_hash'],
                           'prediction_complete': state['prediction_complete'], **reference_metadata(session),'wall_clock':wall_metadata(session,wall_at or now())},
               publication_status='模拟揭示合同；原真实发布时间不补造')
    from .energy_core_call_contract import qualify_context
    return qualify_context(c,session,_live_wall_context(c,session,state,ctx,wall_at))


def _live_wall_context(c,session,state,ctx,wall_at=None):
    real=wall_metadata(session,wall_at or now())
    if not real:return ctx
    from .energy_observations import observation_values
    metadata=source(c,session['source_id'])['metadata']
    for point,row in zip(ctx['points'],_targets(c,session)):
        visible=disclose(row,real['source_batch'] if real['is_current_cycle'] else session['policy']['end'],session['policy'])
        values=observation_values(metadata,visible['values'])['values']
        pv=values.get('solar_actual_mw')
        point.update(values=visible['values'],observation_values=values,field_availability=visible['evidence'],
                     pv_comparison=max(0,pv) if pv is not None else None,actual_visible=any(v is not None for v in values.values()))
    observed=real['source_batch'] if real['is_current_cycle'] else session['policy']['end']
    if ctx['cutoff']!=observed:
        ctx.pop('bundle_id',None);ctx.pop('binding',None)
        ctx['cutoff']=observed
        ctx['context_key']=digest([PROTOCOL,session['id'],observed,state['runs']])
    ctx['simulation'].update(wall_clock=real,business_time=observed,current_business_time=real['source_now'] if real['is_current_cycle'] else observed,prediction_input_cutoff=state['business_time'])
    prior=session.get('previous_session_id')
    if prior and not any(x['count'] for x in ctx['coverage'] if x['key'].endswith('day')):
        old=get_session(c,prior);old_state=get_state(c,prior)
        if old['source_hash']==session['source_hash'] and old['day']==session['day']:
            for module in ('pv_day','price_day'):
                rid=old_state['runs'].get(module)
                row=c.execute('SELECT origin,input_json FROM energy_run WHERE id=?',(rid,)).fetchone() if rid else None
                if not row or row['origin']!='inference' or json.loads(row['input_json']).get('session_id')!=prior:continue
                values={r['start_at']:r['predicted'] for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?',(rid,))}
                for point in ctx['points']:
                    point.setdefault('reference_predictions',{})[module]=values.get(point['start'])
            ctx['display_reference']={'name':'上轮已计算基线参考 · 本轮正在重新生成','round':old['round'],'current_inference':False}
    return ctx


def unstarted_context(c,source_id,day):
    """The simulated current day never falls back to its archived predictions."""
    from .energy_views import context
    policy=make_policy(day);ctx=context(c,source_id,day,policy['day_ahead_cutoff'],'reconstruction')
    rows=c.execute('SELECT * FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)=? ORDER BY start_at',(source_id,day))
    for point,row in zip(ctx['points'],rows):
        revealed=disclose(row,ctx['cutoff'],policy)
        point.update(values=revealed['values'],observation_values={k:None for k in point['observation_values']},actual_visible=False,
                     pv_comparison=None,predictions={m:None for m in MODULES},field_availability=revealed['evidence'])
    for item in ctx['coverage']:item.update(count=0,run_id=None,callable=False,status='本轮尚未启动',reason='尚无本轮真实模型调用回执')
    ctx['plans']=[];ctx['context_key']=digest(['simulation-not-started',source_id,day,policy['policy_hash']])
    ctx['publication_status']='最后一天模拟当前业务日；尚未启动，不引用原D日曲线'
    return ctx


def controller(path,stop):
    """Advance the wall calendar independently of slow numeric/provider calls."""
    import logging
    while not stop.is_set():
        try:tick(path,bootstrap=True)
        except Exception:logging.getLogger(__name__).warning('北京时间轮次检查未完成；既有任务和结果保留')
        stop.wait(1)
