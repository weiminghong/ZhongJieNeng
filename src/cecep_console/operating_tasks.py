"""Bounded operating-agent workflows with durable JSON steps and current permissions."""
from dataclasses import asdict
import json,os,time
from typing import Literal,TypedDict
from pydantic import Field
from .operating_types import Typed
from .operating_settlement import Calculate,calculate,reconcile
from . import operating_store as ledger,operating_workflow as workflow
from .knowledge_core import Access
from .storage import digest,encoded
from .serving import now

class TaskSpec(Typed):
    profile_id:str
    task_type:Literal['readiness_scan','calculate_and_reconcile']
    period_start:str
    period_end:str
    calculation:Calculate|None=None
    bill_id:str|None=None
    input_id:str|None=None
    forecast_rule_id:str|None=None


def access_now(snapshot):
    captured=Access(**{k:tuple(v) if isinstance(v,list) else v for k,v in snapshot.items()})
    policy=os.environ.get('CECEP_KNOWLEDGE_ACCESS_JSON','')
    if captured.principal.startswith('local:'):
        from .auth import access
        current=access(captured.principal)
    elif not policy:
        if captured.principal!='intranet':raise PermissionError('原身份授权已变化，请重新核验任务访问权限')
        current=Access()
    else:
        entries=json.loads(policy);values=next((v for v in entries.values() if v.get('principal')==captured.principal),None)
        if not values:raise PermissionError('原身份已不在服务器授权清单中')
        current=Access(principal=values['principal'],visibilities=tuple(values.get('visibilities',['public'])),scopes=tuple(values.get('scopes',[])),environments=tuple(values.get('environments',['research'])),roles=tuple(values.get('roles',['reader'])),verified=bool(values.get('verified',False)))
    scopes=current.scopes if '*' in captured.scopes else captured.scopes if '*' in current.scopes else tuple(set(current.scopes)&set(captured.scopes))
    return Access(principal=current.principal,visibilities=tuple(set(current.visibilities)&set(captured.visibilities)),scopes=scopes,environments=tuple(set(current.environments)&set(captured.environments)),roles=tuple(set(current.roles)&set(captured.roles)),verified=False)


def create(store,spec,access,actor,reason,key,parent_id=None):
    ledger.permission(access,'editor',ledger.profile_root(store,spec.profile_id));profile=ledger.get(store,spec.profile_id,access,'profile')
    from datetime import date
    date.fromisoformat(spec.period_start);date.fromisoformat(spec.period_end)
    if spec.period_end<spec.period_start:raise ValueError('任务期间结束不能早于开始')
    if spec.calculation and (spec.calculation.profile_id!=spec.profile_id or spec.calculation.period_start.isoformat()!=spec.period_start or spec.calculation.period_end.isoformat()!=spec.period_end):raise ValueError('任务与核算的画像及期间必须完全一致')
    if spec.task_type=='calculate_and_reconcile' and spec.calculation is None:raise ValueError('核算对账任务须明确选择输入和分项适用情况')
    if spec.forecast_rule_id and not spec.input_id:raise ValueError('报送规格须与模型输入同时绑定；仅按模型技术规格推理时可不选政策规则')
    if spec.bill_id:ledger.get(store,spec.bill_id,access,'bill',spec.profile_id)
    fingerprint=digest(dict(spec=spec.model_dump(mode='json'),parent=parent_id,actor=actor,reason=reason,principal=access.principal))
    store.db.execute('BEGIN IMMEDIATE')
    try:
        prev=store.db.execute('SELECT * FROM op_request WHERE request_key=?',(key,)).fetchone()
        if prev:
            if prev['request_hash']!=fingerprint:raise ValueError('提交标记已用于另一任务')
            result=json.loads(prev['response_json']);ledger.get(store,result['id'],access);store.db.rollback();return result
        parent=ledger.get(store,parent_id,access,'workflow_task') if parent_id else None
        root_id=(parent['payload'].get('root_id') or parent['record_id']) if parent else None
        payload=dict(name=('本期资料盘点' if spec.task_type=='readiness_scan' else '分项核算与账单对照')+' · '+spec.period_start,period_start=spec.period_start,period_end=spec.period_end,request=spec.model_dump(mode='json'),principal=asdict(access),root_id=root_id,budget_seconds=300,contract='operating-agent-v1',agent_mode='deterministic_tools_only')
        oid=ledger.add(store,'workflow_task',payload,spec.profile_id,profile['source_kind'],access,actor,reason,state='queued')
        result=dict(id=oid,name=payload['name'],state='queued');store.db.execute('INSERT INTO op_request VALUES(?,?,?,?,?)',(key,fingerprint,access.principal,encoded(result),now()));store.db.commit()
    except Exception:store.db.rollback();raise
    return result


