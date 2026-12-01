"""Read-only prediction capability and immutable feedback exports; no training calls."""

from datetime import date
import json
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from . import learning as ml, task_catalog as tasks
from .learning_api import store_dep
from .storage import Store, digest
from .knowledge_core import access_from_request, Access, get_clause

router = APIRouter(prefix="/api/v1/integrations", tags=["reserved-model-integrations"])
NOTICE = "反馈包只保存核验当时的业务证据与引用，不自动成为训练标签、不触发训练或模型自迭代；训练与迭代回传接口尚未连接。"


def _permission(principal, role, source_key=None):
    if role not in principal.roles:
        raise HTTPException(403, "当前身份没有此集成接口的操作权限")
    if source_key and "*" not in principal.scopes and source_key not in principal.scopes:
        raise HTTPException(403, "当前身份无权读取此业务数据范围")


def capabilities(store, principal=None):
    principal = principal or Access(); _permission(principal, "reader")
    grouped = {task: [] for task in tasks.TASKS}
    checked = {}
    for model in ml.objects(store, "model", 10000):
        p = model["payload"]
        if p["task"] not in grouped or ("*" not in principal.scopes and "market:shandong" not in principal.scopes):
            continue
        trained = ml.is_trained_algorithm(p["algorithm"])
        ready = ml.job(store, p["job_id"])["state"] == "succeeded" and model["state"] != "rejected"
        note = "所属训练尚未成功退出或此版本已拒绝"
        if ready:
            key = (p["weights"]["sha256"], p["algorithm"])
            if key not in checked:
                try:
                    ml.validate_payload(p)
                    checked[key] = True
                except (ValueError, OSError, KeyError, TypeError):
                    checked[key] = False
            ready = checked[key]
            note = "已核验本地权重可加载；具体日期、输入和封存资格在预测时继续校验" if ready else "保存产物当前未能通过加载核验，不能声称可以执行"
        grouped[p["task"]].append(dict(id=model["id"], name=model["display_name"], ready=ready,
                                      kind="trained" if trained else "reference", notice=note))
    return dict(
        prediction=dict(status="connected", endpoint="/api/v1/workspace/commands", action="predict",
                        tasks=[dict(task=k, name=tasks.spec(k)["name"], unit=tasks.spec(k)["display_unit"],
                                    target_points=len(tasks.slots(k)), models=models,
                                    trained_model_count=sum(m["kind"] == "trained" for m in models),
                                    ready_model_count=sum(m["ready"] for m in models),
                                    available=any(m["ready"] for m in models), production_eligible=False)
                               for k, models in grouped.items()],
                        notice="已连接既有公开历史研究预测，不在此接口运行模型或生成结果；可加载与已证明生产效果分别判断。"),
        training=dict(status="reserved_not_connected", executable=False,
                      notice="本中间智能体平台的训练回传适配器尚未连接；既有研究训练链独立运行，本接口不提交训练作业。"),
        rsi=dict(status="reserved_not_connected", executable=False,
                 notice="本中间智能体平台尚未连接模型自迭代；导出反馈引用不会自动更新权重或发布版本。"),
        feedback_export=dict(status="available", automatic_labels=False, notice=NOTICE),
    )


def _knowledge_acl(store, payload, principal):
    for cid in payload.get("knowledge_clause_ids", []):
        get_clause(store, cid, principal, require_published=False)


def owned_export(store, oid, source_key, day, principal):
    _permission(principal, "reader", source_key)
    obj = ml.get_object(store, oid, "integration_feedback_export")
    p = obj["payload"]
    if p["source_key"] != source_key or p["date"] != day:
        raise ValueError("反馈引用包不属于当前来源和交易日期")
    _knowledge_acl(store, p, principal)
    from .business_safety import assessment
    qualified=p.get('usage_assessment') or assessment(p.get('snapshot',{}).get('plan',{}))
    return dict(p,id=obj["id"],created_at=obj["created_at"],usage_assessment=qualified)


class ExportCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_key: str = Field(min_length=1, max_length=160)
    date: date
    issue_id: str = Field(min_length=1, max_length=160)
    actor: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=4000)
    key: str = Field(min_length=1, max_length=160)


