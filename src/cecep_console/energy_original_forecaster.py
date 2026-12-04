"""Causal calls to the original frozen TimesFM3 snapshot and original SDK.

The original univariate invocation is used when future covariates are absent.
Sequence samples are not counted as independent model features. Raw source,
fixed input, native output and adopted revision retain separate meanings.
"""
from datetime import datetime, timedelta
from pathlib import Path
from functools import lru_cache
import hashlib
import json
import math
import os
import struct
import subprocess
import sys

PROTOCOL = 'original_timesfm3_causal_history_v1'
REPOSITORY = 'google/timesfm-3.0-pytorch'
REVISION = '43046b85ec22d584a13f8098c2ed39c889e129c2'
WEIGHT_SHA = 'a7592b0a8432baee54483254e5647856911ce69e09d09a9bb65904b2d98f17da'
MAX_CONTEXT = 15360
NAMES = ['historical_target', 'baseline_reference', 'forecast_lead']
FIELDS = {'pv_day':'solar_actual_mw','pv_update':'solar_actual_mw','price_day':'dam_lmp','price_update':'rt_minus_da_lmp'}


@lru_cache(maxsize=64)
def _verified_file(path,expected,size,mtime,inode):
    p=Path(path);h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(8*1024*1024),b''):h.update(block)
    after=p.stat()
    if (after.st_size,after.st_mtime_ns,after.st_ino)!=(size,mtime,inode) or h.hexdigest()!=expected:
        raise ValueError('原模型冻结文件内容发生变化，未继续使用缓存')
    return p


def checked(root,relative,expected):
    root=Path(root).resolve();p=(root/relative).resolve()
    if not p.is_relative_to(root) or not p.is_file():raise ValueError('原模型资产缺失或越出授权目录')
    s=p.stat();return _verified_file(str(p),expected,s.st_size,s.st_mtime_ns,s.st_ino)


def sdk_verified(root,reference):
    p=checked(root,reference['path'],reference['sha256']);data=json.loads(p.read_text())
    for member in data['members']:checked(root,'unified_model_recovery/original_sdk/'+member['path'],member['sha256'])


def finite(v): return type(v) in (int,float) and math.isfinite(v)


def fill(values):
    known=[i for i,v in enumerate(values) if finite(v)]
    if len(known)<168: raise ValueError('本轮信息截止之前不足一周有效历史')
    out=list(values)
    for i in range(known[0]): out[i]=values[known[0]]
    for a,b in zip(known,known[1:]):
        for i in range(a+1,b): out[i]=values[a]+(values[b]-values[a])*(i-a)/(b-a)
    for i in range(known[-1]+1,len(out)): out[i]=values[known[-1]]
    return [struct.unpack('f',struct.pack('f',v))[0] for v in out]


