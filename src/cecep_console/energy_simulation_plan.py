"""Pure plan inputs from one already-disclosed simulation context.

No database, latest-run lookup, historical D-day curve or wall clock is used here.
Model values and automatic business references remain separate from human edits.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import math

from .energy_contracts import MODULES, digest, finite, instant

PROTOCOL = "simulation_plan_input_v2"


def make_plan_input(ctx, purpose):
    """Return fixed PlanPoint-compatible values, evidence and business scope.

    Decision plans contain only unexecuted intervals at this frozen cutoff.
    Counterfactual study must be explicitly requested and is not executable use.
    """
    if not isinstance(ctx, dict) or purpose not in ("day_ahead", "intraday", "counterfactual"):
        raise ValueError("请选择日前准备、日内调整或明确的反事实研究用途")
    sim = ctx.get("simulation")
    if ctx.get('execution_contract',{}).get('qualified') is False:
        raise ValueError('本轮模型调用与原四任务合同不一致，不能将已隔离的研究变体用于新方案；旧方案原记录保留。')
    if not isinstance(sim, dict) or not isinstance(sim.get("id"), str) or not sim["id"] or (sim.get("historical_outputs_used") is not False and not (sim.get('fixed_day_ahead_references') is True and sim.get('historical_intraday_outputs_used') is False)):
        raise ValueError("方案须使用当前仿真轮次，不能以原D日保存曲线替代本轮预测")
    if any(not isinstance(ctx.get(k), str) or not ctx[k] for k in ("source_id", "day", "cutoff", "context_key")):
        raise ValueError("本轮来源、目标日、信息截止和固定版本不完整")
    try: day = date.fromisoformat(ctx["day"]).isoformat()
    except (ValueError, TypeError): raise ValueError("本轮目标日格式不正确") from None
    cutoff = instant(ctx["cutoff"])
    if sim.get("business_time") and instant(sim["business_time"]) != cutoff:
        raise ValueError("方案输入截止与本轮模拟业务时刻不同，不能把迟到结果贴到当前时点")
    coverage = ctx.get("coverage")
    if not isinstance(coverage, list): raise ValueError("本轮预测运行目录不完整")
    refs = {}
    contracts = {}
    for entry in coverage:
        if not isinstance(entry, dict) or not isinstance(entry.get("key"), str) or entry["key"] not in MODULES or entry["key"] in contracts:
            raise ValueError("本轮预测任务目录重复或含未知任务")
        key = entry["key"]; contracts[key] = entry
        rid = entry.get("run_id")
        if rid is not None and (not isinstance(rid, str) or not rid): raise ValueError("本轮运行引用不完整")
        refs[key] = rid
    if set(contracts) != set(MODULES): raise ValueError("本轮须分别登记四项任务的实际状态，缺项不能藏起")
    rows = ctx.get("points")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 24: raise ValueError("当前方案需要本轮原生小时区间，不复制或拼造时段")
    selected = []; seen = set()
    for row in rows:
        if not isinstance(row, dict): raise ValueError("本轮目标区间结构不完整")
        start, end = instant(row.get("start")), instant(row.get("end"))
        dt = datetime.fromisoformat(start)
        if start[:10] != day or datetime.fromisoformat(end)-dt != timedelta(hours=1) or dt.minute or dt.second or dt.microsecond or start in seen:
            raise ValueError("方案目标须为同一UTC业务日中不重复的原生小时")
        seen.add(start)
        if purpose == "counterfactual" or (start>cutoff if purpose=='intraday' else start>=cutoff):
            selected.append((start, end, row))
    selected.sort(key=lambda x: x[0])
    if not selected: raise ValueError("本轮已无未执行区间；事后研究须明确选择反事实用途")
    gaps = {}; facts = []; points = []
    def gap(key, name, reason, start=None, module=None):
        item = gaps.setdefault(key, {"key": key, "name": name, "reason": reason, "module": module, "starts": [], "state": "missing"})
        if start and start not in item["starts"]: item["starts"].append(start)
    def fact(key, name, value, unit, start, **extra):
        facts.append({"id": "sim-plan-"+digest([sim["id"], ctx["context_key"], key, start])[:24], "kind": "prediction", "name": name, "value": value, "unit": unit, "start": start,
                      "text": "本轮已保存模型输出，原始预测与人工采用分开。", "simulation_id": sim["id"], **extra})
    def prediction(row, module, start):
        item = (row.get("predictions") or {}).get(module)
        if item is None: return None
        if not refs.get(module):
            gap("unbound-"+module, MODULES[module]["name"]+"缺运行依据", "孤立数值没有本轮真实运行引用，未当作已执行预测采用。", start, module); return None
        if not isinstance(item, dict):
            gap("invalid-"+module, MODULES[module]["name"]+"结果结构缺项", "此分项没有可核对的本轮输出结构。", start, module); return None
        fixed=module.endswith('day') and contracts[module].get('fixed_saved_reference') is True and sim.get('fixed_day_ahead_references') is True
        if not fixed and (contracts[module].get("origin") not in (None, "inference") or item.get("origin") not in (None, "inference")):
            gap("recorded-"+module, MODULES[module]["name"]+"不是本轮新预测", "历史保存输出不能替代本轮真实调用。", start, module); return None
        try:
            for k in ("value", "raw", "baseline", "correction"):
                if item.get(k) is not None: finite(item[k])
        except ValueError:
            gap("invalid-"+module, MODULES[module]["name"]+"数值不合格", "此分项不是有限数值，保留其他真实分项，不填零。", start, module); return None
        if item.get("run_id") and item["run_id"] != refs[module]:
            gap("wrong-run-"+module, MODULES[module]["name"]+"版本不一致", "同一点引用与本轮固定运行不一致，未换用其他版本。", start, module); return None
        return item
    def level(row, module, start):
        item = prediction(row, module, start)
        if item is None or item.get("value") is None: return None
        value = finite(item["value"])
        fact(module, start[11:16]+" · "+MODULES[module]["name"], value, MODULES[module]["unit"], start, run_id=refs[module], quantity="pv" if module == "pv_day" else "price")
        return value
    def updated(row, module, baseline_module, baseline, start):
        item = prediction(row, module, start)
        if item is None: return None, None
        correction = item.get("correction") if item.get("correction") is not None else item.get("raw")
        bound = item.get("baseline")
        expected_ref = contracts[module].get("baseline_run_id") or contracts[module].get("baseline_id")
        if baseline is None or bound is None or correction is None or not refs.get(baseline_module) or expected_ref and expected_ref != refs[baseline_module]:
            gap("baseline-"+module, MODULES[module]["name"]+"缺同点原基线", "修订必须保留本轮同点基线和真实修正量，未借历史或其他运行补齐。", start, module); return None, None
        expected = finite(bound)+finite(correction)
        if module == "pv_update": expected = max(0, expected)
        if not math.isclose(bound, baseline, rel_tol=1e-9, abs_tol=1e-7) or item.get("value") is not None and not math.isclose(item["value"], expected, rel_tol=1e-9, abs_tol=1e-7) or item.get("raw") is not None and item.get("correction") is not None and not math.isclose(item["raw"], correction, rel_tol=1e-9, abs_tol=1e-7):
            gap("coherence-"+module, MODULES[module]["name"]+"加回关系不一致", "模型原值、修正量与当前固定基线不能相互对应，未静默改写结果。", start, module); return None, None
        value = finite(item["value"]) if item.get("value") is not None else expected
        fact(module, start[11:16]+" · "+MODULES[module]["name"], value, MODULES[module]["unit"], start, run_id=refs[module], baseline_run_id=refs[baseline_module], quantity="pv" if module == "pv_update" else "price")
        fact(module+"-raw", start[11:16]+" · "+("原始功率残差" if module == "pv_update" else "预测实时减日前价差"), correction, MODULES[module]["unit"], start, run_id=refs[module], quantity="pv_correction" if module == "pv_update" else "spread")
        return value, finite(correction)
    def clearing(row, start):
        proof = (row.get("field_availability") or {}).get("dam_lmp")
        if not isinstance(proof, dict) or proof.get("available") is not True: return None, None
        released = proof.get("simulated_available_at")
        if not released or instant(released) > cutoff: return None, None
        issued = proof.get("original_issued_at")
        if issued and instant(issued) > cutoff: return None, None
        values = row.get("observation_values")
        if not isinstance(values, dict) or "dam_lmp" not in values: values = row.get("values") or {}
        value = values.get("dam_lmp")
        try: return (finite(value), dict(proof)) if value is not None else (None, dict(proof))
        except ValueError:
            gap("invalid-clearing", "日前出清锚点数值缺项", "已揭示标记未对应有效出清数值，未补零。", start, "price_update"); return None, dict(proof)
    intraday = purpose == "intraday" or purpose == "counterfactual" and sim.get("phase") != "day_ahead"
    predeclared = purpose == "day_ahead" and contracts["price_update"].get("stage") == "pre_declaration" and contracts["price_update"].get("pre_declaration_qualified") is True and contracts["price_update"].get("input_qualified") is True
    for start, end, row in selected:
        bp, bd = level(row, "pv_day", start), level(row, "price_day", start)
        up, residual = updated(row, "pv_update", "pv_day", bp, start) if intraday else (None, None)
        ui, spread = updated(row, "price_update", "price_day", bd, start) if intraday else (None, None)
        pre_reference = None
        if predeclared:
            pre_reference, spread = updated(row, "price_update", "price_day", bd, start)
        pv = up if up is not None else bp
        model_price = ui if ui is not None else bd
        known_da, proof = clearing(row, start)
        price = model_price
        anchor = {"kind": "model_day_ahead", "name": "日前模型参考", "value": bd, "business_value": None, "model_value": model_price, "automatic_delta": None, "is_manual": False,
                  "baseline_run_id": refs.get("price_day"), "spread_run_id": refs.get("price_update") if spread is not None else None}
        if intraday and spread is not None:
            if known_da is not None:
                price = finite(known_da+spread)
                anchor.update(kind="cleared_day_ahead", name="已揭示日前出清价＋本轮预测价差", value=known_da, business_value=price, automatic_delta=price-model_price if model_price is not None else None, disclosure=proof)
                fact("business-price", start[11:16]+" · 出清锚派生实时参考", price, "美元/MWh", start, kind="calculation", run_id=refs["price_update"], anchor_value=known_da, predicted_spread=spread, automatic=True, is_manual=False,
                     text="已揭示日前出清价加真实预测价差；独立业务派生，不改写原模型日前价加价差的输出。")
            else:
                anchor.update(kind="model_day_ahead_provisional", name="暂沿模型日前基线＋本轮预测价差")
                gap("clearing-anchor", "日前出清锚点未齐", "暂保留本轮模型价格参考，未把尚未揭示的出清价当作已知输入。", start, "price_update")
        elif intraday:
            anchor.update(kind="retained_day_ahead", name="沿用已发日前模型参考；日内价差缺项")
        point = {"start": start, "end": end, "baseline_pv": bp, "baseline_price": bd, "updated_pv": up, "updated_price": ui,
                 "model_pv": pv, "model_price": model_price, "pv": pv, "price": price, "spread": spread, "pv_correction": residual, "manual": {},
                 "price_anchor": anchor, "pv_source": "updated_model" if up is not None else "retained_day_ahead" if bp is not None else "missing",
                 "price_source": anchor["kind"], "editable": purpose != "counterfactual" and start >= cutoff,
                 "business_reference": {"pv": pv, "price": price, "price_source": anchor["kind"], "automatic_price_delta": anchor["automatic_delta"], "is_manual": False},
                 "spread_stage": "pre_declaration" if predeclared and spread is not None else "intraday" if intraday and spread is not None else None, "pre_declaration_price_reference": pre_reference,
                 "run_refs": {k: refs[k] for k in MODULES if refs.get(k)}}
        points.append(point)
    if not any(p["pv"] is not None or p["price"] is not None for p in points):
        raise ValueError("本轮未来范围尚无可采用的真实预测；不能用历史D曲线或空值生成已完成方案")
    results = []
    targets = {"pv_day": "baseline_pv", "price_day": "baseline_price", "pv_update": "updated_pv", "price_update": "updated_price"}
    for module, field in targets.items():
        count = sum(p["spread"] is not None for p in points) if module == "price_update" and predeclared else sum(p[field] is not None for p in points)
        needed = module.endswith("day") or intraday or module == "price_update" and predeclared
        if module.endswith("day") and not count:
            gap("missing-"+module, MODULES[module]["name"]+"缺本轮结果", "保留其他真实分项；此分项没有合格本轮输出，不补零或借历史曲线。", module=module)
        results.append({"key": module, "name": MODULES[module]["name"], "run_id": refs.get(module), "count": count, "expected": len(points), "used": needed,
                        "state": "available" if count == len(points) else "partial" if count else "missing" if needed else "not_used_for_stage",
                        "note": "仅已有支持窗口使用修订；其余保留已发日前参考" if module.endswith("update") and intraday and count < len(points) else "按本轮固定实际运行取值"})
    if purpose == "day_ahead" and not predeclared:
        gap("pre-declaration-spread", "申报前价差资格未提供", "未把运行日内价差代作申报前预测；日前出力与价格仍可独立形成方案。", module="price_update")
    for item in gaps.values(): item["count"] = len(item["starts"])
    scope = {"source_id": ctx["source_id"], "day": day, "cutoff": cutoff, "mode": ctx.get("mode", "reconstruction"), "context_key": ctx["context_key"], "purpose": purpose,
             "intent": "retrospective" if purpose == "counterfactual" else "decision", "simulation_id": sim["id"], "round": sim.get("round"), "revision": sim.get("revision"), "policy_hash": sim.get("policy_hash"),
             "coverage_start": points[0]["start"], "coverage_end": points[-1]["end"], "business_time": cutoff, "timezone": "UTC", "native_interval_minutes": 60}
    basis = {"protocol": PROTOCOL, "scope": scope, "run_refs": refs, "historical_outputs_used":bool(sim.get('fixed_day_ahead_references')),"historical_intraday_outputs_used":False, "manual_changes_performed": False, "declaring_or_trading_performed": False,
             "pv_adoption": "同点本轮基线＋真实残差，按原PV更新合同截零；无容量上限资料不补上限", "price_model": "本轮模型日前价＋真实预测价差保持原值", "price_business": "已揭示日前出清价＋同点真实预测价差独立派生；来源差量不是人工修改",
             "publication_status": ctx.get("publication_status", "模拟揭示政策，不补造真实历史发布时间"),
             "objective": {"day_ahead": "形成目标日未执行区间的日前量价候选", "intraday": "沿原日前基线核对未来区间的量价调整", "counterfactual": "明确事后用途的固定量价研究，不作为当时采用决定"}[purpose],
             "decision_variables": [{"name": "功率参考", "field": "pv", "unit": "MW"}, {"name": "价格参考", "field": "price", "unit": "美元/MWh"}],
             "trigger_conditions": [{"name": "本轮真实预测已返回", "count": sum(p["pv"] is not None or p["price"] is not None for p in points)},
                                    {"name": "日前出清锚点已揭示且同点价差有效", "count": sum(p["price_anchor"]["business_value"] is not None for p in points)}],
             "constraints": ["只使用本轮固定运行和当前信息截止", "当前执行方案仅覆盖未执行原生区间", "人工修改、按新值研判和明确采用分别保存", "工作台确认不等于市场申报或接受"],
             "assumptions": ["采用已声明模拟揭示批次，不补真实历史发布时间", "容量、费用和交易比例没有依据时保持缺项"],
             "next_actions": ["核对本版分时参考、风险触发和缺项", "人工变更另存候选后按新值重新研判", "由有权身份明确确认采用，旧版保持固定"]}
    return {"points": points, "evidence_facts": facts, "basis": basis, "coverage": results, "scope": scope, "missing": list(gaps.values()),
            "business_price_count": sum(p["price_anchor"]["business_value"] is not None for p in points), "valid_point_count": sum(p["pv"] is not None or p["price"] is not None for p in points),
            "risk_recalculation_required": True, "analysis_state": "pending", "adoption_state": "draft", "protocol": PROTOCOL}