def export_feedback(store, command, principal=None):
    from .business_reviews import owned_issue, verify_result, display
    from .business_workflow import owned_plan, owned_settlement
    principal = principal or Access()
    _permission(principal, "editor", command.source_key)
    if not command.actor.strip() or not command.reason.strip() or not command.key.strip():
        raise ValueError("请填写反馈包导出人、依据和提交标记")
    day = command.date.isoformat()
    oid = "integration_feedback_"+digest(dict(principal=principal.principal, key=command.key))[:32]
    request_hash = digest(dict(request=command.model_dump(mode="json"), principal=principal.principal))
    store.db.execute("BEGIN IMMEDIATE")
    try:
        if store.db.execute("SELECT 1 FROM ml_object WHERE object_id=?", (oid,)).fetchone():
            obj = owned_export(store, oid, command.source_key, day, principal)
            if obj["request_hash"] != request_hash:
                raise ValueError("反馈导出标记已用于另一请求，不能覆盖原包")
            store.db.rollback(); return obj
        issue = owned_issue(store, command.issue_id, command.source_key, day)
        p, state = issue["payload"], ml.state(store, issue["id"])
        if state["state"] != "verified" or not state["detail"].get("verification") or not state["detail"].get("evidence", "").strip():
            raise ValueError("只有已有处理证据及量化核验的已验证事项可以导出反馈引用包")
        verified = state["detail"]["verification"]
        actual = verify_result(store, issue, verified)
        if digest(actual) != digest(verified):
            raise ValueError("保存的核验结论与所引用对照不一致，请先重新核验")
        plan = owned_plan(store, p["plan_id"], command.source_key, day)
        prediction = ml.get_object(store, p["record_id"], "prediction")
        model = ml.get_object(store, p["model_id"], "model")
        pp, pred = plan["payload"], prediction["payload"]
        if (pp["record_id"] != prediction["id"] or pp["model_id"] != model["id"]
                or pred["model_id"] != model["id"] or pred["date"] != day or pred["task"] != p["task"]):
            raise ValueError("反馈事项的模型、预测和方案关联不完整")
        references = [dict(kind="issue", id=issue["id"], name="已验证业务处理事项", date=day, notice="人工处理与量化核验分别保存"),
                      dict(kind="model", id=model["id"], name=model["display_name"], date=day, notice="引用版本，不触发训练"),
                      dict(kind="prediction", id=prediction["id"], name=prediction["display_name"], date=day, notice="原始保存预测，不改写"),
                      dict(kind="plan", id=plan["id"], name=pp.get("name", "保存的申报方案"), date=day, notice="保留原始参数与预计快照")]
        snapshot = dict(issue=p, processing=state, model=dict(id=model["id"], name=model["display_name"], source_hash=model["source_hash"]),
                        prediction=pred, plan=pp, settlement=None, observation=None, comparison_object=None)
        if p.get("settlement_id"):
            settlement = owned_settlement(store, p["settlement_id"], command.source_key, day)
            sp = settlement["payload"]
            observation = ml.get_object(store, sp["observation_id"], "observation_match")
            if sp["plan_id"] != plan["id"] or observation["parent_id"] != prediction["id"] or observation["source_hash"] != sp["observation_source_hash"]:
                raise ValueError("结算和观测版本不属于当前反馈证据链")
            snapshot.update(settlement=sp, observation=observation["payload"])
            references.extend([dict(kind="settlement", id=settlement["id"], name=sp.get("name", "保存的实际结算"), date=day, notice="保留原观测版本，不混用后来修订"),
                               dict(kind="observation", id=observation["id"], name=observation["display_name"], date=day, notice="原始实际值核对快照")])
        else:
            references.extend([dict(kind="settlement", id=None, name="未关联实际结算", date=day, notice="此事项按预测对照核验，不据此声称收益改善"),
                               dict(kind="observation", id=prediction["id"], name="预测保存时的实际值快照", date=day, notice="没有另造独立观测记录，实际值保留在原预测快照中")])
        comparison = ml.get_object(store, verified["comparison_object_id"])
        snapshot["comparison_object"] = comparison["payload"]
        references.append(dict(kind="comparison", id=comparison["id"], name=comparison["payload"].get("name", comparison["display_name"]), date=day, notice="已核验的同口径对照结果"))
        clause_ids = []
        rule = pp.get("rule_snapshot") or {}
        if rule.get("clause_id"):
            clause_ids.append(rule["clause_id"])
        for evidence in pp.get("knowledge_evidence", []):
            cid = evidence.get("clause_id") or evidence.get("citation", {}).get("id")
            if cid:
                clause_ids.append(cid)
        for cid in dict.fromkeys(clause_ids):
            clause = get_clause(store, cid, principal, require_published=False)
            references.append(dict(kind="clause", id=cid, name=clause["document_title"], date=day, notice="仅保留原引用；发布状态和适用性另行校验"))
        shown = display(store, issue)
        issue_summary = {k: shown[k] for k in ("name", "state_name", "category_name", "owner", "reason", "evidence", "verification")}
        payload = dict(name=day+" · 已核验反馈引用包", source_key=command.source_key, date=day,
                       issue_id=issue["id"], actor=command.actor.strip(), reason=command.reason.strip(),
                       status="exported_reference_only", summary=f"{shown['category_name']}事项已保存处理证据和{verified['metric']}对照；核验结论为{verified['outcome']}。此包保留当时引用，不自动训练。",
                       issue=issue_summary, references=references, snapshot=snapshot,
                       knowledge_clause_ids=list(dict.fromkeys(clause_ids)), request_hash=request_hash,
                       training_eligible=False, automatic_label=False, production_eligible=False,
                       adapter_status="reserved_not_connected", notice=NOTICE)
        from .business_safety import assessment
        payload['usage_assessment']=assessment(pp)
        ml.add_object(store, "integration_feedback_export", payload, prediction["source_hash"], issue["id"], oid)
        ml.event(store, oid, "exported_reference_only", actor=command.actor.strip(), reason=command.reason.strip())
        store.db.commit()
    except Exception:
        store.db.rollback(); raise
    return owned_export(store, oid, command.source_key, day, principal)