def prepare(c,sid,model,targets,cutoff,policy,baseline=None):
    from .energy_contracts import instant,digest
    from .energy_simulation_time import disclose,validate_policy
    validate_policy(policy);cutoff=instant(cutoff);field=FIELDS[model['module']]
    rows=[dict(r) for r in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND end_at<=? ORDER BY start_at DESC LIMIT ?', (sid,cutoff,MAX_CONTEXT))][::-1]
    raw=[]
    for row in rows:
        shown=disclose(row,cutoff,policy);v=shown['values'].get(field)
        if field=='rt_minus_da_lmp' and v is None:
            rt,da=shown['values'].get('rt_lmp'),shown['values'].get('dam_lmp')
            v=rt-da if finite(rt) and finite(da) else None
        if not finite(v):v=None
        if field=='solar_actual_mw' and v is not None:v=max(0.,v)
        raw.append(v)
    try:history=fill(raw)
    except ValueError as exc:return {'ready':False,'matrix':[],'snapshots':[],'issues':[{'feature':'historical_target','name':'已揭示历史序列','reason':str(exc),'blocking':True}]}
    matrix=[];snapshots=[];issues=[]
    proof={'feature':'historical_target','operation':'historical_sequence','field':field,'window_start':rows[0]['start_at'],'window_end':rows[-1]['end_at'],
           'sample_count':len(history),'raw_missing_count':sum(v is None for v in raw),'source_rows_hash':digest([r['id'] for r in rows]),
           'source_values_hash':digest(raw),'simulated_available_at':cutoff,'original_publication_verified':False}
    for target in targets:
        lead=(datetime.fromisoformat(instant(target['start_at']))-datetime.fromisoformat(cutoff)).total_seconds()/3600
        base=(baseline or {}).get('values',{}).get(target['start_at'])
        if not lead.is_integer() or not 0<=lead<64:
            issues.append({'feature':'forecast_lead','name':'未来预测窗口','reason':'此目标不在本次支持的未来六十四小时内','blocking':True});continue
        if model['module'].endswith('update') and (not finite(base) or instant(baseline['available_at'])>cutoff):
            issues.append({'feature':'baseline_reference','name':'本轮日前基线','reason':'缺本轮已生成的同目标基线','blocking':True});continue
        vector={'history':history,'baseline':base,'lead':int(lead)}
        matrix.append(vector)
        snapshots.append({'start':target['start_at'],'end':target['end_at'],'feature_names':NAMES,
                          'values':[history,base,lead],'evidence':[proof,{'feature':'baseline_reference','baseline_run_id':(baseline or {}).get('run_id')},{'feature':'forecast_lead'}],
                          'policy_hash':policy['policy_hash'],'input_kind':'historical_sequence','cutoff':cutoff})
    return {'ready':bool(targets) and not issues,'matrix':matrix,'snapshots':snapshots,'issues':issues,
            'input_hash':digest(snapshots),'values_hash':digest({'targets':[s['start'] for s in snapshots],'values':matrix}),
            'policy_hash':policy['policy_hash'],'historical_publication_verified':False}


def predict(model,root,matrix):
    m=model['manifest'];a=m['native_artifact'];root=Path(root).resolve()
    if m.get('original_sequence_protocol')!=PROTOCOL or a.get('sha256')!=WEIGHT_SHA or m.get('checkpoint_revision')!=REVISION:
        raise ValueError('本次调用没有绑定原工程的准确模型快照')
    weight=checked(root,a['path'],WEIGHT_SHA);checked(root,a['config_path'],a['config_sha256'])
    sdk_verified(root,m['sdk_manifest'])
    groups=[];seen={};selectors=[]
    for row in matrix:
        history=row.get('history',[]);lead=row.get('lead')
        if not 168<=len(history)<=MAX_CONTEXT or not all(finite(v) for v in history) or type(lead) is not int or not 0<=lead<64:
            raise ValueError('原模型序列长度、数值或未来目标不合法')
        key=tuple(history);i=seen.get(key)
        if i is None:i=len(groups);seen[key]=i;groups.append({'history':history,'horizon':lead+1})
        groups[i]['horizon']=max(groups[i]['horizon'],lead+1);selectors.append((i,lead))
    payload={'protocol':PROTOCOL,'checkpoint':str(weight.parent),'sdk_root':str(root/'unified_model_recovery/original_sdk'),'positive':model['module'].startswith('pv_'),'groups':groups}
    scratch=root/'native_tmp';scratch.mkdir(exist_ok=True)
    env={k:v for k,v in os.environ.items() if not k.startswith('CECEP_') and not any(t in k.upper() for t in ('TOKEN','PASSWORD','SECRET','API_KEY'))}
    env.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTHONDONTWRITEBYTECODE='1',TMPDIR=str(scratch),OMP_NUM_THREADS='2',MKL_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2')
    try:p=subprocess.run([m['native_python'],'-I','-B',str(Path(__file__).resolve()),'--original-worker'],input=json.dumps(payload,allow_nan=False),text=True,capture_output=True,env=env,timeout=180)
    except subprocess.TimeoutExpired:raise ValueError('原模型本轮计算超时，原预测保留') from None
    if p.returncode:raise ValueError('原模型未完成本轮计算，请核对原环境；未使用替代模型或历史输出')
    try:result=json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError,IndexError):raise ValueError('原模型没有返回有效计算回执') from None
    values=[];levels=[];bounds=[]
    for row,(i,lead) in zip(matrix,selectors):
        out=result['groups'][i];v,lo,hi=out['values'][lead],out['lower'][lead],out['upper'][lead]
        if not all(finite(x) for x in (v,lo,hi)) or lo>hi:raise ValueError('原模型预测或分位区间不合法')
        if model['module'].startswith('pv_'):v,lo,hi=max(0.,v),max(0.,lo),max(0.,hi)
        levels.append(v)
        if model['module']=='pv_update':
            if not finite(row['baseline']):raise ValueError('当前功率更新缺本轮基线')
            values.append(v-row['baseline']);bounds.append([lo,hi])
        elif model['module']=='price_update':
            if not finite(row['baseline']):raise ValueError('当前价差更新缺本轮价格基线')
            values.append(v);bounds.append([row['baseline']+lo,row['baseline']+hi])
        else:values.append(v);bounds.append([lo,hi])
    model['_native_output']={'protocol':PROTOCOL,'checkpoint_revision':REVISION,'levels':levels,'bounds':bounds,
                            'output_kind':'native_level_difference' if model['module']=='pv_update' else 'rt_minus_da_spread' if model['module']=='price_update' else 'level'}
    return values


