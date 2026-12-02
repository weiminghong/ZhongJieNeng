"""Read-only context and evidence adapters shared by business knowledge queries."""

from dataclasses import replace
from datetime import date, datetime
import math

from . import learning as ml, task_catalog as tasks
from .knowledge_core import require_role
from .serving import now
from .storage import instant


def _value(command, key, default=None):
    return command.get(key, default) if isinstance(command, dict) else getattr(command, key, default)


def _scope(value):
    if hasattr(value, "model_dump"):
        value = value.model_dump(exclude_none=True)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("政策查询范围格式无效")
    return value


def require_source(access, source_key):
    require_role(access, "reader")
    if not source_key or ("*" not in access.scopes and source_key not in access.scopes):
        raise PermissionError("当前身份无权分析此数据范围")


def question_intent(question, object_kind=None):
    """Choose only presentation channels; no generated SQL or write dispatch."""
    text = str(question or "")
    markers = {
        "policy_query": ("政策", "条款", "文号", "法规", "细则", "原文", "规定"),
        "data_preparation": ("数据准备", "数据质量", "缺测", "字段", "21列", "数据来源", "日历", "供需", "输入数据"),
        "prediction_analysis": ("预测", "模型", "误差", "精度", "配对", "曲线"),
        "intraday_revision": ("日内", "修订", "截止", "基线"),
        "plan_analysis": ("方案", "申报", "量价", "测算", "费用", "金额", "核算"),
        "review": ("复盘", "复核", "偏差", "案例", "历史经验", "归因", "对账", "结算"),
    }
    matches = {kind for kind, words in markers.items() if any(word in text for word in words)}
    business_kind = {"business_plan": "plan_analysis", "business_settlement": "review",
                     "business_review_issue": "review", "intraday_revision": "intraday_revision"}.get(object_kind)
    operational = matches - {"policy_query"}
    if "prediction_analysis" in matches and "plan_analysis" in matches:
        intent = "comprehensive"
    elif business_kind:
        intent = business_kind
    elif "intraday_revision" in matches and operational <= {"intraday_revision", "prediction_analysis"}:
        intent = "intraday_revision"
    elif len(operational) > 1:
        intent = "comprehensive"
    elif operational:
        intent = next(iter(operational))
    elif "policy_query" in matches:
        intent = "policy_query"
    else:
        intent = "comprehensive"
    names = dict(policy_query="政策依据查询", data_preparation="数据准备核对", prediction_analysis="预测分析",
                 intraday_revision="日内修订对照", plan_analysis="方案依据与测算", review="复盘与经验核对",
                 comprehensive="综合业务分析")
    channels = ["documents", "relations"] if intent == "policy_query" else ["numeric", "documents", "relations"]
    if intent in {"review", "comprehensive"}:
        channels.append("cases")
    return dict(question_intent=intent, intent_name=names[intent], requested_evidence=channels)


