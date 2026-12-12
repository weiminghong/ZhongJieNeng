"""CAISO application entry. Retired markets and workers are deliberately not mounted."""
from contextlib import asynccontextmanager
from pathlib import Path
import json
import re
import sqlite3
import threading

from fastapi import FastAPI, Request, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, FileResponse
from pydantic import BaseModel, ConfigDict, Field

from . import auth
from .energy_store import initialize, location, opened, source
from . import energy_views as views
from . import energy_workflow as workflow
from .knowledge_core import access_from_request, require_role


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=8, max_length=160)
    payload: dict


def actor(request, write=True):
    if write and request.method == "POST":
        auth.origin(request)
    access = access_from_request(request)
    require_role(access, "editor" if write else "reader")
    if write:
        route=request.url.path
        review_routes=(r'/plans/[^/]+/(archive|checks)$',r'/reviews/[^/]+/confirm$',
                       r'/plans/[^/]+/business/(reconciliation|performance)$',r'/business-records/[^/]+/check$',
                       r'/period-reports/[^/]+/(instances|archive|lessons)$',
                       r'/report-experiences/[^/]+$',r'/improvements/[^/]+/acceptance$')
        if any(re.search(pattern,route) for pattern in review_routes) and 'reviewer' not in access.roles:
            raise PermissionError('当前身份可编辑资料，但没有业务审核与确认权限')
        if re.search(r'/rules/(register|[^/]+/events)$',route) and 'publisher' not in access.roles:
            raise PermissionError('当前身份没有规则版本发布权限')
    local = getattr(request.state, "local_user", None)
    if local:
        return "local:"+local["user_id"]
    if auth.required() or access.principal in ("anonymous", "intranet"):
        raise PermissionError("此操作需要登录身份；不接收页面填写的操作人")
    return access.principal


def report_access(request):
    access = access_from_request(request)
    require_role(access,"reader")
    if "internal" not in access.visibilities:
        raise PermissionError("方案包含内部项目资料，当前身份只能查看公开运行数据")
    return access


