"""Fixed research candidates and honest project A/B/C comparison snapshots."""
from __future__ import annotations

import json
from statistics import mean

from .energy_contracts import finite, instant, require_actor
from .energy_context import bundle_context, retained_runs
from .energy_store import action, command_result, digest, encoded, ident, now, opened, remember, source
from .energy_workflow import plan_detail
from . import energy_strategies as strategies


GROUP_NAMES = {"A": "A · 企业原预测与原策略", "B": "B · 项目功率与同一企业策略", "C": "C · 项目量价与智能体研究策略"}
CALCULATION_VERSION = "1.0"
BODY_FIELDS = {"source_id", "day", "cutoff", "mode", "context_key", "purpose", "plan_id", "bundle_id", "review_id", "observed_until", "strategy_ids", "enterprise_forecast", "candidate_strategy_ids", "reason", "preview_hash"}


def _scope(c, body):
    if not isinstance(body, dict) or set(body) - BODY_FIELDS:
        raise ValueError("比较请求包含未登记字段，不能替换原值或隐藏策略参数")
    if any(not isinstance(body.get(k), str) or not body[k] for k in ("source_id", "day", "cutoff", "mode", "context_key")):
        raise ValueError("比较需固定来源、业务日、信息截止与研究模式")
    if body["mode"] not in ("strict", "reconstruction"):
        raise ValueError("请选择历史研究或严格时点核验")
    for key in ("plan_id", "bundle_id", "review_id", "preview_hash"):
        if body.get(key) is not None and (not isinstance(body[key], str) or not body[key] or len(body[key]) > 200):
            raise ValueError("比较关联对象须引用明确保存版本")
    p = plan_detail(c, body["plan_id"]) if body.get("plan_id") else None
    bundle = p["bundle_id"] if p else body.get("bundle_id")
    if not bundle:
        raise ValueError("请先选择固定方案或固定预测，比较不能自动跟随最新结果")
    if p and body.get("bundle_id") and body["bundle_id"] != p["bundle_id"]:
        raise ValueError("比较方案与固定预测不是同一版本")
    ctx = bundle_context(c, bundle)
    if (ctx["source_id"], ctx["day"], ctx["cutoff"], ctx["mode"]) != (body["source_id"], body["day"], instant(body["cutoff"]), body["mode"]) or body["context_key"] != ctx["context_key"]:
        raise ValueError("比较范围已变化，请返回固定方案或原预测范围")
    purpose = p["purpose"] if p else ctx["binding"]["purpose"]
    if body.get("purpose") and body["purpose"] != purpose:
        raise ValueError("比较用途与固定方案不一致")
    if p and (p["source_id"], p["day"], p["cutoff_at"], p["mode"]) != (ctx["source_id"], ctx["day"], ctx["cutoff"], ctx["mode"]):
        raise ValueError("方案与固定预测的范围不一致")
    refs = {x["key"]: x["run_id"] for x in ctx["coverage"]}
    if p and refs != p["runs"]:
        raise ValueError("方案未绑定同一组固定预测，不能改用最新运行")
    retained_runs(c, ctx, refs)
    review = None
    if body.get("review_id"):
        if not p:
            raise ValueError("复盘比较必须绑定原归档方案")
        r = c.execute("SELECT * FROM energy_review WHERE id=? AND plan_id=?", (body["review_id"], p["id"])).fetchone()
        if not r:
            raise ValueError("复盘不属于当前固定方案")
        review = dict(r)
    observed = instant(body.get("observed_until") or (review["observed_until"] if review else ctx["cutoff"]))
    if review and observed != review["observed_until"]:
        raise ValueError("已保存复盘须按其原实绩截止比较，另选截止需追加新复盘")
    scope = {"source_id": ctx["source_id"], "day": ctx["day"], "cutoff": ctx["cutoff"], "observed_until": observed,
             "mode": ctx["mode"], "purpose": purpose, "context_key": ctx["context_key"], "bundle_id": bundle,
             "plan_id": p["id"] if p else None, "plan_version": p["version"] if p else None, "review_id": review["id"] if review else None,
             "timezone": "UTC", "currency": "USD", "actual_targets": {"pv": "原模型口径光伏实际（负值截零仅作模型配对）", "price": "实时实际价格" if purpose == "intraday" else "日前实际价格"}}
    return ctx, p, review, scope, refs


