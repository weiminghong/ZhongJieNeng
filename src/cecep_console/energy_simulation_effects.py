"""Bind every computed event to the same risk, agent and plan context."""
import json

from .energy_store import opened, action, encoded, digest, ident, now
from .energy_contracts import MODULES

BINDING = 'simulation_bundle_bound'
RISK = 'simulation_risk_assessed_v1'
ADVICE_PROTOCOL='future_window_advice_v3'


def adoption_window(points,purpose,decision):
    from datetime import datetime
    at=datetime.fromisoformat(decision)
    unstarted=[x for x in points if datetime.fromisoformat(x['start'])>=at]
    future=[x for x in unstarted if x.get('pv') is not None or x.get('price') is not None]
    def revised(point):return point.get('updated_pv') is not None or point.get('updated_price') is not None or bool(point.get('manual'))
    updated=[x['start'] for x in future if revised(x)]
    reason=''
    if not unstarted:reason='本轮已经没有未来可采用时段；不能将末版追认到过去'
    elif not future:reason='未来时段暂无有效量价参考，不能确认采用空值'
    elif purpose=='intraday' and any(revised(x) for x in points) and not updated:reason='本版日内修正已过可采用窗口，请按当前结果生成新方案；旧原稿保留'
    retained=[x['start'] for x in future if not revised(x)]
    starts=updated if purpose=='intraday' else [x['start'] for x in future]
    if not reason and purpose=='intraday' and not starts:
        reason='未来时段尚无本次修订；日前参考保留，但不能标作日内调整采用'
    return {'allowed':not reason,'starts':starts,'eligible_starts':[x['start'] for x in future],
            'revised_starts':updated,'retained_starts':retained,
            'excluded_starts':[x['start'] for x in points if x not in future],'reason':reason}


def plan_scope(c,plan):
    row=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id LIMIT 1',(BINDING,plan['bundle_id'])).fetchone()
    if not row:return None
    bound=json.loads(row['detail'])
    from .energy_simulation import get_session,get_state
    session=get_session(c,bound['session_id']);state=get_state(c,session['id'])
    from .energy_wallclock import metadata as wall_metadata
    from .energy_simulation import now as simulation_now
    real=wall_metadata(session,simulation_now())
    decision=(real['source_now'] if real['is_current_cycle'] else session['policy']['end']) if real else state['business_time']
    return {'id':session['id'],'round':session['round'],'business_time':bound['cutoff'],
            'current_business_time':decision,'current_revision':state['revision'],
            'adoption_window':adoption_window(plan['points'],plan['purpose'],decision),
            'input_batch':state['business_time'],'phase':state['phase'],'state':state['state'],
            'historical_outputs_used':False,'decision_time':decision,'wall_clock':real}



def guard_plan(c,plan,body,starts=None):
    scope=plan_scope(c,plan)
    if not scope:return None
    from .energy_core_call_contract import require_core_route
    from .energy_simulation import get_session
    for model_id in get_session(c,scope['id'])['model_ids'].values():
        row=c.execute('SELECT * FROM energy_model WHERE id=?',(model_id,)).fetchone()
        if row:require_core_route({**dict(row),'manifest':json.loads(row['manifest'])})
    if body.get('expected_simulation_revision')!=scope['current_revision']:
        raise ValueError('模拟业务时钟已变化，请重新核对此方案的可调整时段')
    from .energy_simulation import latest_session
    if latest_session(c,plan['source_id'])['id']!=scope['id']:
        raise ValueError('这是已保留的旧轮次，只能查看，不能作为当前采用调整')
    if starts is not None and any(start<scope['decision_time'] for start in starts):
        raise ValueError('已开始或已经过去的时段不能修改；只另存本轮尚未执行区间')
    return scope


