"""Automatic source-driven business processing; no saved-prediction fallback.

This module consumes source arrivals, calls registered native models, preserves
baselines, and records the exact outcome. Source time and processing time are
distinct. There is no browser-controlled clock or playback operation.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import json
import math
import statistics

from .energy_contracts import MODULES, instant
from .energy_store import opened, source, action, encoded, digest, ident, now
from .energy_runtime import native_predict
from .energy_plan_risk import evaluate

class LostExecutionLease(ValueError):
    pass


PROTOCOL = 'source_driven_native_v1'
EVENT = 'online_business_event_v1'
STATE = 'online_business_state_v1'
ORDER = ('pv_day', 'price_day', 'pv_update', 'price_update')


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _time(value):
    return datetime.fromisoformat(instant(value))


def last_source_day(c, source_id):
    day = c.execute('SELECT max(substr(start_at,1,10)) FROM energy_interval WHERE source_id=?', (source_id,)).fetchone()[0]
    if not day:
        raise ValueError('当前来源没有可接入的数据')
    return day


def _rows(c, sid, day):
    return [dict(r) for r in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<? ORDER BY start_at',
            (sid, day+'T00:00:00+00:00', (_time(day+'T00:00:00Z')+timedelta(days=1)).isoformat()))]


def _models(c, sid):
    selected = {}
    for r in c.execute('SELECT * FROM energy_model WHERE source_id=? ORDER BY rowid', (sid,)):
        r = dict(r); r['manifest'] = json.loads(r['manifest'])
        if r['module'] not in selected or r['status'] == 'callable_verified':
            selected[r['module']] = r
    return selected


def _state(c, key):
    row = c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1', (STATE, key)).fetchone()
    return json.loads(row['detail']) if row else None


def _feature_matrix(c, sid, model, targets, cutoff, baseline_values=None):
    """Build declared features only from available rows; never cached future X."""
    names = model['manifest'].get('feature_names', [])
    spec = model['manifest'].get('feature_sources', {})
    if not names or set(names)-set(spec):
        raise ValueError('模型未登记完整的在线输入来源，不能用历史矩阵替代当前输入')
    missing_allowed = model['manifest'].get('online_missing_allowed') is True
    definitions={f['key']:f for f in source(c,sid)['metadata'].get('fields',[])}
    vectors = []; evidence = []
    for target in targets:
        vector = []; provenance = []
        for name in names:
            rule = spec[name]; operation = rule.get('operation'); field = rule.get('field')
            start = _time(target['start_at']); rows = []
            baseline_feature={'pv_update':'solar_da_model_pred_mw','price_update':'dam_lmp_model_pred'}.get(model['module'])
            if name==baseline_feature and baseline_values is not None:
                value=baseline_values.get(target['start_at'])
            elif operation == 'calendar':
                calendar = {'hour':start.hour, 'dayofweek':start.weekday(), 'month':start.month,
                            'dayofyear':start.timetuple().tm_yday, 'is_weekend':int(start.weekday()>=5)}
                key = rule.get('component')
                if key not in calendar:
                    raise ValueError('未登记的日历变换，不猜测原模型输入')
                value = calendar[key]
            elif operation in ('direct', 'lag', 'rolling') and isinstance(field, str):
                hours = rule.get('hours', 0)
                if type(hours) is not int or hours < 0 or operation != 'direct' and hours == 0:
                    raise ValueError('模型输入窗口不合法')
                lo = start-timedelta(hours=hours)
                hi = start if operation == 'rolling' else lo+timedelta(hours=1)
                rows = [dict(r) for r in c.execute('SELECT id,start_at,end_at,values_json,availability_json FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<? ORDER BY start_at',
                                                 (sid,lo.isoformat(),hi.isoformat()))]
                values = []
                for row in rows:
                    timing = json.loads(row['availability_json']).get(field, {})
                    if timing.get('available_at') and instant(timing['available_at'])>cutoff:
                        continue
                    if row['end_at'] > cutoff:
                        # Future products require actual separate release evidence.
                        if not (definitions.get(field,{}).get('role') in ('forecast','external_forecast') and timing.get('issued_at') and timing.get('available_at')
                                and instant(timing['issued_at'])<=cutoff and instant(timing['available_at'])<=cutoff):
                            continue
                    raw = json.loads(row['values_json']).get(field)
                    if not _finite(raw):
                        continue
                    if rule.get('source_clip_min') is not None: raw=max(raw,rule['source_clip_min'])
                    if rule.get('source_clip_max') is not None: raw=min(raw,rule['source_clip_max'])
                    values.append(float(raw))
                if operation == 'rolling':
                    minimum = rule.get('min_samples', hours)
                    if type(minimum) is not int or not 1<=minimum<=hours:
                        raise ValueError('模型最少样本数未登记或不合法')
                    stat = rule.get('stat')
                    if len(values)<minimum: value=None
                    elif stat=='mean': value=sum(values)/len(values)
                    elif stat=='min': value=min(values)
                    elif stat=='max': value=max(values)
                    elif stat=='std' and rule.get('ddof') in (0,1):
                        value=statistics.pstdev(values) if rule['ddof']==0 else statistics.stdev(values) if len(values)>1 else None
                    else: raise ValueError('此统计变换没有在线执行合同')
                else:
                    value=values[0] if len(values)==1 else None
            else:
                raise ValueError('此组合特征缺少在线变换合同，不读取未来原值补齐')
            if value is not None:
                if rule.get('clip_min') is not None:value=max(value,rule['clip_min'])
                if rule.get('clip_max') is not None:value=min(value,rule['clip_max'])
            if value is None and not missing_allowed:
                raise ValueError('当前已到输入不足，模型不允许缺值；未补零或使用未来实际')
            vector.append(value)
            provenance.append({'feature':name,'value':value,'source_rows':[r['id'] for r in rows if r['end_at']<=cutoff],
                               'cutoff':cutoff,'operation':operation})
        vectors.append(vector);evidence.append({'start':target['start_at'],'inputs':provenance})
    return vectors,evidence


def _run(path, sid, model, day, cutoff, targets, baseline, key, previous=None, *, job_id=None, lease=None):
    with opened(path) as c:
        prior=c.execute('SELECT * FROM energy_run WHERE request_key=?',(key,)).fetchone()
        if job_id:
            owner=c.execute('SELECT state,lease_until FROM energy_job WHERE id=?',(job_id,)).fetchone()
            if not owner or owner['state']!='running' or owner['lease_until']!=lease:raise LostExecutionLease('执行租期已变化')
        if prior:
            if prior['origin']!='inference' or prior['model_id']!=model['id']:
                raise ValueError('原任务回执与当前模型不一致')
            return prior['id'],False
        if model['status']!='callable_verified' or not model['manifest'].get('native_artifact'):
            raise ValueError('当前任务未绑定可加载的原模型权重；未读取旧预测替代新推理')
        if model['module'].endswith('update') and baseline is None:
            raise ValueError('没有本轮真实推理的日前基线，未借用原保存预测')
        root=source(c,sid)['metadata']['asset_root']
        base={r['start_at']:r['predicted'] for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?',(baseline,))} if baseline else {}
        matrix,inputs=_feature_matrix(c,sid,model,targets,cutoff,base if baseline else None)
        retained=[];retained_snapshots=[]
        if previous:
            parent=c.execute('SELECT * FROM energy_run WHERE id=?',(previous,)).fetchone()
            if not parent or parent['origin']!='inference' or parent['model_id']!=model['id'] or parent['baseline_id']!=baseline or json.loads(parent['input_json']).get('protocol')!=PROTOCOL:
                raise ValueError('前轮修订不是本轮同模型同基线的新推理')
            parent_input=json.loads(parent['input_json']);starts={r['start_at'] for r in targets}
            retained_snapshots=[oid for oid in parent_input.get('snapshots',[]) if (snap:=c.execute('SELECT start_at FROM energy_feature_snapshot WHERE id=?',(oid,)).fetchone()) and snap['start_at'] not in starts]
            retained=[dict(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?',(previous,)) if r['start_at'] not in starts]
    # No SQLite write lock is held while a native estimator is loading/running.
    output=native_predict(model,root,matrix)
    if len(output)!=len(targets) or not all(_finite(v) for v in output):
        raise ValueError('真实模型输出数量或数值不合法')
    contract={'protocol':PROTOCOL,'targets':[r['start_at'] for r in targets],'inputs':inputs,
              'native_call_points':len(output),'retained_run':previous,'retained_points':len(retained),
              'source_time':cutoff,'historical_publication_verified':False}
    with opened(path,write=True) as c:
        if job_id:
            owner=c.execute('SELECT state,lease_until FROM energy_job WHERE id=?',(job_id,)).fetchone()
            if not owner or owner['state']!='running' or owner['lease_until']!=lease:
                raise LostExecutionLease('执行租期已变化，未把结果写入其他任务')
        prior=c.execute('SELECT id FROM energy_run WHERE request_key=?',(key,)).fetchone()
        if prior:return prior['id'],True
        run_id=ident('run');module=model['module'];snapshot_ids=list(retained_snapshots)
        for row,vector,detail in zip(targets,matrix,inputs):
            oid=ident('feature');provenance={'protocol':PROTOCOL,'model_id':model['id'],'baseline_run_id':baseline,'source_time':cutoff,'source_evidence':detail['inputs']}
            content_hash=digest([sid,model['id'],cutoff,row['start_at'],model['manifest']['feature_names'],vector,provenance])
            existing=c.execute('SELECT id FROM energy_feature_snapshot WHERE content_hash=?',(content_hash,)).fetchone()
            if existing:
                oid=existing['id']
            else:
                c.execute('INSERT INTO energy_feature_snapshot(id,created_at,source_id,module,start_at,end_at,cutoff_at,mode,feature_names_json,values_json,availability_json,provenance_json,content_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                          (oid,now(),sid,module,row['start_at'],row['end_at'],cutoff,'reconstruction',encoded(model['manifest']['feature_names']),encoded(vector),encoded({'cutoff_at':cutoff,'historical_publication_verified':False}),encoded(provenance),content_hash))
            snapshot_ids.append(oid)
        contract['snapshots']=snapshot_ids
        c.execute('INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (run_id,now(),sid,model['id'],module,day,cutoff,'reconstruction','inference',baseline,
                   digest(contract),encoded(contract),encoded(['开源来源事件驱动的新推理；未将原历史发布时间声明为已核验']),key))
        for row in retained:
            c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',
                      (run_id,*[row[k] for k in ('start_at','end_at','raw_prediction','baseline_value','correction','predicted','lower_value','upper_value')]))
        for row,raw in zip(targets,output):
            b=base.get(row['start_at']) if baseline else None
            if baseline and b is None:raise ValueError('本轮基线缺同一目标时段')
            adopted=max(0.,b+raw) if module=='pv_update' else b+raw if module=='price_update' else max(0.,raw) if module=='pv_day' else raw
            c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',
                      (run_id,row['start_at'],row['end_at'],raw,b,raw if baseline else None,adopted,None,None))
        return run_id,True


def _risk(path,runs,targets,cutoff):
    with opened(path) as c:
        values={m:{r['start_at']:dict(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?',(rid,))} for m,rid in runs.items()}
    points=[]
    for row in targets:
        at=row['start_at'];pv=values.get('pv_update',{}).get(at) or values.get('pv_day',{}).get(at);pr=values.get('price_update',{}).get(at) or values.get('price_day',{}).get(at)
        points.append({'start':at,'end':row['end_at'],'pv':pv['predicted'] if pv else None,'price':pr['predicted'] if pr else None,
            'baseline_pv':(values.get('pv_day',{}).get(at) or {}).get('predicted'),
            'baseline_price':(values.get('price_day',{}).get(at) or {}).get('predicted'),'manual':{}})
    return evaluate(points,purpose='intraday',cutoff=cutoff,intent='retrospective')


def _advice(path,sid,day,cutoff,runs,actor,key):
    """Persist a fixed native-result bundle and use the existing real report worker."""
    if not runs.get('pv_day') or not runs.get('price_day'):return None
    with opened(path,write=True) as c:
        old=c.execute('SELECT id FROM energy_job WHERE request_key=?',(key,)).fetchone()
        if old:return old['id']
        bid=ident('bundle')
        c.execute('INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)',(bid,now(),actor,sid,day,cutoff,'reconstruction','intraday',digest([key,runs])))
        for module in MODULES:
            rid=runs.get(module)
            c.execute('INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)',(bid,module,rid,'succeeded' if rid else 'missing','本轮真实模型输出' if rid else '本轮该项预测未完成'))
        from .energy_context import bundle_context
        ctx=bundle_context(c,bid)
        body={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key','bundle_id')}
        body.update(purpose='intraday',reason='自动数据接入后，使用本轮真实推理结果整理量价建议；未经人工确认，不代表已执行申报')
        jid=ident('job');stamp=now()
        c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'pending',NULL,NULL,0,NULL)",(jid,stamp,stamp,actor,key,encoded({'kind':'report','body':body})))
        c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(jid,stamp,'pending','新模型结果已固定，等待智能体形成方案建议'))
        return jid


def process_source(path, source_id, actor, *, day=None, job_id=None, lease=None):
    """Consume the existing source day automatically; every new value calls predict.

    Source-event time is kept distinct from execution time. Input source is the
    existing open dataset, not a separate playback product or model-output file.
    """
    from .energy_store import command_result,remember
    with opened(path) as c:
        from .energy_joint_registry import current as joint_current
        joint=joint_current(c,source_id)
    if joint:
        # A source event and the wall-clock controller must share one durable
        # graph. Do not replay a second generic caller across the whole day.
        from .energy_simulation import start,get_session,get_state,latest_session
        from .energy_simulation import tick
        if day is not None:
            with opened(path) as c:
                if day!=last_source_day(c,source_id):raise ValueError('当前数据事件须使用已接入的最新来源日；历史结果通过保存记录查看')
        bound=start(path,{'source_id':source_id},actor,'source-joint:'+digest([source_id,joint['graph_key']]))
        tick(path)
        with opened(path) as c:
            session=latest_session(c,source_id) or get_session(c,bound['session_id']);state=get_state(c,session['id'])
        return {'protocol':'source_driven_joint_handoff_v1','source_id':source_id,'day':session['day'],
                'session_id':session['id'],'state':state['state'],'business_time':state['business_time'],
                'job_id':state.get('job_id'),'runs':state['runs'],'modules':state['modules'],'model_execution_count':state.get('successful_model_calls',0),
                'historical_outputs_used':False,'completed':False,
                'message':'来源事件已交给同一量价协同链；任务完成状态与已生成结果分别查询，未把入队当完成'}
    with opened(path) as c:
        source(c,source_id);day=day or last_source_day(c,source_id);targets=_rows(c,source_id,day)
        if not targets:raise ValueError('所选来源日没有原生目标区间')
        models=_models(c,source_id)
        key=digest([PROTOCOL,source_id,day,{m:r['id'] for m,r in models.items()},[r['id'] for r in targets]])
        saved=_state(c,key)
        if saved and saved['state']=='completed':return saved
    cutoff=instant(day+'T00:00:00Z');runs={};outcomes={};native_calls=0;risk=None;advice_job=None
    def execute(module,selected,at):
        nonlocal native_calls
        model=models.get(module)
        try:
            if not model:raise ValueError('此来源没有登记该预测模型')
            base=runs.get('pv_day' if module=='pv_update' else 'price_day') if module.endswith('update') else None
            rid,called=_run(path,source_id,model,day,at,selected,base,'online:'+digest([key,module,at]),runs.get(module) if module.endswith('update') else None,job_id=job_id,lease=lease)
            runs[module]=rid;native_calls+=int(called)
            outcomes[module]={'state':'completed','run_id':rid,'native_points':len(selected)}
        except LostExecutionLease:
            raise
        except (ValueError,ImportError,OSError) as exc:
            outcomes[module]={'state':'blocked','message':str(exc) if isinstance(exc,ValueError) else '原模型运行依赖未就绪'}
    for module in ('pv_day','price_day'):execute(module,targets,cutoff)
    for i in range(len(targets)+1):
        at=cutoff if i==0 else targets[i-1]['end_at']
        if i:
            row=targets[i-1];event={'source_id':source_id,'source_interval':row['id'],'event_time':at,'received_at':now(),'field_count':len(json.loads(row['values_json']))}
            event_key='online-input:'+digest([PROTOCOL,source_id,row['id']])
            with opened(path,write=True) as c:
                if not command_result(c,event_key,actor,{'interval':row['id']}):
                    action(c,actor,EVENT,source_id,event);remember(c,event_key,actor,{'interval':row['id']},event)
        if i>=len(targets):break
        for module in ('pv_update','price_update'):
            dependency='pv_day' if module=='pv_update' else 'price_day'
            if runs.get(dependency):execute(module,[targets[i]],at)
            elif module not in outcomes:execute(module,[targets[i]],at)
        if runs:risk=_risk(path,runs,targets,at)
        # The final supported future-hour result is a fixed advice input; later
        # observations cannot silently alter this bundle while its LLM job runs.
        if i==len(targets)-1:advice_job=_advice(path,source_id,day,at,runs,actor,'online-advice:'+key)
    with opened(path) as c:
        output_counts={m:c.execute('SELECT count(*) FROM energy_prediction WHERE run_id=?',(rid,)).fetchone()[0] for m,rid in runs.items()}
    complete=len(runs)==4 and all(n==len(targets) for n in output_counts.values()) and all(v['state']=='completed' for v in outcomes.values())
    state={'protocol':PROTOCOL,'source_id':source_id,'day':day,'input_cutoff':targets[-1]['end_at'],'processed_at':now(),
           'state':'completed' if complete else 'partial' if runs else 'blocked','modules':outcomes,'runs':runs,
           'historical_outputs_used':False,'model_execution_count':native_calls,'output_counts':output_counts,
           'risk':risk,'plan_state':'submitted' if advice_job else 'waiting_new_predictions','advice_job_id':advice_job,
           'source_intervals':len(targets),'source_fields':len(json.loads(targets[0]['values_json']))}
    with opened(path,write=True) as c:
        if job_id:
            owner=c.execute('SELECT state,lease_until FROM energy_job WHERE id=?',(job_id,)).fetchone()
            if not owner or owner['state']!='running' or owner['lease_until']!=lease:raise LostExecutionLease('执行租期已变化，未更新数据源状态')
        action(c,actor,STATE,key,state)
    return state


def status(path, source_id):
    with opened(path) as c:
        source(c,source_id)
        rows=c.execute('SELECT detail FROM energy_action WHERE kind=? ORDER BY id DESC',(STATE,))
        state=next((v for r in rows if (v:=json.loads(r['detail'])).get('source_id')==source_id),None)
        if state:
            state=dict(state);state['prediction_times']={m:r['created_at'] for m,rid in state.get('runs',{}).items() if (r:=c.execute('SELECT created_at FROM energy_run WHERE id=? AND origin=?',(rid,'inference')).fetchone())}
            if state.get('advice_job_id'):
                row=c.execute('SELECT state,result_json,error FROM energy_job WHERE id=?',(state['advice_job_id'],)).fetchone()
                if row:
                    state['plan_state']=row['state'];result=json.loads(row['result_json']) if row['result_json'] else {};state['plan_id']=result.get('plan_id')
            return state
        return {'state':'not_started','modules':{},'model_execution_count':0,'historical_outputs_used':False,
                'message':'尚无本数据源的新模型运行回执；不以原保存预测冒充已运行'}


def tick(path):
    """Internal source-service admission, enabled by its operator configuration."""
    import os,importlib.util
    from pathlib import Path
    config=Path(os.environ.get('CECEP_ONLINE_SOURCE_CONFIG',str(Path(__file__).resolve().parents[2]/'runtime/private/online-source.json')))
    if not config.is_file():return {'submitted':False}
    selected=json.loads(config.read_text(encoding='utf-8'))
    if selected.get('enabled') is not True:return {'submitted':False}
    sid=selected.get('source_id')
    if not isinstance(sid,str) or not sid:raise ValueError('自动数据接入缺少来源绑定')
    actor=selected.get('actor')
    if not isinstance(actor,str) or not actor:return {'submitted':False,'state':'permission_required','message':'自动数据接入服务尚未绑定执行授权'}
    from .energy_runtime import task_access
    access=task_access(actor)
    if 'internal' not in access.visibilities or not ({'*','energy_project',sid}&set(access.scopes)):raise PermissionError('执行身份无权处理此来源')
    with opened(path,write=True) as c:
        s=source(c,sid);day=last_source_day(c,sid);models=_models(c,sid)
        assets={}
        for m,d in models.items():
            a=d['manifest'].get('native_artifact') or {};relative=a.get('path');root=Path(s['metadata']['asset_root']).resolve()
            f=(root/relative).resolve() if isinstance(relative,str) else None
            assets[m]=(d['id'],f.is_file(),f.stat().st_size,f.stat().st_mtime_ns) if f and f.is_relative_to(root) and f.is_file() else (d['id'],False)
        signature=digest([PROTOCOL,sid,s['content_hash'],day,assets,
                          {name:importlib.util.find_spec(name) is not None for name in ('xgboost','lightgbm')}])
        key='online-source:'+signature
        old=c.execute('SELECT id FROM energy_job WHERE request_key=?',(key,)).fetchone()
        if old:return {'submitted':False,'job_id':old['id']}
        jid=ident('job');stamp=now()
        c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'pending',NULL,NULL,0,NULL)",(jid,stamp,stamp,actor,key,encoded({'kind':PROTOCOL,'source_id':sid,'day':day})))
        c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(jid,stamp,'pending','数据源已接入，等待原生模型处理与风险计算'))
        return {'submitted':True,'job_id':jid}
