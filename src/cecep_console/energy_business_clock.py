"""T05 persistent family clock and atomic temporal guard.

Clock events lock started intervals; they never prove physical execution, data
publication, model inference or review observations. Revisions remain append-only
in the owning workflow. Call guard_adjustment inside the SAME write transaction
as saving the new version or admitting/committing a model job, not just at enqueue.
"""
from datetime import datetime
import json

from .energy_contracts import MODULES, instant, require_actor
from .energy_store import action, command_result, digest, ident, now, opened, remember
from .knowledge_core import Access, require_role


OPERATION = "business_clock_advanced_v1"
GUARD_OPERATION = "business_clock_guarded_v1"
SCOPE_FIELDS = {"plan_id", "source_id", "family_id"}
ADVANCE_FIELDS = SCOPE_FIELDS | {"clock_mode", "advance_to", "expected_revision", "reason", "confirmed"}
NOTICE = "时钟仅校验可调整时段，不证明输入已发布、模型已执行或业务已成交；未来修订必须另存版本并保留原基线。"


def _access(access=None, actor=None, write=False):
    a = access or Access(principal=actor or "intranet", environments=("research",))
    require_role(a, "editor" if write else "reader")
    if "internal" not in a.visibilities or "research" not in a.environments or not ({"*", "energy_project"} & set(a.scopes)):
        raise PermissionError("当前身份无权访问内部方案时钟")
    if actor is not None and a.principal != require_actor(actor):
        raise PermissionError("时钟推进身份须与当前登录身份一致")
    return a


def _time(value):
    return datetime.fromisoformat(instant(value))


def _scope(body):
    if not isinstance(body, dict) or set(body) != SCOPE_FIELDS or any(not isinstance(body[k], str) or not body[k].strip() or len(body[k]) > 160 for k in SCOPE_FIELDS):
        raise ValueError("请提供完整的固定方案、方案族和来源；不能自行声明操作时点或执行状态")
    return body


def _plans(c, scope):
    _scope(scope)
    selected = c.execute("SELECT * FROM energy_plan WHERE id=?", (scope["plan_id"],)).fetchone()
    if not selected or selected["source_id"] != scope["source_id"] or selected["family_id"] != scope["family_id"]:
        raise ValueError("方案不属于此来源或方案族，不能重绑业务时钟")
    selected = dict(selected); root = selected; seen = set(); lineage = [selected]
    while root["parent_id"]:
        if root["id"] in seen:
            raise ValueError("方案版本链不完整，请核对原方案")
        seen.add(root["id"])
        parent = c.execute("SELECT * FROM energy_plan WHERE id=?", (root["parent_id"],)).fetchone()
        if not parent or (parent["family_id"], parent["source_id"], parent["day"], parent["mode"]) != (selected["family_id"], selected["source_id"], selected["day"], selected["mode"]) or parent["version"] >= root["version"]:
            raise ValueError("方案版本链跨来源、日期或方案族，不能建立时钟")
        root = dict(parent)
        lineage.append(root)
    roots = c.execute("SELECT id FROM energy_plan WHERE family_id=? AND parent_id IS NULL", (selected["family_id"],)).fetchall()
    if len(roots) != 1 or roots[0]["id"] != root["id"]:
        raise ValueError("方案族没有唯一的原始方案，不能借新版本重置时钟")
    binding = {"anchor_plan_id": root["id"], "family_id": root["family_id"], "source_id": root["source_id"], "day": root["day"], "mode": root["mode"], "bundle_id": root["bundle_id"], "runs_hash": digest(json.loads(root["runs_json"])), "original_decision_cutoff": instant(root["cutoff_at"])}
    selected["_counterfactual_lineage"] = any(json.loads(p["analysis_json"]).get("counterfactual") is True or json.loads(p["analysis_json"]).get("adjustment_kind") == "counterfactual_research" for p in lineage)
    return selected, root, binding


