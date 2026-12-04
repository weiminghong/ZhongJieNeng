"""Project-book business orchestration over the existing verified model tools.

Prediction values stay in the frozen model service. Agent text cannot select a
different source, model, baseline, input window, or human confirmation action.
"""
from .energy_contracts import MODULES,instant
from .energy_store import opened,digest,action
from .knowledge_core import require_role

PREDICTION_SKILL='prediction_execution'
PREDICTION_TOOLS=('inspect_prediction','prepare_prediction_inputs','execute_prediction','read_prediction_receipt')


def validate_prediction(path,request,actor,access,scope=None):
    from . import energy_model_services as models
    models._access(access,actor,True)
    models._body(request)
    if request.get('family','registered_supervised')!='registered_supervised':
        raise ValueError('当前业务委托只接已登记监督模型合同，不用另一模型代替共享模型资产')
    if not request.get('bundle_id') or not request.get('model_id'):
        raise ValueError('预测业务须绑定当前保存轮次和具体模型版本')
    with opened(path) as c:
        fixed,ctx,_,model,_,baseline=models._selection(c,request)
    if not model:raise ValueError('当前预测业务缺对应模型版本')
    if scope:
        for key in ('source_id','day','mode','context_key','bundle_id','plan_id'):
            if (fixed.get(key) or '')!=(scope.get(key) or ''):
                raise ValueError('模型工具委托与当前业务范围不一致')
        if instant(fixed['cutoff'])!=instant(scope['cutoff']) or scope['purpose']!=MODULES[request['module']]['stage']:
            raise ValueError('模型工具委托的截止或业务阶段不一致')
    return fixed,ctx,model,baseline


def enqueue_prediction(path,body,actor,key,access):
    from . import energy_agent
    fixed,ctx,model,baseline=validate_prediction(path,body,actor,access)
    request={**body,'cutoff':fixed['cutoff'],'model_id':model['id']}
    if baseline:request['baseline_id']=baseline['id']
    selected=body.get('selected_start') or body.get('window_start') or ctx['points'][0]['start']
    scope={**fixed,'purpose':MODULES[body['module']]['stage'],'selected_start':instant(selected),
           'prediction_request':request,'skill':PREDICTION_SKILL,
           'question':'按当前业务委托核验'+MODULES[body['module']]['name']+'的固定输入与模型，调用专业预测工具并保留实际执行回执。'}
    queued=energy_agent.enqueue(path,scope,actor,key,access)
    return {**queued,'scope':fixed,'module':body['module'],'message':'预测业务已接收，正在核对输入、模型资格并组织专业工具调用；提交不代表预测完成。'}


def prediction_tool(tools,name):
    """Only an explicitly authorised prediction business can reach write tools."""
    from .energy_prediction_skill import NativeInvocation
    invocation=getattr(tools,'_native_prediction',None)
    if isinstance(invocation,NativeInvocation):
        return invocation.tool(tools,name)
    from . import energy_model_services as models
    request=tools.scope.get('prediction_request')
    if not isinstance(request,dict):raise PermissionError('本轮仅有分析权限，没有预测执行委托')
    from .energy_runtime import task_access
    tools.access=task_access(tools.access.principal,'editor')
    validate_prediction(tools.path,request,tools.access.principal,tools.access,tools.scope)
    rid=getattr(tools,'execution_key',None)
    if not rid:raise PermissionError('预测工具缺受控业务任务关联')
    if name=='inspect_prediction':
        report=models.inspect(tools.path,request,tools.access)
        return [tools.fact('prediction-qualification','当前专业模型执行条件',
            text='；'.join(report['inference']['reasons']) if not report['inference']['can_execute'] else '当前固定模型、输入和窗口通过执行前核验；仍须读取实际执行回执。',
            kind='model_qualification',can_execute=report['inference']['can_execute'],module=request['module'])]
    if name=='prepare_prediction_inputs':
        report=models.inspect(tools.path,request,tools.access)
        if report['inputs'].get('ready'):
            return [tools.fact('prepared-inputs','当前固定输入已就绪',text='沿用对应模型与基线的输入快照，不重复生成。',kind='model_input')]
        if not report['inputs'].get('can_prepare'):
            return [tools.fact('input-gap','当前输入准备缺项',text=report['inputs'].get('reason','缺经过核验的输入资料'),kind='gap')]
        try:r=models.prepare(tools.path,request,tools.access.principal,'agent-input:'+rid,tools.access)
        except ValueError as exc:return [tools.fact('input-gap','当前输入准备缺项',text=str(exc),kind='gap')]
        return [tools.fact('prepared-inputs','当前固定输入准备结果',r['result'].get('count'), '点',r['message'],kind='model_input')]
    if name=='execute_prediction':
        report=models.inspect(tools.path,request,tools.access)
        prepared=prediction_tool(tools,'prepare_prediction_inputs') if not report['inputs'].get('ready') else []
        tools.access=task_access(tools.access.principal,'editor')
        r=models.request_execution(tools.path,request,tools.access.principal,'agent-model:'+rid,tools.access)
        tools.prediction_receipt_id=r['receipt_id']
        return prepared+[tools.fact('prediction-execution','专业模型执行委托',text=r['message']+'；'+('；'.join(r['checks']['reasons']) if r['state']=='blocked' else '等待同一固定委托的实际运行结果。'),
            kind='model_execution',model_receipt_id=r['receipt_id'],execution_state=r['state'],executed=False,module=request['module'],
            weight_registration_missing=any(x.get('name')=='冻结权重登记' and x.get('state')=='blocked' for x in report.get('artifact',{}).get('checks',[])))]
    receipt_id=getattr(tools,'prediction_receipt_id',None)
    if not receipt_id:return [tools.fact('receipt-gap','尚未取得本次执行回执',text='先提交本轮受控模型委托，不能改读其他运行。',kind='gap')]
    r=models.get_receipt(tools.path,receipt_id,tools.access.principal,tools.access)
    return [tools.fact('prediction-receipt','当前专业模型执行状态',text=r['message'],kind='model_execution_receipt',
        model_receipt_id=receipt_id,execution_state=r['state'],executed=bool(r.get('executed')),module=request['module'],
        weight_registration_missing=any('没有可调用的冻结权重登记' in reason for reason in r.get('checks',{}).get('reasons',[])))]