def _actuals(c, ctx, scope, review):
    if review:
        samples = json.loads(review["samples_json"])
        return {p["start"]: {"pv": p.get("pv_actual"), "price": p.get("price_actual")} for p in samples}
    records = {r["start_at"]: r for r in c.execute("SELECT start_at,end_at,available_at FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<?", (ctx["source_id"], ctx["points"][0]["start"], ctx["points"][-1]["end"]))}
    from .energy_observations import observation_values
    metadata=source(c,ctx["source_id"])["metadata"]
    result = {}
    for p in ctx["points"]:
        r = records[p["start"]]
        visible = p["end"] <= scope["observed_until"]
        if scope["mode"] == "strict":
            visible = visible and bool(r["available_at"] and r["available_at"] <= scope["observed_until"])
        qualified=observation_values(metadata,p["values"])["values"];power=qualified.get("solar_actual_mw")
        result[p["start"]] = {"pv": max(0,power) if visible and power is not None else None, "price": qualified.get("rt_lmp" if scope["purpose"] == "intraday" else "dam_lmp") if visible else None}
    return result


def _metric(points, actuals, kind):
    samples = [(p[kind], actuals.get(p["start"], {}).get(kind)) for p in points]
    samples = [(a, b) for a, b in samples if a is not None and b is not None]
    return {"count": len(samples), "mae": mean(abs(a-b) for a, b in samples) if samples else None, "unit": strategies.VARIABLES[kind]["unit"]}


def _candidate(key, name, points, actuals, *, definition=None, missing=None, kind="technical_reference"):
    available = any(p["pv"] is not None or p["price"] is not None for p in points)
    return {"key": key, "name": name, "kind": kind, "status": "available" if available else "missing", "status_name": "研究参考可查看" if available else "缺对应保存结果",
            "points": points, "metrics": {k: _metric(points, actuals, k) for k in strategies.VARIABLES}, "missing": missing or [], "definition": definition or {}}


def _technical(ctx, plan, actuals, selected):
    def from_modules(pv, price):
        return [{"start": p["start"], "end": p["end"], "pv": (p["predictions"].get(pv) or {}).get("value"), "price": (p["predictions"].get(price) or {}).get("value")} for p in ctx["points"]]
    base, update = from_modules("pv_day", "price_day"), from_modules("pv_update", "price_update")
    result = [_candidate("baseline", "固定日前基线", base, actuals, definition={"forecast_source": "本项目固定日前功率与价格", "program": "identity_reference", "program_version": "1.0", "program_name": "按原参考值采用", "abc_group": False}),
              _candidate("updated", "固定日内修订", update, actuals, definition={"forecast_source": "同一基线绑定的原日内修订", "program": "identity_reference", "program_version": "1.0", "program_name": "按原参考值采用", "abc_group": False})]
    current = [{"start": p["start"], "end": p["end"], "pv": p["pv"], "price": p["price"]} for p in plan["points"]] if plan else update if ctx["binding"]["purpose"] == "intraday" else base
    if plan:
        result.append(_candidate("current", "当前人工方案参考" if any(bool(p["manual"]) for p in plan["points"]) else "当前固定方案参考", current, actuals,
                                 definition={"forecast_source": "所选方案第"+str(plan["version"])+"版", "program": "manual_reference" if any(bool(p["manual"]) for p in plan["points"]) else "identity_reference", "program_version": "1.0", "program_name": "按固定方案参考采用", "abc_group": False}))
    for strategy in selected:
        if strategy["origin"] not in ("research_reference", "project_agent"):
            raise ValueError("技术候选不可借用企业或外部策略名称替代其原始输入")
        if strategy["program"] == "manual_reference" and not (plan and any(bool(p["manual"]) for p in plan["points"])):
            result.append(_candidate("strategy:"+strategy["id"], strategy["name"], [], actuals, definition=_strategy_definition(strategy, "当前固定方案"), missing=["所选规则需有真实已保存人工参考"])); continue
        result.append(_candidate("strategy:"+strategy["id"], strategy["name"], strategies.apply_strategy(strategy, current), actuals, definition=_strategy_definition(strategy, "当前固定方案")))
    hashes = {}
    for candidate in result:
        h = digest(candidate["points"])
        candidate["distinct"] = h not in hashes
        candidate["same_as"] = hashes.get(h)
        hashes.setdefault(h, candidate["key"])
    return result