def _ledger(c, binding):
    previous = None
    for row in c.execute("SELECT * FROM energy_action WHERE kind=? AND object_id=? ORDER BY id", (OPERATION, binding["family_id"])):
        try:
            event = json.loads(row["detail"])
            floor = previous["business_time"] if previous else binding["original_decision_cutoff"]
            if event["operation"] != OPERATION or event["binding"] != binding or event["revision"] != (previous["revision"] + 1 if previous else 1) or event["previous_event_id"] != (previous["event_id"] if previous else None) or event["clock_mode"] not in ("simulation", "business"):
                raise ValueError("invalid chain")
            if previous and event["clock_mode"] != previous["clock_mode"]:
                raise ValueError("changed mode")
            if _time(event["business_time"]) < _time(floor) or previous and _time(event["business_time"]) == _time(floor):
                raise ValueError("backward clock")
            previous = event
        except (ValueError, KeyError, TypeError):
            raise ValueError("已保存时钟记录的范围或推进顺序不一致，请核对原回执，暂不允许执行调整") from None
    return previous


def current_clock(c, scope):
    """Read durable family state; wall-clock and review times are separate fields."""
    selected, root, binding = _plans(c, scope)
    event = _ledger(c, binding)
    system_time = instant(now())
    persisted = event["business_time"] if event else None
    guard_floor = None
    for row in c.execute("SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id", (GUARD_OPERATION, binding["family_id"])):
        try:
            guard = json.loads(row["detail"])
            if not event or event["clock_mode"] != "business" or guard["binding"] != binding or guard["clock_revision"] > event["revision"] or guard_floor and _time(guard["cutoff"]) < _time(guard_floor):
                raise ValueError("invalid guard")
            guard_floor = instant(guard["cutoff"])
        except (ValueError, TypeError, KeyError):
            raise ValueError("已保存时段保护记录不一致，暂不允许执行调整") from None
    effective = max([persisted, system_time] + ([guard_floor] if guard_floor else []), key=_time) if event and event["clock_mode"] == "business" else persisted
    runs = json.loads(selected["runs_json"])
    executions = []
    for module, run_id in runs.items():
        if module not in MODULES:
            raise ValueError("方案引用了未登记的模型任务")
        if not run_id:
            continue
        run = c.execute("SELECT * FROM energy_run WHERE id=?", (run_id,)).fetchone()
        if not run or (run["source_id"], run["day"], run["module"]) != (selected["source_id"], selected["day"], module):
            raise ValueError("方案的原模型记录跨范围或缺失，不能替换为最新结果")
        executions.append({"name": MODULES[module]["name"], "origin": run["origin"], "model_executed_at": run["created_at"] if run["origin"] == "inference" else None, "recorded_at": run["created_at"], "input_cutoff": run["cutoff_at"]})
    observed = [r[0] for r in c.execute("SELECT observed_until FROM energy_review WHERE plan_id=?", (selected["id"],))]
    return {"scope": dict(scope), "binding": binding, "counterfactual_lineage": selected["_counterfactual_lineage"], "initialized": event is not None, "revision": event["revision"] if event else 0, "event_id": event["event_id"] if event else None,
            "clock_mode": event["clock_mode"] if event else None, "clock_name": {"simulation": "模拟业务时钟", "business": "真实业务时钟"}.get(event["clock_mode"] if event else None, "尚未启用时钟"),
            "system_time": system_time, "persisted_time": persisted, "business_time": persisted, "adjustment_cutoff": effective, "last_guard_cutoff": guard_floor, "original_decision_cutoff": binding["original_decision_cutoff"], "selected_decision_cutoff": instant(selected["cutoff_at"]),
            "review_observed_until": max(observed, key=_time) if observed else None, "model_records": executions, "publication_evidence_created": False, "physical_execution_confirmed": False, "notice": NOTICE}