def resolve_analysis_context(store, view, command, access):
    """Separate the source geography from an explicitly selected policy scope.

    The supplied view is the existing validated workspace snapshot. This function
    checks request/view consistency and never chooses a formal rule from geography.
    """
    source = view["source"]
    source_key = source["key"]
    require_source(access, source_key)
    day = date.fromisoformat(str(view["date"])).isoformat()
    for name, actual in (("source_key", source_key), ("date", day),
                         ("task_id", source.get("task"))):
        requested = _value(command, name)
        if requested is not None and str(requested) != str(actual):
            raise ValueError("请求与当前分析的来源、日期或任务不一致")
    for name in ("record_id", "model_id"):
        requested = _value(command, name)
        if requested and requested != view.get(name):
            raise ValueError("请求与当前保存预测或模型不一致")
    mode = _value(command, "mode", "post")
    until = _value(command, "until", "23:59")
    if mode not in {"post", "live", "replay"}:
        raise ValueError("分析查看方式无效")
    datetime.strptime(until, "%H:%M")
    captured_at = now()
    cutoff = instant(f"{day}T{until}:00+08:00") if mode == "replay" else captured_at
    if cutoff > captured_at:
        raise ValueError("分析截止不能晚于当前时间")
    policy = _scope(_value(command, "policy_scope"))
    policy_day = str(policy.get("business_date") or day)
    if policy_day != day:
        raise ValueError("政策业务日期须与当前分析日期一致")
    knowledge_at = instant(policy.get("knowledge_at") or cutoff)
    if knowledge_at > cutoff:
        raise ValueError("政策知识截止不能晚于当前分析可见时点")
    region = str(policy.get("region") or "").strip() or None
    market = str(policy.get("market") or "").strip() or None
    if any(len(v) > 100 for v in (region, market) if v):
        raise ValueError("政策地区或业务品种名称过长")
    selected = bool(region and market)
    metadata = view.get("metadata") or {}
    source_version = metadata.get("source_hash")
    record_id = view.get("record_id")
    if source.get("domain") == "market" and record_id:
        record = ml.get_object(store, record_id, "prediction")
        p = record["payload"]
        if p.get("date") != day or p.get("task") != source.get("task"):
            raise ValueError("保存预测不属于当前日期或任务")
        if source_version and record["source_hash"] != source_version:
            raise ValueError("保存预测与当前数据版本不一致")
        if view.get("model_id") and p.get("model_id") != view["model_id"]:
            raise ValueError("保存预测与当前模型不一致")
    slot = _value(command, "slot")
    if slot is not None and (isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot < 96):
        raise ValueError("所选分析时段无效")
    object_id = _value(command, "business_object_id")
    object_kind = None
    if object_id:
        obj = ml.get_object(store, object_id)
        payload = obj["payload"]
        object_kind = "intraday_revision" if obj["kind"] == "analysis" and payload.get("protocol") == "cutoff_projection_v1" else obj["kind"]
        if payload.get("source_key") != source_key or payload.get("date") != day:
            raise ValueError("分析对象不属于当前来源和日期")
        if obj["created_at"] > cutoff:
            raise ValueError("分析对象在当前可见时点尚未创建")
    intent = question_intent(_value(command, "question") or _value(command, "reason"), object_kind)
    return dict(
        source=source_key, source_key=source_key, source_name=source.get("name", ""),
        source_mode=source.get("source_mode"), source_version=source_version,
        prediction_source_version=metadata.get("prediction_source_version") or source_version,
        observation_source_version=metadata.get("observation_source_version"),
        data_region=source.get("region") or metadata.get("region"),
        date=day, business_date=day, task=source.get("task"), model=view.get("model_id"),
        model_id=view.get("model_id"), record=record_id, record_id=record_id,
        business_object=object_id, slot=slot, mode=mode, until=until,
        knowledge_at=knowledge_at, captured_at=captured_at, context_version=view.get("context_version"),
        allowed_environments=["research", "production"], **intent,
        policy_scope=dict(region=region, market=market, business_date=day,
                          knowledge_at=knowledge_at, scope_selected=selected,
                          applicability_checked=False,
                          notice=("按明确选择的地区与业务品种检索参考资料；主体资格和执行适用性另行核验。"
                                  if selected else "尚未明确规则适用范围；检索结果仅作通用知识参考，未作业务适用判定。")),
    )


def search_context_knowledge(store, question, context, access):
    """Search the authorized non-synthetic environment intersection in one call."""
    from .knowledge_core import search
    require_source(access, context["source_key"])
    scope = context["policy_scope"]
    environments = tuple(e for e in access.environments if e in {"research", "production"})
    filtered = replace(access, environments=environments)
    result = search(store, question, filtered, region=scope["region"], market=scope["market"],
                    business_date=scope["business_date"], knowledge_at=scope["knowledge_at"])
    result["notice"] = scope["notice"] + result.get("notice", "")
    result["policy_scope"] = scope
    result["trace"] = dict(context=context, retrieval=result.get("retrieval_trace"),
                           allowed_environments=list(environments), excluded_environments=["synthetic"])
    return result