def prediction_result(path,rid,actor,access):
    from . import energy_agent,energy_model_services as models
    r=energy_agent.get_result(path,rid,actor,access)
    if r['skill']!=PREDICTION_SKILL:raise ValueError('所选记录不是预测业务委托')
    result=r.get('result') or {}
    receipts=[f['model_receipt_id'] for f in result.get('evidence',[]) if f.get('kind')=='model_execution' and f.get('model_receipt_id')]
    receipt=models.get_receipt(path,receipts[-1],actor,access) if receipts else None
    post=None
    if receipt and receipt.get('job_id'):
        import json
        with opened(path) as c:
            linked=c.execute("SELECT detail FROM energy_action WHERE kind='prediction_analysis_linked' AND object_id=? AND actor=? ORDER BY id DESC LIMIT 1",(receipt['job_id'],actor)).fetchone()
        if linked:post=energy_agent.get_result(path,json.loads(linked['detail'])['agent_run_id'],actor,access)
    analysis=(post.get('result') or {}).get('analysis') if post else None
    return {'agent_run_id':rid,'state':r['status'],'scope':r['scope'],'analysis':analysis or result.get('analysis'),
            'result_analysis_state':post['status'] if post else None,'result_analysis_scope':post['scope'] if post else None,
            'model_receipt':receipt,'message':r.get('problem') or ('专业工具执行回执已关联到当前业务。' if receipt else '正在核查当前固定模型与输入条件。')}