def can_adjust(c, scope, target_hours, *, intent="execution"):
    """Temporal eligibility only. No client operation_at is accepted.

    Counterfactual eligibility is exclusively research; consumers must persist
    required_annotation on its new version and must not send it to execution.
    """
    if intent not in ("execution", "counterfactual"):
        raise ValueError("请选择未来执行调整或独立反事实研究")
    if not isinstance(target_hours, list) or not 1 <= len(target_hours) <= 24 or any(not isinstance(t, str) for t in target_hours):
        raise ValueError("请选择一至二十四个方案内目标小时")
    starts = [instant(t) for t in target_hours]
    if len(starts) != len(set(starts)):
        raise ValueError("目标小时不能重复")
    state = current_clock(c, scope)
    plan = c.execute("SELECT * FROM energy_plan WHERE id=?", (scope["plan_id"],)).fetchone()
    points = {instant(p["start"]): p for p in json.loads(plan["points_json"])}
    if set(starts) - set(points):
        raise ValueError("目标小时不属于此固定方案，不能跨日期或跨方案调整")
    archived = bool(c.execute("SELECT 1 FROM energy_archive WHERE plan_id=?", (plan["id"],)).fetchone())
    counterfactual_plan = state["counterfactual_lineage"]
    result = []
    for start in starts:
        temporal = state["adjustment_cutoff"] is not None and _time(start) > _time(state["adjustment_cutoff"])
        temporal = temporal and _time(start) > _time(state["selected_decision_cutoff"])
        blocked = "反事实版本不能转换为执行建议" if counterfactual_plan else "已归档版本不能改为新的执行调整" if archived else "请先明确启用并保存业务时钟" if not state["initialized"] else "该时段已经开始或已越过方案决策截止，原采用值必须保留" if not temporal else None
        allowed = intent == "counterfactual" or blocked is None
        result.append({"start": start, "end": instant(points[start]["end"]), "allowed": allowed, "execution_time_allowed": intent == "execution" and blocked is None, "state": "counterfactual" if intent == "counterfactual" else "future" if blocked is None else "locked", "reason": "只允许另存反事实研究，不属于真实或模拟执行" if intent == "counterfactual" else blocked or "尚未开始，可在其他资格核验通过后另存未来修订"})
    adjustment_kind = "counterfactual_research" if intent == "counterfactual" else "simulated_future_revision" if state["clock_mode"] == "simulation" else "business_future_revision"
    annotation = {"counterfactual": intent == "counterfactual", "adjustment_kind": adjustment_kind, "clock_revision": state["revision"], "clock_event_id": state["event_id"], "anchor_plan_id": state["binding"]["anchor_plan_id"], "original_bundle_id": state["binding"]["bundle_id"], "business_time": state["business_time"], "adjustment_cutoff": state["adjustment_cutoff"], "publication_evidence_created": False}
    return {"scope": dict(scope), "clock": state, "intent": intent, "allowed": all(p["allowed"] for p in result), "execution_time_allowed": all(p["execution_time_allowed"] for p in result), "hours": result, "adjustment_kind": adjustment_kind, "required_annotation": annotation, "requires_new_version": True, "requires_input_model_rule_checks": True, "physical_execution_confirmed": False}


def guard_adjustment(c, scope, target_hours, *, intent="execution"):
    """Call inside opened(write=True), immediately before the protected write.

    This preserves serialization against advances. A preview or a guard on a
    different connection is insufficient for model-result commit or revision.
    """
    if not c.in_transaction:
        raise ValueError("执行调整须在同一保存事务内重新核对持久时钟")
    result = can_adjust(c, scope, target_hours, intent=intent)
    if not result["allowed"]:
        blocked = next(p for p in result["hours"] if not p["allowed"])
        raise ValueError(blocked["reason"])
    state = result["clock"]
    if intent == "execution" and state["clock_mode"] == "business" and (not state["last_guard_cutoff"] or _time(state["adjustment_cutoff"]) > _time(state["last_guard_cutoff"])):
        # A committed adjustment remembers its observed boundary even if the
        # operating-system clock later moves backward. This is a protective
        # watermark in the same transaction, not simulated business execution.
        action(c, "system:business-clock-guard", GUARD_OPERATION, scope["family_id"], {"binding": state["binding"], "clock_revision": state["revision"], "cutoff": state["adjustment_cutoff"], "physical_execution_confirmed": False})
        state["last_guard_cutoff"] = state["adjustment_cutoff"]
    return result


