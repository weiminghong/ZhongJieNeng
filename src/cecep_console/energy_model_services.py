"""Fixed-version model services; historical records never imply fresh inference.

The existing worker must explicitly dispatch PROTOCOL jobs to run_bound_job.
Without that adapter this module persists a blocked delegation receipt, rather
than dropping version bindings and sending work to the old latest-model path.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path
import statistics

from .energy_contracts import MODULES, finite, hours, instant, require_actor
from .energy_store import opened, source, encoded, digest, ident, now, action, command_result, remember
from .energy_imports import checked_file
from .knowledge_core import Access, require_role

PROTOCOL='bound_model_job_v1'
SCOPE={'source_id','day','cutoff','mode','context_key','bundle_id','plan_id'}
SELECT={'module','model_id','run_id','baseline_id','selected_start','family','asset_version','operation','window_start','window_end','measure'}
FAMILIES=('registered_supervised','original_timesfm3')
RECOVERY='unified_model_recovery/unified_task_registry.json'


def _access(access=None, actor=None, write=False, *, source_id=None):
    a=access or Access(principal=actor or 'intranet',environments=('research',))
    require_role(a,'editor' if write else 'reader')
    if 'internal' not in a.visibilities:raise PermissionError('模型输入与方案包含内部研究资料，当前身份无权读取')
    if actor is not None and a.principal!=actor:raise PermissionError('任务身份必须与当前登录身份一致')
    if source_id is not None and (not isinstance(source_id,str) or not ({'*','energy_project',source_id} & set(a.scopes))):
        raise PermissionError('当前身份无权访问此来源的模型、输入或执行回执')
    return a


def _body(body, extra=()):
    if not isinstance(body,dict) or set(body)-(SCOPE|SELECT|set(extra)):raise ValueError('请求包含未登记内容；不能指定任意文件、代码或执行身份')
    if any(not isinstance(body.get(k),str) or not body[k] for k in ('source_id','day','cutoff','mode','context_key','module')):raise ValueError('请选择完整来源、日期、截止、模块和固定结果')
    if body['module'] not in MODULES:raise ValueError('请选择已登记的四个模型任务之一')
    for k in ('model_id','run_id','baseline_id','bundle_id','plan_id'):
        if body.get(k) is not None and (not isinstance(body[k],str) or not body[k].strip() or len(body[k])>160):raise ValueError('请选择有效的模型、运行或固定对象版本')
    for k in ('selected_start','window_start','window_end'):
        if body.get(k) is not None and (not isinstance(body[k],str) or not body[k].strip() or len(body[k])>64):raise ValueError('请选择完整的目标区间时间')
    for k in ('family','measure','operation','asset_version'):
        if k in body and (not isinstance(body[k],str) or not body[k].strip() or len(body[k])>128):raise ValueError('模型主体、比较目标或执行方式格式不正确')
    if body.get('family','registered_supervised') not in FAMILIES:raise ValueError('此模型主体尚未登记')


def _selection(c, body, *, require_model=True):
    from .energy_context import checked_context
    from .energy_workflow import plan_detail
    _body(body)
    b={k:body[k] for k in SCOPE if k in body}
    plan=plan_detail(c,b['plan_id']) if b.get('plan_id') else None
    if plan:
        if (plan['source_id'],plan['day'],plan['mode'],plan['cutoff_at'])!=(b['source_id'],b['day'],b['mode'],instant(b['cutoff'])):raise ValueError('当前范围与方案的固定预测不同')
        if b.get('bundle_id') and b['bundle_id']!=plan['bundle_id']:raise ValueError('固定结果不属于此方案')
        b['bundle_id']=plan['bundle_id']
    ctx=checked_context(c,b)
    if ctx['context_key']!=body['context_key']:raise ValueError('来源、日期或预测版本已变化，请按原范围重新核对')
    refs={p['key']:p['run_id'] for p in ctx['coverage']}
    scope={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')}
    if b.get('bundle_id'):scope['bundle_id']=b['bundle_id']
    if plan:scope['plan_id']=plan['id']
    module=body['module'];selected=instant(body['selected_start']) if body.get('selected_start') else None
    if selected and selected not in {p['start'] for p in ctx['points']}:raise ValueError('所选小时不属于当前业务日')
    if selected:scope['selected_start']=selected
    rid=body.get('run_id') or refs.get(module)
    if body.get('run_id') and rid!=refs.get(module):raise ValueError('所选运行不是当前固定结果；请返回该运行自己的固定范围')
    run=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone() if rid else None
    if run and (run['source_id'],run['day'],run['mode'],run['module'])!=(scope['source_id'],scope['day'],scope['mode'],module):raise ValueError('运行与当前来源、日期或任务不一致')
    mid=body.get('model_id') or (run['model_id'] if run else None)
    row=c.execute('SELECT * FROM energy_model WHERE id=?',(mid,)).fetchone() if mid else None
    if row and (row['source_id'],row['module'])!=(scope['source_id'],module):raise ValueError('所选模型不属于当前来源及任务')
    if mid and not row:raise ValueError('所选模型版本不存在；不能改用最新模型代替')
    if require_model and not row:raise ValueError('当前范围缺模型引用，请明确选择已登记版本；不从父来源或最新模型补齐')
    model={**dict(row),'manifest':json.loads(row['manifest'])} if row else None
    dep=MODULES[module]['dependencies'][0] if MODULES[module]['dependencies'] else None
    baseline_id=body.get('baseline_id') or refs.get(dep) if dep else None
    if not dep and body.get('baseline_id'):raise ValueError('当前任务不接受日内修订基线')
    if dep and body.get('baseline_id') and body['baseline_id']!=refs.get(dep):raise ValueError('基线必须与固定结果的原日前版本一致')
    baseline=c.execute('SELECT * FROM energy_run WHERE id=?',(baseline_id,)).fetchone() if baseline_id else None
    if baseline and (baseline['source_id'],baseline['day'],baseline['mode'],baseline['module'])!=(scope['source_id'],scope['day'],scope['mode'],dep):raise ValueError('日前基线跨来源、日期或任务')
    return scope,ctx,source(c,scope['source_id']),model,dict(run) if run else None,dict(baseline) if baseline else None


def _source_assets(s):
    meta=s['metadata'];root=Path(meta['asset_root']).resolve()
    # A derived source can retain the parent's archive location. Its values must
    # not be replaced by the old CSV or cached matrix just because paths match.
    derived=meta.get('source_mode')=='research_derived' or meta.get('input_rebuild_required') is True or meta.get('feature_cache_reuse_allowed') is False or any(meta.get(k) for k in ('derived_from','derivation','parent_source_id','derived_source','correction_version','derived_from_source_id'))
    if derived:return {'ready':False,'reason':'该来源为派生修正版本，原矩阵尚未适配此版本；不复用父来源输入'},root
    try:checked_file(root,meta['relative_path'],s['content_hash'])
    except (ValueError,KeyError,OSError):return {'ready':False,'reason':'当前来源内容与已核验输入原件不一致或原件不可用，未使用旧矩阵'},root
    return {'ready':True,'reason':'原始资料内容与当前来源哈希一致'},root


def _environment(framework):
    try:return importlib.util.find_spec(framework) is not None
    except (ValueError,ImportError,ModuleNotFoundError):return False


def _artifact(c,s,model):
    if model['manifest'].get('joint_protocol'):
        from .energy_joint_native import artifact
        return artifact(c,s,model)
    if model['manifest'].get('original_multivariate_protocol') == 'original_timesfm3_multivariate_intraday_v1':
        from .energy_intraday_forecaster import artifact
        return artifact(c,s,model)
    if model['manifest'].get('original_sequence_protocol') == 'original_timesfm3_causal_history_v1':
        from .energy_core_call_contract import route_issue
        problem=route_issue(model)
        return {'ready':False,'checks':[{'name':'四核心原调用合同','state':'blocked','reason':problem['reason']}],
                'reason':problem['reason'],'research_variant':True,'weights_missing_asserted':False}
    m=model['manifest'];a=m.get('native_artifact');checks=[]
    def check(name,ok,reason):checks.append({'name':name,'state':'ready' if ok else 'blocked','reason':reason});return ok
    if not check('冻结权重登记',model['status']=='callable_verified' and isinstance(a,dict),'只核对当前所选版本；保存预测与新推理分开'):
        return {'ready':False,'checks':checks,'reason':'当前所选监督变体没有可调用的冻结权重登记；历史保存结果仍可读取'}
    fmt=a.get('framework');suffix=Path(str(a.get('path',''))).suffix
    supported=fmt=='xgboost' and suffix in ('.json','.ubj') or fmt=='lightgbm' and suffix=='.txt'
    if not check('原生格式',supported,'只接受已登记的原生格式，不加载未知序列化对象'):return {'ready':False,'checks':checks,'reason':'权重原生格式不受当前执行器支持'}
    try:checked_file(Path(s['metadata']['asset_root']),a['path'],a['sha256']);ok=True
    except (ValueError,KeyError,OSError):ok=False
    check('权重文件与内容',ok,'核对已登记路径和实际内容哈希；不接受页面传入路径')
    ref=m.get('reference_model_id');original=c.execute('SELECT * FROM energy_model WHERE id=?',(ref,)).fetchone() if ref else None
    expected=m.get('reference_predictions',{}).get('rows');protocol=m.get('native_admission_protocol',{})
    recorded=c.execute("SELECT count(*) FROM energy_prediction p JOIN energy_run r ON r.id=p.run_id WHERE r.model_id=? AND r.origin='recorded'",(ref,)).fetchone()[0] if ref else 0
    evidence=[]
    for r in c.execute("SELECT detail FROM energy_action WHERE kind='frozen_model_verified' AND object_id=?",(model['id'],)):
        d=json.loads(r['detail'])
        ids=d.get('snapshots',[])
        if d.get('artifact_hash')!=a.get('sha256') or d.get('rows')!=expected or not isinstance(ids,list) or not all(isinstance(x,str) for x in ids) or len(ids)!=expected or len(set(ids))!=len(ids):continue
        validation=[dict(x) for x in c.execute('SELECT s.* FROM energy_feature_snapshot s JOIN json_each(?) j ON s.id=j.value',(encoded(ids),))]
        if len(validation)!=expected:continue
        reference_starts={r[0] for r in c.execute("SELECT p.start_at FROM energy_prediction p JOIN energy_run r ON r.id=p.run_id WHERE r.model_id=? AND r.origin='recorded'",(ref,))}
        if {x['start_at'] for x in validation}!=reference_starts:continue
        try:
            from .energy_runtime import validate_features
            reference_model={**dict(original),'manifest':json.loads(original['manifest'])} if original else None
            if not reference_model:continue
            validate_features(reference_model,validation,validation[0]['cutoff_at'],'reconstruction')
        except (ValueError,KeyError,TypeError):continue
        evidence.append(d)
    verified=bool(original and original['source_id']==s['id'] and original['module']==model['module'] and isinstance(expected,int) and expected>0 and recorded==expected and protocol.get('rows')==expected and evidence)
    check('完整原保存输出复算回执',verified,'须有同来源、同任务的完整原保存样本和实际复算回执；单行可加载不算通过')
    env=_environment(fmt);check('原生调用环境',env,'核对当前执行环境是否具备对应原生调用库')
    ready=ok and verified and env
    return {'ready':ready,'checks':checks,'reason':'冻结权重和完整输出复算均已核对' if ready else '冻结权重、完整复算回执或原生环境仍有缺项','artifact_hash':a.get('sha256') if ready else None}


def _snapshot_rows(c,scope,model,baseline):
    return [dict(r) for r in c.execute("SELECT * FROM energy_feature_snapshot WHERE source_id=? AND module=? AND start_at>=? AND start_at<? AND cutoff_at=? AND mode=? AND json_extract(provenance_json,'$.model_id')=? AND json_extract(provenance_json,'$.baseline_run_id') IS ? ORDER BY start_at",
        (scope['source_id'],model['module'],hours(scope['day'])[0]['start'],hours(scope['day'])[-1]['end'],scope['cutoff'],scope['mode'],model['id'],baseline['id'] if baseline else None))]


def _input_assets(s,model):
    dataset,root=_source_assets(s)
    if not dataset['ready']:return {'can_prepare':False,'reason':dataset['reason']}
    manifest=model['manifest'];cache=manifest.get('feature_reconstruction',{});pipeline=manifest.get('preprocessor',{})
    cached=False;pure=False
    if cache.get('features_path') and cache.get('features_sha256'):
        try:checked_file(root,cache['features_path'],cache['features_sha256']);cached=True
        except (ValueError,OSError):return {'can_prepare':False,'reason':'原输入缓存内容校验失败，未使用不同版本矩阵'}
    if pipeline.get('pipeline_hash'):
        from .energy_snapshots import PURE_FUNCTIONS
        if pipeline.get('script') in PURE_FUNCTIONS:
            try:checked_file(root,'source_project/energy_poc/'+pipeline['script'],pipeline['pipeline_hash']);pure=True
            except (ValueError,OSError):pass
    return {'can_prepare':cached or pure,'reason':'可按原缓存或已核验纯函数尝试重建；逐日缺项在准备结果中保留' if cached or pure else '所选模型尚无经过核验的输入缓存或纯处理工序'}


def _validate_snapshots(model, snapshots, cutoff, mode, *, c=None):
    from .energy_runtime import validate_features
    for s in snapshots:
        prov=json.loads(s['provenance_json'])
        if not isinstance(prov,dict):raise ValueError('输入快照来源证据结构无效，不能按已核验输入执行')
        entry={'source_id':s['source_id'],'module':s['module'],'start_at':s['start_at'],'end_at':s['end_at'],'cutoff_at':s['cutoff_at'],'mode':s['mode'],'feature_names':json.loads(s['feature_names_json']),'values':json.loads(s['values_json']),'availability':json.loads(s['availability_json']),'provenance':prov}
        if digest(entry)!=s['content_hash']:raise ValueError('输入快照内容校验失败，不能按已验证输入执行')
        if prov.get('model_id')!=model['id']:raise ValueError('输入快照没有绑定所选模型版本')
    result=validate_features(model,snapshots,cutoff,mode)
    if mode=="strict":
        from .energy_feature_provenance import validate_values
        validate_values(c,model,snapshots,cutoff)
    return result


def _window(body, scope, model, baseline):
    operation=body.get('operation','reconstruction')
    if operation not in ('reconstruction','rolling_revision','day_ahead_forecast'):raise ValueError('请选择重建复算、日前预测或未来窗口修订')
    grid=hours(scope['day']);start=instant(body['window_start']) if body.get('window_start') else grid[0]['start'];end=instant(body['window_end']) if body.get('window_end') else grid[-1]['end']
    if start not in {x['start'] for x in grid} or end not in {x['end'] for x in grid} or start>=end:raise ValueError('执行窗口须为目标日内完整小时区间')
    definition=model['manifest'].get('inference_contract',{})
    problems=[];horizon=definition.get('max_horizon_hours')
    if operation=='reconstruction':
        if scope['mode']!='reconstruction':problems.append('原历史重建不能冒充严格事前预测')
    else:
        if scope['mode']!='strict':problems.append('未来执行预测必须使用严格信息截止，不能把事后重建输入改称提前可得')
        if operation=='day_ahead_forecast' and model['module'].endswith('update'):problems.append('日内修订任务不能改称日前预测，须按原基线与未来修订窗口核验')
        if start<=scope['cutoff']:problems.append('未来预测窗口不能包含截止时已经开始或过去的小时')
        if not isinstance(horizon,int) or isinstance(horizon,bool) or horizon<=0:problems.append('所选模型没有已登记的真实未来窗口合同，不能把逐点回放拼成滚动预测')
        elif (datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()/3600>horizon:problems.append('执行窗口超过当前模型真实支持时距')
        if definition.get('interval_minutes')!=60 or definition.get('future_inputs_verified') is not True:problems.append('未来输入和小时输出合同尚未核验')
        if not model['manifest'].get('strict_pit_supported'):problems.append('所选模型未证实严格事前输入资格')
        if operation=='rolling_revision':
            if not model['module'].endswith('update'):problems.append('只有修订模块可以执行日内未来窗口更新')
            if not baseline or baseline['origin']!='inference' or baseline['cutoff_at']>scope['cutoff']:problems.append('真实修订须绑定截止前已发布的同源推理基线，不能替换为事后记录')
    return {'operation':operation,'start':start,'end':end,'native_horizon_hours':horizon if isinstance(horizon,int) and not isinstance(horizon,bool) else None,'points':sum(start<=x['start'] and x['end']<=end for x in grid),'problems':problems,'past_points_preserved':True,'baseline_preserved':True}


def _rolling_clock(c,scope,window,*,commit=False):
    """Recheck a rolling job against the same durable plan clock at commit."""
    if window['operation']!='rolling_revision':return None
    plan=c.execute('SELECT id,source_id,family_id,mode,analysis_json FROM energy_plan WHERE id=?',(scope.get('plan_id'),)).fetchone()
    if not plan or plan['source_id']!=scope['source_id']:
        raise ValueError('未来日内修订须绑定具体方案及其业务时钟，不能仅填写一个旧截止时间')
    if plan['mode']!='strict' or json.loads(plan['analysis_json']).get('intent')!='decision':
        raise ValueError('事后研究方案不能转换为日内执行修订，请保留独立研究用途')
    from .energy_business_clock import can_adjust,guard_adjustment
    binding={'plan_id':plan['id'],'source_id':plan['source_id'],'family_id':plan['family_id']}
    targets=[h['start'] for h in hours(scope['day']) if window['start']<=h['start'] and h['end']<=window['end']]
    result=(guard_adjustment if commit else can_adjust)(c,binding,targets,intent='execution')
    if not result['allowed']:
        raise ValueError(next(p['reason'] for p in result['hours'] if not p['allowed']))
    return result['required_annotation']


def _dispatch_ready():
    from . import energy_runtime
    return getattr(energy_runtime,'BOUND_MODEL_SERVICE_PROTOCOL',None)==PROTOCOL


def inspect(path, body, access=None):
    _access(access)
    _body(body)
    _access(access,source_id=body.get('source_id') if isinstance(body,dict) else None)
    with opened(path) as c:
        if body.get('family')=='original_timesfm3':return _shared_inspect(c,body)
        scope,ctx,s,m,run,baseline=_selection(c,body,require_model=False)
        if not m:return {'scope':scope,'module':body['module'],'module_name':MODULES[body['module']]['name'],'model':None,'raw_data':{'state':'available','points':len(ctx['points']),'version_state':s['metadata'].get('data_version_state','data_available')},'historical':{'available':False,'points':0,'origin':None,'name':'当前数据版本尚无保存结果'},'inputs':{'ready':False,'can_prepare':False,'reason':'当前来源未登记该任务模型和输入，不从父来源或其他模型复制'},'inference':{'eligible':False,'dispatch_supported':_dispatch_ready(),'can_execute':False,'reasons':['当前数据版本缺明确模型与输入合同']},'next_steps':['先核对本版本原值和质量','登记与本版本值一致的输入适配及模型合同，核验后才能准备输入','保留父版本已有结果独立查看，不复制成新版本预测']}
        artifact=_artifact(c,s,m);prep=_input_assets(s,m);snapshots=_snapshot_rows(c,scope,m,baseline);window=_window(body,scope,m,baseline)
        selected=[r for r in snapshots if window['start']<=r['start_at'] and r['end_at']<=window['end']]
        reasons=[]
        if not artifact['ready']:reasons.append(artifact['reason'])
        if not prep['can_prepare']:reasons.append(prep['reason'])
        if MODULES[m['module']]['dependencies'] and not baseline:reasons.append('固定结果缺明确日前基线')
        dependency=MODULES[m['module']]['dependencies'][0] if MODULES[m['module']]['dependencies'] else None
        if m['manifest'].get('output',{}).get('addback_baseline')!=dependency:reasons.append('模型声明的基线依赖与当前任务合同不一致')
        if scope['mode']=='strict' and not m['manifest'].get('strict_pit_supported'):reasons.append('所选模型尚无严格可得时点证明')
        try:_validate_snapshots(m,selected,scope['cutoff'],scope['mode'],c=c);input_ready=True
        except ValueError as exc:input_ready=False;input_problem=str(exc)
        if not input_ready:reasons.append(input_problem)
        if window['operation']!='reconstruction' and len(selected)!=window['points']:reasons.append('真实未来窗口输入不完整，未支持小时保持原日前基线')
        reasons+=window['problems']
        try:_rolling_clock(c,scope,window)
        except ValueError as exc:reasons.append(str(exc))
        if not scope.get('bundle_id'):reasons.append('发起执行前须先固定结果范围；读取和准备输入仍可用，不把任务绑定到动态最新结果')
        saved=c.execute('SELECT count(*) FROM energy_prediction WHERE run_id=?',(run['id'],)).fetchone()[0] if run else 0
        same_model=bool(run and run['model_id']==m['id'])
        eligible=not reasons
        return {'scope':scope,'module':m['module'],'module_name':MODULES[m['module']]['name'],'family':'registered_supervised',
            'model':{'id':m['id'],'name':m['name'],'registered_state':m['status'],'feature_count':len(m['manifest'].get('feature_names',[])),'contract_hash':digest(m['manifest'])},
            'baseline':{'id':baseline['id'],'origin':baseline['origin'],'cutoff':baseline['cutoff_at']} if baseline else None,
            'historical':{'available':bool(same_model and saved),'run_id':run['id'] if same_model else None,'model_id':run['model_id'] if same_model else None,'points':saved if same_model else 0,'other_model_saved_points':saved if run and not same_model else 0,'origin':run['origin'] if same_model else None,'name':'当前所选模型缺此日保存结果，固定范围另有原模型结果' if run and not same_model else '原保存结果' if run and run['origin']=='recorded' else '已保存真实推理' if run else '无保存结果'},
            'artifact':artifact,'inputs':{'ready':input_ready,'prepared_points':len(selected),'can_prepare':prep['can_prepare'] and scope['mode']=='reconstruction' and (not dependency or bool(baseline)),'reason':'缺少固定日前基线，不能重建此修订输入' if dependency and not baseline else prep['reason'] if scope['mode']=='reconstruction' else '严格输入须有真实发布时间，不能由原再分析资料生成','original_frozen_snapshot':False},
            'window':window,'inference':{'eligible':eligible,'dispatch_supported':_dispatch_ready(),'can_execute':eligible and _dispatch_ready(),'reasons':reasons+([] if _dispatch_ready() else ['当前主执行器尚未接固定版本委托，未调用旧的最新模型执行路径'])}}


def _shared_registry(s, token=None):
    data,root=_source_assets(s)
    if not data['ready']:raise ValueError(data['reason'])
    p=(root/RECOVERY).resolve()
    if not p.is_relative_to(root) or not p.is_file() or p.stat().st_size>256*1024:raise ValueError('当前来源没有已交接的共享模型任务登记资料')
    raw=p.read_bytes()
    try:registry=json.loads(raw)
    except ValueError:raise ValueError('共享模型任务登记内容损坏，不能按已核验资产读取') from None
    if registry.get('source_sha256')!=s['content_hash'] or registry.get('model_family')!='original_timesfm3' or type(registry.get('shared_model_instances')) is not int or registry['shared_model_instances']!=1 or registry.get('checkpoint_reference')!='google/timesfm-3.0-pytorch':raise ValueError('共享模型登记与当前来源或已选主体合同不一致')
    tasks=registry.get('tasks')
    if not isinstance(tasks,list) or len(tasks)!=4 or any(not isinstance(t,dict) or not isinstance(t.get('module_id'),str) for t in tasks) or {t['module_id'] for t in tasks}!=set(MODULES):raise ValueError('共享主体的四任务登记不完整')
    if any(not isinstance(t.get('feature_names'),list) or not t['feature_names'] or not all(isinstance(x,str) for x in t['feature_names']) or type(t.get('native_horizon_hours')) is not int or t['native_horizon_hours']<=0 for t in tasks):raise ValueError('共享任务的真实输入或时距合同不完整')
    version=digest(registry)
    if token and token!=version:raise ValueError('共享模型资产版本已变化，不能改用另一版本解释原结果')
    recorded=registry.get('recorded_predictions',{})
    rel=Path(recorded.get('path','')).resolve()
    if not rel.is_relative_to(root):raise ValueError('共享模型保存结果超出当前授权资产目录')
    checked_file(root,rel.relative_to(root),recorded.get('sha256'))
    return registry,version,rel


def _shared_checkpoint(s,reg):
    spec=reg.get('local_checkpoint')
    if not isinstance(spec,dict) or not spec.get('path') or not spec.get('sha256'):
        return {'state':'not_registered','reason':'现有登记未提供可核对的本地checkpoint路径与哈希；不表示其他未授权服务器位置都没有资产'}
    root=Path(s['metadata']['asset_root']).resolve()
    try:
        checked_file(root,spec['path'],spec['sha256'])
        report=json.loads((root/'unified_model_recovery/recovery_receipt.json').read_text(encoding='utf-8'))
    except (ValueError,OSError):return {'state':'unverified','reason':'已声明的checkpoint文件或恢复回执尚未通过实际校验'}
    verified=reg.get('local_checkpoint_verified') is True and report.get('actual_new_inference_succeeded') is True and report.get('checkpoint_sha256')==spec['sha256']
    return {'state':'verified' if verified else 'unverified','reason':'本地文件与恢复调用回执匹配；产品SDK调度与许可仍需分别接入' if verified else '文件存在不等于四任务真实调用已通过，恢复回执仍待核对'}


def catalog(path,source_id,*,page=0,query='',access=None):
    _access(access,source_id=source_id)
    if not isinstance(query,str) or len(query)>120:raise ValueError('搜索内容过长')
    with opened(path) as c:
        s=source(c,source_id)
        rows=[dict(r) for r in c.execute('SELECT id,name,module,status FROM energy_model WHERE source_id=? ORDER BY rowid DESC',(source_id,)) if query.casefold() in r['name'].casefold()]
        total=len(rows);page=min(max(0,int(page)),max(0,(total-1)//5));family=None
        try:
            reg,version,_=_shared_registry(s)
            family={'family':'original_timesfm3','name':'原TimesFM共享主体 · 四任务','model_instances':1,'asset_version':version,'tasks':[{'module':t['module_id'],'name':t['label'],'feature_count':len(t['feature_names']),'native_horizon_hours':t['native_horizon_hours'],'recorded_rows':t['recorded_coverage']['rows']} for t in reg['tasks']],'recorded_rows':reg['recorded_predictions']['rows'],'new_inference_ready':False,'checkpoint':_shared_checkpoint(s,reg),'license_guard':'原调用有非商业、非生产用途守卫；本服务未代为批准许可','reason':'已交接SDK、输入和原结果；共享SDK调用及许可尚未接当前原生监督模型执行器'}
        except (ValueError,KeyError,OSError,json.JSONDecodeError):
            family={'family':'original_timesfm3','name':'原TimesFM共享主体 · 四任务','new_inference_ready':False,'reason':'当前来源未提供可核对的共享主体资产登记；不据此推断其他服务器资产全部缺失'}
        return {'models':rows[page*5:page*5+5],'page':page,'page_size':5,'total':total,'shared_family':family,'training':False,'rsi':False}


def _shared_inspect(c,body):
    if body.get('model_id') or body.get('run_id'):raise ValueError('共享模型资产不能绑定为监督变体的模型或运行')
    scope,ctx,s,_,_,_=_selection(c,body,require_model=False)
    if s['metadata'].get('source_mode')=='research_derived' or s['metadata'].get('input_rebuild_required') is True:
        return {'scope':scope,'module':body['module'],'family':'original_timesfm3','model':None,'raw_data':{'state':'available','points':len(ctx['points'])},'historical':{'available':False,'points':0,'origin':None},'inputs':{'ready':False,'can_prepare':False,'reason':'派生来源尚未适配共享模型输入，不从父版本复制探索输入或保存结果'},'inference':{'eligible':False,'can_execute':False,'dispatch_supported':False,'reasons':['本数据版本未登记共享主体输入和结果','许可与原SDK调用仍需分别核验']},'license_guard_preserved':True}
    reg,version,file=_shared_registry(s,body.get('asset_version'))
    task=next((t for t in reg['tasks'] if t['module_id']==body['module']),None)
    if not task:raise ValueError('共享模型未登记此任务')
    starts={p['start'] for p in ctx['points']};recorded_count=0
    with file.open(encoding='utf-8',newline='') as stream:
        for r in csv.DictReader(stream):
            if r.get('module')==task['original_module'] and instant(r.get('timestamp_utc')) in starts:recorded_count+=1
    checkpoint=_shared_checkpoint(s,reg)
    reasons=([] if checkpoint['state']=='verified' else [checkpoint['reason']])+['共享SDK任务尚未接当前原生监督模型执行器，不能借另一模型替代','原调用许可守卫尚未完成产品接入，不自动放行非生产许可']
    if task.get('strict_pit_verified') is not True:reasons.append('原天气及特征缺严格发布时点，不作为事前已知')
    return {'scope':scope,'module':body['module'],'family':'original_timesfm3','asset_version':version,'model':{'id':None,'name':'同一TimesFM主体 · '+task['label'],'feature_count':len(task['feature_names'])},'historical':{'available':bool(recorded_count),'points':recorded_count,'all_saved_points':task['recorded_coverage']['rows'],'origin':'recorded_asset','name':'原共享模型保存结果，尚未登记为当前运行'},'checkpoint':checkpoint,'inputs':{'ready':False,'can_prepare':False,'reason':'原50点探索输入已交接，不冒充任意目标日的执行输入'},'window':{'native_horizon_hours':task['native_horizon_hours'],'past_points_preserved':True,'baseline_preserved':True},'inference':{'eligible':False,'can_execute':False,'dispatch_supported':False,'reasons':reasons},'license_guard_preserved':True,'shared_model_instances':1}


def read_results(path,body,access=None):
    _access(access)
    _body(body)
    measure=body.get('measure','adopted')
    if measure not in ('adopted','correction') or measure=='correction' and not body.get('module','').endswith('update'):raise ValueError('原始修正量仅适用于日内修订任务')
    _access(access,source_id=body.get('source_id') if isinstance(body,dict) else None)
    with opened(path) as c:
        if body.get('family')=='original_timesfm3':return _shared_results(c,body)
        scope,ctx,selected_source,model,run,baseline=_selection(c,body,require_model=False)
        if not model:return {'scope':scope,'state':'missing','points':[],'origin':None,'new_inference':False,'reason':'数据已存在；当前版本未登记此任务模型或结果，不复制父版本预测'}
        if run and model['id']!=run['model_id']:raise ValueError('该保存结果属于另一模型版本，不能按所选新模型解释')
        points=[]
        if run and scope['mode']=='strict':
            from .energy_prediction_qualification import qualified_run
            if not qualified_run(c,run,scope['cutoff']):
                return {'scope':scope,'points':[],'state':'blocked','reason':'此运行的生成时间或逐项输入晚于决策截止，未作为当时已知结果提供','origin':run['origin']}
            if run['origin']!='inference' or run['cutoff_at']>scope['cutoff'] or not model['manifest'].get('strict_pit_supported'):
                return {'scope':scope,'points':[],'state':'blocked','reason':'此运行没有严格事前结果资格，不借用事后保存值','origin':run['origin']}
            inputs=json.loads(run['input_json']);ids=inputs.get('snapshots',[])
            snapshots=[]
            for oid in ids:
                snapshot=c.execute('SELECT * FROM energy_feature_snapshot WHERE id=?',(oid,)).fetchone()
                if not snapshot:raise ValueError('该运行的原输入快照缺项，不能替换成最新输入')
                snapshots.append(dict(snapshot))
            _validate_snapshots(model,snapshots,run['cutoff_at'],'strict',c=c)
        raw={p['start']:p for p in ctx['points']}
        for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=? ORDER BY start_at',(run['id'],)) if run else []:
            if scope.get('selected_start') and r['start_at']!=scope['selected_start']:continue
            actual=_actual(raw[r['start_at']],body['module'],measure,r['baseline_value'],selected_source['metadata'])
            points.append({'start':r['start_at'],'end':r['end_at'],'value':r['correction'] if measure=='correction' else r['predicted'],'adopted_value':r['predicted'],'raw_prediction':r['raw_prediction'],'baseline':r['baseline_value'],'correction':r['correction'],'lower':r['lower_value'],'upper':r['upper_value'],'actual':actual,'actual_visible':raw[r['start_at']]['actual_visible'],'unit':MODULES[body['module']]['unit']})
            if model['manifest'].get('joint_protocol'):
                from .energy_joint_views import interval
                points[-1]['display_interval']=interval(c,run,r['start_at'],measure)
        return {'scope':scope,'measure':body.get('measure','adopted'),'state':'available' if points else 'missing','origin':run['origin'] if run else None,'run_id':run['id'] if run else None,'model_id':model['id'],'points':points,'new_inference':False,'reason':'读取固定保存结果；没有重新调用模型' if points else '此固定范围没有保存结果'}


def _actual(point,module,measure,baseline=None,metadata=None):
    if not point['actual_visible']:return None
    from .energy_observations import observation_values
    v=observation_values(metadata,point['values'])['values'] if metadata is not None else point.get('observation_values',{})
    pv=v.get('solar_actual_mw');target=max(0,pv) if pv is not None else None
    if module.startswith('pv_'):return target-baseline if measure=='correction' and target is not None and baseline is not None else target if measure!='correction' else None
    if module=='price_day':return v.get('dam_lmp')
    if measure=='correction':return v.get('rt_minus_da_lmp')
    return v.get('rt_lmp')


def _shared_results(c,body):
    if body.get('model_id') or body.get('run_id'):raise ValueError('共享模型原资产不能改名为当前监督变体的模型或运行')
    scope,ctx,s,_,_,baseline=_selection(c,body,require_model=False)
    if not body.get('asset_version'):raise ValueError('请先核对并固定共享模型资产版本')
    reg,version,file=_shared_registry(s,body['asset_version']);task=next(t for t in reg['tasks'] if t['module_id']==body['module'])
    if scope['mode']=='strict':return {'scope':scope,'points':[],'state':'blocked','reason':'共享原结果缺严格时点证明，不作为事前预测','origin':'recorded_asset'}
    measure=body.get('measure') or ('correction' if body['module']=='price_update' and not body.get('baseline_id') else 'adopted')
    if measure not in ('adopted','correction'):raise ValueError('请选择采用值或原始修正量')
    if body['module']=='pv_update' and body.get('baseline_id'):raise ValueError('共享功率修订保留原K10基线，不替换为当前监督变体基线')
    raw={p['start']:p for p in ctx['points']};points=[]
    base={r['start_at']:r['predicted'] for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?',(baseline['id'],))} if body.get('baseline_id') and baseline else {}
    with file.open(encoding='utf-8',newline='') as stream:
        reader=csv.DictReader(stream)
        if not {'module','timestamp_utc','prediction','raw_target_prediction','correction_baseline','q10_raw','q50_raw','q90_raw'}.issubset(reader.fieldnames or []):raise ValueError('共享保存结果的字段与已登记原合同不同')
        for r in reader:
            if r['module']!=task['original_module']:continue
            start=instant(r['timestamp_utc'])
            if start not in raw or scope.get('selected_start') and start!=scope['selected_start']:continue
            def number(k):return finite(float(r[k])) if r.get(k) and r[k].lower() not in ('nan','none') else None
            predicted=number('prediction');correction=number('raw_target_prediction');oldbase=number('correction_baseline')
            if body['module']=='price_update':
                value=finite(base[start]+correction) if start in base and correction is not None else None
            else:value=predicted
            derived=body['module']=='price_update' and start in base
            raw_quantiles={'q10':number('q10_raw'),'q50':number('q50_raw'),'q90':number('q90_raw')}
            if all(x is not None for x in raw_quantiles.values()) and not raw_quantiles['q10']<=raw_quantiles['q50']<=raw_quantiles['q90']:raise ValueError('共享保存的原始分位次序无效，不能展示为有效区间')
            adopted_quantiles={k:finite(v+base[start]) if v is not None else None for k,v in raw_quantiles.items()} if derived else None
            from .energy_intervals import shared_interval
            interval=shared_interval(body['module'],raw_quantiles,baseline=oldbase if body['module']=='pv_update' else base.get(start) if body['module']=='price_update' else None,measure=measure)
            points.append({'start':start,'end':raw[start]['end'],'value':correction if measure=='correction' else value,'value_origin':'derived_reference' if derived and measure=='adopted' else 'recorded_asset','adopted_value':value,'adopted_origin':'derived_reference' if derived else 'recorded_asset' if value is not None else 'missing','raw_prediction':correction,'baseline':oldbase if body['module']=='pv_update' else base.get(start) if body['module']=='price_update' else None,'correction':correction if body['module'].endswith('update') else None,'raw_quantiles':raw_quantiles,'adopted_quantiles':adopted_quantiles,'quantile_note':'原目标分位与加回分位分别保留；加回仅为固定基线的研究派生，不作校准置信保证','actual':_actual(raw[start],body['module'],measure,oldbase,s['metadata']),'actual_visible':raw[start]['actual_visible'],'unit':MODULES[body['module']]['unit']})
            points[-1]['display_interval']=interval
    from .energy_intervals import matched_interval_metrics
    interval_metrics=matched_interval_metrics(points)
    combined=body['module']=='price_update' and bool(base)
    return {'interval_metrics':interval_metrics,'scope':scope,'asset_version':version,'measure':measure,'state':'available' if points else 'missing','origin':'derived_reference' if combined else 'recorded_asset','raw_origin':'recorded_asset','adopted_origin':'derived_reference' if combined else 'recorded_asset' if body['module']!='price_update' else 'missing','family':'original_timesfm3','points':points,'new_inference':False,'baseline_id':baseline['id'] if combined else None,'adopted_source':'当前固定日前模型基线加回原共享模型价差，属于明确的组合研究参考，不是原TimesFM完整实时价保存结果' if combined else '原共享模型保存目标','baseline_note':'功率修订采用原K10保存基线；价格修订未明确绑定日前模型时只展示原始价差，不替换为实际日前价','plan_binding_available':False,'reason':'原结果读取或显式组合研究计算；未执行新推理，未冒充已登记运行'}


def compare(path,body,access=None):
    _access(access);_body(body,{'measure'})
    if body.get('family')=='original_timesfm3':raise ValueError('共享模型原基线与当前监督变体不同，请先登记明确的同目标比较合同')
    measure=body.get('measure','adopted')
    if measure not in ('adopted','correction'):raise ValueError('请选择采用值或原始修正量目标')
    if measure=='correction' and not body.get('module','').endswith('update'):raise ValueError('日前任务没有原始日内修正量目标')
    _access(access,source_id=body.get('source_id') if isinstance(body,dict) else None)
    with opened(path) as c:
        scope,ctx,selected_source,model,run,baseline=_selection(c,{k:v for k,v in body.items() if k!='measure'},require_model=False)
        if not model or not run:return {'scope':scope,'state':'missing','count':0,'model_mae':None,'baseline_mae':None,'change':None,'points':[],'reason':'数据已存在，当前版本缺模型运行及共同样本，不从父来源复制比较结果'}
        if run['model_id']!=model['id']:raise ValueError('比较必须使用保存运行自己的模型版本')
        if scope['mode']=='strict':
            checked=read_results(path,{k:v for k,v in body.items() if k!='measure'},access)
            if checked['state']=='blocked':return {'scope':scope,'state':'blocked','count':0,'points':[],'reason':checked['reason']}
        lookup={p['start']:p for p in ctx['points']};points=[]
        for row in c.execute('SELECT * FROM energy_prediction WHERE run_id=? ORDER BY start_at',(run['id'],)):
            if scope.get('selected_start') and row['start_at']!=scope['selected_start']:continue
            actual=_actual(lookup[row['start_at']],body['module'],measure,row['baseline_value'],selected_source['metadata'])
            predicted=row['correction'] if measure=='correction' else row['predicted'];base=0.0 if measure=='correction' and baseline else row['baseline_value']
            if actual is None or predicted is None:continue
            points.append({'start':row['start_at'],'end':row['end_at'],'model':predicted,'baseline':base,'actual':actual,'model_error':predicted-actual,'baseline_error':base-actual if base is not None else None})
        common=[p for p in points if p['baseline'] is not None]
        relevant=common if baseline else points
        m=statistics.mean(abs(p['model_error']) for p in relevant) if relevant else None;b=statistics.mean(abs(p['baseline_error']) for p in common) if common else None
        return {'scope':scope,'state':'available' if relevant else 'missing','target':{'name':('功率残差' if body['module']=='pv_update' else '实时减日前价差') if measure=='correction' else '同一实际功率' if body['module'].startswith('pv') else '实际日前价' if body['module']=='price_day' else '同一实际实时价','unit':MODULES[body['module']]['unit']},'count':len(relevant),'model_mae':m,'baseline_mae':b,'change':m-b if m is not None and b is not None else None,'points':relevant,'reason':'同一目标、同一可见实绩与共同小时比较；误差变化不等于收益'}


def read_inputs(path,body,access=None):
    _access(access)
    _body(body)
    if body.get('family')=='original_timesfm3':
        report=inspect(path,body,access)
        return {'scope':report['scope'],'state':'metadata_only','kind':'原探索输入合同','feature_count':report['model']['feature_count'],'snapshots':[],'original_frozen_snapshot':False,'reason':'原50点探索输入不代表当前目标日的执行输入；SDK入口与历史数据保留，不虚构任意日期输入'}
    _access(access,source_id=body.get('source_id') if isinstance(body,dict) else None)
    with opened(path) as c:
        scope,_,s,model,run,baseline=_selection(c,body,require_model=False)
        if not model:return {'scope':scope,'state':'missing','kind':'unprepared','snapshots':[],'original_frozen_snapshot':False,'reason':'原数据可查看，当前版本还没有经过核验的模型输入；不得沿用父来源缓存'}
        used_ids=json.loads(run['input_json']).get('snapshots',[]) if run else []
        if run and scope['mode']=='strict':
            from .energy_prediction_qualification import qualified_run
            if not qualified_run(c,run,scope['cutoff']):
                return {'scope':scope,'model_id':model['id'],'run_id':run['id'],'state':'blocked','kind':'unqualified_run_inputs','snapshots':[],'withheld_points':len(used_ids),'original_frozen_snapshot':False,'reason':'该运行未通过本次决策截止，未向当前研判提供其输入；原件留存在原运行中'}
        snapshots=[];kind='reconstructed_inputs'
        if used_ids:
            if model['id']!=run['model_id']:raise ValueError('原执行输入属于保存运行自身的模型版本')
            for oid in used_ids:
                r=c.execute('SELECT * FROM energy_feature_snapshot WHERE id=?',(oid,)).fetchone()
                if not r:raise ValueError('保存运行的输入快照缺项，不能使用最新快照补齐')
                snapshots.append(dict(r))
            kind='executed_inputs' if run['origin']=='inference' else 'original_saved_inputs' if all(json.loads(r['provenance_json']).get('original_frozen_snapshot') is True for r in snapshots) else 'reconstructed_inputs'
        else:snapshots=_snapshot_rows(c,scope,model,baseline)
        if scope.get('selected_start'):snapshots=[r for r in snapshots if r['start_at']==scope['selected_start']]
        withheld=0;visible=[]
        for r in snapshots:
            availability=json.loads(r['availability_json']);provenance=json.loads(r['provenance_json'])
            known=provenance.get('publication_verified') is True and availability and all(t and instant(t)<=scope['cutoff'] for t in availability)
            if scope['mode']=='reconstruction' and r['end_at']>scope['cutoff'] and not known:withheld+=1
            else:visible.append(r)
        snapshots=visible
        fields={x['key']:x for x in s['metadata']['fields']};items=[];dictionary={}
        if model['manifest'].get('feature_dictionary'):
            ref=model['manifest']['feature_dictionary'];dictionary=json.loads(checked_file(Path(s['metadata']['asset_root']),ref['path'],ref['sha256']).read_text(encoding='utf-8'))['features']
        from .energy_views import feature_name
        for r in snapshots:
            provenance=json.loads(r['provenance_json'])
            if provenance.get('model_id')!=model['id'] or provenance.get('baseline_run_id')!=(run['baseline_id'] if used_ids and run else baseline['id'] if baseline else None):raise ValueError('输入快照与模型或基线引用不一致')
            _validate_snapshots(model,[r],run['cutoff_at'] if used_ids and run else scope['cutoff'],scope['mode'],c=c)
            names=json.loads(r['feature_names_json']);values=json.loads(r['values_json'])
            features=[]
            for i,(k,v) in enumerate(zip(names,values)):
                label,base,transform=feature_name(k,s['metadata']['fields']);definition=dictionary.get(k,{})
                features.append({'index':i,'name':definition.get('name',label),'unit':definition.get('unit',fields.get(base,{}).get('unit','无量纲' if transform['kind']=='direct' else '按原特征合同')),'formula':definition.get('formula'),'value':v})
            items.append({'id':r['id'],'start':r['start_at'],'end':r['end_at'],'kind':kind,'feature_count':len(names),'items':features,'original_frozen_snapshot':provenance.get('original_frozen_snapshot') is True,'publication_verified':provenance.get('publication_verified') is True})
        return {'scope':scope,'model_id':model['id'],'run_id':run['id'] if run else None,'state':'available' if items else 'blocked' if withheld else 'missing','kind':kind,'snapshots':items,'withheld_points':withheld,'original_frozen_snapshot':bool(items and all(i['original_frozen_snapshot'] for i in items)),'reason':'所选输入含当前观察截止后尚未证实可得的观测，未向本次研判提供这些值' if withheld and not items else '本次实际调用输入' if kind=='executed_inputs' else '原保存输入快照' if kind=='original_saved_inputs' else '按固定模型重建的输入；原冻结快照未保存，不冒充当时已知'}


def prepare(path,body,actor,key,access=None):
    actor=require_actor(actor);_access(access,actor,True)
    request={'action':'model_service_prepare','body':body}
    _access(access,actor,True,source_id=body.get('source_id') if isinstance(body,dict) else None)
    with opened(path) as c:
        prior=command_result(c,key,actor,request)
        if prior:return prior
        scope,_,s,model,_,baseline=_selection(c,body)
        if body.get('family')=='original_timesfm3':raise ValueError('共享SDK输入尚未适配任意当前日期，不调用监督模型工序代替')
        readiness=_input_assets(s,model)
        if not readiness['can_prepare']:raise ValueError(readiness['reason'])
    from .energy_snapshots import prepare_inputs
    result=prepare_inputs(path,scope['source_id'],model['module'],scope['day'],scope['cutoff'],actor,model_id=model['id'],baseline_id=baseline['id'] if baseline else None,mode=scope['mode'])
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,request)
        if prior:return prior
        _selection(c,body)
        answer={'receipt_id':ident('model_prepare'),'kind':'input_preparation','scope':scope,'state':'prepared','result':result,'new_inference':False,'message':'输入已按固定模型与基线追加保存；没有调用预测模型或更新权重'}
        action(c,actor,'model_service_inputs_prepared',answer['receipt_id'],{'scope':scope,'model_id':model['id'],'baseline_id':baseline['id'] if baseline else None,'snapshot_ids':result['snapshot_ids']})
        remember(c,key,actor,request,answer);return answer


def validate_delegate(path,delegate,*,access=None):
    """Revalidate an exact contract; this function never selects latest models."""
    _access(access)
    if not isinstance(delegate,dict) or set(delegate)!={'protocol','request','selection','snapshots','model_contract_hash','source_hash','window'} or delegate['protocol']!=PROTOCOL:raise ValueError('固定执行委托结构或协议版本不正确')
    request=delegate['request']
    _body(request)
    _access(access,source_id=request['source_id'])
    if not isinstance(request.get('bundle_id'),str) or not request['bundle_id'] or not isinstance(request.get('model_id'),str) or not request['model_id']:raise ValueError('固定执行委托须明确结果范围与模型版本，不能依赖动态最新引用')
    if not isinstance(delegate['snapshots'],list) or not delegate['snapshots'] or len(delegate['snapshots'])>24:raise ValueError('固定执行委托须明确当前窗口的输入快照')
    if request.get('family','registered_supervised')!='registered_supervised':raise ValueError('共享模型SDK调用尚未接入此原生监督执行器，不能借另一变体代替')
    with opened(path) as c:
        scope,ctx,s,model,_,baseline=_selection(c,request)
        selection={'model_id':model['id'],'baseline_id':baseline['id'] if baseline else None,'bundle_id':scope.get('bundle_id')}
        if selection!=delegate['selection'] or digest(model['manifest'])!=delegate['model_contract_hash'] or s['content_hash']!=delegate['source_hash']:raise ValueError('执行委托的模型、基线、来源或固定结果已失配')
        source_ok,_=_source_assets(s)
        if not source_ok['ready']:raise ValueError(source_ok['reason'])
        artifact=_artifact(c,s,model)
        if not artifact['ready']:raise ValueError(artifact['reason'])
        window=_window(request,scope,model,baseline)
        if window!=delegate['window'] or window['problems']:raise ValueError('所请求未来窗口没有完整核验合同；未替换日前基线或过去预测')
        _rolling_clock(c,scope,window)
        snapshots=[];seen=set()
        for oid in delegate['snapshots']:
            if not isinstance(oid,str) or oid in seen:raise ValueError('委托输入快照重复或无效')
            seen.add(oid);r=c.execute('SELECT * FROM energy_feature_snapshot WHERE id=?',(oid,)).fetchone()
            if not r:raise ValueError('固定执行输入不存在，不能改用最新输入')
            r=dict(r);provenance=json.loads(r['provenance_json'])
            if r['cutoff_at']!=scope['cutoff'] or r['mode']!=scope['mode'] or provenance.get('baseline_run_id')!=(baseline['id'] if baseline else None) or not(window['start']<=r['start_at'] and r['end_at']<=window['end']):raise ValueError('固定输入的截止、基线或执行窗口不一致')
            snapshots.append(r)
        snapshots.sort(key=lambda r:r['start_at'])
        if window['operation']!='reconstruction' and len(snapshots)!=window['points']:raise ValueError('未来窗口缺完整输入；未支持小时保持原基线')
        matrix=_validate_snapshots(model,snapshots,scope['cutoff'],scope['mode'],c=c)
        if scope['mode']=='strict' and not model['manifest'].get('strict_pit_supported'):raise ValueError('模型严格时点资格尚未核验')
        return {'scope':scope,'source':s,'model':model,'baseline':baseline,'snapshots':snapshots,'matrix':matrix,'window':window}


def request_execution(path,body,actor,key,access=None):
    actor=require_actor(actor);access=_access(access,actor,True)
    request={'action':'model_service_execute','body':body}
    _access(access,actor,True,source_id=body.get('source_id') if isinstance(body,dict) else None)
    with opened(path) as c:
        prior=command_result(c,key,actor,request)
        if prior:return prior
    report=inspect(path,body,access)
    with opened(path) as c:
        scope,_,s,model,_,baseline=_selection(c,body,require_model=False)
        if body.get('family')=='original_timesfm3':model=None;baseline=None
        snapshots=_snapshot_rows(c,scope,model,baseline) if model else []
    window=report.get('window',{})
    ids=[r['id'] for r in snapshots if window.get('start','')<=r['start_at'] and r['end_at']<=window.get('end','')]
    fixed_request={**body,'model_id':model['id'] if model else None,'baseline_id':baseline['id'] if baseline else None}
    if scope.get('bundle_id'):fixed_request['bundle_id']=scope['bundle_id']
    delegate={'protocol':PROTOCOL,'request':fixed_request,'selection':{'model_id':model['id'] if model else None,'baseline_id':baseline['id'] if baseline else None,'bundle_id':scope.get('bundle_id')},'snapshots':ids,'model_contract_hash':digest(model['manifest']) if model else None,'source_hash':s['content_hash'],'window':window}
    ready=report['inference']['can_execute']
    if ready:validate_delegate(path,delegate,access=access)
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,request)
        if prior:return prior
        # A worker without the explicit protocol adapter must never see a pending
        # job it might interpret as an unbound latest-model request.
        receipt=ident('model_execution');job=None
        if ready:
            job=ident('job');t=now();payload={'kind':'bound_model_inference','delegate':delegate}
            c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'pending',NULL,NULL,0,NULL)",(job,t,t,actor,'model-service:'+key,encoded(payload)))
            c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(job,t,'pending','固定模型、基线与输入委托已保存，等待实际执行'))
        answer={'receipt_id':receipt,'kind':'model_execution_request','scope':scope,'state':'pending' if ready else 'blocked','job_id':job,'executed':False,'delegation':delegate,'checks':report['inference'],'message':'固定版本任务已提交；提交不等于模型执行成功' if ready else '未执行新推理；已保存具体资格缺项与固定委托，历史结果保持可读'}
        action(c,actor,'model_service_requested' if ready else 'model_service_blocked',receipt,{'scope':scope,'job_id':job,'model_id':delegate['selection']['model_id'],'reasons':report['inference']['reasons'],'executed':False})
        remember(c,key,actor,request,answer);return answer


def get_receipt(path,receipt_id,actor,access=None):
    _access(access,actor)
    with opened(path) as c:
        row=c.execute("SELECT * FROM energy_request WHERE json_extract(result_json,'$.receipt_id')=?",(receipt_id,)).fetchone()
        if not row or row['actor']!=actor:raise PermissionError('此模型服务回执不属于当前登录身份')
        result=json.loads(row['result_json']);_access(access,actor,source_id=result.get('scope',{}).get('source_id'));jid=result.get('job_id')
        if jid:
            job=c.execute('SELECT * FROM energy_job WHERE id=?',(jid,)).fetchone()
            if not job or job['actor']!=actor:raise PermissionError('实际任务与回执身份不一致')
            result={**result,'state':job['state'],'attempt':job['attempt'],'message':job['error'] or {'pending':'等待实际执行','running':'正在检查固定输入与原权重','succeeded':'真实模型结果已保存','failed':'模型任务未完成'}.get(job['state'],'任务未完成'),'executed':job['state']=='succeeded','result':json.loads(job['result_json']) if job['result_json'] else None,'events':[dict(r) for r in c.execute('SELECT at,state,message FROM energy_job_event WHERE job_id=? ORDER BY id',(jid,))]}
        return result


def execution_results(path,receipt_id,actor,*,selected_start=None,access=None):
    """Read a completed task's exact result even after newer global runs exist."""
    access=_access(access,actor);receipt=get_receipt(path,receipt_id,actor,access)
    if receipt.get('state')!='succeeded' or not receipt.get('result',{}).get('run_id'):
        return {'scope':receipt['scope'],'state':receipt['state'],'points':[],'reason':'此请求尚未产生成功保存的模型结果；不读取另一任务补齐'}
    scope=receipt['scope'];rid=receipt['result']['run_id'];selection=receipt['delegation']['selection']
    with opened(path) as c:
        run=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone()
        if not run or (run['source_id'],run['day'],run['mode'],run['cutoff_at'],run['model_id'],run['baseline_id'])!=(scope['source_id'],scope['day'],scope['mode'],scope['cutoff'],selection['model_id'],selection['baseline_id']):raise ValueError('实际运行与任务固定委托不同，不能展示为本次成功结果')
        from .energy_views import context
        raw=context(c,scope['source_id'],scope['day'],scope['cutoff'],scope['mode']);lookup={p['start']:p for p in raw['points']}
        if selected_start is not None:
            if not isinstance(selected_start,str):raise ValueError('请选择完整目标时段')
            selected_start=instant(selected_start)
            if selected_start not in lookup:raise ValueError('目标时段不属于此任务原日期')
        points=[]
        for row in c.execute('SELECT * FROM energy_prediction WHERE run_id=? ORDER BY start_at',(rid,)):
            if selected_start and row['start_at']!=selected_start:continue
            p=lookup.get(row['start_at'])
            if not p:raise ValueError('实际输出没有对应原始来源区间')
            points.append({'start':row['start_at'],'end':row['end_at'],'value':row['predicted'],'raw_prediction':row['raw_prediction'],'baseline':row['baseline_value'],'correction':row['correction'],'actual':_actual(p,run['module'],'adopted',row['baseline_value'],source(c,scope['source_id'])['metadata']),'actual_visible':p['actual_visible'],'unit':MODULES[run['module']]['unit']})
        return {'scope':scope,'run_id':rid,'model_id':run['model_id'],'baseline_id':run['baseline_id'],'state':'available','origin':run['origin'],'points':points,'new_inference':False,'reason':'读取此任务已经保存的精确运行，不重选新模型或全局最新结果'}