@router.get("/capabilities")
def get_capabilities(request: Request, store: Store = Depends(store_dep)):
    return capabilities(store, access_from_request(request))


@router.post("/feedback-exports")
def post_export(body: ExportCommand, request: Request, store: Store = Depends(store_dep)):
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "请从本站反馈页面操作")
    return export_feedback(store, body, access_from_request(request))


@router.get("/feedback-exports")
def list_exports(source_key: str, trading_date: date, request: Request, store: Store = Depends(store_dep)):
    principal = access_from_request(request); _permission(principal, "reader", source_key)
    result = []
    for row in store.db.execute("SELECT object_id FROM ml_object WHERE kind='integration_feedback_export' "
                                "AND json_extract(payload_json,'$.source_key')=? AND json_extract(payload_json,'$.date')=? ORDER BY rowid DESC",
                                (source_key, trading_date.isoformat())):
        try:
            p = owned_export(store, row[0], source_key, trading_date.isoformat(), principal)
        except PermissionError:
            continue
        result.append({k:p[k] for k in ("id", "name", "source_key", "date", "created_at", "actor", "status", "summary", "notice")})
    return dict(records=result, notice=NOTICE)


@router.get("/feedback-exports/{oid}/download")
def download(oid: str, source_key: str, trading_date: date, request: Request, store: Store = Depends(store_dep)):
    p = owned_export(store, oid, source_key, trading_date.isoformat(), access_from_request(request))
    issue = p["issue"]; verification = issue["verification"]
    lines = ["# "+p["name"], "", p["summary"], "", "导出人："+p["actor"], "处理事项："+issue["name"],
             "责任人："+issue["owner"], "问题说明："+issue["reason"], "处理证据："+issue["evidence"],
             f"核验：{verification['metric']}，原值{verification['before']}，对照值{verification['after']}，差值{verification['delta']} {verification['unit']}；{verification['outcome']}。",
             "", "引用资料：", *["- "+r["name"]+"："+r["notice"] for r in p["references"]], "", NOTICE]
    return Response("\n".join(lines), media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition":f'attachment; filename="feedback-{p["date"]}.md"'})


@router.get("/feedback-exports/{oid}")
def get_export(oid: str, source_key: str, trading_date: date, request: Request, store: Store = Depends(store_dep)):
    return owned_export(store, oid, source_key, trading_date.isoformat(), access_from_request(request))
