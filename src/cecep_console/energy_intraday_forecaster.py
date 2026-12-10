"""Hourly multivariate calls to the existing, frozen original TimesFM3 asset.

All selected K10/K18 covariates are retained. Unrevealed horizon covariates
stay on the historical side; future actuals never become forecast inputs.
Fixed recorded day-ahead references are labelled separately from new calls.
"""
from functools import lru_cache
from pathlib import Path
import ast
import csv
import hashlib
import json
import math
import os
import re
import subprocess
import sys

PROTOCOL = 'original_timesfm3_multivariate_intraday_v1'
ROLLING_PROTOCOL = 'original_timesfm3_multivariate_future_hours_v2'
ROLLING_HOURS = (1,4)
WEIGHT_SHA = 'a7592b0a8432baee54483254e5647856911ce69e09d09a9bb65904b2d98f17da'
REVISION = '43046b85ec22d584a13f8098c2ed39c889e129c2'
BASELINE_SHA = 'dddbb2339486e39f3bccdda9fb6a9ca74655ad54d82edeaa4f28096858a5f396'
FEATURES = {
 'pv_update': ['solar_rtd_forecast_mw','solar_da_model_pred_mw','solar_actual_mw_clean_lag_1h','solar_actual_mw_clean_lag_24h','solar_actual_mw_clean_lag_72h','shortwave_radiation','solar_rtpd_forecast_mw','solar_actual_mw_clean_roll_3h_std','solar_hasp_forecast_mw','solar_actual_mw_clean_lag_3h'],
 'price_update': ['rt_minus_da_lmp_lag_1h','dam_lmp_diff_1h','rt_lmp_last_lag_1h','rt_minus_da_lmp_energy_lag_1h','renewable_rtd_forecast_mw_diff_1h','dam_lmp','net_load_rtd_forecast_mw_diff_1h','rt_minus_da_lmp_roll_3h_mean','rt_lmp_congestion_last_lag_1h','dam_lmp_congestion','dam_lmp_diff_3h','solar_rtd_forecast_mw_diff_1h','rt_lmp_std_lag_1h','rt_lmp_p95_lag_1h','dam_lmp_congestion_diff_1h','rt_minus_da_lmp_energy_lag_24h','renewable_intraday_delta_mw','hour_cos'],
}
TARGETS = {'pv_update':'intraday_residual_target_mw','price_update':'rt_minus_da_lmp'}
PURE = {
 'generation_two_stage_gpu.py': ('present','add_time_features','add_lag_and_roll_features','build_frame'),
 'train_and_evaluate.py': ('add_time_features',),
 'train_modular_pipeline.py': ('add_supply_demand_features',),
 'spread_deep_dive.py': ('add_spread_features',),
 'price_spread_retrain_gpu.py': ('unique_present','add_time_features','add_supply_features','add_lag_roll_features','build_frame'),
}


def finite(v):
    return type(v) in (int,float) and math.isfinite(v)


def contract_issue(model):
    m=model.get('manifest') or {};module=model.get('module')
    if m.get('original_multivariate_protocol') != PROTOCOL:
        return '日内多变量调用协议未登记' if m.get('original_multivariate_protocol') else None
    valid=(module in FEATURES and m.get('feature_names')==FEATURES[module] and m.get('output_target')==TARGETS[module]
           and m.get('checkpoint_revision')==REVISION and m.get('native_artifact',{}).get('sha256')==WEIGHT_SHA
           and m.get('baseline_asset',{}).get('sha256')==BASELINE_SHA and m.get('future_input_policy')=='known_only_otherwise_historical')
    return None if valid else '日内原模型的特征顺序、目标、冻结快照或输入时点合同不一致'


def _file(root,ref):
    from .energy_original_forecaster import checked
    return checked(root,ref['path'],ref['sha256'])


@lru_cache(maxsize=8)
def _baseline(path,sha,size,mtime):
    from .energy_contracts import instant
    values={}
    with Path(path).open(newline='') as f:
        for row in csv.DictReader(f):
            raw=float(row['day_ahead_prediction_mw'])
            if finite(raw):values[instant(row['timestamp_utc'])]=raw
    return values


