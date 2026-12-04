"""M06: fixed-scope pre-declaration eligibility, never a fifth model or inference.

Only stored model contracts, feature snapshots and source records are evidence.
The decision cutoff is independent of the historical bundle's display cutoff.
Receipts are append-only energy_action / energy_request records.
"""
from datetime import datetime
import json

from . import energy_model_services as models
from .energy_contracts import hours, instant
from .energy_store import action, command_result, digest, ident, now, opened, remember
from .energy_views import feature_name
from .knowledge_core import Access, require_role


OPERATION = "predeclaration_eligibility_v1"
FIELDS = {"source_id", "day", "cutoff", "mode", "context_key", "bundle_id",
          "decision_cutoff", "target_hours", "output_target", "model_id",
          "family", "asset_version"}
TARGETS = {"rt_minus_da_lmp": "实时价减日前价的价差", "corrected_rt_price": "基于固定日前基线的修正价格"}


def _access(access=None, actor=None, write=False):
    a = access or Access(principal=actor or "intranet", environments=("research",))
    require_role(a, "editor" if write else "reader")
    if "internal" not in a.visibilities or "research" not in a.environments or not ({"*", "energy_project"} & set(a.scopes)):
        raise PermissionError("当前身份无权读取内部量价研究资料")
    if actor is not None and a.principal != actor:
        raise PermissionError("回执身份必须与当前登录身份一致")
    return a


def _body(body):
    if not isinstance(body, dict) or set(body) - FIELDS:
        raise ValueError("请求含未登记内容；核验状态、文件、代码和身份由服务端确定")
    for k in ("source_id", "day", "cutoff", "mode", "context_key", "bundle_id", "decision_cutoff"):
        if not isinstance(body.get(k), str) or not body[k].strip() or len(body[k]) > 160:
            raise ValueError("请固定来源、业务日、结果版本和独立申报决策截止")
    if not isinstance(body.get("output_target", "rt_minus_da_lmp"), str) or body.get("output_target", "rt_minus_da_lmp") not in TARGETS:
        raise ValueError("请选择价差或基于固定基线的修正价格目标")
    decision = instant(body["decision_cutoff"])
    grid = hours(body["day"])
    selected = body.get("target_hours", [p["start"] for p in grid])
    if not isinstance(selected, list) or not 1 <= len(selected) <= 24 or any(not isinstance(t, str) for t in selected):
        raise ValueError("目标须为业务日内一至二十四个完整小时")
    selected = [instant(t) for t in selected]
    if len(set(selected)) != len(selected) or set(selected) - {p["start"] for p in grid}:
        raise ValueError("目标小时重复或不属于当前业务日")
    family = body.get("family", "registered_supervised")
    if family == "original_timesfm3" and not body.get("asset_version"):
        raise ValueError("共享模型须绑定已核对的资产版本，不能自动采用最新版本")
    selection = {k: v for k, v in body.items() if k in models.SCOPE | models.SELECT}
    selection["module"] = "price_update"
    models._body(selection)
    return selection, decision, [p for p in grid if p["start"] in selected]


def _problem(code, message):
    return {"code": code, "message": message}


def _bound_snapshots(c, run):
    inputs = json.loads(run["input_json"])
    ids = inputs.get("snapshots", [])
    if digest(inputs) != run["input_hash"] or not isinstance(ids, list) or not ids or any(not isinstance(x, str) for x in ids) or len(ids) != len(set(ids)):
        raise ValueError("原运行缺完整且内容一致的固定输入引用")
    rows = [dict(r) for oid in ids for r in c.execute("SELECT * FROM energy_feature_snapshot WHERE id=?", (oid,))]
    if len(rows) != len(ids):
        raise ValueError("原运行固定输入缺项，不能换成其他版本")
    return rows