def create_app(db_path=None, *, start_worker=True):
    path = Path(db_path or location())

    def scoped_access(request,source_id):
        access=report_access(request)
        if not isinstance(source_id,str) or not source_id:raise ValueError('请选择完整且有效的来源范围')
        if not ({'*','energy_project',source_id} & set(access.scopes)):
            raise PermissionError('当前身份无权访问此来源的内部研究记录')
        return access

    def plan_access(request,pid):
        report_access(request)
        with opened(path) as c:row=c.execute('SELECT source_id FROM energy_plan WHERE id=?',(pid,)).fetchone()
        if not row:raise ValueError('所选方案不存在')
        return scoped_access(request,row['source_id'])

    @asynccontextmanager
    async def lifespan(app):
        from .storage import Store
        with Store() as shared:
            shared.initialize()
        initialize(path)
        from .energy_runtime import worker
        from .energy_simulation import controller
        stop = threading.Event()
        runner = threading.Thread(target=worker, args=(path, stop), kwargs={'lane':'forecasts'}, daemon=True, name="energy-frozen-inference")
        analyst = threading.Thread(target=worker, args=(path, stop), kwargs={'lane':'analysis'}, daemon=True, name="energy-business-analysis")
        calendar=threading.Thread(target=controller,args=(path,stop),daemon=True,name='energy-beijing-calendar')
        if start_worker:
            calendar.start()
            runner.start()
            analyst.start()
        try:
            yield
        finally:
            stop.set()
            if start_worker:
                runner.join(timeout=2)
                analyst.join(timeout=2)
                calendar.join(timeout=2)

    app = FastAPI(title="中节能 · CAISO光伏量价研究", lifespan=lifespan)
    app.middleware("http")(auth.gate)
    app.include_router(auth.router)
    from .energy_risk_api import attach as attach_risk
    attach_risk(app, path, lambda request: actor(request, False))
    from .energy_lifecycle_api import attach as attach_lifecycle
    attach_lifecycle(app,path,report_access,actor)
    from .energy_comparisons_api import attach as attach_comparisons
    from .energy_rules_api import attach as attach_rules
    from .energy_model_services_api import attach as attach_model_services
    attach_comparisons(app,path,report_access,actor)
    attach_rules(app,path,report_access,actor)
    attach_model_services(app,path,report_access,actor)
    from .energy_business_agent_api import attach as attach_business_agent
    attach_business_agent(app,path,report_access,actor)
    from .energy_ingest_api import attach as attach_ingest
    from .energy_predeclaration_api import attach as attach_predeclaration
    from .energy_business_clock_api import attach as attach_clock
    from .energy_scheduler_api import attach as attach_scheduler
    attach_ingest(app,path,report_access,actor)
    attach_predeclaration(app,path,report_access,actor)
    attach_clock(app,path,report_access,actor)
    attach_scheduler(app,path,report_access,actor)
    from .energy_analysis_workspace_api import attach as attach_analysis_workspace
    attach_analysis_workspace(app,path,report_access,actor)
    from .energy_weather_services_api import attach as attach_weather_services
    from .energy_native_grid_api import attach as attach_native_grid
    attach_weather_services(app,path,report_access,actor)
    attach_native_grid(app,path,report_access,actor)
    from .energy_factor_evidence_api import attach as attach_factor_evidence
    attach_factor_evidence(app,path,report_access,actor)
    from .energy_quality_navigation_api import attach as attach_quality_navigation
    attach_quality_navigation(app,path,report_access,actor)
    from .energy_simulation_api import attach as attach_simulation
    attach_simulation(app,path,report_access,actor)
    from .energy_period_report_api import attach as attach_period_reports
    attach_period_reports(app,path,report_access,actor,start_worker=start_worker)
    from .energy_daily_review_api import attach as attach_daily_review
    attach_daily_review(app,path,report_access,actor)
    from .energy_source_history_api import attach as attach_source_history
    attach_source_history(app,path,scoped_access)
    from .energy_plan_checks_api import attach as attach_plan_checks
    attach_plan_checks(app,path,plan_access,actor,Command)
    from .energy_review_workbench_api import attach as attach_review_workbench
    attach_review_workbench(app,path,scoped_access,actor,Command)
    from .energy_plan_business_api import attach as attach_plan_business
    attach_plan_business(app,path,plan_access,actor,Command)

    @app.middleware("http")
    async def private_responses(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=409)

    @app.exception_handler(PermissionError)
    async def forbidden(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=403)

    @app.exception_handler(RequestValidationError)
    async def validation(request, exc):
        return JSONResponse({"error": "输入内容不完整或类型不正确，请核对日期、选中对象和填写项"}, status_code=422)

    @app.exception_handler(KeyError)
    async def missing_input(request, exc):
        return JSONResponse({"error": "操作缺少必要字段，请核对当前对象和填写项"}, status_code=422)

    @app.exception_handler(sqlite3.Error)
    async def storage_error(request, exc):
        return JSONResponse({"error": "资料保存或读取未完成，请稍后重试；原有记录保留"}, status_code=503)

    @app.get("/api/health")
    def health():
        with opened(path) as c:
            return {"status": "ok", "profile": "caiso_np15", "schema": c.execute("SELECT max(version) FROM energy_migration").fetchone()[0], "source_count": c.execute("SELECT count(*) FROM energy_source").fetchone()[0]}

    @app.get("/api/v1/energy/catalog")
    def catalog():
        with opened(path) as c:
            return views.catalog(c)

    @app.get("/api/v1/energy/context")
    def context(source_id: str, day: str, cutoff: str, request:Request, mode: str = "reconstruction"):
        with opened(path) as c:
            from .energy_simulation import latest_session, current_context, unstarted_context
            current=latest_session(c,source_id) if mode=='reconstruction' else None
            last=c.execute('SELECT max(substr(start_at,1,10)) FROM energy_interval WHERE source_id=?',(source_id,)).fetchone()[0]
            result=current_context(c,current['id']) if current and current['day']==day else unstarted_context(c,source_id,day) if mode=='reconstruction' and day==last else views.context(c, source_id, day, cutoff, mode)
        access=access_from_request(request)
        if 'internal' not in access.visibilities or not ({'*','energy_project',source_id} & set(access.scopes)):
            result['plans']=[]
        return result

    @app.get('/api/v1/energy/day-ahead-context')
    def day_ahead_context(source_id:str,day:str,cutoff:str,request:Request,mode:str='reconstruction'):
        scoped_access(request,source_id)
        from .energy_day_ahead_view import read
        with opened(path) as c:
            return read(c,source_id,day,cutoff,mode)

    @app.get('/api/v1/energy/history-context')
    def history_context(source_id:str,day:str,cutoff:str,request:Request):
        scoped_access(request,source_id)
        from .energy_history_view import read
        with opened(path) as c:
            return read(c,source_id,day,cutoff)

    @app.get("/api/v1/energy/decision-context")
    def decision_context(source_id: str, day: str, cutoff: str, purpose: str,request:Request):
        from .energy_time_policy import restrict_stage
        with opened(path) as c:
            result=restrict_stage(views.context(c,source_id,day,cutoff,"strict"),purpose)
        access=access_from_request(request)
        if 'internal' not in access.visibilities or not ({'*','energy_project',source_id} & set(access.scopes)):
            result['plans']=[]
        result["usage"]="decision"
        result["purpose"]=purpose
        result["qualification"]={"eligible":any(x["count"] for x in result["coverage"]),"reason":"仅返回通过事前资格的字段与结果；原件浏览走独立入口"}
        return result

    @app.post("/api/v1/energy/bundles")
    def freeze_results(b: Command, request: Request):
        scoped_access(request,b.payload.get('source_id'))
        from .energy_context import freeze
        return freeze(path, b.payload, actor(request), b.key)

    @app.get("/api/v1/energy/bundles/{bid}")
    def fixed_results(bid: str, request: Request):
        actor(request, False)
        from .energy_context import bundle_context
        with opened(path) as c:
            row=c.execute('SELECT source_id FROM energy_bundle WHERE id=?',(bid,)).fetchone()
            if not row:raise ValueError('固定结果不存在')
            scoped_access(request,row['source_id'])
            return bundle_context(c, bid)

    @app.get("/api/v1/energy/raw")
    def raw(source_id: str, start: str, bundle_id:str|None=None,run_id:str|None=None,target_start:str|None=None):
        with opened(path) as c:
            if run_id:
                run=c.execute('SELECT source_id,input_json FROM energy_run WHERE id=?',(run_id,)).fetchone()
                if not run or run['source_id']!=source_id:raise ValueError('原值来源与所选模型输入不一致')
                sid=json.loads(run['input_json']).get('session_id')
                if sid:
                    from .energy_simulation_views import raw_detail
                    return raw_detail(c,sid,start,input_run_id=run_id,target_start=target_start)
            if bundle_id:
                from .energy_context import bundle_context
                bound=bundle_context(c,bundle_id)
                if bound['source_id']!=source_id:raise ValueError('来源与固定数据范围不一致')
                if bound.get('simulation'):
                    from .energy_simulation_views import raw_detail
                    return raw_detail(c,bound['simulation']['id'],start,bound['cutoff'])
            from .energy_simulation import latest_session
            current=latest_session(c,source_id)
            if current and start[:10]==current['day']:
                from .energy_simulation_views import raw_detail
                return raw_detail(c,current['id'],start)
            return views.raw_detail(c, source_id, start)

    @app.get("/api/v1/energy/inputs")
    def inputs(source_id: str, module: str, start: str, index: int | None = None,run_id:str|None=None,bundle_id:str|None=None):
        with opened(path) as c:
            if run_id:
                run=c.execute('SELECT source_id,input_json FROM energy_run WHERE id=?',(run_id,)).fetchone()
                if not run or run['source_id']!=source_id:raise ValueError('模型输入与来源不一致')
                sid=json.loads(run['input_json']).get('session_id')
                if sid:
                    from .energy_simulation_views import input_detail
                    return input_detail(c,sid,module,start,run_id,index)
            if bundle_id:
                from .energy_context import bundle_context
                fixed=bundle_context(c,bundle_id)
                if fixed['source_id']!=source_id:raise ValueError('输入来源与固定版本不一致')
                run_id=next((x['run_id'] for x in fixed['coverage'] if x['key']==module),None)
                if fixed.get('simulation'):
                    from .energy_simulation_views import input_detail
                    return input_detail(c,fixed['simulation']['id'],module,start,run_id,index)
            return views.inputs(c, source_id, module, start, index,run_id)

    @app.post('/api/v1/energy/inputs/prepare')
    def prepare_inputs(b:Command,request:Request):
        who=actor(request)
        with opened(path) as c:
            selected_context=workflow.check_context(c,b.payload)
            selected_run=next((x['run_id'] for x in selected_context['coverage'] if x['key']==b.payload.get('module')),None)
            retained=c.execute('SELECT model_id,baseline_id FROM energy_run WHERE id=?',(selected_run,)).fetchone() if selected_run else None
            if retained and any(b.payload.get(k) is not None and b.payload[k]!=retained[k] for k in ('model_id','baseline_id')):
                raise ValueError('所选模型或基线与当前固定预测不一致，请先明确切换结果')
        from .energy_snapshots import prepare_inputs
        p=b.payload
        return prepare_inputs(path,p['source_id'],p['module'],p['day'],p['cutoff'],who,model_id=retained['model_id'] if retained else p.get('model_id'),baseline_id=retained['baseline_id'] if retained else p.get('baseline_id'),mode=p['mode'])

    @app.get("/api/v1/energy/history")
    def history(source_id: str, module: str, month: str,cutoff:str|None=None):
        with opened(path) as c:
            return views.history(c, source_id, module, month,cutoff)

    @app.get("/api/v1/energy/plans/{pid}")
    def plan(pid: str,request:Request):
        plan_access(request,pid)
        with opened(path) as c:
            return workflow.plan_detail(c, pid)

    @app.get("/api/v1/energy/plans/{pid}/graph")
    def graph(pid:str,request:Request):
        plan_access(request,pid)
        from .energy_graph import adjacency
        with opened(path) as c:
            return adjacency(c,pid)

    @app.get('/api/v1/energy/plans/{pid}/risk-actions')
    def adopted_risk_actions(pid:str,request:Request,page:int=Query(0,ge=0)):
        plan_access(request,pid)
        from .energy_plan_risk import actions
        return actions(path,pid,page)

    @app.get('/api/v1/energy/plans/{pid}/research-values')
    def research_values(pid:str,request:Request,page:int=Query(0,ge=0)):
        plan_access(request,pid)
        from .energy_research_valuation import listing
        return listing(path,pid,page)

    @app.post('/api/v1/energy/plans/{pid}/research-values')
    def research_value_save(pid:str,b:Command,request:Request):
        principal=actor(request);access=plan_access(request,pid)
        from .energy_research_valuation import save
        try:return save(path,pid,b.payload,principal,b.key,access)
        except ValueError as exc:raise HTTPException(422,str(exc)) from None

    @app.post('/api/v1/energy/plans/{pid}/risk-actions')
    def adopted_risk_handle(pid:str,b:Command,request:Request):
        current_actor=actor(request)
        current_access=plan_access(request,pid)
        from .energy_plan_risk import handle
        try:
            return handle(path,pid,b.payload,current_actor,b.key,current_access)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from None

    @app.get('/api/v1/energy/agent/skills')
    def agent_skills(request:Request):
        report_access(request)
        from .energy_skills import catalog
        return {'skills':catalog(),'writes':'人工修改、归档与确认经验由用户在具体业务页面操作'}

    @app.post('/api/v1/energy/agent/tasks')
    def agent_task(b:Command,request:Request):
        auth.origin(request);access=report_access(request)
        from .energy_agent import enqueue
        return enqueue(path,b.payload,actor(request,False),b.key,access)

    @app.get('/api/v1/energy/agent/runs/{rid}')
    def agent_result(rid:str,request:Request):
        access=report_access(request)
        from .energy_agent import get_result
        return get_result(path,rid,actor(request,False),access)

    @app.post('/api/v1/energy/agent/runs/{rid}/cancel')
    def agent_cancel(rid:str,b:Command,request:Request):
        auth.origin(request);report_access(request)
        from .energy_agent import cancel
        return cancel(path,rid,actor(request,False),b.key)

    @app.get('/api/v1/energy/plans/{pid}/agent')
    def plan_agent_result(pid:str,request:Request):
        access=plan_access(request,pid)
        with opened(path) as c:p=workflow.plan_detail(c,pid)
        rid=p['analysis'].get('agent',{}).get('run_id')
        if not rid:return {'status':'not_recorded','message':'该历史方案没有原生工具调用记录，不按新智能体任务补写轨迹'}
        from .energy_agent import get_result
        return get_result(path,rid,actor(request,False),access,report=True)

    @app.post("/api/v1/energy/plans")
    def create_plan(b: Command, request: Request):
        scoped_access(request,b.payload.get('source_id'))
        from .energy_runtime import enqueue_report
        return enqueue_report(path, b.payload, actor(request), b.key)

    @app.get("/api/v1/energy/tasks/{jid}")
    def task(jid:str,request:Request):
        current=actor(request,False)
        with opened(path) as c:
            row=c.execute("SELECT * FROM energy_job WHERE id=?",(jid,)).fetchone()
            if not row or row["actor"]!=current:
                raise PermissionError("此任务不属于当前登录身份")
            result=json.loads(row["result_json"]) if row["result_json"] else {}
            payload=json.loads(row["payload_json"])
            is_agent=payload.get("kind")=="agent"
            body=payload.get("body",payload)
            scope={k:body[k] for k in ("source_id","day","cutoff","mode") if k in body}
            messages={"pending":"等待核对当前业务事实","running":"正在选择工具并核对依据，可离开页面稍后返回","succeeded":"研判与实际核查记录已保存"} if is_agent else {"pending":"等待整理研究事实","running":"正在结合证据生成分析，可离开页面稍后返回","succeeded":"方案与分析状态已保存"}
            return {"state":row["state"],"message":row["error"] or messages.get(row["state"],"任务未完成"),"scope":scope,**result}

    @app.post('/api/v1/energy/plans/{pid}/reassess')
    def reassess_plan(pid:str,b:Command,request:Request):
        plan_access(request,pid)
        from .energy_reassessment import enqueue
        return enqueue(path,pid,b.payload,actor(request),b.key)

    @app.post("/api/v1/energy/plans/{pid}/{kind}")
    def mutate(pid: str, kind: str, b: Command, request: Request):
        plan_access(request,pid)
        who=actor(request)
        result=workflow.mutate(path, kind, pid, b.payload, who, b.key)
        if kind=='review' and result.get('review_id'):
            from .energy_business_agent import enqueue_review
            result={**result,'analysis_task':enqueue_review(path,result['review_id'],who,report_access(request))}
        return result

    @app.post("/api/v1/energy/reviews/{rid}/confirm")
    def confirm(rid: str, b: Command, request: Request):
        report_access(request)
        with opened(path) as c:r=c.execute('SELECT plan_id FROM energy_review WHERE id=?',(rid,)).fetchone()
        if not r:raise ValueError('所选复盘不存在')
        plan_access(request,r['plan_id'])
        return workflow.mutate(path, "confirm_review", rid, b.payload, actor(request), b.key)

    @app.get("/api/v1/energy/readiness")
    def readiness(source_id: str):
        with opened(path) as c:
            s = source(c, source_id)
            return {"data": "已核验并导入", "results": "真实历史保存结果", "inference": "缺可加载的原模型权重", "gaps": s["metadata"].get("known_gaps", []),
                    "extensions": [{"name": n, "status": "仅预留，未接入"} for n in ("浙江场站与设备", "合同和正式申报", "计量与账单")], "training": "本轮不执行", "rsi": "本轮不执行"}

    @app.post("/api/v1/energy/execution")
    def execution(b: Command, request: Request):
        who=actor(request)
        access=report_access(request)
        if not b.payload.get('bundle_id') or not b.payload.get('model_id') or not b.payload.get('operation'):
            raise ValueError('请先固定结果、具体模型和执行方式；不能按动态最新模型直接发起推理')
        from .energy_model_services import request_execution
        return request_execution(path,b.payload,who,b.key,access)

    @app.get("/api/v1/energy/execution")
    def execution_status(source_id: str,request:Request):
        current=actor(request,False)
        with opened(path) as c:
            rows=[dict(r) for r in c.execute('SELECT id,updated_at,payload_json,state,error FROM energy_job WHERE actor=? ORDER BY rowid DESC LIMIT 200',(current,))]
        jobs=[]
        for row in rows:
            payload=json.loads(row['payload_json'])
            body=payload.get('delegate',{}).get('request',payload)
            if body.get('source_id')!=source_id or body.get('module') is None:continue
            jobs.append({'id':row['id'],'module':body['module'],'day':body['day'],'state':row['state'],'message':row['error'] or {'pending':'等待执行','running':'正在核对固定模型与输入','succeeded':'已保存真实推理'}.get(row['state'],'未完成'),'updated_at':row['updated_at']})
        return {'jobs':jobs}

    @app.get("/api/v1/energy/knowledge")
    def knowledge(source_id: str, request: Request, question: str = "光伏 功率 电价 价差 智能体 方案", mode: str = "reconstruction", cutoff: str | None = None):
        from .energy_knowledge import retrieve
        result = retrieve(path, source_id, question, mode=mode, cutoff=cutoff, access=access_from_request(request))
        return {**result, "message": "仅检索已绑定的业务原文；当前缺项不影响已有量价研究"}

    @app.get("/api/v1/energy/documents/{oid}/original")
    def original(oid: str, request: Request):
        raise HTTPException(410, '开发资料已从业务系统移除')

    @app.get("/api/{retired:path}")
    @app.post("/api/{retired:path}")
    def retired(retired: str):
        raise HTTPException(410, "旧业务入口已封存，请使用当前CAISO业务工作台")

    dist = Path(__file__).resolve().parents[2] / "apps/web/dist"

    @app.get("/{page:path}", include_in_schema=False)
    def spa(page: str):
        if page.startswith("api/"):
            raise HTTPException(404, "接口不存在")
        target = (dist/page).resolve()
        if not target.is_relative_to(dist.resolve()):
            raise HTTPException(404, "页面不存在")
        if target.is_file() and page not in ("replay.html", "settings.html"):
            return FileResponse(target,headers={"Cache-Control":"no-store"} if target.suffix=='.html' else None)
        if Path(page).suffix:
            raise HTTPException(404, "页面资源不存在")
        if (dist/"index.html").is_file():
            return FileResponse(dist/"index.html",headers={"Cache-Control":"no-store"})
        raise HTTPException(503, "页面正在发布，请稍后访问")
    return app


