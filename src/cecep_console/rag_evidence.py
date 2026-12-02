"""Claim-level evidence over immutable business snapshots and authorized clauses."""
import copy
import json

from . import learning as ml
from .knowledge_core import get_clause, require_role
from .serving import now

PROTOCOL = "business_evidence_v1"


def readable_details(tool, view, business):
    """Expose allowlisted business values from saved tool outputs, never recompute them."""
    output, name = tool.get("output") or {}, tool["name"]
    result = dict(metrics=[], inputs=[], basis=[], tables=[])
    if not isinstance(output, dict):
        result["basis"] = [tool["summary"]]
        return result
    unit = view["source"]["unit"]
    def metrics(values, definitions, destination="metrics"):
        for key, label, value_unit in definitions:
            if key in values:
                result[destination].append(dict(label=label, value=values[key], unit=value_unit))
    def table(title, columns, rows):
        if rows:
            result["tables"].append(dict(title=title, columns=[dict(label=a, unit=b) for a,b in columns], rows=rows))
    if name == "核对预测与实际值":
        metrics(output.get("metrics", {}), [("n", "预测与实际配对时段", "个"), ("mae", "平均绝对误差", unit), ("rmse", "均方根误差", unit)])
        result["basis"].append("仅使用本次保存的预测与可见实际值配对；未配对时段不进入误差。")
    elif name == "核对所选时段":
        metrics(output, [("predicted", "模型预测", unit), ("actual", "实际观测", unit),
                         ("da_price", "日前小时对齐价格", "元/MWh"), ("rt_price", "实时价格", "元/MWh")])
        result["basis"].append("数值来自本次分析选定时段的保存快照；空值保持缺失。")
    elif name == "检查数据完整性":
        metrics(output, [("total", "目标时段", "个"), ("paired", "预测与实际已配对", "个"),
                         ("missing", "应到缺测", "个"), ("pending", "未来待到", "个")])
    elif name == "比较同口径版本":
        table("同口径版本比较", [("模型", ""), ("共同样本", "个"), ("平均绝对误差", unit), ("均方根误差", unit)],
              [[v["name"], v.get("n"), v.get("score", {}).get("mae"), v.get("score", {}).get("rmse")] for v in output.get("versions", [])])
    elif name == "核对偏差线索":
        result["metrics"].append(dict(label="本次核对的较大偏差时段", value=len(output.get("cases", [])), unit="个"))
        result["basis"].append("偏差表示数值不同，不能据此确认天气、设备或其他根因。")
    elif name == "核对21列供需与日历证据":
        groups, calendar = output.get("groups", []), output.get("calendar", [])
        hours = [h for h in output.get("hours", []) if h.get("visible")]
        result["metrics"].extend([
            dict(label="当前源日历", value=output.get("calendar_name"), unit=""),
            dict(label="已揭示源时段", value=len(output.get("source_lines", [])), unit="个"),
            dict(label="已揭示完整小时", value=len(hours), unit="个"),
        ])
        metrics(output.get("analysis_scope", {}), [("lookback", "历史窗口", "天")], "inputs")
        table("源文件预测与实际的分组对照", [("数据组", ""), ("单位", ""), ("配对时段", "个"),
              ("平均绝对误差", ""), ("均方根误差", ""), ("实际减源预测的均值", "")],
              [[g["name"], g["unit"], g.get("n"), g.get("mae"), g.get("rmse"), g.get("bias")] for g in groups])
        table("本次截止内的小时价格", [("时段", ""), ("日前价格", "元/MWh"), ("实时均价", "元/MWh"),
              ("实时减日前", "元/MWh"), ("日前价口径", ""), ("实时价格季度数", "个")],
              [[h["time"], h.get("da_price"), h.get("rt_price"), h.get("spread"), h.get("da_method"), h.get("rt_quarters")] for h in hours])
        table("目标日前的日历分组", [("日历类别", ""), ("历史天数", "天"), ("完整价格天数", "天"),
              ("日均实时价格均值", "元/MWh"), ("完整光伏配对天数", "天"), ("源光伏预测平均绝对误差", "MW")],
              [[g["name"], g.get("days"), g.get("complete_price_days"), g.get("mean_rt"), g.get("paired_pv_days"), g.get("source_pv_mae")] for g in calendar])
        result["basis"].extend(["此处误差比较源文件预测与源实际值，不是本系统模型精度。",
                               "小时表仅保留工具输出明确已揭示的时段；不足一小时的价格不补齐。",
                               output.get("physical_balance", {}).get("reason", "")])
    elif name == "核对保存的日内修订":
        metrics(output, [("updated_points", "截止后修订时段", "个"), ("cutoff", "输入截止", "")])
        result["basis"].append("沿用本次日内修订绑定的日前基线；已执行时段保持原值，截止后实际观测不进入证据。")

    plan = (business or {}).get("plan") or {}
    if name in {"核对业务对象快照", "核对保存的预计结果", "核对保存的结算复盘", "核对业务处理进展"} and plan:
        from .business_safety import assessment
        qualification = assessment(plan)
        result["basis"].extend([qualification["notice"], "参数依据：" + qualification["parameter_basis"],
                               "功率按时长估算电量属于已保存的研究假设，不是场站结算计量。"])
        params = plan.get("parameters", {})
        metrics(params, [("bid_ratio", "研究申报系数", "倍"), ("fee_yuan_mwh", "研究单位费用", "元/MWh"),
                         ("min_ratio", "系数下限", "倍"), ("max_ratio", "系数上限", "倍"),
                         ("ratio_step", "系数调整步长", "倍"), ("spread_threshold", "价差触发阈值", "元/MWh"),
                         ("max_bid_mwh", "研究每小时申报上限", "MWh")], "inputs")
        if params.get("hourly_ratios") is not None:
            table("保存的逐小时申报系数", [("时段", ""), ("研究申报系数", "倍")],
                  [[f"{h:02d}:00–{h+1:02d}:00", ratio] for h,ratio in enumerate(params["hourly_ratios"])])
        result["inputs"].extend([
            dict(label="负预测处理", value={"keep":"保留有符号原值", "clip_zero":"研究估算时截零"}.get(params.get("negative_power_handling"), "未保存处理依据"), unit=""),
            dict(label="研究申报方式", value={"manual":"按保存的申报系数", "spread_rule":"按保存的价差规则调整"}.get(params.get("mode"), "未保存申报方式"), unit=""),
        ])
        if plan.get("rule_snapshot"):
            result["basis"].append("采用本方案保存的研究规则版本；规则适用边界沿用保存记录。")
        else:
            result["basis"].append("保存方案没有独立偏差考核规则；原记录中的零占位不代表正式业务免考。")
        if name in {"核对业务对象快照", "核对保存的预计结果"}:
            estimated = plan.get("estimated", {})
            metrics(estimated, [("forecast_mwh", "预测功率估算电量", "MWh"), ("bid_mwh", "研究申报电量", "MWh"),
                                ("expected_value", "已有完整价格时段的预计金额", "元"), ("expected_fee", "全部目标时段研究预计费用", "元"),
                                ("priced_hours", "预计金额覆盖", "小时"), ("total_hours", "目标范围", "小时")])
            table("保存方案的逐小时预计", [("时段", ""), ("预测功率估算电量", "MWh"), ("研究申报电量", "MWh"),
                  ("日前预测价格", "元/MWh"), ("实时预测均价", "元/MWh"), ("预计金额", "元"), ("资料情况", "")],
                  [[h["time"], h.get("forecast_mwh"), h.get("bid_mwh"), h.get("da_forecast"), h.get("rt_forecast"),
                    h.get("expected_value"), h.get("missing_reason") or "价格输入齐备"] for h in plan.get("hours", [])])
            result["basis"].append(estimated.get("notice", ""))
            if plan.get("rule_snapshot"):
                metrics(estimated, [("expected_penalty", "保存研究规则的预计偏差费用", "元")])
        if name == "核对保存的结算复盘":
            actual, comparison = output.get("actual", {}), output.get("comparison", {})
            metrics(actual, [("settled_hours", "已有实绩核算时段", "小时"), ("excluded_hours", "排除时段", "小时"),
                             ("actual_mwh", "实际功率估算电量", "MWh"), ("bid_mwh", "同范围研究申报电量", "MWh"),
                             ("value", "已覆盖时段研究核算金额", "元"), ("full_day_value", "完整日研究核算金额", "元"),
                             ("reference", "同范围全实时研究对照", "元"), ("delta", "相对全实时对照差额", "元"),
                             ("fee", "研究核算费用", "元")])
            metrics(comparison, [("matched_hours", "预计与实绩可比时段", "小时"), ("expected_value", "可比时段预计金额", "元"),
                                 ("actual_value", "可比时段核算金额", "元"), ("delta", "核算减预计", "元"),
                                 ("power_effect", "电量差额项", "元"), ("price_effect", "价格差额项", "元"), ("fee_effect", "费用差额项", "元")])
            table("保存核算的逐小时明细", [("时段", ""), ("功率估算电量", "MWh"), ("研究申报电量", "MWh"),
                  ("日前价格", "元/MWh"), ("实时均价", "元/MWh"), ("研究核算金额", "元"), ("资料情况", "")],
                  [[h["time"], h.get("actual_mwh"), h.get("bid_mwh"), h.get("da_price"), h.get("rt_price"),
                    h.get("value"), "实绩资料齐备" if h.get("complete") else h.get("missing_reason") or "资料未齐"] for h in output.get("hours", [])])
            result["basis"].extend(["核算依据保存的观测版本；未覆盖时段不补零、不计入已覆盖金额。", comparison.get("notice", "")])
            if plan.get("rule_snapshot"):
                metrics(actual, [("penalty", "保存研究规则的核算偏差费用", "元")])
                metrics(comparison, [("penalty_effect", "偏差费用差额项", "元")])
        if name == "核对业务处理进展":
            state = output.get("state", {})
            result["metrics"].append(dict(label="处理进度", value={"pending":"待调查", "in_progress":"处理中", "resolved":"待验证", "verified":"已验证"}.get(state.get("state"), "状态待核对"), unit=""))
            verification = state.get("detail", {}).get("verification") or {}
            metrics(verification, [("delta", "已保存对照差额", "元")])
            result["basis"].append("处理完成声明与量化验证分别保存，状态更新不代表收益或精度改善。")
    result["basis"] = list(dict.fromkeys(x for x in [*result["basis"], output.get("notice"), output.get("reason")] if isinstance(x, str) and x))
    if not any(result.values()):
        result["basis"] = [tool["summary"]]
    return result