def baseline_values(root,manifest):
    p=_file(root,manifest['baseline_asset']);s=p.stat()
    return _baseline(str(p),manifest['baseline_asset']['sha256'],s.st_size,s.st_mtime_ns)


def _pure(root,manifest,script,namespace):
    """Only original named pure builders are evaluated, never training entrypoints."""
    file=_file(root,manifest['builder_sources'][script]);tree=ast.parse(file.read_text(encoding='utf-8'))
    nodes=[ast.ImportFrom(module='__future__',names=[ast.alias(name='annotations')],level=0)]
    for n in tree.body:
        if isinstance(n,ast.FunctionDef) and n.name in PURE[script]:
            for x in ast.walk(n):
                if isinstance(x,(ast.Import,ast.ImportFrom,ast.Global,ast.Nonlocal)):
                    raise ValueError('原纯特征函数含未允许的外部操作')
                if isinstance(x,ast.Name) and x.id in ('eval','exec','open','compile','__import__'):
                    raise ValueError('原纯特征函数含未允许的外部操作')
            nodes.append(n)
        elif isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in ('TARGET','DA_TARGET','SPREAD_TARGET') for t in n.targets):
            ast.literal_eval(n.value);nodes.append(n)
    exec(compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),str(file),'exec'),namespace)


def disclosed_source(c,sid,model,cutoff,policy):
    import numpy as np
    import pandas as pd
    import warnings
    from .energy_store import source
    from .energy_simulation_time import DA_FORECAST_FIELDS,DA_CLEARING_FIELDS
    from .energy_contracts import instant
    src=source(c,sid);m=model['manifest'];root=Path(src['metadata']['asset_root'])
    if m.get('source_hash')!=src['content_hash']:raise ValueError('日内原输入不属于当前冻结来源')
    rawfile=_file(root,{'path':src['metadata']['relative_path'],'sha256':src['content_hash']})
    raw=pd.read_csv(rawfile);raw.index=pd.to_datetime(raw.pop(src['metadata']['time_column']),utc=True);raw=raw.sort_index()
    stamp=pd.Timestamp(cutoff)
    if raw.index.has_duplicates or any(raw.index.to_series().diff().dropna()!=pd.Timedelta(hours=1)):
        raise ValueError('原日内工序需要连续原生小时，不补行或重排成别的时间尺度')
    for field in raw:
        if field in policy['static_fields']:
            allowed=np.ones(len(raw),dtype=bool)
        elif field in DA_FORECAST_FIELDS or field in DA_CLEARING_FIELDS:
            batch=policy['da_forecast_batch'] if field in DA_FORECAST_FIELDS else policy['da_clearing_batch']
            allowed=raw.index.normalize()-pd.Timedelta(days=1)+pd.Timedelta(hours=pd.Timestamp(batch).hour)<=stamp
        else:allowed=raw.index+pd.Timedelta(hours=1)<=stamp
        raw[field]=raw[field].where(allowed,np.nan)
    for row in c.execute("SELECT start_at,availability_json FROM energy_interval WHERE source_id=? AND availability_json<>'{}'",(sid,)):
        at=pd.Timestamp(row['start_at'])
        if at not in raw.index:continue
        for field,timing in json.loads(row['availability_json']).items():
            if field not in raw:continue
            late=timing.get('issued_at') and instant(timing['issued_at'])>cutoff
            if timing.get('basis') in ('verified_source','source_publication') and timing.get('available_at'):
                late=late or instant(timing['available_at'])>cutoff
            if late:raw.at[at,field]=np.nan
    return raw,root


def _frame(c,sid,model,cutoff,policy):
    import numpy as np
    import pandas as pd
    import warnings
    raw,root=disclosed_source(c,sid,model,cutoff,policy);m=model['manifest']
    ns={'pd':pd,'np':np}
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',pd.errors.PerformanceWarning)
        if model['module']=='pv_update':
            _pure(root,m,'generation_two_stage_gpu.py',ns);frame=ns['build_frame'](raw)
            series=pd.Series(baseline_values(root,m),dtype=float);series.index=pd.to_datetime(series.index,utc=True)
            frame['solar_da_model_pred_mw']=series.reindex(frame.index)
            frame['intraday_residual_target_mw']=frame['solar_actual_mw_clean']-frame['solar_da_model_pred_mw']
        else:
            for script in ('train_and_evaluate.py','train_modular_pipeline.py','spread_deep_dive.py'):_pure(root,m,script,ns)
            frame=ns['add_spread_features'](raw)
    return frame,root


