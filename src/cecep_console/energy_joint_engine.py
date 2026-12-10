"""Durable quantity/price DAG. Only complete graphs become current results."""
from datetime import datetime,timedelta
import json
from .energy_store import opened,source,encoded,digest,ident,now,action
from .energy_contracts import hours,instant
from .energy_joint_contract import PROTOCOL,BASELINE_DAYS,WEIGHT_SHA
from .energy_joint_registry import model as read_model,seed_model
from .energy_joint_inputs import frames,prepare
from .energy_joint_native import predict_batch,artifact


def _guard(path,session,job,lease):
    from .energy_runtime import task_access
    from .energy_simulation import _lease,get_state
    access=task_access(job['actor'])
    if 'internal' not in access.visibilities or not ({'*','energy_project',session['source_id']}&set(access.scopes)):raise PermissionError('当前身份已失去协同来源权限')
    request=json.loads(job['payload_json'])
    with opened(path) as c:
        _lease(c,job,lease);state=get_state(c,session['id'])
        if state['revision']!=request['revision'] or state['job_id']!=job['id']:raise ValueError('协同执行已不属于当前固定事件')
    return access


def _progress(path,job,lease,session,stage,detail):
    _guard(path,session,job,lease)
    with opened(path,write=True) as c:
        c.execute('UPDATE energy_job SET updated_at=? WHERE id=?',(now(),job['id']))
        c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(job['id'],now(),'running',detail))
        action(c,job['actor'],'joint_prediction_stage_v1',job['id'],{'session_id':session['id'],'stage':stage,'name':detail,'protocol':PROTOCOL})