def retry(path,receipt_id,actor,key,access=None):
    """Reuse a failed fixed contract; do not accept replacement model parameters."""
    actor=require_actor(actor);access=_access(access,actor,True);prior=get_receipt(path,receipt_id,actor,access)
    if not prior.get('job_id') or prior['state']!='failed':raise ValueError('只有明确失败的实际固定任务可以恢复；未提交的阻断项请先补齐资格')
    return request_execution(path,prior['delegation']['request'],actor,key,access)


def run_bound_job(path,job,lease):
    """Worker adapter, called only after its normal exclusive lease is acquired.

    Host integration: set energy_runtime.BOUND_MODEL_SERVICE_PROTOCOL=PROTOCOL;
    dispatch payload kind bound_model_inference here before the old model branch.
    """
    jid=job['id'] if isinstance(job,dict) else job
    with opened(path) as c:
        current=c.execute('SELECT * FROM energy_job WHERE id=?',(jid,)).fetchone()
        if not current or current['state']!='running' or current['lease_until']!=lease:return True
        actor=current['actor'];payload=json.loads(current['payload_json'])
        if payload.get('kind')!='bound_model_inference':raise ValueError('任务不是固定模型委托，不能由此处理器执行')
    try:
        from .energy_runtime import task_access,native_predict
        access=task_access(actor);checked=validate_delegate(path,payload['delegate'],access=access)
        m=checked['model'];baseline=checked['baseline'];snapshots=checked['snapshots'];scope=checked['scope']
        result=native_predict(m,checked['source']['metadata']['asset_root'],checked['matrix'])
        if len(result)!=len(snapshots):raise ValueError('原生调用返回数量与固定输入不同，未保存成功')
        result=[finite(x) for x in result]
        task_access(actor)
        with opened(path,write=True) as c:
            owner=c.execute('SELECT state,lease_until FROM energy_job WHERE id=?',(jid,)).fetchone()
            if owner['state']!='running' or owner['lease_until']!=lease:return True
            prior=c.execute('SELECT id FROM energy_run WHERE request_key=?',(jid,)).fetchone()
            rid=prior['id'] if prior else ident('run')
            if not prior:
                clock_annotation=_rolling_clock(c,scope,checked['window'],commit=True)
                inp={'snapshots':[s['id'] for s in snapshots],'source_id':scope['source_id'],'model_id':m['id'],'baseline_id':baseline['id'] if baseline else None,'delegation':payload['delegate'],'protocol':PROTOCOL}
                if clock_annotation:inp['business_clock']=clock_annotation
                warnings=['本次为事后重建复算；原输入缺发布时间，不证明观察截止前已经可得'] if checked['window']['operation']=='reconstruction' else []
                c.execute('INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(rid,now(),scope['source_id'],m['id'],m['module'],scope['day'],scope['cutoff'],scope['mode'],'inference',baseline['id'] if baseline else None,digest(inp),encoded(inp),encoded(warnings),jid))
                base={r['start_at']:r['predicted'] for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?',(baseline['id'],))} if baseline else {}
                for snap,value in zip(snapshots,result):
                    b=base.get(snap['start_at'])
                    if baseline and b is None:raise ValueError('所绑定日前基线缺对应小时，不能换其他基线加回')
                    adopted=value+b if b is not None else value
                    if m['module'].startswith('pv_'):adopted=max(0,adopted)
                    adopted=finite(adopted)
                    c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',(rid,snap['start_at'],snap['end_at'],value,b,value if baseline else None,adopted,None,None))
            c.execute("UPDATE energy_job SET state='succeeded',updated_at=?,result_json=?,error=NULL,lease_until=NULL WHERE id=?",(now(),encoded({'run_id':rid,'model_id':m['id'],'baseline_id':baseline['id'] if baseline else None,'points':len(snapshots),'new_inference':True,'window':checked['window']}),jid))
            c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(jid,now(),'succeeded','固定原生模型已返回并追加保存；原基线与过去已发点未覆盖'))
            action(c,actor,'bound_model_executed',rid,{'job_id':jid,'model_id':m['id'],'baseline_id':baseline['id'] if baseline else None,'points':len(snapshots),'weight_updates':False})
    except Exception as exc:
        safe=str(exc) if isinstance(exc,(ValueError,PermissionError)) else '固定模型调用未完成，请核对原权重、环境或输入；已有结果保持不变'
        with opened(path,write=True) as c:
            changed=c.execute("UPDATE energy_job SET state='failed',updated_at=?,error=?,lease_until=NULL WHERE id=? AND state='running' AND lease_until=?",(now(),safe,jid,lease)).rowcount
            if changed:c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(jid,now(),'failed',safe))
    return True