def _inputs(c, source, model, baseline, point, cutoff, snapshots):
    """Validate exact snapshots and each feature's stored source evidence.

    input_evidence is optional stored provenance: one entry per feature with
    interval_ids + field, or kind=calendar / baseline. It is never request input.
    Unknown evidence is missing, and actual/reanalysis end times bound availability.
    """
    names = model["manifest"].get("feature_names", []) if model else []
    matching = [r for r in snapshots if r["start_at"] == point["start"]]
    issues = []
    snapshot = matching[0] if len(matching) == 1 else None
    valid = False
    provenance = {}
    availability = []
    if not snapshot:
        issues.append(_problem("input_missing" if not matching else "input_ambiguous", "缺此小时固定输入快照" if not matching else "此小时有多份输入，尚未明确绑定原版本"))
    else:
        provenance = json.loads(snapshot["provenance_json"])
        availability = json.loads(snapshot["availability_json"])
        try:
            if snapshot["end_at"] != point["end"] or instant(snapshot["cutoff_at"]) > cutoff:
                raise ValueError("输入快照区间或决策截止不一致")
            if provenance.get("source_hash") != source["content_hash"] or provenance.get("baseline_run_id") != (baseline["id"] if baseline else None):
                raise ValueError("输入快照与来源内容或固定日前基线不一致")
            models._validate_snapshots(model, [snapshot], cutoff, "strict",c=c)
            if provenance.get("publication_verified") is not True:
                raise ValueError("原输入没有已保存的发布时间核验记录")
            valid = True
        except (ValueError, KeyError, TypeError):
            issues.append(_problem("input_unverified", "输入快照的来源、顺序、缺值、发布时间或内容校验未通过"))
    evidence = provenance.get("input_evidence", [])
    if not isinstance(evidence, list):
        evidence = []
    items = []
    fields = {f["key"]: f for f in source["metadata"].get("fields", [])}
    for index, name in enumerate(names):
        label = feature_name(name, list(fields.values()))[0]
        at = availability[index] if index < len(availability) else None
        entry = evidence[index] if index < len(evidence) and isinstance(evidence[index], dict) else {}
        reason = "缺此特征的可得时点原件关联"; state = "missing"
        refs = entry.get("interval_ids", [])
        try:
            if at and instant(at) > cutoff:
                state, reason = "blocked", "特征在决策截止后才可得"
            elif entry.get("feature") != name or not at:
                pass
            elif entry.get("kind") == "calendar" and name in {"hour", "hour_sin", "hour_cos", "dayofweek", "month", "dayofyear", "is_weekend", "doy_sin", "doy_cos"}:
                state, reason = "available", "已登记日历输入与可得时点"
            elif entry.get("kind") == "baseline":
                bp = c.execute("SELECT 1 FROM energy_prediction WHERE run_id=? AND start_at=? AND end_at=?", (baseline["id"], point["start"], point["end"])).fetchone() if baseline else None
                if baseline and bp and entry.get("run_id") == baseline["id"] and baseline["origin"] == "inference" and baseline["mode"] == "strict" and instant(baseline["created_at"]) <= instant(at) <= cutoff and instant(baseline["cutoff_at"]) <= cutoff:
                    state, reason = "available", "绑定截止前的固定日前推理基线"
                else:
                    state, reason = "blocked", "基线输入缺严格事前运行或同小时结果"
            elif entry.get("kind") == "source" and isinstance(refs, list) and refs and len(refs) <= 10000 and all(isinstance(x, str) for x in refs):
                field = entry.get("field")
                definition = fields.get(field, {})
                if definition.get("role") not in ("actual", "reanalysis", "forecast"):
                    raise ValueError("unknown role")
                for rid in refs:
                    r = c.execute("SELECT * FROM energy_interval WHERE id=? AND source_id=?", (rid, source["id"])).fetchone()
                    if not r or field not in json.loads(r["values_json"]):
                        raise ValueError("foreign input")
                    published = json.loads(r["availability_json"]).get(field)
                    if not published or instant(published) > instant(at) or instant(published) > cutoff:
                        raise ValueError("unavailable")
                    if definition["role"] in ("actual", "reanalysis") and instant(r["end_at"]) > instant(published):
                        raise ValueError("future observation")
                    if definition["role"] == "forecast" and (not r["issued_at"] or instant(r["issued_at"]) > instant(published)):
                        raise ValueError("unknown issue")
                state, reason = "available", "来源原件与逐字段可得时点相符"
        except (ValueError, TypeError, KeyError):
            state, reason = "blocked", "来源、发布时间或观测结束时点不合法；不能提前使用未来实际"
        if state == "available" and not valid:
            state, reason = "blocked", "特征原件已关联，但所属输入快照整体核验未通过"
        items.append({"index": index, "name": label, "state": state, "available_at": at, "reason": reason})
    if not names:
        issues.append(_problem("feature_contract_missing", "缺所选模型的输入字段合同"))
    if any(i["state"] != "available" for i in items):
        issues.append(_problem("feature_evidence_missing", "部分特征缺证据或晚于独立决策截止，详见逐项核对"))
    return {"state": "available" if valid and names and not issues else "blocked" if snapshot else "missing", "snapshot_id": snapshot["id"] if snapshot else None, "items": items, "issues": issues}