def adoption_map(c,session_id):
    """Per-hour human decisions, never a market submission or final plan backfill."""
    from .energy_simulation import get_session,_targets
    session=get_session(c,session_id)
    result={r['start_at']:None for r in _targets(c,session)}
    rows=c.execute("SELECT detail FROM energy_action WHERE kind='simulation_adoption_confirmed_v1' AND json_extract(detail,'$.session_id')=? ORDER BY id",(session_id,))
    for row in rows:
        record=json.loads(row['detail'])
        for start in record['starts']:
            if start in result and record['simulated_confirmed_at']<=start:
                result[start]={'plan_id':record['plan_id'],'simulated_confirmed_at':record['simulated_confirmed_at'],
                               'confirmation_kind':'workbench_simulated_adoption',
                               'adoption_kind':'retained_day_ahead' if start in record.get('retained_starts',[]) else 'revised' if start in record.get('revised_starts',[]) else 'legacy_unspecified'}
    return result


def project_bundle(c, bundle_id, ctx):
    row = c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id LIMIT 1', (BINDING,bundle_id)).fetchone()
    if not row: return ctx
    bound = json.loads(row['detail'])
    from .energy_simulation import get_session, get_state, paused
    from .energy_simulation_time import disclose
    session = get_session(c, bound['session_id'])
    from .energy_auto_plan import read as auto_plan_setting
    from .energy_intraday_forecaster import reference_metadata
    if (ctx['source_id'],ctx['day'],ctx['cutoff']) != (session['source_id'],session['day'],bound['cutoff']):
        raise ValueError('本轮固定结果的来源、日期或信息截止不一致')
    rows = {r['start_at']:dict(r) for r in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)=?', (ctx['source_id'],ctx['day']))}
    for point in ctx['points']:
        revealed = disclose(rows[point['start']],ctx['cutoff'],session['policy'])
        point['values'] = revealed['values']
        point['observation_values'] = {key: revealed['values'].get(key) if revealed['evidence'].get(key,{}).get('available') else None for key in point['observation_values']}
        pv = point['observation_values'].get('solar_actual_mw')
        point.update(field_availability=revealed['evidence'], simulation_disclosure=True, actual_visible=any(v is not None for v in point['observation_values'].values()),
                     pv_comparison=max(0.,pv) if pv is not None else None)
    for coverage in ctx['coverage']:
        run = c.execute('SELECT * FROM energy_run WHERE id=?',(coverage.get('run_id'),)).fetchone()
        outcome=bound.get('model_results',{}).get(coverage['key'],{})
        coverage['prediction_generated_at'] = run['created_at'] if run else None
        coverage['status'] = '已固定日前基线（历史研究）' if coverage['key'] in session.get('fixed_day_ahead_runs',{}) else '本轮真实模型预测' if run else '本轮此项尚未完成'
        coverage['reason']='；'.join(outcome.get('reasons',[])) or ('本轮输入与模型回执已固定' if run else '此项尚未完成本轮真实模型调用')
        coverage['callable']=outcome.get('state')=='succeeded' and coverage['key'] not in session.get('fixed_day_ahead_runs',{})
        from .energy_intraday_forecaster import fixed_reference
        coverage['origin']=run['origin'] if run else None
        coverage['fixed_saved_reference']=bool(run and fixed_reference(session,run))
        coverage['current_window']=outcome.get('rolling_contract')
        saved_inputs=json.loads(run['input_json']) if run else {}
        if saved_inputs.get('stage')=='pre_declaration':
            coverage.update(stage='pre_declaration',pre_declaration_qualified=True,input_qualified=True,
                            qualification_scope='reconstruction',strict_pit_supported=False)
    state=get_state(c,session['id'])
    if state['state']=='queued':
        job=c.execute('SELECT state FROM energy_job WHERE id=?',(state.get('job_id'),)).fetchone()
        if job and job['state']=='failed':state={**state,'state':'failed'}
    ctx['simulation'] = {**bound, 'id':session['id'], 'round':session['round'], 'business_time':ctx['cutoff'],
                         'current_business_time':state['business_time'],'current_revision':state['revision'],
                         'current_state':state['state'],'paused':paused(c,session['id']),
                         **reference_metadata(session), 'policy_hash':session['policy']['policy_hash']}
    pre=next((x for x in ctx['coverage'] if x['key']=='price_update' and x.get('stage')=='pre_declaration'),None)
    if pre:
        ctx['simulation']['pre_declaration_spread']={'qualified':True,'state':'succeeded','forecast_count':pre['count'],
                                                   'cutoff':bound['cutoff'],'strict_pit_supported':False,
                                                   'scope':'declared_reconstruction_policy'}
    valid={r['object_id'] for r in c.execute("SELECT object_id FROM energy_action WHERE kind=? AND json_extract(detail,'$.session_id')=?",(BINDING,session['id']))}
    ctx['plans']=[p for p in ctx['plans'] if c.execute('SELECT bundle_id FROM energy_plan WHERE id=?',(p['id'],)).fetchone()['bundle_id'] in valid]
    from .energy_wallclock import metadata as wall_metadata
    from .energy_simulation import now as simulation_now
    ctx['simulation']['wall_clock']=wall_metadata(session,simulation_now())
    ctx['simulation']['auto_plan'] = auto_plan_setting(c, session['source_id'])
    ctx['binding']['name'] = '本轮自动预测 · 固定时点'
    link=c.execute("SELECT detail FROM energy_action WHERE kind='simulation_event_effects' AND object_id=? ORDER BY id DESC LIMIT 1",(bundle_id,)).fetchone()
    if link:
        details=json.loads(link['detail']);job=c.execute('SELECT state,result_json FROM energy_job WHERE id=?',(details.get('report_job_id'),)).fetchone()
        if job:
            value=json.loads(job['result_json']) if job['result_json'] else {}
            ctx['simulation'].update(plan_state='paused' if value.get('state')=='cancelled' else job['state'],plan_id=value.get('plan_id'))
    ctx['publication_status'] = '按原生区间逐时揭示的历史数据业务仿真；未知原始发布时间保留未知'
    from .energy_core_call_contract import qualify_context
    return qualify_context(c,session,ctx)


