"""Reanalyse the exact adopted plan, retaining old text and archive snapshots."""
import json
from .energy_contracts import instant
from .energy_store import opened,ident,now,encoded,digest,action,command_result,remember
from .energy_workflow import plan_detail,require_plan_context,reason,candidate_summary,experience_choices
from .energy_context import bundle_context


def reassess(path,pid,body,actor,key,access,*,job_id=None,lease=None):
    from .knowledge_core import require_role
    require_role(access,'editor')
    if access.principal!=actor:raise PermissionError('重新研判身份与当前授权不一致')
    from .energy_agent import start,execute
    payload={'operation':'reassess_plan','plan_id':pid,'body':body}
    why=reason(body.get('reason'))
    with opened(path) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        p=plan_detail(c,pid);require_plan_context(p,body)
        if p['archive']:
            raise ValueError('已归档版本只读，不能追加新的分析版本；请在归档前完成当前采用值研判')
        selected=instant(body['selected_start']) if body.get('selected_start') else None
        if selected and selected not in {x['start'] for x in p['points']}:
            raise ValueError('所选研判时段不属于当前固定方案')
        if c.execute('SELECT max(version) FROM energy_plan WHERE family_id=?',(p['family_id'],)).fetchone()[0]!=p['version']:
            raise ValueError('此方案已有新版本，请明确选择当前版本重新研判')
        original_digest=digest(p['points'])
        from .energy_plan_business import current as business_current
        business_state=business_current(c,pid);business=business_state['draft'];calculation=business_state['expected_calculation']
        calculation_hash=calculation.get('input_hash') if calculation else None
        if body.get('_calculation_hash')!=calculation_hash:raise ValueError('费用或研究核算假设在排队期间变化，请按当前版本重新研判')
        business_hash=business['content_hash'] if business else None
        if job_id and '_business_hash' not in body and business:raise ValueError('原任务未绑定后来加入的业务草案，请重新提交研判')
        if '_business_hash' in body and body['_business_hash']!=business_hash:raise ValueError('业务资料在排队期间变化，请按当前草案重新研判')
        ctx=bundle_context(c,p['bundle_id']);ctx['purpose']=p['purpose']
    scope={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')}
    modified=selected or next((x['start'] for x in p['points'] if x.get('manual')),p['points'][0]['start'])
    scope.update(bundle_id=p['bundle_id'],purpose=p['purpose'],plan_id=pid,selected_start=modified,skill='plan_reassessment',question=why)
    rid=start(path,scope,actor,'reassess:'+digest([actor,key]),access)
    result=execute(path,rid,access)
    if result['status'] not in ('succeeded','tools_only'):
        raise ValueError('本版本重新研判尚未完成，原方案保持不变，已执行核查记录保留')
    if business and not any(x.get('business_hash')==business_hash for x in result['evidence']):raise ValueError('研判未实际读取所选合同与申报草案，不能标为已核对')
    analysis={**result['analysis'],'agent':result['agent'],'manual_revision':False,
              'reference_digest':original_digest,'analysis_parent_plan_id':pid,
              'intent':p['analysis'].get('intent','retrospective' if p['mode']=='reconstruction' else 'decision'),
              'risk_snapshot':p['analysis'].get('risk_snapshot'),
              'risk_scope':'原模型风险，人工采用值通过当前方案工具独立读取'}
    if business:analysis['business_hash']=business_hash
    if calculation:
        if not any(x.get('calculation_id')==calculation['id'] for x in result['evidence']):raise ValueError('研判未实际读取所选核算回执，不能标为已核对')
        analysis['calculation_input_hash']=calculation_hash
    for annotation in ('counterfactual','adjustment_kind','clock_revision','clock_event_id','anchor_plan_id','original_bundle_id','business_time','adjustment_cutoff','publication_evidence_created','decision_eligible','simulation_basis','simulated_adoption','missing_items','rolling_reference'):
        if annotation in p['analysis']:analysis[annotation]=p['analysis'][annotation]
    from .energy_plan_risk import evaluate as evaluate_plan_risk, facts as plan_risk_facts
    analysis['adopted_risk']=evaluate_plan_risk(p['points'],purpose=p['purpose'],cutoff=p['cutoff_at'],
        intent=analysis['intent'],parent=p['analysis'].get('adopted_risk'),analysis_current=True)
    if p.get('simulation'):
        from .energy_simulation_risk import report
        ctx['analysis_reference_digest']=original_digest
        analysis['adopted_risk']=report(ctx,p['purpose'],previous=p['analysis'].get('adopted_risk'),points=p['points'])
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        if job_id:
            owner=c.execute('SELECT state,lease_until FROM energy_job WHERE id=?',(job_id,)).fetchone()
            if not owner or owner['state']!='running' or owner['lease_until']!=lease:raise ValueError('任务执行租期已变化，未写入新的分析版本')
        current=plan_detail(c,pid)
        if current['archive']:
            raise ValueError('此版本在研判期间已归档，新文字未写入归档；已完成的核查记录保留')
        latest=c.execute('SELECT max(version) FROM energy_plan WHERE family_id=?',(p['family_id'],)).fetchone()[0]
        latest_calculation=business_current(c,pid)['expected_calculation']
        if (latest_calculation or {}).get('input_hash')!=calculation_hash:raise ValueError('核算假设在研判期间变化，新结果未贴到另一版费用条件')
        if latest!=p['version'] or digest(current['points'])!=original_digest:
            raise ValueError('原方案已有后续版本，研判结果未贴到其他版本；请核对原任务记录')
        oid=ident('plan')
        # Keep the facts actually read by the analysis, including an input risk
        # that this successful reassessment resolves. Current risks are separate.
        facts={f['id']:{**f,**({'use':'研判输入时的风险记录；当前触发或解除状态以本版本风险核对为准。'} if f.get('kind')=='adopted_risk' else {})} for f in result['evidence']}
        facts.update({f['id']:f for f in plan_risk_facts(analysis['adopted_risk'])})
        facts=list(facts.values())
        c.execute('INSERT INTO energy_plan VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(oid,p['family_id'],p['version']+1,now(),actor,p['source_id'],p['bundle_id'],p['day'],p['cutoff_at'],p['mode'],p['purpose'],p['coverage_start'],p['coverage_end'],encoded(p['runs']),pid,why,encoded(analysis),encoded(p['points']),encoded(facts),encoded(candidate_summary(p['points']))))
        from .energy_plan_business import inherit
        inherit(c,pid,oid,actor,expected=business_hash)
        for use in experience_choices(c,ctx):
            c.execute('INSERT INTO energy_experience_use VALUES(?,?,?,?)',(oid,use['experience_id'],use['decision'],use['reason']))
        action(c,actor,'plan_reassessed',oid,{'parent':pid,'agent_run_id':rid,'adopted_values_unchanged':True})
        answer={'plan_id':oid,'agent_run_id':rid,'message':'当前采用值已重新核查并另存分析版本，原文字与归档保持不变'}
        remember(c,key,actor,payload,answer);return answer


def enqueue(path,pid,body,actor,key):
    if set(body)-{'source_id','day','cutoff','mode','reason','selected_start','expected_simulation_revision'}:raise ValueError('重新研判只接受固定方案范围、所选时段和理由')
    reason(body.get('reason'))
    payload={'kind':'plan_reassessment','plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        p=plan_detail(c,pid);require_plan_context(p,body)
        if p['archive']:
            raise ValueError('已归档版本只读，不能提交重新研判任务')
        if body.get('selected_start') and instant(body['selected_start']) not in {x['start'] for x in p['points']}:
            raise ValueError('所选研判时段不属于当前固定方案')
        prior=c.execute('SELECT * FROM energy_job WHERE request_key=?',(key,)).fetchone()
        if prior:
            saved=json.loads(prior['payload_json']);saved['body'].pop('_business_hash',None)
            saved['body'].pop('_calculation_hash',None)
            if prior['actor']!=actor or saved!=payload:raise ValueError('此任务标记已用于其他内容')
            return {'job_id':prior['id'],'state':prior['state']}
        oid=ident('job');stamp=now()
        from .energy_plan_business import current as business_current
        business_state=business_current(c,pid);business=business_state['draft'];calculation=business_state['expected_calculation']
        if business:payload['body']={**body,'_business_hash':business['content_hash']}
        if calculation:payload['body']={**payload['body'],'_calculation_hash':calculation.get('input_hash')}
        c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'pending',NULL,NULL,0,NULL)",(oid,stamp,stamp,actor,key,encoded(payload)))
        c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(oid,stamp,'pending','已固定人工版本，等待重新核查采用值与依据'))
        return {'job_id':oid,'state':'pending'}