def _strategy_definition(s, forecast):
    return {"forecast_source": forecast, "strategy_id": s.get("id"), "strategy_name": s["name"], "strategy_version": s.get("version", 1), "program": s["program"], "program_name": s.get("program_name") or strategies.PROGRAMS[s["program"]]["name"],
            "program_version": s["program_version"], "parameters": s["parameters"], "basis": s["basis"], "rule_kind": "研究采用规则，非正式交易或已证实最优策略"}


def _enterprise(c, ctx, scope, value):
    if value is None:
        return [], ["尚未提供企业原预测及其字段来源，CAISO公开预报不作为企业A组"], None
    if not isinstance(value, dict) or set(value) - {"power_field", "price_field", "document_id"}:
        raise ValueError("企业原预测须引用已存字段及原件，不接受页面传入的假曲线")
    doc = strategies._document(c, ctx["source_id"], value.get("document_id"))
    policy = doc["applicability"] if doc else {}
    if policy.get("role") != "enterprise_forecast" or policy.get("verified") is not True or not policy.get("enterprise_name"):
        return [], ["企业原预测缺已核验原件和企业范围，不能以公开区域预报替代"], None
    metadata = source(c, ctx["source_id"])["metadata"]
    fields = {f["key"]: f for f in metadata["fields"]}
    selected = {"pv": value.get("power_field"), "price": value.get("price_field")}
    if any(field is not None and not isinstance(field, str) for field in selected.values()):
        raise ValueError("企业预测须选择已登记字段，不接受计算表达式")
    if not selected["pv"]:
        return [], ["企业原功率预测字段缺项"], None
    for key, field in selected.items():
        if not field:
            continue
        meta = fields.get(field, {})
        expected = ("MW",) if key == "pv" else ("美元/MWh", "USD/MWh")
        if meta.get("origin") != "enterprise" or meta.get("role") not in ("enterprise_forecast", "enterprise_reference") or meta.get("enterprise_name") != policy["enterprise_name"] or field not in policy.get("forecast_fields", []):
            return [], ["指定字段不是经原件核验的企业原预测，外部CAISO源预报只能作外部研究对照"], None
        if meta.get("unit") not in expected:
            return [], ["企业"+strategies.VARIABLES[key]["name"]+"的单位与所需"+expected[0]+"不一致"], None
    points = []
    availability = {r["start_at"]: json.loads(r["availability_json"]) for r in c.execute("SELECT start_at,availability_json FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<?", (ctx["source_id"], ctx["points"][0]["start"], ctx["points"][-1]["end"]))}
    for p in ctx["points"]:
        row = {"start": p["start"], "end": p["end"], "pv": None, "price": None}
        for key, field in selected.items():
            if field:
                timing = availability[p["start"]].get(field, {})
                known = scope["mode"] == "reconstruction" or isinstance(timing, dict) and bool(timing.get("available_at") and instant(timing["available_at"]) <= scope["cutoff"])
                raw = p["values"].get(field)
                row[key] = finite(raw) if known and raw is not None else None
        points.append(row)
    gaps = ["原发布时间未逐点证实，严格模式不使用未证实的企业预测"] if scope["mode"] == "strict" and not any(p["pv"] is not None for p in points) else []
    return points, gaps, policy["enterprise_name"]+" · 已绑定原预测"


