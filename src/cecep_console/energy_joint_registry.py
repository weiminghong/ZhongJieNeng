"""Trusted-host registration of existing assets, separately from old estimators."""
from pathlib import Path
import json,hashlib
from .energy_store import opened,source,digest,encoded,ident,now,action
from .energy_joint_contract import (PROTOCOL,FEATURES,TARGETS,BUILDERS,DAY_CONTEXT,UPDATE_CONTEXT,BASELINE_DAYS,
    DAY_POWER,DAY_PRICE,WEIGHT_SHA,REVISION,implementation_hash)


def register(path,sid,actor,*,proof=None):
    activated=proof is not None
    with opened(path,write=True) as c:
        src=source(c,sid);root=Path(src['metadata']['asset_root']);previous=None
        for row in c.execute('SELECT manifest FROM energy_model WHERE source_id=? ORDER BY rowid DESC',(sid,)):
            m=json.loads(row['manifest'])
            if m.get('native_artifact',{}).get('sha256')==WEIGHT_SHA and m.get('native_python') and m.get('sdk_manifest'):
                previous=m;break
        if not previous:raise ValueError('没有找到已核验的现有共享权重与执行环境')
        registry=root/'unified_model_recovery/unified_task_registry.json';catalog=json.loads(registry.read_text());tasks={x['module_id']:x for x in catalog['tasks']}
        if tasks['pv_day']['feature_names']!=DAY_POWER or tasks['price_day']['feature_names']!=DAY_PRICE:raise ValueError('原日前特征登记与协同接线不一致')
        builders={}
        for name in BUILDERS:
            p=root/'source_project/energy_poc'/name
            builders[name]={'path':str(p.relative_to(root)),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
        common={'joint_protocol':PROTOCOL,'implementation_hash':implementation_hash(),'feature_dtype':'float32','source_hash':src['content_hash'],
                'native_artifact':previous['native_artifact'],'native_python':previous['native_python'],'sdk_manifest':previous['sdk_manifest'],
                'checkpoint_revision':REVISION,'checkpoint_repository':'google/timesfm-3.0-pytorch','builder_sources':builders,
                'original_registry':{'path':str(registry.relative_to(root)),'sha256':hashlib.sha256(registry.read_bytes()).hexdigest()},
                'future_input_policy':'known_or_frozen_upstream_otherwise_historical','strict_pit_supported':False,
                'day_context':DAY_CONTEXT,'update_context':UPDATE_CONTEXT,'baseline_history_days':BASELINE_DAYS,
                'original_usage_scope':previous.get('original_usage_scope'),'historical_estimator_reproduction_claimed':False,
                'joint_method':'physical_power -> supply_conditioned_price -> predeclaration_spread; price used by business decisions only',
                'physical_power_price_input':False,'power_target_semantics':'available_physical_power'}
        graph_key=digest(common);common['joint_graph_key']=graph_key
        if activated:
            if not isinstance(proof,dict) or proof.get('protocol')!=PROTOCOL or proof.get('graph_key')!=graph_key or proof.get('source_hash')!=src['content_hash'] or proof.get('weight_sha256')!=WEIGHT_SHA:
                raise ValueError('协同模型缺同版本真实执行资格回执')
            if proof.get('native_executed') is not True or proof.get('training_called') is not False or proof.get('day_ahead_points')!=24 or proof.get('coupling_consumed') is not True or proof.get('baseline_history_consistent') is not True:
                raise ValueError('日前新推理、协同消费或同口径残差历史尚未验证')
            if proof.get('predeclaration_native_executed') is not True or proof.get('predeclaration_future_actual_excluded') is not True:
                raise ValueError('独立申报前价差及其未来实际隔离尚未验证')
            if proof.get('physical_power_independent_of_price') is not True:
                raise ValueError('物理功率不受预测电价反向输入的资格尚未验证')
        status='callable_verified' if activated else 'unverified';result={}
        labels={'pv_seed':'日前出力初算','pv_day':'日前出力协同预测','price_day':'日前电价协同预测','pv_update':'日内出力残差修正','price_update':'日内价差量价联动','price_predeclaration':'申报前价差独立预测'}
        for role,names in FEATURES.items():
            if role=='pv_seed':continue
            module='pv_day' if role=='pv_seed' else 'price_update' if role=='price_predeclaration' else role
            manifest={**common,'joint_role':role,'feature_names':names,'feature_count':len(names),'output_target':TARGETS[role],
                      'output':{'kind':'residual' if role=='pv_update' else 'rt_minus_da_spread' if role in ('price_update','price_predeclaration') else 'level','adopted_clip_min':0 if role.startswith('pv') else None},
                      'model_dependencies':[] if role=='pv_day' else ['pv_day'] if role in ('price_day','pv_update') else ['price_day','pv_day'] if role=='price_predeclaration' else ['price_day','pv_day','pv_update']}
            from .energy_joint_native import artifact
            ready=artifact(c,src,{'module':module,'manifest':manifest})
            if not ready['ready']:raise ValueError(ready['reason'])
            prior=c.execute('SELECT id FROM energy_model WHERE source_id=? AND module=? AND status=? AND manifest=?',(sid,module,status,encoded(manifest))).fetchone()
            mid=prior['id'] if prior else ident('model')
            if not prior:
                label=labels[role]+' · TimesFM3冻结多变量协同版'+('（资格验证）' if not activated else '')
                c.execute('INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)',(mid,now(),module,sid,label,status,encoded(manifest)))
                action(c,actor,'joint_model_registered_v1',mid,{'source_id':sid,'protocol':PROTOCOL,'graph_key':graph_key,'role':role,'activation':activated,'qualification':proof,'training_called':False})
            result[role]=mid
        if activated:action(c,actor,'joint_graph_activated_v1',graph_key,{'source_id':sid,'models':result,'protocol':PROTOCOL,'qualification':proof,'old_records_preserved':True})
        return {'models':result,'graph_key':graph_key,'source_hash':src['content_hash'],'protocol':PROTOCOL,'activated':activated}


def predeclaration_model(c,session):
    parent=model(c,session['model_ids']['price_day'])
    row=c.execute("SELECT id FROM energy_model WHERE source_id=? AND json_extract(manifest,'$.joint_graph_key')=? AND json_extract(manifest,'$.joint_role')='price_predeclaration' AND status=? ORDER BY rowid DESC LIMIT 1",
                  (session['source_id'],parent['manifest']['joint_graph_key'],parent['status'])).fetchone()
    if not row:raise ValueError('当前量价图尚未登记独立申报前价差模型')
    return model(c,row['id'])


def model(c,mid):
    row=c.execute('SELECT * FROM energy_model WHERE id=?',(mid,)).fetchone()
    if not row:raise ValueError('协同模型登记不存在')
    return {**dict(row),'manifest':json.loads(row['manifest'])}


def seed_model(c,session):
    parent=model(c,session['model_ids']['pv_day']);m=parent['manifest']
    row=c.execute("SELECT id FROM energy_model WHERE source_id=? AND json_extract(manifest,'$.joint_graph_key')=? AND json_extract(manifest,'$.joint_role')='pv_seed' AND status=? ORDER BY rowid DESC LIMIT 1",(session['source_id'],m['joint_graph_key'],parent['status'])).fetchone()
    if not row:raise ValueError('协同图缺少同版本功率初算模型')
    return model(c,row['id'])


def current(c,sid):
    row=c.execute("SELECT detail FROM energy_action WHERE kind='joint_graph_activated_v1' AND json_extract(detail,'$.source_id')=? ORDER BY id DESC LIMIT 1",(sid,)).fetchone()
    if not row:return None
    value=json.loads(row['detail']);models={k:value['models'][k] for k in ('pv_day','price_day','pv_update','price_update')}
    from .energy_joint_contract import active
    if not active(c,models):raise ValueError('当前协同模型图登记不完整，不能混用其他模型')
    return {'models':models,'graph_key':model(c,models['pv_day'])['manifest']['joint_graph_key']}