def _inspect(c, body):
    selection, decision, grid = _body(body)
    scope, ctx, source, model, run, baseline = models._selection(c, selection, require_model=False)
    # _selection reads checked_context/bundle_context and validates all fixed runs.
    output = body.get("output_target", "rt_minus_da_lmp")
    scope = {**scope, "decision_cutoff": decision, "target_hours": [p["start"] for p in grid], "output_target": output}
    shared = selection.get("family") == "original_timesfm3"
    global_issues = []
    historical = {"name": "固定原结果，仅作事后研究参考", "run_id": run["id"] if run else None, "model_id": run["model_id"] if run else None, "points": [], "eligible_for_predeclaration": False}
    if run and not shared:
        selected_starts = set(scope["target_hours"])
        historical["points"] = [{"start": r["start_at"], "spread": r["correction"], "corrected_price": r["predicted"]} for r in c.execute("SELECT * FROM energy_prediction WHERE run_id=? ORDER BY start_at", (run["id"],)) if r["start_at"] in selected_starts]
    snapshots = []
    if shared:
        info = models._shared_inspect(c, selection)
        registry, version, _ = models._shared_registry(source, selection["asset_version"])
        task = next(t for t in registry["tasks"] if t["module_id"] == "price_update")
        horizon = task["native_horizon_hours"]
        contract = {}; model = {"manifest": {"feature_names": task["feature_names"]}}
        capability = {"family": "original_timesfm3", "model_id": None, "name": info["model"]["name"], "asset_version": version, "native_horizon_hours": horizon, "weight_ready": info["checkpoint"]["state"] == "verified", "strict_pit_supported": task.get("strict_pit_verified") is True, "dispatch_supported": info["inference"]["dispatch_supported"]}
        historical = {**historical, "run_id": None, "model_id": None, "asset_version": version, "points": [], "recorded_points_in_scope": info["historical"]["points"], "name": "原共享模型保存结果，尚未绑定为业务运行"}
        if scope["mode"] == "reconstruction":
            saved = models._shared_results(c, {**selection, "measure": "correction"})
            historical["points"] = [{"start": p["start"], "spread": p["correction"], "corrected_price": None} for p in saved["points"] if p["start"] in scope["target_hours"]]
            historical["recorded_points_in_scope"] = len(historical["points"])
        global_issues.extend(_problem("shared_dependency", r) for r in info["inference"]["reasons"])
    else:
        manifest = model["manifest"] if model else {}
        contract = manifest.get("inference_contract", {})
        horizon = contract.get("max_horizon_hours")
        horizon = horizon if type(horizon) is int and horizon > 0 else None
        artifact = models._artifact(c, source, model) if model else {"ready": False, "reason": "固定范围没有价差模型版本"}
        capability = {"family": "registered_supervised", "model_id": model["id"] if model else None, "name": model["name"] if model else "未绑定价差模型", "contract_hash": digest(manifest), "native_horizon_hours": horizon, "weight_ready": artifact["ready"], "strict_pit_supported": manifest.get("strict_pit_supported") is True, "dispatch_supported": models._dispatch_ready()}
        if not artifact["ready"]:
            global_issues.append(_problem("weights_unavailable", artifact["reason"]))
        if model and manifest.get("output", {}).get("addback_baseline") != "price_day":
            global_issues.append(_problem("baseline_contract_invalid", "价差模型的加回基线合同与日前价格任务不一致"))
        if model:
            if run and run["model_id"] == model["id"] and run["origin"] == "inference":
                try:
                    snapshots = _bound_snapshots(c, run)
                except ValueError:
                    global_issues.append(_problem("run_inputs_invalid", "原运行输入引用不完整或内容核验未通过"))
            else:
                snapshots = models._snapshot_rows(c, {**scope, "cutoff": decision, "mode": "strict"}, model, baseline)
    if not capability["strict_pit_supported"]:
        global_issues.append(_problem("pit_unverified", "所选模型没有严格事前输入资格证明"))
    if not capability["dispatch_supported"]:
        global_issues.append(_problem("dispatch_unavailable", "当前执行器尚不支持所选模型的固定版本委托"))
    if contract.get("predeclaration_supported") is not True or contract.get("output_target") != "rt_minus_da_lmp" or contract.get("interval_minutes") != 60 or contract.get("future_inputs_verified") is not True:
        global_issues.append(_problem("purpose_unverified", "所选价差模型未登记申报前用途、输出定义和未来小时输入合同"))
    if not horizon:
        global_issues.append(_problem("horizon_unknown", "原模型没有已登记的支持时距，不能将逐小时回放拼成整日预测"))
    if not baseline:
        global_issues.append(_problem("baseline_missing", "固定范围缺原日前价格基线"))
    elif baseline["origin"] != "inference" or baseline["mode"] != "strict" or instant(baseline["cutoff_at"]) > decision or instant(baseline["created_at"]) > decision:
        global_issues.append(_problem("baseline_unavailable", "固定日前基线没有截止前的严格推理记录；不以历史实际价格代替"))
    baseline_inputs = []; baseline_model = None
    if baseline and baseline["origin"] == "inference":
        try:
            baseline_inputs = _bound_snapshots(c, baseline)
            row = c.execute("SELECT * FROM energy_model WHERE id=? AND source_id=? AND module='price_day'", (baseline["model_id"], scope["source_id"])).fetchone()
            if not row:
                raise ValueError("missing model")
            baseline_model = {**dict(row), "manifest": json.loads(row["manifest"])}
            if baseline_model["manifest"].get("strict_pit_supported") is not True:
                raise ValueError("unverified model")
        except ValueError:
            global_issues.append(_problem("baseline_inputs_unverified", "原日前基线缺已验证的原输入与模型合同"))
    points = []
    for point in grid:
        issues = list(global_issues)
        lead = (datetime.fromisoformat(point["end"]) - datetime.fromisoformat(decision)).total_seconds() / 3600
        supported = horizon is not None and point["start"] >= decision and 0 < lead <= horizon
        if point["start"] < decision:
            issues.append(_problem("past_target", "该小时已在独立决策截止前开始，不属于申报前目标"))
        elif horizon is not None and not supported:
            issues.append(_problem("outside_horizon", "该小时超出从本次决策截止起算的原模型支持时距"))
        inputs = _inputs(c, source, model, baseline, point, decision, snapshots)
        issues.extend(inputs["issues"])
        if baseline and not c.execute("SELECT 1 FROM energy_prediction WHERE run_id=? AND start_at=? AND end_at=?", (baseline["id"], point["start"], point["end"])).fetchone():
            issues.append(_problem("baseline_hour_missing", "原日前基线缺此小时，不能借另一版本补齐"))
        if baseline_model:
            baseline_check = _inputs(c, source, baseline_model, None, point, instant(baseline["cutoff_at"]), baseline_inputs)
            if baseline_check["state"] != "available":
                issues.append(_problem("baseline_hour_inputs_unverified", "此小时日前基线的原输入未通过其自身决策截止核验"))
        points.append({**point, "lead_hours": lead, "within_supported_horizon": supported, "state": "available" if not issues else "missing" if not model and not shared else "blocked", "inputs": inputs, "issues": issues})
    count = sum(p["state"] == "available" for p in points)
    return {"operation": OPERATION, "scope": scope, "source_name": ctx["source_name"], "source_mode": source["metadata"].get("source_mode", "unknown"), "module": "price_update", "output": {"target": output, "name": TARGETS[output], "unit": "美元/MWh"}, "capability": capability,
            "baseline": {"run_id": baseline["id"], "model_id": baseline["model_id"], "origin": baseline["origin"], "cutoff": baseline["cutoff_at"]} if baseline else None,
            "state": "available" if count == len(points) else "partial" if count else "blocked", "summary": {"requested": len(points), "eligible": count, "blocked": len(points) - count, "within_supported_horizon": sum(p["within_supported_horizon"] for p in points)}, "hours": points,
            "historical_reference": historical, "legal_output": {"state": "not_executed" if count else "blocked", "points": [], "new_inference": False, "message": "这里只检查输入与模型资格；未调用模型，未生成新的申报前价差"}, "training": False, "rsi": False}


