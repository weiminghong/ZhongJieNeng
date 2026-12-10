"""Causal input snapshots and immutable upstream values for the joint graph."""
from datetime import datetime,timedelta
import json
from .energy_store import source,digest
from .energy_contracts import instant
from .energy_joint_contract import (PROTOCOL,FEATURES,TARGETS,DAY_CONTEXT,UPDATE_CONTEXT,
    SUPPLY,PRICE,REVISION_SIGNAL,contract_issue)
from .energy_intraday_forecaster import disclosed_source,_pure,finite


def frames(c,sid,model,cutoff,policy):
    import numpy as np
    import pandas as pd
    import warnings
    raw,root=disclosed_source(c,sid,model,instant(cutoff),policy)
    m=model['manifest']
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',pd.errors.PerformanceWarning)
        gen_ns={'pd':pd,'np':np};_pure(root,m,'generation_two_stage_gpu.py',gen_ns)
        gen=gen_ns['build_frame'](raw)
        price_ns={'pd':pd,'np':np};_pure(root,m,'price_spread_retrain_gpu.py',price_ns)
        price=price_ns['build_frame'](raw)
        spread_ns={'pd':pd,'np':np}
        for script in ('train_and_evaluate.py','train_modular_pipeline.py','spread_deep_dive.py'):_pure(root,m,script,spread_ns)
        spread=spread_ns['add_spread_features'](raw)
    return {'generation':gen,'price':price,'spread':spread}


def _filled(values):
    import numpy as np
    clean=values.replace([np.inf,-np.inf],np.nan)
    if getattr(clean,'ndim',1)==1:
        if clean.notna().sum()==0:raise ValueError('截止前缺少有效输入历史，不能默认补零')
    elif (clean.notna().sum()==0).any():raise ValueError('有模型输入完全没有有效历史，不能默认补零')
    result=clean.interpolate(limit_direction='both').ffill().bfill().to_numpy(dtype=np.float32)
    if not np.isfinite(result).all():raise ValueError('历史缺值处理后仍存在不可用输入')
    return result


def reference(c,rid,sid,*,cutoff=None,day=None,module=None,graph_key=None,role=None,stage=None):
    row=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone()
    if not row or row['source_id']!=sid or row['origin']!='inference':raise ValueError('协同输入必须引用同来源真实新推理')
    if module and row['module']!=module:raise ValueError('协同输入的任务角色不匹配')
    if day and row['day']!=day:raise ValueError('协同输入的目标日期不匹配')
    if cutoff and instant(row['cutoff_at'])!=instant(cutoff):raise ValueError('协同输入的起报截止不一致')
    data=json.loads(row['input_json'])
    if data.get('joint_protocol')!=PROTOCOL:raise ValueError('协同输入属于另一数值协议，不能混用')
    if graph_key and data.get('joint_graph_key')!=graph_key:raise ValueError('协同输入属于另一调用版本，不能混用')
    if role and data.get('joint_role') not in ((role,) if isinstance(role,str) else role):raise ValueError('协同输入没有对应的模型角色')
    if stage and data.get('stage')!=stage:raise ValueError('协同输入不是所需阶段的最终结果')
    points=(data.get('native_output') or {}).get('future_points',[])
    if not points or any(not finite(p.get('value')) for p in points):raise ValueError('协同上游未保存完整真实预测路径')
    return {'run_id':rid,'source_id':sid,'cutoff':row['cutoff_at'],'day':row['day'],'module':row['module'],'role':data.get('joint_role'),'stage':data.get('stage'),'graph_key':data.get('joint_graph_key'),
            'values':{p['start']:p['value'] for p in points},'content_hash':digest(points)}


def baseline_history(c,sid,run_ids,*,graph_key=None):
    values={};proof=[]
    for rid in run_ids:
        ref=reference(c,rid,sid,module='pv_day',graph_key=graph_key,role='pv_day',stage='day_power_feedback')
        row=c.execute('SELECT cutoff_at,day,input_json FROM energy_run WHERE id=?',(rid,)).fetchone()
        origin=json.loads(row['input_json'])
        if origin.get('joint_role')!='pv_day' or instant(row['cutoff_at'])>=row['day']+'T00:00:00+00:00':raise ValueError('残差历史必须使用同协议、各自日前起报的最终功率预测')
        points=c.execute('SELECT start_at,predicted FROM energy_prediction WHERE run_id=? ORDER BY start_at',(rid,)).fetchall()
        if len(points)!=24:raise ValueError('残差历史的日前基线不足二十四个原生小时')
        for p in points:
            if p['start_at'] in values:raise ValueError('残差历史的日前基线存在重复时段')
            values[p['start_at']]=p['predicted']
        proof.append({'run_id':rid,'day':ref['day'],'cutoff':ref['cutoff'],'hash':ref['content_hash']})
    return values,proof


