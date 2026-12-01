"""Rule lifecycle and actual typed execution; HTTP identity cannot self-verify."""

from datetime import date
import json
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from .storage import Store, digest, encoded
from .serving import now
from .learning_api import store_dep
from . import rule_tools as rules

router = APIRouter(prefix="/api/v1/rules", tags=["policy-bound-rules"])


class Command(rules.Typed):
    action: Literal["draft", "test", "approve", "reject", "retire", "run"]
    rule_id: str = Field(default="", max_length=160)
    draft: rules.Draft | None = None
    input: rules.Input | None = None
    business_object_id: str | None = Field(default=None, max_length=160)
    market: str = Field(default="现货", min_length=1, max_length=160)
    region: str | None = Field(default=None, max_length=160)
    trading_date: date | None = None
    source_mode: Literal["synthetic", "public_reference", "production"] = "public_reference"
    actor: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=4000)
    key: str = Field(default="", max_length=160)
    confirmed: bool = False


@router.get("/catalog")
def catalog(request: Request, region: str | None = None, market: str | None = None, business_date: date | None = None,
            environment: Literal["research", "synthetic", "production"] = "research",
            store: Store = Depends(store_dep)):
    from .knowledge_core import access_from_request
    principal = access_from_request(request)
    if "reader" not in principal.roles:
        raise HTTPException(403, "当前身份没有规则目录读取权限")
    result = []
    for row in store.db.execute("SELECT rule_id FROM agent_rule ORDER BY rowid DESC"):
        try:
            rule = rules.rule_detail(store, row[0], principal)
        except (ValueError, PermissionError):
            continue
        if region and rule["region"] != region or market and rule["market"] != market:
            continue
        if business_date and not rule["effective_from"] <= business_date.isoformat() <= (rule["effective_to"] or "9999-12-31"):
            continue
        item = {k: rule[k] for k in ("id", "name", "version", "region", "market", "effective_from", "effective_to", "usage",
                                     "tool_name", "state", "state_name", "production_eligible", "clause", "latest_test", "notice")}
        try:
            rules.validate_for_scope(store, rule["id"], rule["market"], business_date.isoformat() if business_date else rule["effective_from"],
                                     environment, principal, rule["region"])
            item.update(can_use=True, eligibility_notice="当前范围的研究规则已通过样例与审核，执行仍需输入完整性校验。")
        except (ValueError, PermissionError) as exc:
            item.update(can_use=False, eligibility_notice=str(exc))
        result.append(item)
    return dict(rules=result, tools=[dict(key=rules.TOOL, name="光伏小时量价结算", notice="四个季度实绩与实时价齐备才结算；费用只读所选规则参数。")],
                capabilities=dict(research=True, production=False, can_draft="editor" in principal.roles,
                                  can_test="reviewer" in principal.roles, can_approve="publisher" in principal.roles,
                                  can_retire="reviewer" in principal.roles, can_run="reader" in principal.roles), notice=rules.NOTICE)


@router.get("/{rule_id}")
def detail(rule_id: str, request: Request, store: Store = Depends(store_dep)):
    from .knowledge_core import access_from_request
    principal = access_from_request(request)
    if "reader" not in principal.roles:
        raise HTTPException(403, "当前身份没有规则详情读取权限")
    try:
        return rules.rule_detail(store, rule_id, principal)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None


def business_inputs(store, object_id, market, day):
    """Restore the saved observation archive, never current CSV or default bids."""
    from .business_workflow import owned_settlement, owned_plan
    from . import data_flow, learning as ml, task_catalog as tc
    if market != "现货":
        raise ValueError("现有山东业务来源只支持现货研究规则，不能套用其他市场品种")
    source = "market:shandong"
    settlement = owned_settlement(store, object_id, source, day)
    payload = settlement["payload"]
    plan = owned_plan(store, payload["plan_id"], source, day)
    observation = ml.get_object(store, payload["observation_id"], "observation_match")
    if (observation["parent_id"] != plan["payload"]["record_id"]
            or observation["source_hash"] != payload["observation_source_hash"]
            or payload["record_id"] != plan["payload"]["record_id"]):
        raise ValueError("保存结算与方案或观测版本关联不一致")
    _, _, days = data_flow.source_version(store, observation["source_hash"])
    rows = days[day]
    observed = {p["slot"]: p["actual"] for p in observation["payload"]["points"]}
    result = []
    for h in plan["payload"]["hours"]:
        end = h["hour"]*4+3
        slots = range(end-3, end+1)
        if any(observed.get(s) != tc.target("pv_day_ahead_reference", rows, s) for s in slots):
            raise ValueError("归档观测与原始实际值不一致，不能执行规则")
        result.append(dict(hour=h["hour"], bid_mwh=h["bid_mwh"], actual_mw=[observed.get(s) for s in slots],
                           da_price=tc.hour_value(rows, end, "da_price"), rt_prices=[rows.get(s, {}).get("rt_price") for s in slots]))
    return dict(hours=result)