def _future_eligible(name):
    # Same-hour source forecasts and historical weather have no verified early
    # publication. Keep them as complete historical covariates, never fake zero.
    if name=='net_load_rtd_forecast_mw_diff_1h':return False
    return bool(re.search(r'_lag_\d+h$',name) or '_roll_' in name or name.startswith('dam_lmp') or name in ('solar_da_model_pred_mw','hour','hour_cos','hour_sin'))


def _filled(frame):
    import numpy as np
    return frame.replace([np.inf,-np.inf],np.nan).interpolate(limit_direction='both').fillna(0.).to_numpy(dtype=np.float32)


def future_targets(targets,cutoff,hours=4):
    """Complete native intervals strictly after the fixed information cutoff."""
    from datetime import datetime,timedelta
    from .energy_contracts import instant
    if type(hours) is not int or hours not in ROLLING_HOURS:raise ValueError('原生小时研究窗口只支持一小时或四小时')
    at=datetime.fromisoformat(instant(cutoff));last=at+timedelta(hours=hours)
    return [r for r in targets if at<datetime.fromisoformat(instant(r['start_at']))<=last]


def prepare(c,sid,model,targets,cutoff,policy,baseline=None):
    import numpy as np
    import pandas as pd
    from .energy_contracts import instant,digest
    from .energy_simulation_time import validate_policy
    validate_policy(policy);cutoff=instant(cutoff);m=model['manifest']
    problem=contract_issue(model)
    if problem:raise ValueError(problem)
    at=pd.Timestamp(cutoff)
    leads=[(pd.Timestamp(instant(t['start_at']))-at).total_seconds()/3600 for t in targets]
    monitoring=leads==[0]
    if model['module'] not in FEATURES or not leads or leads!=sorted(set(leads)) or any(h!=int(h) or h<0 or h>4 for h in leads) or (not monitoring and (min(leads)<1 or len(leads)>4 or leads!=list(range(int(min(leads)),int(max(leads))+1)))):
        raise ValueError('日内窗口须为截止后连续的原生未来小时；当前小时仅保留独立监测用途')
    if any(pd.Timestamp(t['end_at'])-pd.Timestamp(t['start_at'])!=pd.Timedelta(hours=1) for t in targets):raise ValueError('日内输出保持原生小时，不复制或插值成季度点')
    horizon=int(max(leads))+1
    frame,root=_frame(c,sid,model,cutoff,policy);names=m['feature_names'];target_name=m['output_target']
    if any(n not in frame for n in names) or target_name not in frame:raise ValueError('原纯特征工序未产生完整的日内输入和目标')
    historical=frame.loc[frame.index<at];first=historical[target_name].first_valid_index()
    if first is None or historical[target_name].notna().sum()<168:raise ValueError('本轮信息截止前不足一周有效目标历史')
    historical=historical.loc[first:].tail(15360)
    future_index=pd.date_range(at,periods=horizon,freq='h')
    ahead=frame.reindex(future_index)[names]
    future=[n for n in names if _future_eligible(n) and ahead[n].map(lambda v:finite(float(v))).all()]
    past=[n for n in names if n not in future]
    # Filling follows the existing original caller and is restricted to past
    # samples. No unavailable horizon covariate or future actual is filled.
    history=_filled(historical[target_name]).tolist()
    past_values=_filled(historical[past]).T.tolist() if past else []
    future_values=np.concatenate([_filled(historical[future]),ahead[future].to_numpy(dtype=np.float32)],axis=0).T.tolist() if future else []
    protocol=PROTOCOL if monitoring else ROLLING_PROTOCOL;matrix=[];snapshots=[]
    original_baselines=baseline_values(root,m) if model['module']=='pv_update' else {}
    for target,lead in zip(targets,leads):
        base=(baseline or {}).get('values',{}).get(target['start_at'])
        if not finite(base):raise ValueError('本次修正缺少同目标的固定日前基线')
        if model['module']=='pv_update' and base!=original_baselines.get(target['start_at']):raise ValueError('功率修正必须使用原K10任务对应的同点日前基线')
        vector={'target_context':history,'past_only':past_values,'past_future':future_values,'past_names':past,'future_names':future,'baseline':base,
                'horizon':horizon,'window_target_count':len(targets),'target_index':int(lead),'horizon_end':(at+pd.Timedelta(hours=horizon)).isoformat(),'protocol':protocol}
        row=ahead.loc[pd.Timestamp(target['start_at'])];values=[float(row[n]) if n in future else None for n in names]
        evidence=[{'feature':n,'placement':'known_future' if n in future else 'historical_only','window_start':historical.index[0].isoformat(),'window_end':cutoff,'value':values[i],
                   'historical_sample_count':len(historical),'raw_missing_count':int(historical[n].isna().sum()),'simulated_available_at':cutoff,'original_publication_verified':False} for i,n in enumerate(names)]
        snapshots.append({'start':target['start_at'],'end':target['end_at'],'feature_names':names,'values':values,'evidence':evidence,'input_kind':'original_multivariate',
              'native_input':vector,'history_start':historical.index[0].isoformat(),'policy_hash':policy['policy_hash'],'baseline_run_id':baseline['run_id'],'protocol':protocol,'monitoring_only':monitoring})
        matrix.append(vector)
    return {'ready':True,'matrix':matrix,'snapshots':snapshots,'issues':[],'policy_hash':policy['policy_hash'],'input_hash':digest(snapshots),
            'values_hash':digest({'targets':[t['start_at'] for t in targets],'native_input':matrix}),'historical_publication_verified':False,
            'rolling_contract':{'protocol':protocol,'target_lead_hours':leads,'native_horizon_hours':horizon,'monitoring_only':monitoring}}