def artifact(c,source,model):
    m=model['manifest'];a=m.get('native_artifact') or {};root=Path(source['metadata']['asset_root'])
    try:
        if m.get('original_sequence_protocol')!=PROTOCOL or m.get('checkpoint_revision')!=REVISION or a.get('sha256')!=WEIGHT_SHA:raise ValueError('原模型快照登记不一致')
        checked(root,a['path'],WEIGHT_SHA);checked(root,a['config_path'],a['config_sha256'])
        sdk_verified(root,m['sdk_manifest'])
        if not Path(m['native_python']).is_file():raise ValueError('原模型执行环境不可读')
        proof=c.execute("SELECT detail FROM energy_action WHERE kind='original_sequence_admitted' AND object_id=? ORDER BY id DESC LIMIT 1",(model['id'],)).fetchone()
        if not proof or json.loads(proof['detail']).get('weight_sha256')!=WEIGHT_SHA:raise ValueError('此原模型版本缺实际调用记录')
    except (KeyError,OSError,ValueError) as exc:return {'ready':False,'checks':[],'reason':str(exc) if isinstance(exc,ValueError) else '原模型资产尚未完整接回'}
    return {'ready':True,'checks':[{'name':'原模型冻结快照','state':'ready','reason':'原SDK、原快照及实际调用已核对'}],'reason':'原模型可以执行本轮历史数据仿真','artifact_hash':WEIGHT_SHA}


