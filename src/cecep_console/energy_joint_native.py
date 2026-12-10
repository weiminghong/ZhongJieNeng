"""Offline calls to the admitted frozen SDK; no fitting and no historical outputs."""
from pathlib import Path
from datetime import datetime,timedelta
import json,os,subprocess,sys
if __name__!='__main__':
    from .energy_joint_contract import PROTOCOL,REVISION,WEIGHT_SHA,contract_issue,implementation_hash
    from .energy_intraday_forecaster import _file,finite
    from .energy_original_forecaster import sdk_verified


def artifact(c,src,model):
    m=model['manifest'];root=Path(src['metadata']['asset_root'])
    try:
        problem=contract_issue(model)
        if problem:raise ValueError(problem)
        if m.get('source_hash')!=src['content_hash']:raise ValueError('协同模型与当前来源版本不一致')
        if m.get('implementation_hash')!=implementation_hash():raise ValueError('协同调用代码与已登记版本不一致，请沿新版本重新核验')
        _file(root,m['native_artifact']);_file(root,{'path':m['native_artifact']['config_path'],'sha256':m['native_artifact']['config_sha256']})
        sdk_verified(root,m['sdk_manifest'])
        for ref in m['builder_sources'].values():_file(root,ref)
        if not Path(m['native_python']).is_file():raise ValueError('协同模型的既有执行环境不可用')
    except (KeyError,OSError,ValueError) as exc:
        return {'ready':False,'checks':[],'reason':str(exc) if isinstance(exc,ValueError) else '协同模型资产登记不完整'}
    return {'ready':True,'checks':[{'name':'冻结多变量协同模型','state':'ready','reason':'现有权重、原SDK、输入协议和依赖已固定'}],'reason':'可以执行固定输入的真实新推理'}