def build(view, command, analysis_context, tools, citations, policy, business=None):
    context = dict(analysis_context)
    context.update(source_key=view["source"]["key"], date=view["date"], task=view["source"]["task"],
                   model_id=view.get("model_id"), record_id=view.get("record_id"), slot=command.slot,
                   mode=command.mode, until=command.until,
                   source_hash=view.get("metadata", {}).get("source_hash"),
                   source_name=view["source"]["name"], task_name=view["source"]["task_name"])
    if business:
        context["source_hash"] = business.get("source_hash") or (business.get("plan") or {}).get("input_source_hash") or context["source_hash"]
        if business.get("kind") == "intraday_revision":
            context["task_name"] = "日内修订（绑定日前基线）"
    evidence, claims, gaps = [], [], []
    requested = analysis_context.get("requested_evidence")
    def wants(channel):
        return True if requested is None else bool(requested.get(channel)) if isinstance(requested, dict) else channel in requested

    def claim(title, text, kind, status, refs):
        claims.append(dict(id=f"claim-{len(claims)+1}", title=title, text=text,
                           kind=kind, status=status, evidence_ids=refs))

    def data_link(group=None, slot=None):
        task = context["task"]
        return dict(source_key=context["source_key"], date=context["date"], task_id=task,
                    model_id=context["model_id"], record_id=context["record_id"],
                    source_hash=context["source_hash"], slot=context["slot"] if slot is None else slot,
                    group=group or ("renewable" if "pv" in task else "price"),
                    mode=context["mode"], until=context["until"], basis=command.basis)

    for tool in tools:
        if not wants("numeric"):
            continue
        if tool["name"] in {"检索已发布政策条款", "检索同范围已确认案例与资料"}:
            continue
        eid = f"tool-{len(evidence)+1}"
        output = tool.get("output") or {}
        numerical = tool["name"] in {"核对预测与实际值", "比较同口径版本", "核对保存的日内修订", "核对保存的预计结果", "核对保存的结算复盘", "核算同范围量价参考"}
        points = output.get("points", output.get("cases", [])) if isinstance(output, dict) else []
        if isinstance(output, dict) and "slot" in output:
            points = [output]
        if tool["name"] == "核对业务对象快照" and business:
            points = (business.get("revision") or {}).get("points", [])
        item = dict(id=eid, kind="calculation" if numerical else "data", title=tool.get("display_name", tool["name"]),
                    summary=tool["summary"], data_link=data_link(slot=points[0].get("slot") if points else None),
                    points=copy.deepcopy(points), tool_name=tool["name"])
        item.update(readable_details(tool, view, business))
        if tool["name"] in {"核对保存的预计结果", "核对保存的结算复盘"}:
            item["unit"] = "元"
        elif tool["name"] in {"核对预测与实际值", "核对所选时段", "比较同口径版本", "核对偏差线索", "核对保存的日内修订"}:
            item["unit"] = view["source"]["unit"]
        if "21列" in tool["name"]:
            group = output.get("analysis_scope", {}).get("group", "all")
            aliases = {"pv":"renewable", "wind":"renewable", "import":"load", "nuclear":"other", "self":"other", "local":"other"}
            item["data_link"] = data_link(group=aliases.get(group, group) if group != "all" else None)
        if tool["name"] == "核对保存的结算复盘" and output.get("observation_source_hash"):
            item["data_link"]["source_hash"] = output["observation_source_hash"]
        evidence.append(item)
        missing = isinstance(output, dict) and output.get("status") in {"unavailable", "missing", "blocked"}
        claim(item["title"], item["summary"], "missing" if missing else "calculation" if numerical else "fact",
              "missing" if missing else "supported", [eid])
        if missing:
            gaps.append(output.get("reason", item["summary"]))

    for entry in citations:
        if entry.get("kind") == "business_object":
            continue
        eid = f"citation-{len(evidence)+1}"
        is_clause = bool(entry.get("citation"))
        if not wants("documents" if is_clause or entry.get("kind") == "reference_document" else "cases"):
            continue
        citation = dict(entry.get("citation") or {})
        if is_clause:
            citation.setdefault("clause_id", citation.get("id", entry["id"]))
        item = dict(id=eid, kind="clause" if is_clause else "case", title=entry["title"],
                    summary=entry.get("text", ""), citation=citation if is_clause else None,
                    source_reference=entry["id"], notice=entry.get("notice", ""),
                    environment=entry.get("environment"))
        if is_clause:
            item["context_clauses"] = [p for p in policy.get("context_clauses", [])
                                       if p.get("context_for") == citation.get("clause_id")]
        else:
            item["reference_type"] = entry.get("kind", "reference_document")
            item["basis"] = ["这条资料引用保持自己的来源和日期，不跳转到当前分析日期的原始数值。"]
            item["inputs"] = [dict(label="复核资料日期", value=entry["date"], unit="")] if entry.get("date") else []
        evidence.append(item)
        text = ("检索到相关原文，可查看完整条款与条件；本条引用不代表规则已适用或已经参与金额计算。"
                if is_clause else "找到同范围的已确认复核记录；人工意见保留为意见，不能据此确认本次偏差的原因。"
                if entry.get("kind") == "confirmed_case" else "找到补充参考资料，其内容不等于本次业务结论已得到验证。")
        heading = entry.get("clause_heading") if is_clause else None
        if heading and len(heading) > 60:
            heading = heading[:60] + "…"
        claim(heading or entry["title"], text, "reference", "conflict" if is_clause and policy.get("conflicts") else "partial", [eid])

    scope = analysis_context.get("policy_scope", {})
    if wants("documents") and not scope.get("applicability_checked", False):
        gaps.append("政策相关性与业务适用性分别判断；当前引用没有替代主体资格、规则条件及参数依据的核验。")
    if wants("documents") and not policy.get("hits"):
        gaps.append("本次未找到符合范围的已发布资料；数值分析保留，规则性结论暂缺依据。")
    if wants("documents") and policy.get("conflicts"):
        gaps.append("相关资料存在版本或适用冲突，尚不能形成可执行的规则结论。")
    if wants("numeric") and view["source"]["domain"] == "market":
        gaps.append("已有公开数据没有辐照、温度、云量和设备事件；不能据此确认天气或设备根因。")
    for gap in dict.fromkeys(gaps):
        claim("待补证据", gap, "missing", "missing", [])
    return dict(protocol=PROTOCOL, context=context, policy_scope=scope, claims=claims, evidence=evidence,
                gaps=list(dict.fromkeys(gaps)), retrieval=policy.get("trace", policy.get("retrieval_trace", {})),
                conflicts=policy.get("conflicts", []), historical_reconstruction=policy.get("historical_reconstruction", False))