def artifact(c,src,model):
    m=model['manifest'];root=Path(src['metadata']['asset_root'])
    try:
        issue=contract_issue(model)
        if issue:raise ValueError(issue)
        _file(root,m['native_artifact']);_file(root,{'path':m['native_artifact']['config_path'],'sha256':m['native_artifact']['config_sha256']})
        _file(root,m['baseline_asset'])
        from .energy_original_forecaster import sdk_verified
        sdk_verified(root,m['sdk_manifest'])
        for ref in m['builder_sources'].values():_file(root,ref)
        if not Path(m['native_python']).is_file():raise ValueError('原共享模型执行环境不可读')
    except (ValueError,OSError,KeyError) as exc:return {'ready':False,'reason':str(exc) if isinstance(exc,ValueError) else '原日内模型资产或登记缺项','checks':[]}
    return {'ready':True,'reason':'原冻结模型、多变量输入及固定日前基线已经绑定','checks':[{'name':'原多变量日内模型','state':'ready','reason':'10/18项特征按已知未来与历史侧分别送入同一原SDK'}]}


def predict(model,root,matrix):
    m=model['manifest'];problem=contract_issue(model)
    if problem:raise ValueError(problem)
    weight=_file(root,m['native_artifact'])
    from .energy_original_forecaster import sdk_verified
    sdk_verified(root,m['sdk_manifest'])
    payload={'checkpoint':str(weight.parent),'sdk_root':str(Path(root)/'unified_model_recovery/original_sdk'),'rows':matrix}
    env={k:v for k,v in os.environ.items() if not k.startswith('CECEP_') and not any(s in k.upper() for s in ('TOKEN','PASSWORD','SECRET','API_KEY'))}
    scratch=Path(root)/'native_tmp';scratch.mkdir(exist_ok=True)
    env.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTHONDONTWRITEBYTECODE='1',TMPDIR=str(scratch),OMP_NUM_THREADS='4',OPENBLAS_NUM_THREADS='4',MKL_NUM_THREADS='4')
    try:result=subprocess.run([m['native_python'],'-I','-B',str(Path(__file__).resolve()),'--native-worker'],input=json.dumps(payload,allow_nan=False),text=True,capture_output=True,env=env,timeout=240)
    except subprocess.TimeoutExpired:raise ValueError('原多变量日内模型本轮计算超时，已保存结果保留') from None
    if result.returncode:
        import logging
        logging.getLogger(__name__).error('Original multivariate caller failed: %s',result.stderr[-5000:])
        raise ValueError('原多变量日内模型未返回，请核对已有执行环境；未读取旧预测代替')
    try:data=json.loads(result.stdout.strip().splitlines()[-1]);rows=data['rows']
    except (ValueError,KeyError,IndexError):raise ValueError('原多变量日内模型未返回合法回执') from None
    if len(rows)!=len(matrix) or any(not all(finite(r.get(k)) for k in ('value','lower','upper')) or r['lower']>r['upper'] for r in rows):raise ValueError('原日内模型输出长度或分位数不合法')
    power=model['module']=='pv_update';bounds=[]
    for row,vector in zip(rows,matrix):
        lo,hi=vector['baseline']+row['lower'],vector['baseline']+row['upper'];bounds.append([max(0.,lo),max(0.,hi)] if power else [lo,hi])
    model['_native_output']={'protocol':matrix[0].get('protocol',PROTOCOL),'checkpoint_revision':REVISION,'bounds':bounds,'feature_count':len(m['feature_names']),
                             'target':m['output_target'],'past_only_names':matrix[0]['past_names'],'future_names':matrix[0]['future_names'],'model_load_count':data['model_load_count'],'training_called':False}
    model['_native_output'].update(native_batch_count=data.get('native_batch_count'),target_lead_hours=[x.get('target_index',0) for x in matrix])
    return [r['value'] for r in rows]