def after_model_job(path,job_id):
    """Analyse exact completed outputs; never replace the model or its baseline."""
    import json
    from . import energy_agent
    from .energy_context import bundle_context
    from .energy_runtime import task_access
    from .energy_store import ident,now,encoded
    with opened(path) as c:
        job=c.execute('SELECT * FROM energy_job WHERE id=?',(job_id,)).fetchone()
        if not job or job['state']!='succeeded':return None
        payload=json.loads(job['payload_json']);result=json.loads(job['result_json'] or '{}')
        if payload.get('kind')!='bound_model_inference' or not result.get('run_id'):return None
        request=payload['delegate']['request'];run=c.execute('SELECT * FROM energy_run WHERE id=?',(result['run_id'],)).fetchone()
        if not run or run['origin']!='inference' or run['source_id']!=request['source_id'] or run['module']!=request['module']:
            raise ValueError('完成记录与本次专业预测任务不一致')
        target_starts=[r[0] for r in c.execute('SELECT start_at FROM energy_prediction WHERE run_id=? ORDER BY start_at',(run['id'],))]
        if not target_starts:raise ValueError('完成的模型任务没有实际输出时段')
        selected=instant(request['selected_start']) if request.get('selected_start') else None
        selected=selected if selected in target_starts else target_starts[0]
        old=c.execute('SELECT * FROM energy_bundle WHERE id=?',(request['bundle_id'],)).fetchone()
        if not old:raise ValueError('原预测业务的固定范围不存在')
        refs={r['module']:r['run_id'] for r in c.execute('SELECT * FROM energy_bundle_module WHERE bundle_id=?',(old['id'],))}
    module=run['module'];refs[module]=run['id']
    # A new DA model cannot inherit a correction that belongs to an older DA run.
    if module in ('pv_day','price_day'):refs['pv_update' if module=='pv_day' else 'price_update']=None
    purpose=MODULES[module]['stage'];fingerprint=digest(['prediction-result-analysis',run['id']])
    with opened(path,write=True) as c:
        prior=c.execute('SELECT id FROM energy_bundle WHERE request_hash=?',(fingerprint,)).fetchone()
        bid=prior['id'] if prior else ident('bundle')
        if not prior:
            c.execute('INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)',(bid,now(),job['actor'],run['source_id'],run['day'],old['cutoff_at'],run['mode'],purpose,fingerprint))
            for m in MODULES:c.execute('INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)',(bid,m,refs.get(m),'succeeded' if refs.get(m) else 'missing','本次执行完成后的固定结果；原基线和过去记录保留'))
        ctx=bundle_context(c,bid)
    body={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key','bundle_id')}
    body.update(purpose=purpose,skill=purpose,selected_start=selected,
                question='核对本次已完成专业预测的真实输出、原输入、基线修订与量价风险。只解释通过原信息截止核验的结果，不补造可得时点。')
    q=energy_agent.enqueue(path,body,job['actor'],'prediction-result:'+run['id'],task_access(job['actor'],'reader'))
    with opened(path,write=True) as c:
        if not c.execute("SELECT 1 FROM energy_action WHERE kind='prediction_analysis_linked' AND object_id=?",(job_id,)).fetchone():
            action(c,job['actor'],'prediction_analysis_linked',job_id,{'agent_run_id':q['agent_run_id'],'run_id':run['id'],'bundle_id':bid})
    return q


def model_result_analysis(path,receipt_id,actor,access):
    import json
    from . import energy_model_services as models,energy_agent
    receipt=models.get_receipt(path,receipt_id,actor,access)
    with opened(path) as c:
        row=c.execute("SELECT detail FROM energy_action WHERE kind='prediction_analysis_linked' AND object_id=? AND actor=? ORDER BY id DESC LIMIT 1",(receipt.get('job_id'),actor)).fetchone()
    if not row:return {'state':'not_requested','message':'数值执行回执保持可查，此任务尚未取得结果研判。'}
    r=energy_agent.get_result(path,json.loads(row['detail'])['agent_run_id'],actor,access)
    return {'state':r['status'],'scope':r['scope'],'analysis':(r.get('result') or {}).get('analysis'),
            'message':r.get('problem') or '正在核对本次真实输出、基线与风险。'}


def enqueue_review(path,review_id,actor,access):
    from . import energy_agent
    from .energy_workflow import plan_detail
    from .energy_context import bundle_context
    require_role(access,'editor')
    if access.principal!=actor:raise PermissionError('复盘研判身份与当前用户不一致')
    with opened(path) as c:
        row=c.execute('SELECT plan_id FROM energy_review WHERE id=?',(review_id,)).fetchone()
        if not row:raise ValueError('复盘不存在')
        p=plan_detail(c,row['plan_id']);ctx=bundle_context(c,p['bundle_id'])
    body={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key','bundle_id')}
    body.update(plan_id=p['id'],review_id=review_id,purpose=p['purpose'],skill='review',selected_start=p['points'][0]['start'],
                question='解释当前固定复盘的同样本预测误差、人工差量及可支持的经验；正式金额缺项仅标对应分项，不代替用户确认经验。')
    key='review-business:'+digest([actor,review_id]);q=energy_agent.enqueue(path,body,actor,key,access)
    with opened(path,write=True) as c:
        if not c.execute("SELECT 1 FROM energy_action WHERE kind='review_agent_linked' AND object_id=? AND actor=?",(review_id,actor)).fetchone():
            action(c,actor,'review_agent_linked',review_id,{'agent_run_id':q['agent_run_id'],'job_id':q['job_id'],'plan_id':p['id']})
    return q


def review_result(path,review_id,actor,access):
    import json
    from . import energy_agent
    require_role(access,'reader')
    if access.principal!=actor or 'internal' not in access.visibilities:raise PermissionError('当前身份无权读取此内部复盘研判')
    with opened(path) as c:
        row=c.execute("SELECT detail FROM energy_action WHERE kind='review_agent_linked' AND object_id=? AND actor=? ORDER BY id DESC LIMIT 1",(review_id,actor)).fetchone()
    if not row:return {'state':'not_requested','message':'此历史复盘尚未留存业务研判，数值复盘保持原样。'}
    r=energy_agent.get_result(path,json.loads(row['detail'])['agent_run_id'],actor,access)
    if r['scope'].get('review_id')!=review_id:raise ValueError('研判与当前复盘快照不一致')
    return {'state':r['status'],'message':r.get('problem'),'analysis':(r.get('result') or {}).get('analysis'),'evidence':(r.get('result') or {}).get('evidence',[])}