def persist(store, analysis_id, bundle):
    def encoded(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    store.db.execute("INSERT INTO rag_retrieval_run VALUES(?,?,?,?,?,?)",
                     (analysis_id, PROTOCOL, encoded(bundle["context"]), encoded(bundle["retrieval"]), encoded(bundle["gaps"]), now()))
    for item in bundle["evidence"]:
        store.db.execute("INSERT INTO rag_evidence VALUES(?,?,?,?)", (analysis_id, item["id"], item["kind"], encoded(item)))
    for ordinal, item in enumerate(bundle["claims"]):
        store.db.execute("INSERT INTO rag_claim VALUES(?,?,?,?,?,?,?)",
                         (analysis_id, item["id"], item["kind"], item["status"], item["title"], item["text"], ordinal))
        for eid in item["evidence_ids"]:
            store.db.execute("INSERT INTO rag_claim_evidence VALUES(?,?,?)", (analysis_id, item["id"], eid))


def load(store, analysis_id, access):
    require_role(access, "reader")
    obj = ml.get_object(store, analysis_id, "analysis")
    payload = obj["payload"]
    if "*" not in access.scopes and payload.get("source_key") not in access.scopes:
        raise PermissionError("当前身份无权查看此分析范围")
    if payload.get("source_mode") == "synthetic" and "synthetic" not in access.environments:
        raise PermissionError("当前身份无权查看合成分析")
    if payload.get("source_mode") != "synthetic" and "research" not in access.environments:
        raise PermissionError("当前身份无权查看研究分析")
    business = payload.get("business_snapshot")
    if business and business.get("plan"):
        from .business_workflow import authorize_policy
        for saved in (business.get("plan"), business.get("settlement"), business.get("issue")):
            if saved and (saved.get("source_key") != payload.get("source_key") or saved.get("date") != payload.get("date")):
                raise ValueError("保存的业务证据不属于此分析的来源或日期")
        authorize_policy(store, business["plan"], access)
    bundle = payload.get("evidence_bundle")
    if not bundle:
        return dict(protocol="legacy", context={}, claims=[], evidence=[], gaps=["这份历史分析尚无逐条证据关联，请按原保存记录查看。"])
    for item in bundle["evidence"]:
        if item["kind"] == "clause":
            get_clause(store, item["citation"]["clause_id"], access, require_published=False)
            for adjacent in item.get("context_clauses", []):
                get_clause(store, adjacent.get("clause_id", adjacent.get("id")), access, require_published=False)
        elif item["kind"] == "case" and item.get("reference_type") == "confirmed_case":
            case = ml.get_object(store, item["source_reference"], "knowledge_case")
            saved = case["payload"]
            if (saved.get("source_key") != payload.get("source_key") or saved.get("task") != payload.get("task")
                    or saved.get("source_mode") != payload.get("source_mode") or saved.get("date", "") > payload.get("date", "")
                    or case["created_at"] > obj["created_at"]):
                raise ValueError("复核案例的来源、任务或日期与保存分析不一致")
    return copy.deepcopy(bundle)


def append_graph(store, analysis_id, access, cutoff, nodes, edges, max_nodes=500):
    """Project only stored claim/evidence links; callers validate the complete bundle first."""
    from .knowledge_core import get_clause, get_version
    row = store.db.execute("SELECT * FROM ml_object WHERE object_id=? AND kind='analysis' AND created_at<=?", (analysis_id, cutoff)).fetchone()
    if row is None or analysis_id not in nodes:
        return False
    bundle = load(store, analysis_id, access)
    if bundle.get("protocol") == "legacy":
        return False
    base = dict(authority="enterprise", environment="research", visibility="internal")
    truncated = False
    edge_ids = {e["id"] for e in edges}
    def node(oid, name, kind, **metadata):
        nonlocal truncated
        if oid not in nodes and len(nodes) >= max_nodes:
            truncated = True
            return False
        nodes.setdefault(oid, dict(id=oid, name=name, type=kind, **{**base, **metadata}))
        return True
    def edge(source, target, relation, name, evidence=None):
        key = source + ":" + relation + ":" + target
        if source in nodes and target in nodes and key not in edge_ids:
            edges.append(dict(id=key, source=source, target=target, relation=relation, name=name,
                              status="saved_reference", evidence=evidence or dict(known_at=row["created_at"], text="本次分析保存的明确证据关联")))
            edge_ids.add(key)
    index = {e["id"]:e for e in bundle.get("evidence", [])}
    for claim in bundle.get("claims", []):
        cid = analysis_id + ":" + claim["id"]
        if not node(cid, claim["title"], "evidence_claim", state=claim["status"]):
            break
        edge(analysis_id, cid, "has_claim", "保存分析结论", dict(text=claim["text"], known_at=row["created_at"]))
        for ref in claim["evidence_ids"]:
            item = index[ref]
            eid = analysis_id + ":" + item["id"]
            if not node(eid, item["title"], "evidence_" + item["kind"]):
                continue
            edge(cid, eid, "supported_by", "依据保存证据", dict(text=item["summary"], known_at=row["created_at"]))
            if item["kind"] in {"data", "calculation"}:
                target = bundle["context"].get("business_object") or bundle["context"].get("record_id")
                if target:
                    edge(eid, target, "uses_saved_object", "读取保存的业务输入")
            elif item["kind"] == "clause":
                references = [(item["citation"]["clause_id"], "cites_clause", "引用原文条款")]
                references.extend((c.get("clause_id", c.get("id")), "clause_context", "核对相关原文条件") for c in item.get("context_clauses", []))
                for clause_id, relation, label in references:
                    # Neighbor text receives an independent permission/time check.
                    clause = get_clause(store, clause_id, access, require_published=False, knowledge_at=cutoff)
                    if clause["environment"] == "synthetic":
                        continue
                    metadata = {k:clause[k] for k in ("authority", "environment", "visibility")}
                    if not node(clause_id, clause["heading"], "clause", **metadata):
                        continue
                    edge(eid, clause_id, relation, label, dict(citation=clause["citation"], known_at=row["created_at"]))
                    version = get_version(store, clause["version_id"], access, knowledge_at=cutoff)
                    if node(version["id"], version["title"] + f" · 第{version['version']}版", "document_version", **metadata):
                        edge(version["id"], clause_id, "contains", "原文条款")
                    if node(version["document_id"], version["title"], "document", **metadata):
                        edge(version["document_id"], version["id"], "has_version", "资料版本")
    return truncated