def _batch(path,job,lease,session,entries,stage):
    """Resolve only byte-matching new-inference inputs; never recorded curves."""
    found={};missing=[]
    with opened(path) as c:
        for entry in entries:
            m=entry['model'];p=entry['prepared']
            key='joint-native:'+digest([session['id'],m['id'],stage,entry['day'],p['input_hash']]);entry['key']=key
            previous=c.execute("SELECT id,input_json FROM energy_run WHERE request_key=? AND origin='inference'",(key,)).fetchone()
            if previous:
                old=json.loads(previous['input_json'])
                if old.get('joint_protocol')!=PROTOCOL or old.get('input_hash')!=p['input_hash']:raise ValueError('协同缓存与固定输入不一致')
                found[entry['day']]=previous['id']
            else:missing.append(entry)
    if missing:
        _guard(path,session,job,lease);started=now()
        with opened(path) as c:root=source(c,session['source_id'])['metadata']['asset_root']
        results=predict_batch([x['model'] for x in missing],root,[x['prepared'] for x in missing])
        _guard(path,session,job,lease);batch_id=ident('native_batch')
        with opened(path,write=True) as c:
            from .energy_simulation import _lease
            _lease(c,job,lease)
            for entry,out in zip(missing,results):
                m=entry['model'];p=entry['prepared'];rid=ident('run');stamp=now()
                inputs={**p['provenance'],'protocol':PROTOCOL,'joint_protocol':PROTOCOL,'joint_role':m['manifest']['joint_role'],
                        'session_id':session['id'],'joint_graph_key':m['manifest']['joint_graph_key'],'stage':stage,'input_hash':p['input_hash'],
                        'model_id':m['id'],'native_output':out,'native_execution_id':batch_id,'native_call_points':len(p['snapshots']),
                        'baseline_run_id':p['provenance']['baseline_id'],
                        'actual_started_at':started,'actual_finished_at':stamp,'simulated_available_at':entry['cutoff'],
                        'clock_policy':session.get('clock_policy'),'wall_cycle_day':session.get('cycle_day'),
                        'forecast_use':'current_day' if entry['day']==session['day'] else 'residual_history_input',
                        'retained_run_id':entry.get('retained_run_id'),'rolling_contract':p['rolling_contract']}
                c.execute('INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(rid,stamp,session['source_id'],m['id'],m['module'],entry['day'],entry['cutoff'],'reconstruction','inference',p['provenance']['baseline_id'],p['input_hash'],encoded(inputs),encoded(['原生小时新推理；历史发布时间未证实，不冒充严格事前成绩']),entry['key']))
                if entry.get('retained_run_id'):
                    replace={x['start'] for x in p['snapshots']}
                    for row in c.execute('SELECT * FROM energy_prediction WHERE run_id=?',(entry['retained_run_id'],)).fetchall():
                        if row['start_at'] not in replace:c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',(rid,*[row[k] for k in ['start_at','end_at','raw_prediction','baseline_value','correction','predicted','lower_value','upper_value']]))
                for snapshot,raw,value,bounds in zip(p['snapshots'],out['raw'],out['values'],out['bounds']):
                    baseline=p['baseline_values'].get(snapshot['start']) if m['module'].endswith('update') else None
                    c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',(rid,snapshot['start'],snapshot['end'],raw,baseline,raw if baseline is not None else None,value,*bounds))
                action(c,job['actor'],'joint_native_called_v1',rid,{'job_id':job['id'],'session_id':session['id'],'stage':stage,'module':m['module'],'day':entry['day'],'input_hash':p['input_hash'],'native_execution_id':batch_id,'native_points':len(out['values']),'model_loaded':True,'weight_sha256':WEIGHT_SHA,'training_called':False,'dependencies':p['provenance']['dependencies']})
                found[entry['day']]=rid
    return found


def _day_targets(c,sid,day):
    rows=[dict(r) for r in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)=? ORDER BY start_at',(sid,day))]
    if len(rows)!=24:raise ValueError('协同起报日缺完整二十四个原生小时')
    return rows


def run_day_ahead(path,job,lease,session):
    from .energy_simulation_time import make_policy
    day=datetime.fromisoformat(session['day']);days=[(day-timedelta(days=i)).date().isoformat() for i in reversed(range(BASELINE_DAYS))]
    with opened(path) as c:
        power_seed=seed_model(c,session);power=read_model(c,session['model_ids']['pv_day']);price=read_model(c,session['model_ids']['price_day'])
        src=source(c,session['source_id'])
        for m in (power_seed,power,price):
            ready=artifact(c,src,m)
            if not ready['ready']:raise ValueError(ready['reason'])
    cache={};policies={};targets={}
    for target_day in days:
        policy=make_policy(target_day,static_fields=session['policy']['static_fields']);policies[target_day]=policy
        with opened(path) as c:
            targets[target_day]=_day_targets(c,session['source_id'],target_day)
            cache[target_day]=frames(c,session['source_id'],power_seed,policy['day_ahead_cutoff'],policy)
    def entries(m,dependency=None):
        result=[]
        for target_day in days:
            policy=policies[target_day]
            with opened(path) as c:p=prepare(c,session['source_id'],m,targets[target_day],policy['day_ahead_cutoff'],policy,cache=cache[target_day],dependency_id=dependency.get(target_day) if dependency else None)
            result.append({'model':m,'prepared':p,'day':target_day,'cutoff':policy['day_ahead_cutoff']})
        return result
    _progress(path,job,lease,session,'power_seed','正在真实计算日前出力初算及残差所需基线历史')
    seed=_batch(path,job,lease,session,entries(power_seed),'day_power_seed')
    _progress(path,job,lease,session,'price_seed','正在将新出力预测送入日前电价模型')
    price_seed=_batch(path,job,lease,session,entries(price,seed),'day_price_seed')
    _progress(path,job,lease,session,'power_feedback','正在将新价格反馈送入出力协同预测')
    final_power=_batch(path,job,lease,session,entries(power,price_seed),'day_power_feedback')
    _progress(path,job,lease,session,'price_final','正在计算最终日前电价并核对联合依赖')
    final_price=_batch(path,job,lease,session,entries(price,final_power),'day_price_final')
    from .energy_joint_registry import predeclaration_model
    with opened(path) as c:
        pre=predeclaration_model(c,session)
        cutoff=policies[session['day']]['day_ahead_cutoff']
        prepared=prepare(c,session['source_id'],pre,targets[session['day']],cutoff,policies[session['day']],
                         cache=cache[session['day']],baseline_id=final_price[session['day']],dependency_id=final_power[session['day']])
    _progress(path,job,lease,session,'predeclaration','正在独立预测申报前价差，未读取目标日出清或实时实际')
    pre_id=_batch(path,job,lease,session,[{'model':pre,'prepared':prepared,'day':session['day'],'cutoff':cutoff}],'pre_declaration')[session['day']]
    history_ids=[final_power[d] for d in days]
    return {'pv_day':final_power[session['day']],'price_day':final_price[session['day']],'price_update':pre_id},history_ids


def run_intraday(path,job,lease,session,state,at):
    from .energy_intraday_forecaster import future_targets
    with opened(path) as c:
        selected=future_targets(_day_targets(c,session['source_id'],session['day']),at,session.get('rolling_window_hours',4))
        power=read_model(c,session['model_ids']['pv_update']);price=read_model(c,session['model_ids']['price_update'])
        if not selected:return {},{'pv_update':{'state':'succeeded','execution_kind':'no_future_window','target_starts':[]},'price_update':{'state':'succeeded','execution_kind':'no_future_window','target_starts':[]}}
        history_ids=state.get('joint_baseline_history',[])
        if len(history_ids)!=BASELINE_DAYS:raise ValueError('本轮尚无同协议日前历史，不能混用旧K10残差')
        cache=frames(c,session['source_id'],power,at,session['policy'])
        p=prepare(c,session['source_id'],power,selected,at,session['policy'],cache=cache,baseline_id=state['runs']['pv_day'],history_ids=history_ids)
    _progress(path,job,lease,session,'power_update','正在按新日前基线真实预测日内功率残差')
    power_id=_batch(path,job,lease,session,[{'model':power,'prepared':p,'day':session['day'],'cutoff':at,'retained_run_id':state['runs'].get('pv_update')}],'intraday_power')[session['day']]
    with opened(path) as c:q=prepare(c,session['source_id'],price,selected,at,session['policy'],cache=cache,baseline_id=state['runs']['price_day'],dependency_id=power_id,history_ids=history_ids)
    _progress(path,job,lease,session,'spread_update','正在将本轮出力修订送入价差模型')
    with opened(path) as c:
        previous=c.execute('SELECT input_json FROM energy_run WHERE id=?',(state['runs'].get('price_update'),)).fetchone()
        retained=state['runs'].get('price_update') if previous and json.loads(previous['input_json']).get('stage')=='intraday_price' else None
    price_id=_batch(path,job,lease,session,[{'model':price,'prepared':q,'day':session['day'],'cutoff':at,'retained_run_id':retained}],'intraday_price')[session['day']]
    return {'pv_update':power_id,'price_update':price_id},{m:{'state':'succeeded','run_id':rid,'input_qualified':True,'input_issues':[],
              'native_points':len(selected),'target_starts':[r['start_at'] for r in selected],'rolling_contract':(p if m=='pv_update' else q)['rolling_contract']} for m,rid in [('pv_update',power_id),('price_update',price_id)]}


def run_event(path,job,lease):
    from .energy_simulation import get_session,get_state,_save_state,_lease,_targets,_visible_version
    request=json.loads(job['payload_json'])
    with opened(path) as c:
        session=get_session(c,request['session_id']);state=get_state(c,session['id'])
        if _visible_version(c,session,request['at'])!=request['visible_version']:raise ValueError('协同事件的输入揭示版本发生变化')
    _guard(path,session,job,lease);at=request['at'];runs=dict(state['runs']);outcomes=dict(state['modules']);history=state.get('joint_baseline_history',[])
    if request['phase']=='day_ahead':
        fresh,history=run_day_ahead(path,job,lease,session);runs.update(fresh)
        for module,rid in fresh.items():outcomes[module]={'state':'succeeded','run_id':rid,'new_inference':True,'input_qualified':True,'native_points':24,'execution_kind':'joint_native_inference','input_issues':[]}
        outcomes['price_update'].update(stage='pre_declaration',pre_declaration_qualified=True,
                                       qualification_scope='reconstruction',strict_pit_supported=False)
    elif request['phase']=='intraday':
        fresh,updated=run_intraday(path,job,lease,session,state,at);runs.update(fresh);outcomes.update(updated)
    else:fresh={}
    _guard(path,session,job,lease)
    with opened(path,write=True) as c:
        _lease(c,job,lease);current=get_state(c,session['id']);active=('pv_day','price_day') if request['phase']=='day_ahead' else ('pv_update','price_update') if request['phase']=='intraday' else ()
        counts={m:c.execute('SELECT count(*) FROM energy_prediction WHERE run_id=?',(rid,)).fetchone()[0] for m,rid in runs.items()}
        complete=all(counts.get(m)==24 for m in ('pv_day','price_day','pv_update','price_update'))
        calls=c.execute("SELECT count(*) FROM energy_run WHERE origin='inference' AND json_extract(input_json,'$.session_id')=?",(session['id'],)).fetchone()[0]
        final={**current,'revision':current['revision']+1,'runs':runs,'modules':outcomes,'joint_protocol':PROTOCOL,'joint_baseline_history':history,
               'state':('ended' if complete else 'ended_incomplete') if request['phase']=='review' else 'ready','processed_at':now(),'successful_model_calls':calls,
               'output_counts':counts,'prediction_complete':complete,'current_window_complete':all(outcomes.get(m,{}).get('state')=='succeeded' for m in active),
               'historical_outputs_used':False,'new_predictions':bool(fresh),'forecast_window_changed':runs!=current['runs']}
        _save_state(c,session,final)
        c.execute("UPDATE energy_job SET state='succeeded',updated_at=?,result_json=?,lease_until=NULL WHERE id=?",(now(),encoded({'session_id':session['id'],'revision':final['revision'],'joint_protocol':PROTOCOL}),job['id']))
        c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(job['id'],now(),'succeeded','本次量价协同真实推理已完成，输入与上游依赖已固定'))
    from .energy_simulation_effects import finish_event
    finish_event(path,session,final['revision'])
    return True