def admit(path,sid,actor,descriptor):
    """Admit the original model only after four real task calls, without fit."""
    from .energy_store import opened,source,encoded,ident,now,action
    from .energy_simulation_time import make_policy
    from .energy_contracts import MODULES
    if descriptor.get('repository')!=REPOSITORY or descriptor.get('revision')!=REVISION or not descriptor.get('exact_original_snapshot_verified'):
        raise ValueError('缺原运行记录与精确模型快照的对应证据')
    with opened(path) as c:
        original=source(c,sid);root=Path(original['metadata']['asset_root']).resolve();directory=Path(descriptor['destination']).resolve()
        if not directory.is_relative_to(root):raise ValueError('原模型必须在已登记资产目录内')
        files={f['name']:f for f in descriptor['files']};sdk=root/'unified_model_recovery/sdk_manifest.json'
        record=root/'source_project/energy_poc/outputs_timesfm3_four_modules_selected_20260903/run_meta.json'
        # Carry forward the recorded original research scope; this does not
        # assert a commercial licence or authorize real market execution.
        if json.loads(record.read_text())['config'].get('allow_noncommercial_weights') is not True:raise ValueError('原运行用途记录不完整')
        artifact_info={'framework':'original_timesfm3','path':str((directory/'model.safetensors').relative_to(root)),
                       'sha256':WEIGHT_SHA,'config_path':str((directory/'config.json').relative_to(root)),
                       'config_sha256':files['config.json']['sha256']}
        day=c.execute('SELECT max(substr(start_at,1,10)) FROM energy_interval WHERE source_id=?',(sid,)).fetchone()[0]
        targets=[dict(r) for r in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)=? ORDER BY start_at',(sid,day))]
        if len(targets)!=24:raise ValueError('最后一天不具完整原生小时')
        policy=make_policy(day);baselines={};models=[]
        for module in ('pv_day','price_day','pv_update','price_update'):
            field=FIELDS[module];unit='MW' if module.startswith('pv') else '美元/MWh'
            m={'original_sequence_protocol':PROTOCOL,'model_family':'原TimesFM3','feature_names':NAMES,'feature_count':3,'feature_dtype':'float32',
               'feature_sources':{'historical_target':{'operation':'historical_sequence','field':field,'name':'已揭示历史序列','unit':unit},
                                 'baseline_reference':{'operation':'baseline','name':'本轮日前基线','unit':unit},
                                 'forecast_lead':{'operation':'calendar','name':'目标距离信息截止','unit':'小时'}},
               'native_artifact':artifact_info,'native_python':descriptor['native_python'],
               'sdk_manifest':{'path':str(sdk.relative_to(root)),'sha256':hashlib.sha256(sdk.read_bytes()).hexdigest()},
               'checkpoint_repository':REPOSITORY,'checkpoint_revision':REVISION,'context_limit_hours':MAX_CONTEXT,
               'callable':True,'strict_pit_supported':False,'artifact_status':'original_snapshot_loaded_and_called',
               'original_usage_scope':'原工程非商业、非生产的历史数据研究；不代表商业授权或真实市场执行资格',
               'variant':'原SDK已有的单变量历史预测调用；不冒充旧XGBoost曲线复算',
               'output':{'kind':'native_absolute_level_difference' if module=='pv_update' else 'rt_minus_da_spread' if module=='price_update' else 'level',
                         'adopted_clip_min':0 if module.startswith('pv') else None},
               'model_dependencies':['pv_day'] if module=='pv_update' else ['price_day'] if module=='price_update' else []}
            model={'id':ident('model'),'source_id':sid,'module':module,'name':MODULES[module]['name']+' · 原TimesFM3历史输入','status':'callable_verified','manifest':m}
            daily=module.endswith('day');at=policy['day_ahead_cutoff'] if daily else policy['start'];selected=targets if daily else targets[:1]
            base=None if daily else baselines['pv_day' if module=='pv_update' else 'price_day']
            prepared=prepare(c,sid,model,selected,at,policy,base)
            if not prepared['ready']:raise ValueError('本轮原模型输入不足，未登记可调用状态')
            values=predict(model,root,prepared['matrix'])
            if daily:baselines[module]={'run_id':'admission:'+model['id'],'available_at':at,'values':{t['start_at']:v for t,v in zip(selected,values)}}
            models.append((model,len(values)))
    result={}
    with opened(path,write=True) as c:
        for model,count in models:
            manifest=encoded(model['manifest']);old=c.execute('SELECT id FROM energy_model WHERE source_id=? AND module=? AND manifest=?',(sid,model['module'],manifest)).fetchone();mid=old['id'] if old else model['id']
            if not old:
                c.execute('INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)',(mid,now(),model['module'],sid,model['name'],'callable_verified',manifest))
                action(c,actor,'original_sequence_admitted',mid,{'weight_sha256':WEIGHT_SHA,'original_snapshot':REVISION,'physical_calls':1,'probe_points':count,
                                                               'source_id':sid,'training_called':False,'probe_is_business_run':False})
            result[model['module']]=mid
    return result