def finish_event(path, session, expected_revision):
    from .energy_simulation import get_state
    from .energy_context import bundle_context
    from .energy_simulation_risk import report as assess
    with opened(path,write=True) as c:
        state = get_state(c,session['id'])
        if state['revision'] != expected_revision: return None
        from .energy_auto_plan import read as auto_plan_setting
        automatic = auto_plan_setting(c, session['source_id'])
        at = state['business_time']; purpose = 'day_ahead' if state['phase']=='day_ahead' else 'intraday'
        signature = digest([session['id'],at,state['runs']]); request_hash='simulation-fixed:'+signature
        old = c.execute('SELECT id FROM energy_bundle WHERE request_hash=?',(request_hash,)).fetchone()
        bid = old['id'] if old else ident('bundle')
        counts = state.get('output_counts',{})
        bound = {'session_id':session['id'],'source_id':session['source_id'],'day':session['day'],
                 'cutoff':at,'phase':state['phase'],'state':state['state'],'revision':state['revision'],
                 'actual_processed_at':state['processed_at'],'successful_model_calls':state['successful_model_calls'],
                 'prediction_complete':state.get('prediction_complete',False),'model_results':state['modules']}
        if not old:
            c.execute('INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)',(bid,now(),session['actor'],session['source_id'],session['day'],at,'reconstruction',purpose,request_hash))
            for module in MODULES:
                rid=state['runs'].get(module)
                c.execute('INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)',(bid,module,rid,'succeeded' if rid else 'missing','本轮真实模型结果' if rid else '本轮此项尚未完成'))
            action(c,session['actor'],BINDING,bid,bound)
        ctx=bundle_context(c,bid)
        previous=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(RISK,session['id'])).fetchone()
        report=assess(ctx,purpose,json.loads(previous['detail'])['report'] if previous else None)
        from .energy_monitor_policy import evaluate as monitor_deviation
        monitor_event=monitor_deviation(c,ctx,session['actor'])
        from .energy_feedback_trial import use,track
        track(c,ctx,session,session['actor'])
        if purpose=='intraday' and state['state']=='ready' and any(p['start']>at for p in ctx['points']) and counts.get('pv_update') and ctx.get('execution_contract',{}).get('qualified') is not False:
            use(c,ctx,session,session['actor'])
        rolling=None
        if purpose=='intraday' and state['state']=='ready' and at<session['policy']['end'] and counts.get('pv_update') and counts.get('price_update'):
            from .energy_rolling_business import freeze,CHANGE
            try:
                rolling=freeze(c,ctx,monitor_event,session['actor'])
            except ValueError as exc:
                action(c,session['actor'],CHANGE,bid,{'session_id':session['id'],'bundle_id':bid,'cutoff':at,'items':[],
                       'issues':[{'plan_id':None,'reason':str(exc)}]})
        report_signature=digest(sorted({(w['rule'],w['state']) for w in report['warnings']}))
        if not c.execute('SELECT 1 FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,\'$.bundle_id\')=?',(RISK,session['id'],bid)).fetchone():
            action(c,session['actor'],RISK,session['id'],{'bundle_id':bid,'risk_signature':report_signature,'report':report})
        # Numeric updates do not wait for the language provider. Text jobs keep
        # their own fixed bundle even if the next source hour arrives meanwhile.
        prior_effect=c.execute("SELECT detail FROM energy_action WHERE kind='simulation_event_effects' AND object_id=? ORDER BY id DESC LIMIT 1",(bid,)).fetchone()
        same_advice=bool(prior_effect and json.loads(prior_effect['detail']).get('advice_protocol')==ADVICE_PROTOCOL)
        meaningful=not previous or json.loads(previous['detail'])['risk_signature']!=report_signature or at==session['policy']['end'] or (previous and json.loads(previous['detail'])['report']['purpose']!=purpose) or state.get('auto_plan_revision',0)!=automatic['revision'] or state.get('forecast_window_changed',False) or not same_advice
        meaningful=meaningful or monitor_event.get('triggered',False) or bool(rolling and rolling['items'])
        has_future=any(p['start']>at for p in ctx['points'])
        jid=json.loads(prior_effect['detail']).get('report_job_id') if same_advice else None
        if automatic['enabled'] and meaningful and has_future and at<session['policy']['end'] and counts.get('pv_day') and counts.get('price_day') and ctx.get('execution_contract',{}).get('qualified') is not False:
            key='simulation-advice:'+digest([session['id'],bid,automatic['revision'],ADVICE_PROTOCOL]);saved=c.execute('SELECT id FROM energy_job WHERE request_key=?',(key,)).fetchone()
            jid=saved['id'] if saved else ident('job')
            if not saved:
                body={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key','bundle_id')}
                body.update(purpose=purpose,analysis_intent='retrospective',reason='按本轮已完成的真实模型预测整理量价建议，保留本次信息截止、风险及依据；待人工采用。')
                body['automatic_plan'] = {'revision': automatic['revision']}
                stamp=now();c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'pending',NULL,NULL,0,NULL)",(jid,stamp,stamp,session['actor'],key,encoded({'kind':'report','body':body})))
                c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(jid,stamp,'pending','本轮量价结果和风险已固定，正在形成方案建议'))
            state = {**state, 'auto_plan_revision': automatic['revision']}
        action(c,session['actor'],'simulation_event_effects',bid,{'report_job_id':jid,'risk_reference':bid,'advice_protocol':ADVICE_PROTOCOL})
        from .energy_simulation import _save_state
        _save_state(c,session,{**state,'bundle_id':bid,'risk_reference':bid,'report_job_id':jid})
        return bid