def _group(key, points, actuals, strategy, missing, forecast):
    usable = strategy is not None and any(p.get("pv") is not None or p.get("price") is not None for p in points)
    if usable:
        points = strategies.apply_strategy(strategy, points)
    else:
        points = []
    missing = list(missing)
    if strategy and usable:
        for variable in strategy["definition"]["decision_variables"]:
            if not any(p[variable] is not None for p in points):
                missing.append(strategies.VARIABLES[variable]["name"]+"缺对应输入，仅阻断此分项")
    partial = usable and bool(missing)
    return {"key": key, "name": GROUP_NAMES[key], "status": "partial" if partial else "available" if usable else "missing", "status_name": "已有分项可比较，其余列缺" if partial else "研究参考可比较" if usable else "对应分组缺项", "definition": _strategy_definition(strategy, forecast) if strategy else {"forecast_source": forecast, "strategy_name": "缺已确认采用规则", "parameters": {}, "basis": {}},
            "points": points, "missing": missing, "metrics": {k: _metric(points, actuals, k) for k in strategies.VARIABLES}}


def _pair(left, right, actuals):
    lhs, rhs = {p["start"]: p for p in left["points"]}, {p["start"]: p for p in right["points"]}
    times = sorted(set(lhs) & set(rhs)); common = {}; metrics = {}
    points = []
    for start in times:
        a, b = lhs[start], rhs[start]
        points.append({"start": start, "pv_delta": a["pv"]-b["pv"] if a["pv"] is not None and b["pv"] is not None else None,
                       "price_delta": a["price"]-b["price"] if a["price"] is not None and b["price"] is not None else None})
    for kind in strategies.VARIABLES:
        eligible = [t for t in times if lhs[t][kind] is not None and rhs[t][kind] is not None and actuals.get(t, {}).get(kind) is not None]
        common[kind] = eligible
        lm = mean(abs(lhs[t][kind]-actuals[t][kind]) for t in eligible) if eligible else None
        rm = mean(abs(rhs[t][kind]-actuals[t][kind]) for t in eligible) if eligible else None
        metrics[kind] = {"count": len(eligible), "left_name": left["name"], "right_name": right["name"], "left_mae": lm, "right_mae": rm, "mae_delta": lm-rm if lm is not None else None, "unit": strategies.VARIABLES[kind]["unit"]}
    usable = any(p["pv_delta"] is not None or p["price_delta"] is not None for p in points)
    matched = any(common.values())
    missing = ([] if usable else ["比较所需两组参考值未齐"]) + ([] if matched else ["同目标共同实绩尚未齐；参考差量不当作收益或精度改善"])
    return {"key": left["key"]+"-"+right["key"], "name": left["key"]+" − "+right["key"], "status": "available" if matched else "partial" if usable else "missing", "status_name": "同样本误差可比较" if matched else "仅参考差量，缺共同实绩" if usable else "缺对应分组", "common": common, "points": points, "metrics": metrics, "missing": missing,
            "interpretation": "参考差量和同目标误差变化分别计算；误差变化为负表示该共同样本误差较小，不等于收益或因果证明。"}