def register(path,sid,actor):
    """Register existing local assets and recorded references, without training."""
    from .energy_store import opened,source,encoded,ident,now,action,digest
    from .energy_contracts import instant
    from .energy_simulation_time import make_policy
    with opened(path,write=True) as c:
        src=source(c,sid);root=Path(src['metadata']['asset_root']);day=c.execute('SELECT max(substr(start_at,1,10)) FROM energy_interval WHERE source_id=?',(sid,)).fetchone()[0]
        old=c.execute("SELECT * FROM energy_model WHERE source_id=? AND json_extract(manifest,'$.original_sequence_protocol')='original_timesfm3_causal_history_v1' ORDER BY rowid DESC LIMIT 1",(sid,)).fetchone()
        if not old:raise ValueError('没有已接回的原冻结模型和执行环境，不下载或换模型')
        previous=json.loads(old['manifest']);policy=make_policy(day)
        baseline={'path':'source_project/energy_poc/outputs_remaining_modules_k_sweep/intraday_generation_correction_k10_predictions.csv','sha256':BASELINE_SHA}
        baseline_values(root,{'baseline_asset':baseline})
        builders={name:{'path':'source_project/energy_poc/'+name,'sha256':hashlib.sha256((root/'source_project/energy_poc'/name).read_bytes()).hexdigest()} for name in PURE}
        registry_ref={'path':'unified_model_recovery/unified_task_registry.json','sha256':hashlib.sha256((root/'unified_model_recovery/unified_task_registry.json').read_bytes()).hexdigest()}
        registry=json.loads(_file(root,registry_ref).read_text())
        for module in FEATURES:
            original=next(t for t in registry['tasks'] if t['module_id']==module)
            if original['feature_names']!=FEATURES[module] or original['output_target']!=TARGETS[module]:raise ValueError('原日内任务登记与所选特征和目标不一致')
        baseline_manifest={'feature_names':[],'feature_count':0,'fixed_reference_only':True,'source_hash':src['content_hash'],
                           'reference_predictions':{**baseline,'relative_path':baseline['path'],'timestamp_column':'timestamp_utc','output_column':'day_ahead_prediction_mw'},
                           'reason':'原修正任务已保存的监督日前基线；不证明真实事前发布或已恢复监督权重'}
        prior=c.execute('SELECT id FROM energy_model WHERE source_id=? AND module=? AND manifest=?',(sid,'pv_day',encoded(baseline_manifest))).fetchone()
        pv_model=prior['id'] if prior else ident('model')
        if not prior:c.execute('INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)',(pv_model,now(),'pv_day',sid,'原修正任务所用日前功率基线','recorded_only',encoded(baseline_manifest)))
        key='original-fixed-da:'+digest([sid,day,BASELINE_SHA]);run=c.execute('SELECT id FROM energy_run WHERE request_key=?',(key,)).fetchone()
        pv_run=run['id'] if run else ident('run')
        if not run:
            values=baseline_values(root,{'baseline_asset':baseline});inputs={'fixed_saved_reference':True,'baseline_asset':baseline,'original_publication_verified':False}
            c.execute('INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(pv_run,now(),sid,pv_model,'pv_day',day,policy['day_ahead_cutoff'],'reconstruction','recorded',None,digest(inputs),encoded(inputs),encoded(['原保存监督基线，历史研究，不代表本轮新推理']),key))
            for r in c.execute('SELECT start_at,end_at FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)=? ORDER BY start_at',(sid,day)).fetchall():
                value=values.get(instant(r['start_at']))
                if value is not None:c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',(pv_run,r['start_at'],r['end_at'],value,None,None,value,None,None))
        price=c.execute("SELECT * FROM energy_run WHERE source_id=? AND day=? AND module='price_day' AND origin='recorded' AND mode='reconstruction' ORDER BY rowid LIMIT 1",(sid,day)).fetchone()
        if not price:raise ValueError('当前目标日缺已保存日前价格，不制造基线')
        price_key='fixed-da-price-reference:'+digest([sid,day,price['id'],PROTOCOL])
        prior_price=c.execute('SELECT id FROM energy_run WHERE request_key=?',(price_key,)).fetchone()
        price_run=prior_price['id'] if prior_price else ident('run')
        if not prior_price:
            proof={'fixed_saved_reference':True,'original_reference_run_id':price['id'],'original_cutoff_at':price['cutoff_at'],
                   'simulated_reference_available_at':policy['day_ahead_cutoff'],'original_publication_verified':False}
            c.execute('INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(price_run,now(),sid,price['model_id'],'price_day',day,policy['day_ahead_cutoff'],'reconstruction','recorded',None,digest(proof),encoded(proof),encoded(['固定原保存价格参考；模拟可用时点，不证明原发布时点']),price_key))
            c.execute('INSERT INTO energy_prediction SELECT ?,start_at,end_at,raw_prediction,baseline_value,correction,predicted,lower_value,upper_value FROM energy_prediction WHERE run_id=?',(price_run,price['id']))
        refs={'pv_day':pv_run,'price_day':price_run};model_ids={}
        for module in FEATURES:
            manifest={'original_multivariate_protocol':PROTOCOL,'feature_names':FEATURES[module],'feature_count':len(FEATURES[module]),'feature_dtype':'float32',
                      'output_target':TARGETS[module],'source_hash':src['content_hash'],'native_artifact':previous['native_artifact'],'native_python':previous['native_python'],
                      'sdk_manifest':previous['sdk_manifest'],'checkpoint_revision':REVISION,'checkpoint_repository':previous['checkpoint_repository'],
                      'builder_sources':builders,'baseline_asset':baseline,'original_registry':registry_ref,'fixed_day_ahead_runs':refs,
                      'future_input_policy':'known_only_otherwise_historical','strict_pit_supported':False,'context_limit_hours':15360,
                      'original_usage_scope':previous.get('original_usage_scope'),'output':{'kind':'residual' if module=='pv_update' else 'rt_minus_da_spread','adopted_clip_min':0 if module=='pv_update' else None},
                      'model_dependencies':['pv_day' if module=='pv_update' else 'price_day']}
            candidate={'module':module,'manifest':manifest};ready=artifact(c,src,candidate)
            if not ready['ready']:raise ValueError(ready['reason'])
            prior=c.execute('SELECT id FROM energy_model WHERE source_id=? AND module=? AND manifest=?',(sid,module,encoded(manifest))).fetchone();mid=prior['id'] if prior else ident('model')
            if not prior:
                c.execute('INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)',(mid,now(),module,sid,('日内出力修正' if module=='pv_update' else '日内价差')+' · 原多变量模型','callable_verified',encoded(manifest)))
                action(c,actor,'original_multivariate_model_registered',mid,{'protocol':PROTOCOL,'source_id':sid,'feature_count':len(FEATURES[module]),'checkpoint_sha256':WEIGHT_SHA,'training_called':False,'new_forecast_created':False,'fixed_day_ahead_runs':refs})
            model_ids[module]=mid
    return {'models':model_ids,'fixed_day_ahead_runs':refs,'new_forecast_created':False}


def session_references(c,model_ids):
    refs=None
    for module in FEATURES:
        row=c.execute('SELECT manifest FROM energy_model WHERE id=?',(model_ids.get(module),)).fetchone()
        manifest=json.loads(row['manifest']) if row else {}
        if manifest.get('original_multivariate_protocol')!=PROTOCOL:return None
        if refs is None:refs=manifest.get('fixed_day_ahead_runs')
        elif refs!=manifest.get('fixed_day_ahead_runs'):raise ValueError('两项日内模型的固定日前引用不一致')
    for module,rid in (refs or {}).items():
        row=c.execute('SELECT model_id FROM energy_run WHERE id=?',(rid,)).fetchone()
        if not row:raise ValueError('已登记的固定日前基线不存在')
        model_ids[module]=row['model_id']
    return refs


def fixed_reference(session,run):
    return bool(run and run['origin']=='recorded' and session.get('fixed_day_ahead_runs',{}).get(run['module'])==run['id'] and
                (run['source_id'],run['day'],run['mode'])==(session['source_id'],session['day'],'reconstruction') and session['model_ids'].get(run['module'])==run['model_id'])


def reference_metadata(session):
    fixed=bool(session.get('fixed_day_ahead_runs'))
    return {'fixed_day_ahead_references':fixed,'historical_outputs_used':fixed,'historical_intraday_outputs_used':False,
            'day_ahead_reference_kind':'original_saved_research' if fixed else 'native_current_round'}


def baseline_data(c,session,rid):
    row=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone()
    if not row:raise ValueError('固定日前基线不存在')
    data=json.loads(row['input_json'])
    if fixed_reference(session,row):available=session['policy']['day_ahead_cutoff']
    elif row['origin']=='inference' and data.get('session_id')==session['id']:available=data['simulated_available_at']
    else:raise ValueError('基线既不是本轮真实结果，也不是本轮明确绑定的固定保存版')
    return {'run_id':rid,'available_at':available,'values':{r['start_at']:r['predicted'] for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?',(rid,))},'fixed_saved_reference':fixed_reference(session,row)}


def input_detail(model,snapshot,start,cutoff,index=None):
    from datetime import datetime,timedelta
    names=snapshot['feature_names'];native=snapshot['native_input'];items=[]
    labels={'solar_rtd_forecast_mw':'光伏实时调度源预报','solar_da_model_pred_mw':'所用日前功率基线','shortwave_radiation':'历史水平总辐射','solar_rtpd_forecast_mw':'光伏实时预调度源预报','solar_hasp_forecast_mw':'光伏小时前调度源预报','dam_lmp':'日前出清价','dam_lmp_congestion':'日前拥塞分项','renewable_intraday_delta_mw':'新能源源预报修订差量','hour_cos':'小时周期特征'}
    for i,name in enumerate(names):
        label=labels.get(name)
        if not label:
            base=name.split('_lag_')[0].split('_roll_')[0].split('_diff_')[0]
            label={'solar_actual_mw_clean':'历史实际出力','rt_minus_da_lmp':'历史实时减日前价差','rt_lmp_last':'历史实时末次价格','rt_minus_da_lmp_energy':'历史能量分项价差','rt_lmp_congestion_last':'历史实时拥塞末次价格','rt_lmp_std':'历史实时价格波动','rt_lmp_p95':'历史实时价格分位','dam_lmp':'日前出清价','dam_lmp_congestion':'日前拥塞分项','renewable_rtd_forecast_mw':'新能源实时调度源预报','net_load_rtd_forecast_mw':'历史净负荷研究参考','solar_rtd_forecast_mw':'光伏实时调度源预报'}.get(base,'原模型历史派生输入')
            match=re.search(r'_(lag|roll|diff)_(\d+)h',name)
            if match:label+=' · '+{'lag':'前','roll':'前','diff':'相差'}[match[1]]+match[2]+'小时'+('标准差' if name.endswith('_std') else '均值' if name.endswith('_mean') else '')
        value=snapshot['values'][i];past=name in native['past_names']
        unit='W/m²' if name=='shortwave_radiation' else '无量纲' if name in ('hour','hour_cos','hour_sin') else 'MW' if model['module']=='pv_update' or '_mw' in name else '美元/MWh' if 'lmp' in name else '原生单位'
        items.append({'index':i,'name':label,'group':'历史协变量' if past else '本时点已知输入','unit':unit,'value':value,'display_value':'历史序列' if past else None,'transform':{'kind':'historical_sequence' if past else 'direct'}})
    result={'name':model['name'],'start':start,'feature_count':len(names),'items':items,'groups':list(dict.fromkeys(i['group'] for i in items)),
            'status':'本轮原多变量模型实际使用输入','input_kind':'original_multivariate','input_summary':'原模型多变量滚动输入','input_count_label':str(len(names))+'项协变量 · '+(str(native.get('window_target_count',1))+'个原生未来区间' if native.get('target_index',0)>0 else '当前区间监测'),
            'input_notice':'所有已选特征均保留。未揭示的未来信息只使用历史侧序列；缺测处理限定在过去数据，原值不覆盖。','window':None,'dependencies':model['manifest']['model_dependencies']}
    if index is not None:
        if type(index) is not int or not 0<=index<len(names):raise ValueError('所选输入不属于此固定预测')
        name=names[index];past=name in native['past_names'];values=native['past_only'][native['past_names'].index(name)] if past else native['past_future'][native['future_names'].index(name)]
        first=datetime.fromisoformat(snapshot['history_start']);points=[{'start':(first+timedelta(hours=i)).isoformat(),'value':v} for i,v in enumerate(values)][-168:]
        result['window']={'item':items[index],'start':snapshot['history_start'],'end':cutoff if past else native.get('horizon_end',snapshot['end']),'points':points,'sample_count':len(values),'source_available':True,'source_field':'','source_kind':'sequence','baseline_run_id':snapshot['baseline_run_id'],
                          'note':'显示本次实际使用序列的最后168点。完整序列和处理方式已随原预测固定保存。'}
    return result


def _worker():
    import numpy as np
    data=json.loads(sys.stdin.read());sys.path.insert(0,data['sdk_root'])
    import torch
    torch.set_num_threads(4)
    from timesfm3 import ModelConfig,TimesFM3Evaluator
    model=TimesFM3Evaluator(ModelConfig(checkpoint_path=data['checkpoint'],device='cpu',per_core_batch_size=1,local_files_only=True))
    output=[];cache={}
    for row in data['rows']:
        context=np.asarray(row['target_context'],dtype=np.float32)
        past=np.asarray(row['past_only'],dtype=np.float32) if row['past_only'] else None
        future=np.asarray(row['past_future'],dtype=np.float32) if row['past_future'] else None
        horizon=row.get('horizon',1);index=row.get('target_index',0)
        if type(horizon) is not int or not 1<=horizon<=5 or type(index) is not int or not 0<=index<horizon:raise ValueError('Invalid native forecast horizon')
        key=json.dumps({k:row.get(k) for k in ('target_context','past_only','past_future','horizon')},sort_keys=True)
        if key not in cache:
            predictions=list(model.predict_batch(contexts=[context],horizon=horizon,past_only_covariates=[past],past_future_covariates=[future],return_quantiles=True,
                               use_symmetric_averaging=True,make_positive=False,sort_quantiles=True,use_znorm=False,padding_mode='none'))
            cache[key]=predictions[0]
        p=cache[key];output.append({'value':float(p.forecast[index]),'lower':float(p.quantiles[index,0]),'upper':float(p.quantiles[index,8])})
    print(json.dumps({'rows':output,'model_load_count':1,'native_batch_count':len(cache)},allow_nan=False))


if __name__=='__main__' and '--native-worker' in sys.argv:_worker()