def prepare(c,sid,model,targets,cutoff,policy,*,cache=None,dependency_id=None,baseline_id=None,history_ids=()):
    import numpy as np
    import pandas as pd
    from .energy_simulation_time import validate_policy
    validate_policy(policy);cutoff=instant(cutoff);issue=contract_issue(model)
    if issue:raise ValueError(issue)
    role=model['manifest']['joint_role'];names=FEATURES[role];at=pd.Timestamp(cutoff)
    leads=[(pd.Timestamp(instant(t['start_at']))-at).total_seconds()/3600 for t in targets]
    if not leads or any(v!=int(v) or v<0 or v>=48 for v in leads) or leads!=sorted(set(leads)):raise ValueError('协同目标必须是截止后明确的原生小时')
    if any(pd.Timestamp(t['end_at'])-pd.Timestamp(t['start_at'])!=pd.Timedelta(hours=1) for t in targets):raise ValueError('协同模型不插值或复制原生时段')
    horizon=int(max(leads))+1;index=pd.date_range(at,periods=horizon,freq='h')
    data=cache or frames(c,sid,model,cutoff,policy)
    frame=data['generation' if role.startswith('pv') else 'price' if role=='price_day' else 'spread'].copy()
    refs=[];history_values={}
    if role=='pv_update' or role=='price_update':
        base=reference(c,baseline_id,sid,day=policy['day'],module='pv_day' if role=='pv_update' else 'price_day',graph_key=model['manifest'].get('joint_graph_key'),role='pv_day' if role=='pv_update' else 'price_day',stage='day_power_feedback' if role=='pv_update' else 'day_price_final')
        if instant(base['cutoff'])>=policy['start']:raise ValueError('日内不能绑定运行日才起报的日前基线')
        refs.append({**base,'values':None})
        if any(t['start_at'] not in base['values'] for t in targets):raise ValueError('新日前基线缺少同目标时段')
        if role=='pv_update' or role=='price_update':
            history_values,history_proof=baseline_history(c,sid,history_ids,graph_key=model['manifest'].get('joint_graph_key'))
            refs.extend(history_proof)
        if role=='pv_update':
            series=pd.Series(history_values,dtype=float);series.index=pd.to_datetime(series.index,utc=True)
            frame['solar_da_model_pred_mw']=series.reindex(frame.index)
            frame[TARGETS[role]]=frame['solar_actual_mw_clean']-frame['solar_da_model_pred_mw']
            for stamp,value in base['values'].items():
                if stamp[:10]==policy['day'] and pd.Timestamp(stamp) in frame.index:frame.at[pd.Timestamp(stamp),'solar_da_model_pred_mw']=value
    else:base=None
    if role=='price_predeclaration':
        base=reference(c,baseline_id,sid,cutoff=cutoff,day=policy['day'],module='price_day',
                       graph_key=model['manifest'].get('joint_graph_key'),role='price_day',stage='day_price_final')
        if cutoff!=policy['day_ahead_cutoff'] or cutoff>=policy['da_clearing_batch']:
            raise ValueError('申报前预测须独立绑定出清前的日前决策截止')
        refs.append({**base,'values':None})
    coupling=PRICE if role=='pv_day' else SUPPLY if role in ('price_day','price_predeclaration') else REVISION_SIGNAL if role=='price_update' else None
    pv_values=None
    if coupling==REVISION_SIGNAL:
        pv_base=next((x for x in history_ids if c.execute('SELECT day FROM energy_run WHERE id=?',(x,)).fetchone()[0]==policy['day']),None)
        if pv_base is None:raise ValueError('出力修订传递缺本日最终日前功率基线')
        pv_values=reference(c,pv_base,sid,module='pv_day',graph_key=model['manifest'].get('joint_graph_key'),role='pv_day',stage='day_power_feedback')['values']
    if coupling:
        upstream=reference(c,dependency_id,sid,cutoff=cutoff,module='price_day' if role=='pv_day' else 'pv_day' if role in ('price_day','price_predeclaration') else 'pv_update',graph_key=model['manifest'].get('joint_graph_key'),
            role='price_day' if role=='pv_day' else ('pv_seed','pv_day') if role=='price_day' else 'pv_day' if role=='price_predeclaration' else 'pv_update',stage='day_price_seed' if role=='pv_day' else 'intraday_power' if role=='price_update' else 'day_power_feedback' if role=='price_predeclaration' else None)
        refs.append({**upstream,'values':None})
        if any(t.isoformat() not in upstream['values'] for t in index):raise ValueError('协同上游未覆盖本次完整原生时距，不能用旧曲线补齐')
        if coupling==PRICE:frame[coupling]=data['price']['dam_lmp']
        elif coupling==SUPPLY:frame[coupling]=data['generation']['solar_actual_mw_clean']
        else:
            history=pd.Series(history_values,dtype=float);history.index=pd.to_datetime(history.index,utc=True)
            frame[coupling]=data['generation']['solar_actual_mw_clean']-history.reindex(frame.index)
        for stamp in index:
            v=upstream['values'][stamp.isoformat()]
            if coupling==REVISION_SIGNAL:
                if stamp.isoformat() not in pv_values:raise ValueError('出力修订传递缺同点日前功率')
                v-=pv_values[stamp.isoformat()]
            frame.at[stamp,coupling]=v
    if any(name not in frame for name in names) or TARGETS[role] not in frame:raise ValueError('原纯特征工序未形成完整协同输入')
    context=frame.loc[frame.index<at].tail(UPDATE_CONTEXT if role.endswith('update') else DAY_CONTEXT)
    if context[TARGETS[role]].notna().sum()<UPDATE_CONTEXT:raise ValueError('截止前不足一周同口径目标历史')
    ahead=frame.reindex(index)[names]
    # The raw frame has already hidden all unavailable future actuals. A
    # channel is future-facing only if every horizon row is actually known.
    future=[n for n in names if ahead[n].map(lambda v:finite(float(v))).all()]
    past=[n for n in names if n not in future]
    if coupling and coupling not in future:raise ValueError('协同预测输入没有实际送入未来侧')
    native={'target_context':_filled(context[TARGETS[role]]).tolist(),'past_only':_filled(context[past]).T.tolist() if past else [],
            'past_future':np.concatenate([_filled(context[future]),ahead[future].to_numpy(dtype=np.float32)]).T.tolist() if future else [],
            'past_names':past,'future_names':future,'horizon':horizon,'history_start':context.index[0].isoformat(),'horizon_start':cutoff,
            'indices':[int(v) for v in leads],'role':role,'protocol':PROTOCOL}
    evidence=[{'feature':n,'placement':'known_future' if n in future else 'historical_only','window_start':context.index[0].isoformat(),
               'window_end':cutoff,'raw_missing_count':int(context[n].isna().sum()),'historical_sample_count':len(context),
               'original_publication_verified':False,'upstream_run_id':dependency_id if n==coupling else baseline_id if n=='solar_da_model_pred_mw' else None} for n in names]
    snapshots=[{'start':t['start_at'],'end':t['end_at'],'feature_names':names,'values':[float(frame.at[pd.Timestamp(t['start_at']),n]) if n in future else None for n in names],
                'evidence':evidence,'input_kind':'joint_multivariate','target_index':int(lead),'history_start':context.index[0].isoformat(),'baseline_run_id':baseline_id,
                'protocol':PROTOCOL,'dependencies':refs,'policy_hash':policy['policy_hash']} for t,lead in zip(targets,leads)]
    provenance={'joint_protocol':PROTOCOL,'joint_role':role,'source_id':sid,'source_hash':source(c,sid)['content_hash'],'cutoff':cutoff,
                'dependencies':refs,'policy_hash':policy['policy_hash'],'native_input':native,'snapshots':snapshots,'baseline_id':baseline_id}
    signature=digest(provenance)
    return {'ready':True,'matrix':[native],'native_input':native,'snapshots':snapshots,'issues':[],'input_hash':signature,'values_hash':signature,
            'provenance':provenance,'baseline_values':base['values'] if base else {},'policy_hash':policy['policy_hash'],
            'rolling_contract':{'protocol':PROTOCOL,'target_lead_hours':leads,'native_horizon_hours':horizon,'monitoring_only':False}}