def _preview(c, body):
    ctx, p, review, scope, refs = _scope(c, body)
    actuals = _actuals(c, ctx, scope, review)
    ids = body.get("strategy_ids", {})
    if not isinstance(ids, dict) or set(ids) - {"A", "B", "C"} or any(not isinstance(v, str) or not v for v in ids.values()):
        raise ValueError("请选择明确的A、B、C策略版本")
    selected = {k: strategies._get(c, v) for k, v in ids.items()}
    candidate_ids = body.get("candidate_strategy_ids", [])
    if not isinstance(candidate_ids, list) or len(candidate_ids) > 8 or any(not isinstance(x, str) or not x for x in candidate_ids) or len(set(candidate_ids)) != len(candidate_ids):
        raise ValueError("技术候选须选择有限、不重复的已存策略版本")
    optional = [strategies._get(c, oid) for oid in candidate_ids]
    for s in list(selected.values())+optional:
        if (s["source_id"], s["purpose"]) != (scope["source_id"], scope["purpose"]):
            raise ValueError("策略与比较来源或用途不同")
        if s["basis"].get("plan_id") and (not p or s["basis"]["plan_id"] != p["id"]):
            raise ValueError("该采用规则属于另一固定方案，不能换用当前人工版本")
    a, b = selected.get("A"), selected.get("B")
    if a and a["origin"] != "enterprise" or b and b["origin"] != "enterprise":
        raise ValueError("A和B只能采用同一已核验企业原策略，技术参考不能改名充作A或B")
    if a and b and a["id"] != b["id"]:
        raise ValueError("A/B策略版本及参数必须完全相同，不能混改策略后归因功率模型")
    a = a or b; b = b or a
    enterprise_points, enterprise_missing, enterprise_name = _enterprise(c, ctx, scope, body.get("enterprise_forecast"))
    policy_missing = []
    if a and scope["mode"] == "strict":
        document = strategies._document(c, scope["source_id"], a["document_id"])
        if not document.get("available_at") or instant(document["available_at"]) > scope["cutoff"]:
            a, b = None, None
            policy_missing.append("企业原策略的可得时点未由原件证实，不用于严格截止前的A/B采用")
    if a and enterprise_points:
        original = strategies._document(c, scope["source_id"], a["document_id"])["applicability"]
        forecast_doc = strategies._document(c, scope["source_id"], body["enterprise_forecast"]["document_id"])["applicability"]
        if original.get("enterprise_name") != forecast_doc.get("enterprise_name"):
            enterprise_points, enterprise_missing, enterprise_name = [], ["企业原预测与企业原策略的主体不同，不能混为同一A组"], None
    technical = _technical(ctx, p, actuals, optional)
    active = next((x["points"] for x in technical if x["key"] == "current"), next(x["points"] for x in technical if x["key"] == ("updated" if scope["purpose"] == "intraday" else "baseline")))
    model_power = {x["start"]: x["model_pv"] for x in p["points"]} if p else {x["start"]: x["pv"] for x in active}
    b_points = [{"start": x["start"], "end": x["end"], "pv": model_power[x["start"]], "price": next((e["price"] for e in enterprise_points if e["start"] == x["start"]), None)} for x in active]
    c_strategy = selected.get("C") or (strategies.plan_strategy(c, p) if p else None)
    if c_strategy and c_strategy["origin"] != "project_agent":
        raise ValueError("C须绑定真实已存智能体或人工方案采用规则，不能用普通版本改标签")
    a_missing = list(enterprise_missing) + policy_missing + ([] if a else ["缺经原件核验的企业原策略；未填默认交易比例"])
    b_missing = policy_missing + ([] if b else ["缺与A完全相同的企业原策略版本及参数"])
    groups = [_group("A", enterprise_points, actuals, a, a_missing, enterprise_name or "企业原预测缺项"),
              _group("B", b_points, actuals, b, b_missing, "项目固定功率；价格沿用企业原策略输入"),
              _group("C", active, actuals, c_strategy, [] if c_strategy else ["尚未选择已有成功智能体研判或已保存人工采用的固定方案"], "项目固定功率与价格，绑定所选方案")]
    by_group = {g["key"]: g for g in groups}
    pairs = [_pair(by_group[a], by_group[b], actuals) for a, b in (("B", "A"), ("C", "B"), ("C", "A"))]
    structured = {"purpose": "日前量价研究" if scope["purpose"] == "day_ahead" else "日内量价修订研究", "decision_variables": [{"key": k, **v} for k, v in strategies.VARIABLES.items()],
                  "adoption_rule": {"name": "按固定方案参考采用" if p else "按固定模型参考采用", "version": "1.0", "basis": "直接读取所选对象的采用值；不形成默认交易比例或费用", "plan_id": p["id"] if p else None},
                  "triggers": ["依据所选固定预测与方案，在同一小时核对量价参考"], "constraints": ["UTC小时与美元口径保持原始模型语义", "企业A/B/C与普通技术参考分开展示", "正式收益、申报和报价不以研究参考冒充"],
                  "missing": list(dict.fromkeys(x for g in groups for x in g["missing"])), "next_actions": ["先查看真实技术参考和同点差量", "企业原预测与原策略齐备后再完整比较A/B/C", "由人工明确修改、另存及确认归档"]}
    structured["risk_treatments"] = [] if not p else [{"id": r["id"], "evidence_id": r["evidence_id"], "start": r["start_at"], "state": r["state"], "reason": r["reason"], **json.loads(r["payload_json"])} for r in c.execute("SELECT * FROM energy_strategy_risk_action a WHERE plan_id=? AND (?='reconstruction' OR created_at<=?) AND NOT EXISTS(SELECT 1 FROM energy_strategy_risk_action n WHERE n.parent_id=a.id AND (?='reconstruction' OR n.created_at<=?)) ORDER BY rowid DESC LIMIT 12", (p["id"], scope["mode"], scope["cutoff"], scope["mode"], scope["cutoff"]))]
    facts = []
    if p:
        facts = [f for f in p["evidence"] if f.get("kind") in ("scope", "risk_statistic", "project_document", "manual")][:12]
    facts += [{"id": "comparison-contract", "kind": "calculation", "name": "共同样本比较口径", "text": "每一差量均为名称左组减右组；两组误差都在同一批小时对同一实际目标计算。没有执行收益核算。", "value": None, "unit": "", "start": None}]
    result = {"scope": scope, "structured_plan": structured, "candidates": technical, "groups": groups, "comparisons": pairs, "actuals": [{"start": t, **a} for t, a in actuals.items()], "money": {"available": False, "value": None, "missing": ["已核验主体与权益", "适用核算规则、费用与合同", "正式申报、计量及账单配对"]},
              "evidence": facts, "status_name": "研究参考已计算；缺项按组列示", "runs": refs, "source_of_actual": "固定已存复盘" if review else "按独立实绩截止配对原始资料",
              "calculation_protocol": {"name": "共同小时量价研究比较", "version": CALCULATION_VERSION, "reference_delta": "名称左组减右组", "error_delta": "在相同实际目标和共同小时上计算左组平均绝对误差减右组平均绝对误差", "money_calculated": False}}
    result["snapshot_hash"] = digest(result)
    return result, c_strategy