def get_state(path, scope, access=None):
    _access(access)
    with opened(path) as c:
        return current_clock(c, scope)


def inspect_adjustment(path, body, access=None):
    _access(access)
    if not isinstance(body, dict) or set(body) - (SCOPE_FIELDS | {"target_hours", "intent"}):
        raise ValueError("核验请求含未登记字段，操作时点由服务端时钟确定")
    with opened(path) as c:
        return can_adjust(c, {k: body.get(k) for k in SCOPE_FIELDS}, body.get("target_hours"), intent=body.get("intent", "execution"))


def advance(path, body, actor, key, access=None):
    _access(access, actor, True)
    if not isinstance(body, dict) or set(body) - ADVANCE_FIELDS:
        raise ValueError("时钟请求含未登记字段，不能声明发布时间、模型执行或复盘结果")
    scope = _scope({k: body.get(k) for k in SCOPE_FIELDS})
    if body.get("confirmed") is not True:
        raise ValueError("请明确确认推进时钟，已开始时段将锁定执行调整")
    why = body.get("reason")
    if not isinstance(why, str) or not 3 <= len(why.strip()) <= 1200:
        raise ValueError("请填写至少三个字的时钟推进理由")
    mode = body.get("clock_mode")
    if not isinstance(mode, str) or mode not in ("simulation", "business"):
        raise ValueError("请选择模拟或真实业务时钟")
    if type(body.get("expected_revision")) is not int or body["expected_revision"] < 0:
        raise ValueError("请提供已读取的时钟版本，避免覆盖其他人的推进")
    if mode == "simulation" and (not isinstance(body.get("advance_to"), str) or not body["advance_to"]):
        raise ValueError("模拟推进须明确指定含时区的业务时点")
    if mode == "business" and "advance_to" in body:
        raise ValueError("真实业务时钟只能使用服务器当前时间，不能由页面指定")
    if not isinstance(key, str) or not 8 <= len(key) <= 160:
        raise ValueError("操作标记无效，请重新发起推进")
    request = {"operation": OPERATION, "scope": scope, "body": body}
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, request)
        if prior:
            return prior
        state = current_clock(c, scope)
        if state["counterfactual_lineage"]:
            raise ValueError("反事实方案及其后续版本仅作独立研究，不能推进执行时钟")
        if state["revision"] != body["expected_revision"]:
            raise ValueError("时钟已被推进，请读取当前状态后重新确认")
        if state["initialized"] and mode != state["clock_mode"]:
            raise ValueError("已启用时钟的模拟或真实属性不能转换，请保留原方案范围")
        target = instant(body["advance_to"]) if mode == "simulation" else state["system_time"]
        floor = max([state["persisted_time"] or state["original_decision_cutoff"]] + ([state["last_guard_cutoff"]] if state["last_guard_cutoff"] else []), key=_time)
        if _time(target) < _time(floor) or state["initialized"] and _time(target) == _time(floor):
            raise ValueError("业务时钟只能向前推进，不能倒退或重复推进到同一时点")
        event = {"operation": OPERATION, "event_id": ident("business_clock"), "previous_event_id": state["event_id"], "revision": state["revision"] + 1, "binding": state["binding"], "requested_from_plan_id": scope["plan_id"], "clock_mode": mode, "business_time": target, "system_recorded_at": state["system_time"], "reason": why.strip(), "publication_evidence_created": False, "physical_execution_confirmed": False}
        action(c, actor, OPERATION, scope["family_id"], event)
        result = {"receipt_id": event["event_id"], "operation": OPERATION, "state": "advanced", "message": "业务时钟已保存；已开始时段只允许独立反事实研究，原方案与原发布时间保持不变", "clock": current_clock(c, scope)}
        remember(c, key, actor, request, result)
        return result