def input_detail(c,model,snapshot,start,cutoff,index=None):
    history,base,lead=snapshot['values'];proof=snapshot['evidence'][0];unit='MW' if model['module'].startswith('pv') else '美元/MWh'
    names={'pv_day':'历史光伏出力','pv_update':'历史光伏出力','price_day':'历史日前电价','price_update':'历史实时—日前价差'}
    items=[{'index':0,'name':names[model['module']],'group':'历史序列','value':None,'display_value':str(len(history))+'点历史序列','unit':unit,'transform':{'kind':'historical_sequence'}}]
    if model['module'].endswith('update'):
        items.append({'index':1,'name':'本轮日前基线','group':'结果合成','value':base,'unit':unit,'transform':{'kind':'composition_baseline'}})
    items.append({'index':2,'name':'目标时段距离输入截止','group':'预测设置','value':lead,'unit':'小时','transform':{'kind':'forecast_horizon'}})
    window=None
    if index is not None:
        item=next((item for item in items if item['index']==index),None)
        if item is None:raise ValueError('此模型输入项不存在')
        points=[]
        if index==0:
            end=datetime.fromisoformat(proof['window_end']);lo=max(0,len(history)-168)
            points=[{'start':(end-timedelta(hours=len(history)-i)).isoformat(),'value':v} for i,v in enumerate(history) if i>=lo]
        begin,finish=(proof['window_start'],proof['window_end']) if index==0 else (start,snapshot['end']) if index==1 else (cutoff,start)
        note=('模型接收完整历史序列；图中仅展示最后168个小时，单击可核对固定使用值。已揭示区间内原有'+str(proof.get('raw_missing_count',0))+'个缺值按原工序填补，源值未覆盖。') if index==0 else '用于本轮结果合成，不作为历史序列模型的额外输入特征。' if index==1 else '模型按目标时距请求预测，并取出对应小时；这是调用设置，不是额外气象或市场特征。'
        window={'item':item,'start':begin,'end':finish,'points':points,
                'sample_count':len(history) if index==0 else 1,'source_available':bool(points),'source_field':proof['field'] if index==0 else '',
                'source_kind':'sequence' if index==0 else 'baseline' if index==1 else 'derived','baseline_run_id':snapshot['evidence'][1].get('baseline_run_id'),
                'note':note}
    return {'name':model['name'],'start':start,'feature_count':len(items),'input_kind':'historical_sequence','input_summary':'原TimesFM3 · 历史序列预测',
            'input_count_label':'1组历史序列 · 1项预测设置'+(' · 1项结果合成参数' if model['module'].endswith('update') else ''),
            'input_notice':'该次模型使用截止前的完整历史序列。气象、风电与负荷可在关联数据核对，本次未作为该模型入参；历史多特征模型的输入保留在历史记录。',
            'items':items,'groups':list(dict.fromkeys(item['group'] for item in items)),'window':window,
            'status':'原模型本轮固定输入 · '+str(len(history))+'个历史小时','input_cutoff':cutoff,'dependencies':model['manifest'].get('model_dependencies',[])}


def _worker():
    request=json.load(sys.stdin)
    if request.get('protocol')!=PROTOCOL:raise ValueError('Unknown original-model protocol')
    sys.path.insert(0,request['sdk_root'])
    import numpy as np
    import torch
    from timesfm3 import ModelConfig,TimesFM3Evaluator
    torch.set_num_threads(2)
    model=TimesFM3Evaluator(ModelConfig(checkpoint_path=request['checkpoint'],device='cpu',per_core_batch_size=1,local_files_only=True));groups=[]
    for item in request['groups']:
        history=np.asarray(item['history'],dtype=np.float32)
        if not 168<=len(history)<=MAX_CONTEXT or not np.isfinite(history).all() or not 1<=item['horizon']<=64:raise ValueError('Invalid original-model input')
        with torch.inference_mode():out=list(model.predict_batch(contexts=[history],horizon=item['horizon'],past_only_covariates=[None],past_future_covariates=[None],return_quantiles=True,use_symmetric_averaging=True,make_positive=request['positive'],sort_quantiles=True,use_znorm=False,padding_mode='none'))[0]
        groups.append({'values':out.forecast.tolist(),'lower':out.quantiles[:,0].tolist(),'upper':out.quantiles[:,8].tolist()})
    print(json.dumps({'groups':groups},allow_nan=False))


if __name__=='__main__' and sys.argv[1:]==['--original-worker']:_worker()
