"""Bounded LangGraph workflows with durable, JSON-only tool receipts."""
from dataclasses import asdict
from datetime import date, datetime, timezone
import json
import time
from types import SimpleNamespace
from typing import Literal, TypedDict
from urllib.parse import urlsplit
from uuid import uuid4

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import learning as ml, business_workflow as business, data_flow, task_catalog as tasks
from .learning_api import store_dep
from .storage import Store
from .serving import now
from .storage import instant
from .rag_context import require_source, resolve_analysis_context, search_context_knowledge

router=APIRouter(prefix="/api/v1/agent",tags=["agent-business-tasks"])
STATES=dict(queued="排队中",running="执行中",completed="已完成",waiting_data="等待业务输入",
            waiting_rule="等待规则核验",waiting_evidence="等待知识证据",failed="未完成",cancel_requested="正在取消",
            cancelled="已取消",interrupted="执行中断")
TERMINAL=set(STATES)-{"queued","running","cancel_requested"}
NOTICE="基于已授权知识、现有模型和历史数据的受控任务；不执行正式交易申报，不训练模型，不自动实施模型自迭代。"


class TaskCommand(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action: Literal["create","retry","cancel"]
    source_key: str="market:shandong"
    date: date
    task_type: Literal["knowledge_query","research_workflow"]="knowledge_query"
    task_id: str="pv_day_ahead_reference"
    model_id: str|None=None
    record_id: str|None=None
    rule_bundle_id: str|None=None
    policy_scope: dict[str, str|None]|None=None
    question: str=Field(default="",max_length=4000)
    parameters: business.Parameters|None=None
    energy_assumption_confirmed: bool=False
    usage: str="business"
    research_confirmed: bool=False
    assumption_basis: str=Field(default="",max_length=4000)
    actor: str=Field(min_length=1,max_length=100)
    reason: str=Field(min_length=1,max_length=4000)
    key: str=Field(min_length=1,max_length=100)
    task_ref: str|None=None


def principal(request):
    from .knowledge_core import access_from_request
    return access_from_request(request)


def owned(store,oid,source_key,day,access):
    from .knowledge_core import require_role
    require_role(access,"reader")
    require_source(access,source_key)
    obj=ml.get_object(store,oid,"agent_business_task")
    if obj["payload"]["source_key"]!=source_key or obj["payload"]["date"]!=day:
        raise ValueError("任务不属于当前来源和日期")
    if obj["payload"]["principal"]["principal"]!=access.principal:
        raise PermissionError("不能读取其他身份的任务和证据")
    return obj


def view(store,obj):
    p=obj["payload"];steps=[];outputs={}
    for row in store.db.execute("SELECT state,payload_json,created_at FROM ml_event WHERE subject_id=? ORDER BY rowid",(obj["id"],)):
        detail=json.loads(row["payload_json"])
        if "step" in detail:
            step=dict(name=detail["step"],status=row["state"],status_name=detail.get("step_status_name",STATES.get(row["state"],"处理中")),summary=detail.get("summary",""),created_at=row["created_at"])
            if steps and steps[-1]["name"]==step["name"]:steps[-1]=step
            else:steps.append(step)
        outputs.update(detail.get("outputs",{}))
    detail=obj["detail"]
    if steps and steps[-1]["status_name"]=="执行中" and obj["state"] in TERMINAL:
        steps[-1].update(status=obj["state"],status_name=STATES[obj["state"]],summary=detail.get("error") or "本步骤已停止；已完成证据保留")
    return dict(id=obj["id"],name=("政策知识查询" if p["request"]["task_type"]=="knowledge_query" else "预测与规则业务研判")+" · "+p["date"],
                status=obj["state"],status_name=STATES.get(obj["state"],"待核对"),created_at=obj["created_at"],request=p["request"],
                steps=steps,outputs=outputs,error=detail.get("error",""),notice=NOTICE,planner="LangGraph bounded workflow",agent_mode="deterministic_tools_only")


@router.get("/tasks")
def catalog(source_key: str="market:shandong",trading_date: date|None=None,request: Request=None,store: Store=Depends(store_dep)):
    from .knowledge_core import require_role
    access=principal(request);day=trading_date.isoformat() if trading_date else date.today().isoformat()
    require_role(access,"reader")
    require_source(access,source_key)
    records=[]
    for row in store.db.execute("SELECT object_id FROM ml_object WHERE kind='agent_business_task' AND json_extract(payload_json,'$.source_key')=? AND json_extract(payload_json,'$.date')=? ORDER BY rowid DESC LIMIT 100",(source_key,day)):
        obj=ml.get_object(store,row[0])
        if obj["payload"]["principal"]["principal"]==access.principal:records.append(view(store,obj))
    return dict(records=records,capabilities=dict(executor="LangGraph",worker=ml.state(store,"agent-task-worker")["state"],
                precision_training="reserved_not_connected",rsi="reserved_not_connected",formal_submission=False),notice=NOTICE)


@router.get("/tasks/{oid}")
def detail(oid: str,source_key: str,trading_date: date,request: Request,store: Store=Depends(store_dep)):
    return view(store,owned(store,oid,source_key,trading_date.isoformat(),principal(request)))


@router.post("/task-commands")
def command(b: TaskCommand,request: Request,store: Store=Depends(store_dep)):
    from .knowledge_core import require_role
    access=principal(request);require_role(access,"editor")
    require_source(access,b.source_key)
    if request.headers.get("origin") and urlsplit(request.headers["origin"]).netloc!=request.headers.get("host"):
        raise HTTPException(403,"请从本站任务助手操作")
    if not b.actor.strip() or not b.reason.strip():raise ValueError("请填写操作人和依据")
    if access.principal!="intranet" and ("restricted" in access.visibilities or "production" in access.environments):
        raise ValueError("受限和生产知识可通过专门查询核验；当前异步研究任务不复制高权限身份")
    if b.action=="cancel":
        obj=owned(store,b.task_ref,b.source_key,b.date.isoformat(),access)
        if obj["state"] not in {"queued","running"}:raise ValueError("当前任务阶段不可取消")
        ml.event(store,obj["id"],"cancelled" if obj["state"]=="queued" else "cancel_requested",actor=b.actor,reason=b.reason);store.db.commit()
        return view(store,ml.get_object(store,obj["id"]))
    parent=None;root_id=None
    if b.action=="retry":
        old=owned(store,b.task_ref,b.source_key,b.date.isoformat(),access)
        if old["state"] not in TERMINAL-{"completed"}:raise ValueError("仅失败、待补或中断任务可以创建新尝试")
        payload=dict(old["payload"]);req=payload["request"];parent=old["id"];root_id=payload["root_id"]
    else:
        req=b.model_dump(mode="json",exclude={"action","key","task_ref"})
        if b.parameters is not None:
            req["parameters"]=b.parameters.model_dump(exclude_unset=True)
    if req['task_type']=='research_workflow':
        from .business_safety import require_research
        require_research(req.get('usage'),req.get('research_confirmed'),req.get('assumption_basis'))
        if not req.get('energy_assumption_confirmed'):raise ValueError('请明确确认研究平均功率估算电量假设后提交核算任务')
        if not req.get('parameters'):raise ValueError('请逐项填写研究参数；任务不会自动补齐申报系数或费用')
    key="agent-task-submit:"+ml.digest(b.key)
    fingerprint=ml.digest(dict(request=req,parent=parent,principal=access.principal))
    store.db.execute("BEGIN IMMEDIATE")
    try:
        previous=ml.state(store,key)
        if previous["state"]=="saved":
            if previous["detail"]["fingerprint"]!=fingerprint:raise ValueError("提交标记已绑定另一任务")
            store.db.rollback();return view(store,ml.get_object(store,previous["detail"]["task_id"]))
        oid="agent_task_"+uuid4().hex
        payload=dict(source_key=b.source_key,date=b.date.isoformat(),request=req,principal=asdict(access),
                     environment="research",root_id=root_id or oid,knowledge_cutoff=now(),budget_seconds=300,max_steps=8)
        ml.add_object(store,"agent_business_task",payload,ml.digest(payload),parent,oid)
        ml.event(store,oid,"queued",actor=b.actor,reason=b.reason)
        ml.event(store,key,"saved",fingerprint=fingerprint,task_id=oid);store.db.commit()
    except Exception:store.db.rollback();raise
    return view(store,ml.get_object(store,oid))


class Waiting(Exception):
    def __init__(self,state,message):self.state,self.message=state,message


class State(TypedDict):
    task_id: str
    outputs: dict


def execute(store,oid):
    from langgraph.graph import StateGraph,START,END
    from .knowledge_core import Access
    from .rule_tools import validate_for_scope, rule_detail, business_market
    from . import workbench_context as workspace
    task=ml.get_object(store,oid,"agent_business_task");p=task["payload"];req=p["request"]
    if task["state"] != "queued":
        raise ValueError("仅排队中的任务可开始执行；请刷新或明确创建新尝试")
    access=Access(**{k:tuple(v) if isinstance(v,list) else v for k,v in p["principal"].items()})
    started=time.monotonic();outputs={};keyroot=p["root_id"]
    def step(name,operation):
        def run(state):
            nonlocal access
            if access.principal.startswith('local:'):
                from .auth import access as local_access
                from .knowledge_core import require_role
                access=local_access(access.principal)
                require_role(access,'editor')
            require_source(access,req['source_key'])
            if ml.state(store,oid)["state"]=="cancel_requested":raise Waiting("cancelled","任务已按请求取消；已保存业务对象保留")
            if time.monotonic()-started>p["budget_seconds"]:raise Waiting("failed","任务达到执行时间预算，已完成步骤保留")
            checkpoint="agent-task-step:"+keyroot+":"+name
            previous=ml.state(store,checkpoint)
            if previous["state"]=="completed":
                restored=previous["detail"]["outputs"]
                if restored.get('knowledge'):
                    from dataclasses import replace
                    from .knowledge_core import get_clause
                    permitted=replace(access,environments=tuple(e for e in access.environments if e in {'research','production'}))
                    for hit in [*restored['knowledge'].get('hits',[]),*restored['knowledge'].get('context_clauses',[])]:
                        get_clause(store,hit.get('clause_id',hit.get('id')),permitted,require_published=False)
                outputs.update(restored)
            else:
                ml.event(store,oid,"running",step=name,step_status_name="执行中",summary="正在读取已授权业务证据");store.db.commit()
                outputs.update(state.get("outputs",{}));new=operation(outputs)
                outputs.update(new)
                ml.event(store,checkpoint,"completed",outputs=new)
            ml.event(store,oid,"running",step=name,step_status_name="已完成",summary=outputs.get("summary","步骤结果已保存"),outputs=dict(outputs));store.db.commit()
            return dict(task_id=oid,outputs=dict(outputs))
        return run
    def check_inputs(out):
        if req['task_type']=='research_workflow':
            from .business_safety import require_research
            try:require_research(req.get('usage'),req.get('research_confirmed'),req.get('assumption_basis'))
            except ValueError as e:raise Waiting('waiting_evidence',str(e))
        if req["task_type"]=="research_workflow" and (req["source_key"]!=business.SOURCE or req["task_id"]!=business.PV_TASK):
            raise Waiting("waiting_data","当前研究计算工具只支持已登记的区域光伏日前数据；不会借用其他来源")
        source=workspace.source(store,req["source_key"],req["task_id"])
        scope=dict(req.get('policy_scope') or {})
        if scope.get('knowledge_at') and instant(scope['knowledge_at'])>p['knowledge_cutoff']:
            raise Waiting('waiting_evidence','政策知识截止晚于任务保存时点')
        scope['knowledge_at']=scope.get('knowledge_at') or p['knowledge_cutoff']
        # A user-selected research rule supplies its own declared scope; source geography does not.
        if req['task_type']=='research_workflow' and req.get('rule_bundle_id'):
            selected=rule_detail(store,req['rule_bundle_id'],access)
            scope.setdefault('region',selected['region']);scope.setdefault('market',selected['market'])
        record=ml.get_object(store,req['record_id'],'prediction') if req.get('record_id') else None
        snapshot=dict(source=source,date=req['date'],model_id=req.get('model_id') or (record['payload']['model_id'] if record else None),
                      record_id=req.get('record_id'),metadata=dict(source_hash=record['source_hash'] if record else None))
        context=resolve_analysis_context(store,snapshot,dict(req,policy_scope=scope),access)
        return dict(analysis_context=context,summary="已分别核对数据范围、知识可见时间与明确选择的政策范围")
    def retrieve(out):
        context=out['analysis_context']
        result=search_context_knowledge(store,req["question"] or "电力市场 交易 结算",context,access)
        if req["task_type"]=="research_workflow":
            if not req.get("rule_bundle_id"):raise Waiting("waiting_rule","请选择已测试且审核启用的研究规则")
            try:
                policy=context['policy_scope']
                calculation_scope=business_market(req['source_key'])
                if policy['region']!=calculation_scope['region'] or policy['market']!=calculation_scope['market']:
                    raise ValueError('所选规则范围与研究计算工具的数据适用范围不一致')
                rule=validate_for_scope(store,req["rule_bundle_id"],policy['market'],req["date"],"research",access,region=policy['region'])
            except (ValueError,PermissionError) as e:raise Waiting("waiting_rule",str(e))
            # Rule validation checks its exact evidence; unrelated reference search gaps do not stop calculation.
            return dict(knowledge=result,rule=rule,summary="已核对所选研究规则；通用知识检索结果与规则执行依据分别保存")
        if result.get("status")=="conflict":
            out["knowledge"]=result
            raise Waiting("waiting_evidence","存在尚未解决的知识冲突，请先复核条款关系再继续")
        if not result.get("hits",result.get("citations",[])):
            raise Waiting("waiting_evidence",result.get("notice","当前没有足够的已发布知识证据"))
        return dict(knowledge=result,summary="已保存全文、语义及适用关系的检索证据")
    def forecast(out):
        if req["task_type"]=="knowledge_query":return dict(summary="知识任务无需调用预测模型")
        s=workspace.source(store,req["source_key"],req["task_id"])
        if req.get("record_id"):
            pv,model=business.prediction(store,req["record_id"],business.PV_TASK,req["date"])
        else:
            mid=req.get("model_id") or ml.active(store,business.PV_TASK)["detail"].get("model_id")
            if not mid:raise Waiting("waiting_data","当前没有可运行的光伏预测版本")
            try:pv=ml.prediction(store,mid,req["date"])
            except ValueError as e:raise Waiting("waiting_data",str(e))
            model=ml.get_object(store,mid,"model")
        if req.get("model_id") and model["id"]!=req["model_id"]:raise Waiting("waiting_data","所选模型与保存预测不匹配")
        price={}
        for role,task_id in {"da":"da_price_reference","rt":ml.TASK}.items():
            found=None
            for candidate in ml.objects(store,"prediction",10000):
                cp=candidate["payload"]
                if cp["task"]==task_id and cp["date"]==req["date"] and candidate["source_hash"]==pv["source_hash"] and cp["logical_cutoff"]==pv["payload"]["logical_cutoff"] and not cp["validation_only"]:
                    cm=ml.get_object(store,cp["model_id"],"model")
                    if business.information_budget(cm)==business.information_budget(model):found=candidate;break
            if found is None:
                group=next(g for g in business.price_preparation(store,pv['id'],req['date'])['groups'] if g['role']==role)
                available=[m for m in group['models'] if m['available']]
                active=ml.active(store,task_id)['detail'].get('model_id')
                candidate=next((m for m in available if m['id']==active),None) or next(iter(available),None)
                if not candidate:raise Waiting('waiting_data','缺少兼容的'+group['name']+'模型；请在方案研究的组合准备中核对具体缺口')
                try:
                    prepared=business.prepare_price_records(store,pv['id'],req['date'],{role:candidate['id']},req['actor'],req['reason'])
                    item=prepared['results'][0]
                    if item['status']=='failed':raise ValueError(item['reason'])
                    found=ml.get_object(store,item['record_id'],'prediction')
                except ValueError as e:raise Waiting("waiting_data",str(e))
            price[role+"_record_id"]=found["id"]
        data_flow.reconcile(store,pv["source_hash"])
        return dict(prediction_id=pv["id"],model_id=model["id"],prediction_name=pv["display_name"],price_records=price,summary="已取得真实保存的功率及同条件价格预测")
    def make_plan(out):
        if req["task_type"]=="knowledge_query":return dict(summary="知识任务无需生成方案")
        b=business.Command(action="create_plan",usage=req.get('usage','business'),research_confirmed=req.get('research_confirmed',False),assumption_basis=req.get('assumption_basis',''),energy_assumption_confirmed=bool(req.get("energy_assumption_confirmed")),source_key=req["source_key"],trading_date=req["date"],model_id=out["model_id"],record_id=out["prediction_id"],
                           rule_bundle_id=req["rule_bundle_id"],parameters=business.Parameters(**(req.get("parameters") or {})),actor=req["actor"],reason=req["reason"],key=keyroot+":plan",**out["price_records"])
        result=business.command_for_actor(b,store,access)
        return dict(plan_id=result["plan"]["id"],plan_name=result["plan"]["name"],summary="已保存绑定政策规则和真实预测的研究方案")
    def settle(out):
        if req["task_type"]=="knowledge_query":return dict(summary="知识任务无需核算实绩")
        observation=data_flow.latest_observation(store,out["prediction_id"])
        if observation is None:raise Waiting("waiting_data","方案已保存，等待该预测对应的实际观测")
        result=business.command_for_actor(business.Command(action="settle",usage=req.get('usage','business'),research_confirmed=req.get('research_confirmed',False),assumption_basis=req.get('assumption_basis',''),source_key=req["source_key"],trading_date=req["date"],plan_id=out["plan_id"],record_id=out["prediction_id"],
                                observation_id=observation["id"],actor=req["actor"],reason=req["reason"],key=keyroot+":settlement"),store,access)
        item=result["settlement"]
        return dict(settlement_id=item["id"],settlement_name=item["name"],settlement_actual=item["actual"],summary="已按方案固定规则与观测核算，原方案不改写")
    def report(out):
        lines=["研究任务结果",f"业务日：{req['date']}。{NOTICE}"]
        if out.get("plan_name"):lines += ["申报方案："+out["plan_name"],"实绩结算："+out.get("settlement_name","尚未形成")]
        if out.get("settlement_actual"):
            value=out["settlement_actual"].get("value");lines.append("实际研究净额："+(f"{value:,.2f}元" if value is not None else "缺少完整时段，未形成金额"))
        knowledge=out.get("knowledge",{});citations=knowledge.get("hits",knowledge.get("citations",[]))
        if out.get('analysis_context'):
            lines.append(out['analysis_context']['policy_scope']['notice'])
        if not citations:
            lines.append('未检索到可补充的已发布文本；数值计算只使用保存的数据和已核验研究规则，不补造政策依据。')
        for item in citations[:5]:
            citation=item.get("citation",{})
            location=f"第{citation.get('version',1)}版"
            if citation.get("page"):location+=f" · 第{citation['page']}页"
            if citation.get("paragraph"):location+=f" · 第{citation['paragraph']}段"
            lines.append("依据：《"+str(item.get("document_title",citation.get("title","已发布条款")))+"》 · "+location+"\n"+str(item.get("text",""))[:1200])
            if citation.get("source_url"):lines.append("原文来源："+citation["source_url"])
        if knowledge.get("historical_reconstruction"):
            lines.append("上述知识为后来收录后解释历史业务日的事后重构，不能声称当日已经获知。")
        if out.get("rule"):lines += ["规则："+out["rule"]["name"],"政策与研究计算假设的引用均随规则版本保存，研究结果不代表真实市场收益。"]
        text="\n\n".join(lines)
        rid=ml.add_object(store,"agent_business_report",dict(source_key=req["source_key"],date=req["date"],task_id=oid,report_text=text,evidence=out),ml.digest(out),oid)
        ml.event(store,rid,"saved");store.db.commit()
        return dict(report_id=rid,report_text=text,summary="报告与原始证据已追加保存")
    graph=StateGraph(State)
    nodes=[("检查输入",check_inputs),("检索政策与规则",retrieve),("调用已有预测",forecast),("保存研究方案",make_plan),("核算实绩",settle),("生成证据报告",report)]
    for name,fn in nodes:graph.add_node(name,step(name,fn))
    graph.add_edge(START,nodes[0][0])
    for a,b in zip(nodes,nodes[1:]):graph.add_edge(a[0],b[0])
    graph.add_edge(nodes[-1][0],END)
    try:
        ml.event(store,oid,"running",started_at=now());store.db.commit()
        result=graph.compile().invoke(dict(task_id=oid,outputs={}),config=dict(recursion_limit=20))
        ml.event(store,oid,"completed",outputs=result["outputs"],summary="任务完成，未发送正式申报")
    except Waiting as e:ml.event(store,oid,e.state,error=e.message,outputs=outputs)
    except Exception as e:ml.event(store,oid,"failed",error=str(e)[:1200],error_type=type(e).__name__,outputs=outputs)
    store.db.commit()
    return view(store,ml.get_object(store,oid))