app = create_app(),r'/business-records/[^/]+/check$',
                       r'/period-reports/[^/]+/(instances|archive|lessons)$',
                       r'/report-experiences/[^/]+$',r'/improvements/[^/]+/acceptance$')
        if any(re.search(pattern,route) for pattern in review_routes) and 'reviewer' not in access.roles:
            raise PermissionError('当前身份可编辑资料，但没有业务审核与确认权限')
        if re.search(r'/rules/(register|[^/]+/events)$',route) and 'publisher' not in access.roles:
            raise PermissionError('当前身份没有规则版本发布权限')
    local = getattr(request.state, "local_user", None)
    if local:
        return "local:"+local["user_id"]
    if auth.required() or access.principal in ("anonymous", "intranet"):
        raise PermissionError("此操作需要登录身份；不接收页面填写的操作人")
    return access.principal


def report_access(request):
    access = access_from_request(request)
    require_role(access,"reader")
    if "internal" not in access.visibilities:
        raise PermissionError("方案包含内部项目资料，当前身份只能查看公开运行数据")
    return access


def create_app(db_path=None, *, start_worker=True):
    path = Path(db_path or location())

    def scoped_access(request,source_id):
        access=report_access(request)
        if not isinstance(source_id,str) or not source_id:raise ValueError('请选择完整且有效的来源范围')
        if not ({'*','energy_project',source_id} & set(access.scopes)):
            raise PermissionError('当前身份无权访问此来源的内部研究记录')
        return access

    def plan_access(request,pid):
        report_access(request)
        with opened(path) as c:row=c.execute('SELECT source_id FROM energy_plan WHERE id=?',(pid,)).fetchone()
        if not row:raise ValueError('所选方案不存在')
        return scoped_access(request,row['source_id'])

    @asynccontextmanager
    async def lifespan(app):
        from .storage import Store
        with Store() as shared:
            shared.initialize()
        initialize(path)
        from .energy_runtime import worker
        from .energy_simulation import controller
        stop = threading.Event()
        runner = threading.Thread(target=worker, args=(path, stop), kwargs={'lane':'forecasts'}, daemon=True, name="energy-frozen-inference")
        analyst = threading.Thread(target=worker, args=(path, stop), kwargs={'lane':'analysis'}, daemon=True, name="energy-business-analysis")
        calendar=threading.Thread(target=controller,args=(path,stop),daemon=True,name='energy-beijing-calendar')
        if start_worker:
            calendar.start()
            runner.start()
            analyst.start()
        try:
            yield
        finally:
            stop.set()
            if start_worker:
                runner.join(timeout=2)
                analyst.join(timeout=2)
                calendar.join(timeout=2)

    app = FastAPI(title="中节能 · CAISO光伏量价研究", lifespan=lifespan)
    app.middleware("http")(auth.gate)
    app.include_router(auth.router)
    from .energy_risk_api import attach as attach_risk
    attach_risk(app, path, lambda request: actor(request, False))
    from .energy_lifecycle_api import attach as attach_lifecycle
    attach_lifecycle(app,path,report_access,actor)
    from .energy_comparisons_api import attach as attach_comparisons
    from .energy_rules_api import attach as attach_rules
    from .energy_model_services_api import attach as attach_model_services
    attach_comparisons(app,path,report_access,actor)
    attach_rules(app,path,report_access,actor)
    attach_model_services(app,path,report_access,actor)
    from .energy_business_agent_api import attach as attach_business_agent
    attach_business_agent(app,path,report_access,actor)
    from .energy_ingest_api import attach as attach_ingest
    from .energy_predeclaration_api import attach as attach_predeclaration
    from .energy_business_clock_api import attach as attach_clock
    from .energy_scheduler_api import attach as attach_scheduler
    attach_ingest(app,path,report_access,actor)
    attach_predeclaration(app,path,report_access,actor)
    attach_clock(app,path,report_access,actor)
    attach_scheduler(app,path,report_access,actor)
    from .energy_analysis_workspace_api import attach as attach_analysis_workspace
    attach_analysis_workspace(app,path,report_access,actor)
    from .energy_weather_services_api import attach as attach_weather_services
    from .energy_native_grid_api import attach as attach_native_grid
    attach_weather_services(app,path,report_access,actor)
    attach_native_grid(app,path,report_access,actor)
    from .energy_factor_evidence_api import attach as attach_factor_evidence
    attach_factor_evidence(app,path,report_access,actor)
    from .energy_quality_navigation_api import attach as attach_quality_navigation
    attach_quality_navigation(app,path,report_access,actor)
    from .energy_simulation_api import attach as attach_simulation
    attach_simulation(app,path,report_access,actor)
    from .energy_period_report_api import attach as attach_period_reports
    attach_period_reports(app,path,report_access,actor,start_worker=start_worker)
    from .energy_daily_review_api import attach as attach_daily_review
    attach_daily_review(app,path,report_access,actor)
    from .energy_source_history_api import attach as attach_source_history
    attach_source_history(app,path,scoped_access)
    from .energy_plan_checks_api import attach as attach_plan_checks
    attach_plan_checks(app,path,plan_access,actor,Command)
    from .energy_review_workbench_api import attach as attach_review_workbench
    attach_review_workbench(app,path,scoped_access,actor,Command)
    from .energy_plan_business_api import attach as attach_plan_business
    attach_plan_business(app,path,plan_access,actor,Command)

    @app.middleware("http")
    async def private_responses(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=409)

    @app.exception_handler(PermissionError)
    async def forbidden(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=403)

    @app.exception_handler(RequestValidationError)
    async def validation(request, exc):
        return JSONResponse({"error": "输入内容不完整或类型不正确，请核对日期、选中对象和填写项"}, status_code=422)

    @app.exception_handler(KeyError)
    async def missing_input(request, exc):
        return JSONResponse({"error": "操作缺少必要字段，请核对当前对象和填写项"}, status_code=422)

    @app.exception_handler(sqlite3.Error)
    async def storage_error(request, exc):
        return JSONResponse({"error": "资料保存或读取未完成，请稍后重试；原有记录保留"}, status_code=503)

    @app.get("/api/health")
    def health():
        with opened(path) as c:
            return {"status": "ok", "profile": "caiso_np15", "schema": c.execute("SELECT max(version) FROM energy_migration").fetchone()[0], "source_count": c.execute("SELECT count(*) FROM energy_source").fetchone()[0]}

    @app.get("/api/v1/energy/catalog")
    def catalog():
        with opened(path) as c:
            return views.catalog(c)

    @app.get("/api/v1/energy/context")
    def context(source_id: str, day: str, cutoff: str, request:Request, mode: str = "reconstruction"):
        with opened(path) as c:
            from .energy_simulation import latest_session, current_context, unstarted_context
            current=latest_session(c,source_id) if mode=='reconstruction' else None
            last=c.execute('SELECT max(substr(start_at,1,10)) FROM energy_interval WHERE source_id=?',(source_id,)).fetchone()[0]
            result=current_context(c,current['id']) if current and current['day']==day else unstarted_context(c,source_id,day) if mode=='reconstruction' and day==last else views.context(c, source_id, day, cutoff, mode)
        access=access_from_request(request)
        if 'internal' not in access.visibilities or not ({'*','energy_project',source_id} & set(access.scopes)):
            result['plans']=[]
        return result

    @app.get('/api/v1/energy/day-ahead-context')
    def day_ahead_context(source_id:str,day:str,cutoff:str,request:Request,mode:str='reconstruction'):
        scoped_access(request,source_id)
        from .energy_day_ahead_view import read
        with opened(path) as c:
            return read(c,source_id,day,cutoff,mode)

    @app.get('/api/v1/energy/history-context')
    def history_context(source_id:str,day:str,cutoff:str,request:Request):
        scoped_access(request,source_id)
        from .energy_history_view import read
        with opened(path) as c:
            return read(c,source_id,day,cutoff)

    @app.get("/api/v1/energy/decision-context")
    def decision_context(source_id: str, day: str, cutoff: str, purpose: str,request:Request):
        from .energy_time_policy import restrict_stage
        with opened(path) as c:
            result=restrict_stage(views.context(c,source_id,day,cutoff,"strict"),purpose)
        access=access_from_request(request)
        if 'internal' not in access.visibilities or not ({'*','energy_project',source_id} & set(access.scopes)):
            result['plans']=[]
        result["usage"]="decision"
        result["purpose"]=purpose
        result["qualification"]={"eligible":any(x["count"] for x in result["coverage"]),"reason":"仅返回通过事前资格的字段与结果；原件浏览走独立入口"}
        return result

    @app.post("/api/v1/energy/bundles")
    def freeze_results(b: Command, request: Request):
        scoped_access(request,b.payload.get('source_id'))
        from .energy_context import freeze
        return freeze(path, b.payload, actor(request), b.key)

    @app.get("/api/v1/energy/bundles/{bid}")
    def fixed_results(bid: str, request: Request):
        actor(request, False)
        from .energy_context import bundle_context
        with opened(path) as c:
            row=c.execute('SELECT source_id FROM energy_bundle WHERE id=?',(bid,)).fetchone()
            if not row:raise ValueError('固定结果不存在')
            scoped_access(request,row['source_id'])
            return bundle_context(c, bid)

    @app.get("/api/v1/energy/raw")
    def raw(source_id: str, start: str, bundle_id:str|None=None,run_id:str|None=None,target_start:str|None=None):
        with opened(path) as c:
            if run_id:
                run=c.execute('SELECT source_id,input_json FROM energy_run WHERE id=?',(run_id,)).fetchone()
                if not run or run['source_id']!=source_id:raise ValueError('原值来源与所选模型输入不一致')
                sid=json.loads(run['input_json']).get('session_id')
                if sid:
                    from .energy_simulation_views import raw_detail
                    return raw_detail(c,sid,start,input_run_id=run_id,target_start=target_start)
            if bundle_id:
                from .energy_context import bundle_context
                bound=bundle_context(c,bundle_id)
                if bound['source_id']!=source_id:raise ValueError('来源与固定数据范围不一致')
                if bound.get('simulation'):
                    from .energy_simulation_views import raw_detail
                    return raw_detail(c,bound['simulation']['id'],start,bound['cutoff'])
            from .energy_simulation import latest_session
            current=latest_session(c,source_id)
            if current and start[:10]==current['day']:
                from .energy_simulation_views import raw_detail
                return raw_detail(c,current['id'],start)
            return views.raw_detail(c, source_id, start)

    @app.get("/api/v1/energy/inputs")
    def inputs(source_id: str, module: str, start: str, index: int | None = None,run_id:str|None=None,bundle_id:str|None=None):
        with opened(path) as c:
            if run_id:
                run=c.execute('SELECT source_id,input_json FROM energy_run WHERE id=?',(run_id,)).fetchone()
                if not run or run['source_id']!=source_id:raise ValueError('模型输入与来源不一致')
                sid=json.loads(run['input_json']).get('session_id')
                if sid:
                    from .energy_simulation_views import input_detail
                    return input_detail(c,sid,module,start,run_id,index)
            if bundle_id:
                from .energy_context import bundle_context
                fixed=bundle_context(c,bundle_id)
                if fixed['source_id']!=source_id:raise ValueError('输入来源与固定版本不一致')
                run_id=next((x['run_id'] for x in fixed['coverage'] if x['key']==module),None)
                if fixed.get('simulation'):
                    from .energy_simulation_views import input_detail
                    return input_detail(c,fixed['simulation']['id'],module,start,run_id,index)
            return views.inputs(c, source_id, module, start, index,run_id)

    @app.post('/api/v1/energy/inputs/prepare')
    def prepare_inputs(b:Command,request:Request):
        who=actor(request)
        with opened(path) as c:
            selected_context=workflow.check_context(c,b.payload)
            selected_run=next((x['run_id'] for x in selected_context['coverage'] if x['key']==b.payload.get('module')),None)
            retained=c.execute('SELECT model_id,baseline_id FROM energy_run WHERE id=?',(selected_run,)).fetchone() if selected_run else None
            if retained and any(b.payload.get(k) is not None and b.payload[k]!=retained[k] for k in ('model_id','baseline_id')):
                raise ValueError('所选模型或基线与当前固定预测不一致，请先明确切换结果')
        from .energy_snapshots import prepare_inputs
        p=b.payload
        return prepare_inputs(path,p['source_id'],p['module'],p['day'],p['cutoff'],who,model_id=retained['model_id'] if retained else p.get('model_id'),baseline_id=retained['baseline_id'] if retained else p.get('baseline_id'),mode=p['mode'])

    @app.get("/api/v1/energy/history")
    def history(source_id: str, module: str, month: str,cutoff:str|None=None):
        with opened(path) as c:
            return views.history(c, source_id, module, month,cutoff)

    @app.get("/api/v1/energy/plans/{pid}")
    def plan(pid: str,request:Request):
        plan_access(request,pid)
        with opened(path) as c:
            return workflow.plan_detail(c, pid)

    @app.get("/api/v1/energy/plans/{pid}/graph")
    def graph(pid:str,request:Request):
        plan_access(request,pid)
        from .energy_graph import adjacency
        with opened(path) as c:
            return adjacency(c,pid)

    @app.get('/api/v1/energy/plans/{pid}/risk-actions')
    def adopted_risk_actions(pid:str,request:Request,page:int=Query(0,ge=0)):
        plan_access(request,pid)
        from .energy_plan_risk import actions
        return actions(path,pid,page)

    @app.get('/api/v1/energy/plans/{pid}/research-values')
    def research_values(pid:str,request:Request,page:int=Query(0,ge=0)):
        plan_access(request,pid)
        from .energy_research_valuation import listing
        return listing(path,pid,page)

    @app.post('/api/v1/energy/plans/{pid}/research-values')
    def research_value_save(pid:str,b:Command,request:Request):
        principal=actor(request);access=plan_access(request,pid)
        from .energy_research_valuation import save
        try:return save(path,pid,b.payload,principal,b.key,access)
        except ValueError as exc:raise HTTPException(422,str(exc)) from None

    @app.post('/api/v1/energy/plans/{pid}/risk-actions')
    def adopted_risk_handle(pid:str,b:Command,request:Request):
        current_actor=actor(request)
        current_access=plan_access(request,pid)
        from .energy_plan_risk import handle
        try:
            return handle(path,pid,b.payload,current_actor,b.key,current_access)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from None

    @app.get('/api/v1/energy/agent/skills')
    def agent_skills(request:Request):
        report_access(request)
        from .energy_skills import catalog
        return {'skills':catalog(),'writes':'人工修改、归档与确认经验由用户在具体业务页面操作'}

    @app.post('/api/v1/energy/agent/tasks')
    def agent_task(b:Command,request:Request):
        auth.origin(request);access=report_access(request)
        from .energy_agent import enqueue
        return enqueue(path,b.payload,actor(request,False),b.key,access)

    @app.get('/api/v1/energy/agent/runs/{rid}')
    def agent_result(rid:str,request:Request):
        access=report_access(request)
        from .energy_agent import get_result
        return get_result(path,rid,actor(request,False),access)

    @app.post('/api/v1/energy/agent/runs/{rid}/cancel')
    def agent_cancel(rid:str,b:Command,request:Request):
        auth.origin(request);report_access(request)
        from .energy_agent import cancel
        return cancel(path,rid,actor(request,False),b.key)

    @app.get('/api/v1/energy/plans/{pid}/agent')
    def plan_agent_result(pid:str,request:Request):
        access=plan_access(request,pid)
        with opened(path) as c:p=workflow.plan_detail(c,pid)
        rid=p['analysis'].get('agent',{}).get('run_id')
        if not rid:return {'status':'not_recorded','message':'该历史方案没有原生工具调用记录，不按新智能体任务补写轨迹'}
        from .energy_agent import get_result
        return get_result(path,rid,actor(request,False),access,report=True)

    @app.post("/api/v1/energy/plans")
    def create_plan(b: Command, request: Request):
        scoped_access(request,b.payload.get('source_id'))
        from .energy_runtime import enqueue_report
        return enqueue_report(path, b.payload, actor(request), b.key)

    @app.get("/api/v1/energy/tasks/{jid}")
    def task(jid:str,request:Request):
        current=actor(request,False)
        with opened(path) as c:
            row=c.execute("SELECT * FROM energy_job WHERE id=?",(jid,)).fetchone()
            if not row or row["actor"]!=current:
                raise PermissionError("此任务不属于当前登录身份")
            result=json.loads(row["result_json"]) if row["result_json"] else {}
            payload=json.loads(row["payload_json"])
            is_agent=payload.get("kind")=="agent"
            body=payload.get("body",payload)
            scope={k:body[k] for k in ("source_id","day","cutoff","mode") if k in body}
            messages={"pending":"等待核对当前业务事实","running":"正在选择工具并核对依据，可离开页面稍后返回","succeeded":"研判与实际核查记录已保存"} if is_agent else {"pending":"等待整理研究事实","running":"正在结合证据生成分析，可离开页面稍后返回","succeeded":"方案与分析状态已保存"}
            return {"state":row["state"],"message":row["error"] or messages.get(row["state"],"任务未完成"),"scope":scope,**result}

    @app.post('/api/v1/energy/plans/{pid}/reassess')
    def reassess_plan(pid:str,b:Command,request:Request):
        plan_access(request,pid)
        from .energy_reassessment import enqueue
        return enqueue(path,pid,b.payload,actor(request),b.key)

    @app.post("/api/v1/energy/plans/{pid}/{kind}")
    def mutate(pid: str, kind: str, b: Command, request: Request):
        plan_access(request,pid)
        who=actor(request)
        result=workflow.mutate(path, kind, pid, b.payload, who, b.key)
        if kind=='review' and result.get('review_id'):
            from .energy_business_agent import enqueue_review
            result={**result,'analysis_task':enqueue_review(path,result['review_id'],who,report_access(request))}
        return result

    @app.post("/api/v1/energy/reviews/{rid}/confirm")
    def confirm(rid: str, b: Command, request: Request):
        report_access(request)
        with opened(path) as c:r=c.execute('SELECT plan_id FROM energy_review WHERE id=?',(rid,)).fetchone()
        if not r:raise ValueError('所选复盘不存在')
        plan_access(request,r['plan_id'])
        return workflow.mutate(path, "confirm_review", rid, b.payload, actor(request), b.key)

    @app.get("/api/v1/energy/readiness")
    def readiness(source_id: str):
        with opened(path) as c:
            s = source(c, source_id)
            return {"data": "已核验并导入", "results": "真实历史保存结果", "inference": "缺可加载的原模型权重", "gaps": s["metadata"].get("known_gaps", []),
                    "extensions": [{"name": n, "status": "仅预留，未接入"} for n in ("浙江场站与设备", "合同和正式申报", "计量与账单")], "training": "本轮不执行", "rsi": "本轮不执行"}

    @app.post("/api/v1/energy/execution")
    def execution(b: Command, request: Request):
        who=actor(request)
        access=report_access(request)
        if not b.payload.get('bundle_id') or not b.payload.get('model_id') or not b.payload.get('operation'):
            raise ValueError('请先固定结果、具体模型和执行方式；不能按动态最新模型直接发起推理')
        from .energy_model_services import request_execution
        return request_execution(path,b.payload,who,b.key,access)

    @app.get("/api/v1/energy/execution")
    def execution_status(source_id: str,request:Request):
        current=actor(request,False)
        with opened(path) as c:
            rows=[dict(r) for r in c.execute('SELECT id,updated_at,payload_json,state,error FROM energy_job WHERE actor=? ORDER BY rowid DESC LIMIT 200',(current,))]
        jobs=[]
        for row in rows:
            payload=json.loads(row['payload_json'])
            body=payload.get('delegate',{}).get('request',payload)
            if body.get('source_id')!=source_id or body.get('module') is None:continue
            jobs.append({'id':row['id'],'module':body['module'],'day':body['day'],'state':row['state'],'message':row['error'] or {'pending':'等待执行','running':'正在核对固定模型与输入','succeeded':'已保存真实推理'}.get(row['state'],'未完成'),'updated_at':row['updated_at']})
        return {'jobs':jobs}

    @app.get("/api/v1/energy/knowledge")
    def knowledge(source_id: str, request: Request, question: str = "光伏 功率 电价 价差 智能体 方案", mode: str = "reconstruction", cutoff: str | None = None):
        from .energy_knowledge import retrieve
        result = retrieve(path, source_id, question, mode=mode, cutoff=cutoff, access=access_from_request(request))
        return {**result, "message": "仅检索已绑定的业务原文；当前缺项不影响已有量价研究"}

    @app.get("/api/v1/energy/documents/{oid}/original")
    def original(oid: str, request: Request):
        raise HTTPException(410, '开发资料已从业务系统移除')

    @app.get("/api/{retired:path}")
    @app.post("/api/{retired:path}")
    def retired(retired: str):
        raise HTTPException(410, "旧业务入口已封存，请使用当前CAISO业务工作台")

    dist = Path(__file__).resolve().parents[2] / "apps/web/dist"

    @app.get("/{page:path}", include_in_schema=False)
    def spa(page: str):
        if page.startswith("api/"):
            raise HTTPException(404, "接口不存在")
        target = (dist/page).resolve()
        if not target.is_relative_to(dist.resolve()):
            raise HTTPException(404, "页面不存在")
        if target.is_file() and page not in ("replay.html", "settings.html"):
            return FileResponse(target,headers={"Cache-Control":"no-store"} if target.suffix=='.html' else None)
        if Path(page).suffix:
            raise HTTPException(404, "页面资源不存在")
        if (dist/"index.html").is_file():
            return FileResponse(dist/"index.html",headers={"Cache-Control":"no-store"})
        raise HTTPException(503, "页面正在发布，请稍后访问")
    return app


app = create_app()