def execute(store,oid):
    from langgraph.graph import StateGraph,START,END
    task=ledger.raw(store,oid)
    if task['state']!='queued':raise ValueError('仅排队任务可开始执行')
    p=task['payload'];spec=TaskSpec.model_validate(p['request']);actor=task['actor'];reason=task['reason'];outputs={};started=time.monotonic()
    try:
        access=access_now(p['principal']);ledger.permission(access,'editor',ledger.profile_root(store,spec.profile_id));ledger.get(store,spec.profile_id,access,'profile')
    except PermissionError as e:
        with store.db:ledger.event(store,oid,'waiting_permission',Access(),actor,reason,error=str(e))
        return
    root=oid
    class State(TypedDict):outputs:dict
    def step(name,fn):
        def run(state):
            nonlocal outputs,access
            current=ledger.raw(store,oid)
            if current['state']=='cancel_requested':raise InterruptedError('任务已按请求停止，已保存对象保留')
            if time.monotonic()-started>p['budget_seconds']:raise TimeoutError('任务达到执行预算，已保存步骤保留')
            # Every step checks current server authorization; no token or elevated identity is persisted.
            current_access=access_now(p['principal']);ledger.permission(current_access,'editor',ledger.profile_root(store,spec.profile_id));access=current_access
            previous=next((e['detail'].get('step_output') for e in reversed(current['history']) if e['detail'].get('step')==name and e['detail'].get('step_status')=='completed'),None)
            with store.db:ledger.event(store,oid,'running',access,actor,reason,step=name,step_status='running',summary='正在读取授权范围内的保存资料')
            out=previous if previous is not None else fn(state.get('outputs',{}))
            outputs.update({k:v for k,v in out.items() if k!='_step_state'})
            for field in ['forecast_id','calculation_id','reconciliation_id']:
                if out.get(field):
                    with store.db:store.db.execute('INSERT OR IGNORE INTO op_link VALUES(?,?,?)',(oid,out[field],'task_result'))
            with store.db:ledger.event(store,oid,'running',access,actor,reason,step=name,step_status=out.get('_step_state','completed'),summary=out.get('summary','步骤结果已保存'),step_output=out,outputs=dict(outputs))
            return dict(outputs=dict(outputs))
        return run
    def inspect(out):
        r=workflow.readiness(store,spec.profile_id,access,spec.period_start,spec.period_end)
        return dict(readiness=r,summary='资料目录核对完成；'+r['overall'])
    def predict(out):
        if not spec.input_id:return dict(summary='本任务未请求模型调用，不生成或借用预测数值',_step_state='skipped')
        result=workflow.infer(store,spec.input_id,spec.forecast_rule_id,access,actor,reason,root+':infer')
        return dict(forecast_id=result['id'],summary='已使用现有权重实际推理并保存，未训练或改主版本')
    def compute(out):
        if spec.task_type=='readiness_scan':return dict(summary='资料盘点不执行核算，不生成金额',_step_state='skipped')
        result=calculate(store,spec.calculation,access,actor,reason,root+':calculate');c=ledger.get(store,result['id'],access)['payload']
        return dict(calculation_id=result['id'],needs_data=not c['complete'],summary='已保存分项结果与待补清单；'+('完整暂算形成，仍待官方对照' if c['complete'] else '输入或规则仍有缺口，完整金额不可用'))
    def match(out):
        if spec.task_type=='readiness_scan':return dict(summary='资料盘点不执行账单对账',_step_state='skipped')
        if out.get('needs_data'):return dict(summary='未执行账单核对：完整核算条件未满足',needs_data=True,_step_state='waiting')
        if not spec.bill_id:return dict(summary='未执行账单核对：尚未选择独立官方账单',needs_data=True,_step_state='waiting')
        result=reconcile(store,out['calculation_id'],spec.bill_id,access,actor,reason,root+':reconcile');r=ledger.get(store,result['id'],access)['payload']
        return dict(reconciliation_id=result['id'],needs_data=not r['matched'],summary='已保存实际账单逐项对照；'+('金额匹配，归档条件另行检查' if r['matched'] else '存在差异或缺项待处理'))
    def report(out):
        lines=['业务期间：'+spec.period_start+'至'+spec.period_end,'本报告只记录实际工具步骤，不自动审批、提交交易、关账、训练或自迭代。']
        for s in out['readiness']['stages']:
            lines.append(s['name']+'：'+('资料目录可继续核验' if s['ready'] else '待补或待核'))
            lines.extend(s['missing'])
        policy=out['readiness'].get('policy',{})
        for d in policy.get('documents',[]):
            lines.append('已有官方材料：'+d['name']+'；'+'；'.join(d['missing'] or ['已发布原文，规则适用性另行核验']))
        for c in policy.get('coverage',[]):
            lines.append(c['stage']+'规则：'+c['name']+'；'+('有唯一适用规则，须绑定业务输入' if c['usable'] else '；'.join(c['missing'])))
        for m in policy.get('materials',[]):
            lines.append('资料：'+m['name']+'；'+m['status']+'；所需：'+m['requirement'])
        for field,label in [('forecast_id','保存预测'),('calculation_id','分项核算'),('reconciliation_id','账单对账')]:
            if out.get(field):lines.append(label+'：'+ledger.get(store,out[field],access)['name'])
        return dict(report_text='\n\n'.join(lines),summary='实际步骤与待补事项已形成证据报告')
    graph=StateGraph(State);nodes=[('检查经营画像与输入',inspect),('按请求调用现有模型',predict),('形成分项核算与缺口',compute),('核对独立官方账单',match),('保存业务证据报告',report)]
    for name,fn in nodes:graph.add_node(name,step(name,fn))
    graph.add_edge(START,nodes[0][0])
    for a,b in zip(nodes,nodes[1:]):graph.add_edge(a[0],b[0])
    graph.add_edge(nodes[-1][0],END)
    try:
        with store.db:ledger.event(store,oid,'running',access,actor,reason,summary='有界业务任务开始')
        graph.compile().invoke(dict(outputs={}),config=dict(recursion_limit=15))
        with store.db:ledger.event(store,oid,'waiting_data' if outputs.get('needs_data') else 'completed',access,actor,reason,outputs=outputs,summary='已保存待补报告，业务仍待补齐' if outputs.get('needs_data') else '所请求的工具任务已完成；不代表正式交易已执行')
    except InterruptedError as e:
        with store.db:ledger.event(store,oid,'cancelled',access,actor,reason,error=str(e),outputs=outputs)
    except (ValueError,PermissionError,TimeoutError) as e:
        with store.db:ledger.event(store,oid,'waiting_permission' if isinstance(e,PermissionError) else 'failed',access,actor,reason,error=str(e),outputs=outputs)
    except Exception:
        with store.db:ledger.event(store,oid,'failed',access,actor,reason,error='工具执行失败，已保存步骤保留；请由维护人员核对执行日志。',outputs=outputs)
        raise