def preview(path, body):
    with opened(path) as c:
        return _preview(c, body)[0]


def capture(path, body, actor, key):
    actor = require_actor(actor)
    if not isinstance(body, dict):
        raise ValueError("请填写完整比较范围")
    strategies.text(body.get("reason"), "比较保存理由")
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, body)
        if prior:
            return prior
        result, derived = _preview(c, body)
        if body.get("preview_hash") and body["preview_hash"] != result["snapshot_hash"]:
            raise ValueError("比较预览已变化，请核对当前共同范围后再保存")
        if derived and not derived.get("id"):
            oid = strategies._insert(c, derived, actor)
            for group in result["groups"]:
                if group["key"] == "C":
                    group["definition"]["strategy_id"] = oid
        oid, at = ident("comparison"), now()
        scope = result["scope"]
        result["snapshot_hash"] = digest({k: v for k, v in result.items() if k != "snapshot_hash"})
        c.execute("INSERT INTO energy_comparison_snapshot VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (oid, at, actor, scope["source_id"], scope["plan_id"], scope["bundle_id"], scope["review_id"], scope["day"], scope["cutoff"], scope["observed_until"], scope["mode"], scope["purpose"], encoded(scope), encoded(result), result["snapshot_hash"]))
        for group in result["groups"]:
            c.execute("INSERT INTO energy_comparison_group VALUES(?,?,?,?,?,?)", (oid, group["key"], group["definition"].get("strategy_id"), "enterprise_original" if group["key"] == "A" else "project_power_enterprise_rule" if group["key"] == "B" else "project_quantity_price_agent_rule", group["status"], encoded(group["definition"])))
        for candidate in result["candidates"]:
            c.execute("INSERT INTO energy_comparison_candidate VALUES(?,?,?)", (oid, candidate["key"], candidate["definition"].get("strategy_id")))
        for module, run_id in result["runs"].items():
            if run_id:
                c.execute("INSERT INTO energy_comparison_run VALUES(?,?,?)", (oid, module, run_id))
        action(c, actor, "comparison_snapshot_saved", oid, {"plan_id": scope["plan_id"], "review_id": scope["review_id"], "snapshot_hash": result["snapshot_hash"], "formal_revenue": False, "reason": body["reason"]})
        response = {**result, "id": oid, "created_at": at, "message": "比较快照已保存，原方案、预测及旧复盘保持原值"}
        remember(c, key, actor, body, response)
        return response


def get(path, oid):
    with opened(path) as c:
        row = c.execute("SELECT * FROM energy_comparison_snapshot WHERE id=?", (oid,)).fetchone()
        if not row:
            raise ValueError("此比较快照不存在")
        result = json.loads(row["result_json"])
        if result["snapshot_hash"] != row["snapshot_hash"] or digest({k: v for k, v in result.items() if k != "snapshot_hash"}) != row["snapshot_hash"]:
            raise ValueError("比较快照与保存校验不一致，不能显示成当前重算结果")
        return {**result, "id": row["id"], "created_at": row["created_at"]}


def list_snapshots(path, source_id, plan_id=None, page=0, query=""):
    if type(page) is not int or page < 0:
        raise ValueError("比较分页不正确")
    with opened(path) as c:
        source(c, source_id)
        where, args = "source_id=?", [source_id]
        if plan_id:
            p = c.execute("SELECT id FROM energy_plan WHERE id=? AND source_id=?", (plan_id, source_id)).fetchone()
            if not p:
                raise ValueError("方案不属于所选来源")
            where += " AND plan_id=?"; args.append(plan_id)
        if query:
            where += " AND instr(day,?)>0"; args.append(str(query)[:80])
        total = c.execute("SELECT count(*) FROM energy_comparison_snapshot WHERE "+where, args).fetchone()[0]
        pages = max(1, (total+4)//5); page = min(page, pages-1)
        rows = c.execute("SELECT id,created_at,scope_json FROM energy_comparison_snapshot WHERE "+where+" ORDER BY rowid DESC LIMIT 5 OFFSET ?", args+[page*5]).fetchall()
        return {"items": [{"id": r["id"], "created_at": r["created_at"], "scope": json.loads(r["scope_json"]), "status_name": "固定研究比较"} for r in rows], "page": page, "pages": pages, "total": total}


def record_risk_action(path, body, actor, key):
    actor = require_actor(actor)
    if not isinstance(body, dict) or set(body) - {"source_id", "day", "cutoff", "mode", "context_key", "purpose", "bundle_id", "plan_id", "comparison_id", "parent_id", "evidence_id", "start", "state", "reason", "treatment", "clear_condition", "clearance_evidence"}:
        raise ValueError("风险处理请求包含未登记字段")
    reason = strategies.text(body.get("reason"), "风险处理理由")
    treatment = strategies.text(body.get("treatment"), "处理建议")
    clear = strategies.text(body.get("clear_condition"), "解除条件")
    if body.get("state") not in ("noted", "needs_review", "resolved"):
        raise ValueError("请选择记录、待复核或人工标记已处理")
    for name in ("comparison_id", "parent_id", "evidence_id"):
        if body.get(name) is not None and (not isinstance(body[name], str) or not body[name] or len(body[name]) > 200):
            raise ValueError("风险处理须引用具体对象和固定依据")
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, body)
        if prior:
            return prior
        scope_body = {k: body[k] for k in ("source_id", "day", "cutoff", "mode", "context_key", "purpose", "bundle_id", "plan_id") if k in body}
        _, p, _, _, _ = _scope(c, scope_body)
        if not p:
            raise ValueError("风险处理须绑定具体方案及其固定证据")
        facts = {f["id"]: f for f in p["evidence"]}
        fact = facts.get(body.get("evidence_id"))
        if not fact or fact.get("kind") not in ("risk_statistic", "relationship"):
            raise ValueError("风险对象须引用当前方案实际保存的风险或量价关系")
        start = instant(body["start"]) if body.get("start") else fact.get("start")
        if start and start not in {x["start"] for x in p["points"]}:
            raise ValueError("风险时段不属于当前方案")
        if fact.get("start") and start != fact["start"]:
            raise ValueError("风险处理与引用证据不是同一时段")
        if body.get("comparison_id"):
            match = c.execute("SELECT plan_id FROM energy_comparison_snapshot WHERE id=?", (body["comparison_id"],)).fetchone()
            if not match or match["plan_id"] != p["id"]:
                raise ValueError("风险处理不能引用另一方案的比较")
        parent = None
        if body.get("parent_id"):
            parent = c.execute("SELECT * FROM energy_strategy_risk_action WHERE id=?", (body["parent_id"],)).fetchone()
            if not parent or parent["plan_id"] != p["id"] or parent["evidence_id"] != body["evidence_id"] or parent["start_at"] != start:
                raise ValueError("风险后续处理须接续同一对象和时段")
            if c.execute("SELECT 1 FROM energy_strategy_risk_action WHERE parent_id=?", (parent["id"],)).fetchone():
                raise ValueError("风险已有后续处理，请查看最新记录")
        if body["state"] == "resolved":
            if not parent:
                raise ValueError("需先记录处理建议，再依据人工复核另存处理结论")
            evidence = body.get("clearance_evidence")
            if not isinstance(evidence, list) or not evidence or any(not isinstance(x, str) or x not in facts for x in evidence):
                raise ValueError("人工处理结论须引用当前固定依据，不能自动宣布风险消除")
        payload = {"treatment": treatment, "clear_condition": clear, "clearance_evidence": body.get("clearance_evidence", []), "risk_snapshot": fact,
                   "assessment": "人工记录，不表示模型或系统已经证明风险消除"}
        oid = ident("risk_action")
        c.execute("INSERT INTO energy_strategy_risk_action VALUES(?,?,?,?,?,?,?,?,?,?,?)", (oid, now(), actor, p["id"], body.get("comparison_id"), body.get("parent_id"), body["evidence_id"], start, body["state"], reason, encoded(payload)))
        action(c, actor, "research_risk_action_saved", oid, {"plan_id": p["id"], "evidence_id": body["evidence_id"], "state": body["state"], "reason": reason})
        result = {"id": oid, "message": "风险处理记录已追加，原方案与已归档数值未改变"}
        remember(c, key, actor, body, result)
        return result


def risk_actions(path, plan_id, page=0):
    if type(page) is not int or page < 0:
        raise ValueError("风险处理分页不正确")
    with opened(path) as c:
        plan_detail(c, plan_id)
        total = c.execute("SELECT count(*) FROM energy_strategy_risk_action WHERE plan_id=?", (plan_id,)).fetchone()[0]
        pages = max(1, (total+4)//5); page = min(page, pages-1)
        rows = c.execute("SELECT * FROM energy_strategy_risk_action WHERE plan_id=? ORDER BY rowid DESC LIMIT 5 OFFSET ?", (plan_id, page*5)).fetchall()
        return {"items": [{**{k: r[k] for k in ("id", "created_at", "parent_id", "evidence_id", "start_at", "state", "reason")}, "payload": json.loads(r["payload_json"]), "state_name": {"noted": "已记录处理建议", "needs_review": "待人工复核", "resolved": "人工标记已处理"}[r["state"]]} for r in rows], "page": page, "pages": pages, "total": total}