def predict_batch(models,root,prepared):
    if len(models)!=len(prepared) or not prepared:raise ValueError('协同模型批次与输入不匹配')
    for model in models:
        problem=contract_issue(model)
        if problem:raise ValueError(problem)
    m=models[0]['manifest'];root=Path(root);weight=_file(root,m['native_artifact']);sdk_verified(root,m['sdk_manifest'])
    if any(x['manifest']['native_artifact']['sha256']!=WEIGHT_SHA for x in models):raise ValueError('同批协同模型必须使用同一冻结权重')
    rows=[x['native_input'] for x in prepared]
    payload={'checkpoint':str(weight.parent),'sdk_root':str(root/'unified_model_recovery/original_sdk'),'rows':rows,'protocol':PROTOCOL}
    env={k:v for k,v in os.environ.items() if not k.startswith('CECEP_') and not any(s in k.upper() for s in ('TOKEN','PASSWORD','SECRET','API_KEY'))}
    scratch=root/'native_tmp';scratch.mkdir(exist_ok=True)
    env.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTHONDONTWRITEBYTECODE='1',TMPDIR=str(scratch),OMP_NUM_THREADS='4',OPENBLAS_NUM_THREADS='4',MKL_NUM_THREADS='4')
    try:process=subprocess.run([m['native_python'],'-I','-B',str(Path(__file__).resolve()),'--joint-worker'],input=json.dumps(payload,allow_nan=False),text=True,capture_output=True,env=env,timeout=120)
    except subprocess.TimeoutExpired:raise ValueError('本批协同模型计算超时，已保存结果保留') from None
    if process.returncode:
        import logging
        logging.getLogger(__name__).error('Joint frozen caller failed: %s',process.stderr[-3000:])
        raise ValueError('协同模型执行未完成；未使用历史结果代替')
    try:result=json.loads(process.stdout.strip().splitlines()[-1]);outputs=result['rows']
    except (ValueError,KeyError,IndexError):raise ValueError('协同模型没有返回有效数值回执') from None
    if len(outputs)!=len(prepared):raise ValueError('协同批次输出个数不匹配')
    records=[]
    for model,inputs,out in zip(models,prepared,outputs):
        native=inputs['native_input'];horizon=native['horizon']
        if any(len(out.get(k,[]))!=horizon or any(not finite(v) for v in out[k]) for k in ('value','lower','median','upper')):raise ValueError('协同输出的原生时距或数值不合法')
        role=model['manifest']['joint_role'];clip=role in ('pv_seed','pv_day','pv_update');base=inputs.get('baseline_values',{})
        additive=role.endswith('update') or role=='price_predeclaration'
        full=[];selected=[];bounds=[];raw_values=[]
        origin=datetime.fromisoformat(native['horizon_start'])
        for i,(raw,lo,hi) in enumerate(zip(out['value'],out['lower'],out['upper'])):
            if not lo<=raw<=hi:raise ValueError('协同分位数次序不合法')
            stamp=(origin+timedelta(hours=i)).isoformat();b=base.get(stamp)
            if additive:
                if not finite(b):raise ValueError('协同日内输出缺本次同小时日前基线')
                value,lower,upper=b+raw,b+lo,b+hi
            else:value,lower,upper=raw,lo,hi
            if clip:value,lower,upper=max(0.,value),max(0.,lower),max(0.,upper)
            median=out['median'][i]+b if additive else out['median'][i]
            if clip:median=max(0.,median)
            full.append({'start':stamp,'value':value,'raw':raw,'lower':lower,'q50':median,'upper':upper,'baseline':b,'raw_lower':lo,'raw_q50':out['median'][i],'raw_upper':hi})
        for i in native['indices']:
            point=full[i];selected.append(point['value']);raw_values.append(point['raw']);bounds.append([point['lower'],point['upper']])
        records.append({'raw':raw_values,'values':selected,'bounds':bounds,'future_points':full,'protocol':PROTOCOL,
                        'checkpoint_revision':REVISION,'feature_count':len(model['manifest']['feature_names']),
                        'past_only_names':native['past_names'],'future_names':native['future_names'],
                        'model_load_count':result['model_load_count'],'native_batch_count':result['native_batch_count'],
                        'training_called':False,'conditional_quantiles':True,'joint_calibration_claimed':False})
    return records


def _worker():
    import numpy as np
    data=json.loads(sys.stdin.read());sys.path.insert(0,data['sdk_root'])
    import torch
    torch.set_num_threads(4)
    from timesfm3 import ModelConfig,TimesFM3Evaluator
    model=TimesFM3Evaluator(ModelConfig(checkpoint_path=data['checkpoint'],device='cpu',per_core_batch_size=1,local_files_only=True))
    rows=data['rows'];out=[]
    for row in rows:
        horizon=row['horizon']
        if type(horizon) is not int or not 1<=horizon<=48:raise ValueError('Invalid joint horizon')
        context=np.asarray(row['target_context'],dtype=np.float32)
        past=np.asarray(row['past_only'],dtype=np.float32) if row['past_only'] else None
        future=np.asarray(row['past_future'],dtype=np.float32) if row['past_future'] else None
        predictions=list(model.predict_batch(contexts=[context],horizon=horizon,past_only_covariates=[past],past_future_covariates=[future],return_quantiles=True,
                         use_symmetric_averaging=True,make_positive=False,sort_quantiles=True,use_znorm=False,padding_mode='none'))
        p=predictions[0]
        out.append({'value':np.asarray(p.forecast,dtype=float).tolist(),'lower':np.asarray(p.quantiles[:,0],dtype=float).tolist(),'median':np.asarray(p.quantiles[:,4],dtype=float).tolist(),'upper':np.asarray(p.quantiles[:,8],dtype=float).tolist()})
    print(json.dumps({'rows':out,'model_load_count':1,'native_batch_count':len(rows),'training_called':False},allow_nan=False))


if __name__=='__main__' and '--joint-worker' in sys.argv:
    # Standalone -I execution deliberately has no application import path.
    _worker()