def inspect(path, body, access=None):
    _access(access)
    with opened(path) as c:
        return _inspect(c, body)


def save(path, body, actor, key, access=None):
    _access(access, actor, True)
    _body(body)
    if not isinstance(key, str) or not 8 <= len(key) <= 160:
        raise ValueError("操作标记无效，请重新发起核验")
    request = {"operation": OPERATION, "body": body}
    with opened(path, write=True) as c:
        previous = command_result(c, key, actor, request)
        if previous:
            return previous
        result = _inspect(c, body)
        receipt = {"receipt_id": ident("predeclaration"), "created_at": now(), "operation": OPERATION, "state": "checked", "result": result}
        action(c, actor, OPERATION, receipt["receipt_id"], {"operation": OPERATION, "scope": result["scope"], "receipt": receipt})
        remember(c, key, actor, request, receipt)
        return receipt


def get_receipt(path, receipt_id, actor, access=None):
    _access(access, actor)
    with opened(path) as c:
        row = c.execute("SELECT detail,actor FROM energy_action WHERE kind=? AND object_id=?", (OPERATION, receipt_id)).fetchone()
        if not row or row["actor"] != actor:
            raise ValueError("当前身份没有此核验回执，请从自己的检查记录进入")
        return json.loads(row["detail"])["receipt"]