@router.post("/commands")
def command(body: Command, request: Request, store: Store = Depends(store_dep)):
    from .knowledge_core import access_from_request
    principal = access_from_request(request)
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "请从本站规则页面操作")
    request_hash = digest(dict(request=body.model_dump(mode="json"), principal=principal.principal))
    if body.key:
        store.db.execute("BEGIN IMMEDIATE")
        previous = store.db.execute("SELECT * FROM agent_rule_request WHERE request_key=?", (body.key,)).fetchone()
        if previous:
            store.db.rollback()
            if previous["request_hash"] != request_hash:
                raise ValueError("规则提交标记已用于另一请求，不能覆盖原操作")
            result = store.db.execute("SELECT * FROM agent_rule_request_result WHERE request_key=?", (body.key,)).fetchone()
            if not result:
                raise HTTPException(409, "该请求已经接收，完成状态尚待核验；不重复执行规则操作")
            response = json.loads(result["response_json"])
            if result["succeeded"]:
                if response.get("id") and body.action != "run":
                    rules.rule_detail(store, response["id"], principal)
                elif response.get("rule_id"):
                    rules.rule_detail(store, response["rule_id"], principal)
                return response
            raise HTTPException(response["status"], response["detail"])
        store.db.execute("INSERT INTO agent_rule_request VALUES(?,?,?,?,?)", (body.key, request_hash, principal.principal, body.action, now()))
        store.db.commit()
    try:
        result = execute(body, store, principal)
    except (ValueError, PermissionError, HTTPException) as exc:
        store.db.rollback()
        status = exc.status_code if isinstance(exc, HTTPException) else 403 if isinstance(exc, PermissionError) else 400
        message = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
        if body.key:
            store.db.execute("INSERT INTO agent_rule_request_result VALUES(?,?,?,?)", (body.key, 0, encoded(dict(status=status, detail=message)), now()))
            store.db.commit()
        raise HTTPException(status, message) from None
    if body.key:
        store.db.execute("INSERT INTO agent_rule_request_result VALUES(?,?,?,?)", (body.key, 1, encoded(result), now()))
        store.db.commit()
    return result


def execute(body, store, principal):
    if body.action in {"approve", "retire"} and not body.confirmed:
        raise ValueError("请明确确认已经核对规则条款、样例及适用范围后再执行审核或停用")
    if body.action == "draft":
        if body.draft is None:
            raise ValueError("请填写规则草稿、条款引用和手算样例")
        rules._role(principal,"editor")
        required={"fee_yuan_mwh","min_bid_mwh","deviation_tolerance_mwh","penalty_yuan_mwh"}
        if "parameters" not in body.draft.model_fields_set or not required <= body.draft.parameters.model_fields_set:
            raise ValueError("请逐项填写费用、最低申报量、偏差容许量和参考扣减，并在依据中说明研究假设；缺省不能代替零")
        return rules.create_rule(store, body.draft, body.actor, body.reason, principal)
    if not body.rule_id:
        raise ValueError("请选择规则包")
    if body.action == "test":
        return rules.test_rule(store, body.rule_id, body.actor, body.reason, principal)
    if body.action in {"approve", "reject", "retire"}:
        return rules.decide_rule(store, body.rule_id, body.action, body.actor, body.reason, principal)
    if not body.trading_date:
        raise ValueError("规则执行必须指定业务日期")
    if body.business_object_id:
        if body.input is not None or body.source_mode != "public_reference":
            raise ValueError("保存业务结算的输入必须恢复原快照，不能同时另传数据或更改为生产口径")
        inputs = business_inputs(store, body.business_object_id, body.market, body.trading_date.isoformat())
    elif body.input is not None:
        inputs = body.input.model_dump()
    else:
        raise ValueError("请选择保存的实际结算，或明确填写声明输入")
    return rules.run_rule(store, body.rule_id, inputs, body.market, body.trading_date.isoformat(), body.actor, body.reason,
                          body.source_mode, body.business_object_id, principal, region=body.region or ("山东" if body.business_object_id else None))