def resolve_intraday_evidence(store, object_id, context, access):
    """Validate and return the saved revision without rerunning or changing it."""
    require_source(access, context["source_key"])
    obj = ml.get_object(store, object_id, "analysis")
    p = obj["payload"]
    if p.get("protocol") != "cutoff_projection_v1":
        raise ValueError("所选分析记录不是已保存的日内修订")
    if p.get("source_key") != context["source_key"] or p.get("date") != context["date"]:
        raise ValueError("日内修订不属于当前来源和日期")
    visible_at = context.get("knowledge_at") or now()
    if obj["created_at"] > visible_at:
        raise ValueError("日内修订在当前知识时点尚未创建")
    baseline = ml.get_object(store, p["baseline_id"], "prediction")
    bp = baseline["payload"]
    pairs = {"pv_day_ahead_reference": "pv_intraday_reference",
             "prebid_spread_reference": "intraday_spread_reference"}
    if (bp.get("date") != p["date"] or pairs.get(bp.get("task")) != p["task"]
            or bp.get("validation_only") or p.get("record_id") != baseline["id"]
            or baseline["source_hash"] != obj["source_hash"]):
        raise ValueError("日内修订与日前基线的日期、任务或数据版本不一致")
    if baseline.get("created_at") and baseline["created_at"] > visible_at:
        raise ValueError("日前基线在当前知识时点尚未创建")
    if context.get("source_version") and context["source_version"] != obj["source_hash"]:
        raise ValueError("日内修订与当前数据版本不一致")
    if context.get("record_id") and context["record_id"] != baseline["id"]:
        raise ValueError("日内修订不属于所选日前基线")
    if context.get("task") and context["task"] not in {bp["task"], p["task"]}:
        raise ValueError("日内修订不属于当前预测任务")
    model = ml.get_object(store, p["model_id"], "model")
    if model["payload"].get("task") != p["task"]:
        raise ValueError("日内修订绑定的模型任务不一致")
    clock = datetime.strptime(p["cutoff"], "%H:%M")
    cursor = (clock.hour * 60 + clock.minute) // 15
    if clock.minute % 15 or cursor >= 96:
        raise ValueError("日内修订截止不是有效的十五分钟边界")
    if context.get("mode") == "replay" and p["cutoff"] > context["until"]:
        raise ValueError("日内修订使用的输入晚于当前回放截止")
    grid = tasks.slots(p["task"])
    if sorted(v["slot"] for v in p["points"]) != grid:
        raise ValueError("日内修订时段不完整或重复")
    base = {v["slot"]: v["predicted"] for v in bp["points"]}
    points = []
    for item in p["points"]:
        q = dict(item)
        slot = q["slot"]
        start = slot // 4 * 4 if tasks.spec(p["task"])["hourly"] else slot
        future = start >= cursor
        if slot not in base or any(not isinstance(q.get(k), (int, float)) or not math.isfinite(q[k])
                                   for k in ("baseline", "revised", "delta")):
            raise ValueError("日内修订含缺失或无效预测值")
        if (q["baseline"] != base[slot] or bool(q.get("updated")) != future
                or not math.isclose(q["delta"], q["revised"] - q["baseline"], abs_tol=1e-9, rel_tol=1e-10)
                or (not future and (q["revised"] != q["baseline"] or q["delta"] != 0))):
            raise ValueError("日内修订改变了已执行基线或差量关联不一致")
        # The task slot denotes hour-end for hourly targets. Partial hours are not observable.
        if slot >= cursor:
            if q.get("actual") is not None:
                raise ValueError("日内修订包含截止后不可见的实际观测")
            q["actual"] = None
        elif q.get("actual") is not None and (not isinstance(q["actual"], (int, float)) or not math.isfinite(q["actual"])):
            raise ValueError("日内修订包含无效实际观测")
        points.append(q)
    return dict(id=obj["id"], created_at=obj["created_at"], source_hash=obj["source_hash"],
                source_key=p["source_key"], date=p["date"], name=p["name"],
                task=p["task"], model_id=p["model_id"], baseline_id=baseline["id"],
                baseline_task=bp["task"], baseline_model_id=bp["model_id"], cutoff=p["cutoff"],
                unit=p["unit"], points=points, updated_points=sum(v["updated"] for v in points),
                known_input=dict(source_hash=obj["source_hash"], observed_slots_before=cursor,
                                 feature_value_hash=p.get("feature_value_hash"),
                                 future_values_masked=True, original_publication_times_verified=False),
                notice=p["notice"], production_eligible=False)
