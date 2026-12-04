"""Evidence-bound quantity and price diagnostics; no fitted model or fee assumptions.

Historical error ranges describe the retained observations. They are deliberately
separate from model quantiles and are never advertised as calibrated forecasts.
"""
from __future__ import annotations

from collections import defaultdict
import json
import math

from .energy_contracts import MODULES, digest, instant
from .energy_views import context, run_points
from .energy_store import source
from .energy_observations import observation_values


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def percentile(values, probability):
    """Linear empirical quantile, including real zero and negative values."""
    if not 0 <= probability <= 1:
        raise ValueError("分位位置须在零和一之间")
    ordered = sorted(float(v) for v in values if number(v))
    if not ordered:
        return None
    position = (len(ordered) - 1) * probability
    lo, hi = math.floor(position), math.ceil(position)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (position - lo)


def error_statistics(pairs):
    usable = [(float(p), float(a)) for p, a in pairs if number(p) and number(a)]
    errors = [p - a for p, a in usable]
    n = len(errors)
    return {
        "count": n,
        "mae": sum(abs(e) for e in errors) / n if n else None,
        "rmse": math.sqrt(sum(e * e for e in errors) / n) if n else None,
        "bias": sum(errors) / n if n else None,
        "error_q10": percentile(errors, .1),
        "error_q50": percentile(errors, .5),
        "error_q90": percentile(errors, .9),
        "absolute_error_p95": percentile([abs(e) for e in errors], .95),
        "over_count": sum(e > 0 for e in errors),
        "under_count": sum(e < 0 for e in errors),
        "equal_count": sum(e == 0 for e in errors),
    }


def model_interval(q10, q50, q90, *, baseline=None, clip_zero=False):
    """Transform actual model quantiles without substituting empirical errors."""
    if not all(number(v) for v in (q10, q50, q90)):
        return {"available": False, "reason": "原模型未保存完整分位数"}
    if not q10 <= q50 <= q90:
        return {"available": False, "reason": "原分位数顺序异常，保留原件待核对"}
    if baseline is not None and not number(baseline):
        return {"available": False, "reason": "缺少此区间绑定的日前基线"}
    values = [float(v) + (baseline if baseline is not None else 0) for v in (q10, q50, q90)]
    if clip_zero:
        values = [max(0., v) for v in values]
    return {
        "available": True, "kind": "model_quantiles", "q10": values[0],
        "q50": values[1], "q90": values[2],
        "raw": {"q10": q10, "q50": q50, "q90": q90},
        "baseline": baseline, "clip_zero": clip_zero,
        "baseline_uncertainty_included": False if baseline is not None else None,
        "coverage_guaranteed": False,
    }


def _actual(values, module):
    key = {"pv_day": "solar_actual_mw", "pv_update": "solar_actual_mw",
           "price_day": "dam_lmp", "price_update": "rt_lmp"}[module]
    value = values.get(key)
    if not number(value):
        return None
    return max(0., float(value)) if module.startswith("pv_") else float(value)


def _history(c, sid, day, cutoff, module, run):
    """Use one retained execution/day of the identical model, before target day."""
    samples, seen, references = [], set(), []
    metadata=source(c,sid)['metadata']
    baseline_model = None
    if module.endswith("update"):
        linked = c.execute("SELECT model_id FROM energy_run WHERE id=? AND source_id=?", (run["baseline_id"], sid)).fetchone()
        if not linked:
            return [], []
        baseline_model = linked["model_id"]
    for execution in c.execute(
        "SELECT * FROM energy_run WHERE source_id=? AND model_id=? AND module=? "
        "AND mode=? AND day<? ORDER BY day DESC,rowid DESC",
        (sid, run["model_id"], module, run["mode"], day),
    ):
        if execution["day"] in seen:
            continue
        seen.add(execution["day"])
        if baseline_model:
            historical_base = c.execute("SELECT model_id FROM energy_run WHERE id=? AND source_id=?", (execution["baseline_id"], sid)).fetchone()
            if not historical_base or historical_base["model_id"] != baseline_model:
                continue
        used = 0
        for row in c.execute(
            "SELECT p.start_at,p.predicted,i.end_at,i.values_json FROM energy_prediction p "
            "JOIN energy_interval i ON i.source_id=? AND i.start_at=p.start_at "
            "WHERE p.run_id=? AND i.end_at<=? ORDER BY p.start_at",
            (sid, execution["id"], cutoff),
        ):
            actual = _actual(observation_values(metadata,json.loads(row["values_json"]))["values"], module)
            if number(row["predicted"]) and actual is not None:
                samples.append({"start": row["start_at"], "prediction": row["predicted"], "actual": actual})
                used += 1
        if used:
            references.append({"run_id": execution["id"], "day": execution["day"], "count": used})
    samples.sort(key=lambda p: p["start"])
    return samples, references


def _revision(points, baseline, update):
    pairs = [p for p in points if p["predictions"].get(baseline) and p["predictions"].get(update)
             and number(p["predictions"][baseline]["value"]) and number(p["predictions"][update]["value"])]
    changes = [{"start": p["start"], "delta": p["predictions"][update]["value"] - p["predictions"][baseline]["value"]} for p in pairs]
    common = [(p["predictions"][baseline]["value"], p["predictions"][update]["value"], _actual(p.get("observation_values",{}), update))
              for p in pairs if p["actual_visible"] and _actual(p.get("observation_values",{}), update) is not None]
    before = error_statistics([(b, a) for b, u, a in common])
    after = error_statistics([(u, a) for b, u, a in common])
    # DA and RT levels have different truth labels. A price update can only be
    # compared against a DA-as-RT reference; never call its before error DA MAE.
    return {
        "baseline_module": baseline, "update_module": update,
        "count": len(changes), "points": changes,
        "increase_count": sum(p["delta"] > 0 for p in changes),
        "decrease_count": sum(p["delta"] < 0 for p in changes),
        "unchanged_count": sum(p["delta"] == 0 for p in changes),
        "largest": max(changes, key=lambda p: abs(p["delta"]), default=None),
        "common_count": len(common), "baseline_on_update_target": before,
        "update_on_same_target": after,
        "mae_change": after["mae"] - before["mae"] if common else None,
        "improved_count": sum(abs(u - a) < abs(b - a) for b, u, a in common),
        "degraded_count": sum(abs(u - a) > abs(b - a) for b, u, a in common),
        "equal_error_count": sum(abs(u - a) == abs(b - a) for b, u, a in common),
        "comparison_target": "光伏实际功率（原脚本截零口径）" if update == "pv_update" else "实时实际小时价格",
        "baseline_label": "日前功率基线" if update == "pv_update" else "日前预测价作为实时参考",
    }


def context_report(c, sid, day, cutoff, mode="reconstruction", *, run_ids=None):
    ctx = context(c, sid, day, cutoff, mode)
    cutoff = instant(cutoff)
    runs = run_points(c, sid, day, mode) if mode == "reconstruction" else {}
    if run_ids is not None:
        if mode != "reconstruction" and any(run_ids.values()):
            raise ValueError("严格模式不能改用历史保存结果计算风险")
        if set(run_ids) - set(MODULES):
            raise ValueError("固定风险依据包含未知预测任务")
        runs = {}
        for module, rid in run_ids.items():
            if rid is None:
                continue
            row = c.execute("SELECT * FROM energy_run WHERE id=?", (rid,)).fetchone()
            if not row or (row["source_id"], row["day"], row["mode"], row["module"]) != (sid, day, mode, module):
                raise ValueError("固定风险依据与当前来源、日期或任务不一致")
            if module.endswith("update") and row["baseline_id"] != run_ids.get("pv_day" if module == "pv_update" else "price_day"):
                raise ValueError("固定修订与日前基线不一致")
            runs[module] = dict(row)
        points = {module: {p["start_at"]: dict(p) for p in c.execute("SELECT * FROM energy_prediction WHERE run_id=?", (r["id"],))}
                  for module, r in runs.items()}
        for point in ctx["points"]:
            point["predictions"] = {}
            for module in MODULES:
                saved = points.get(module, {}).get(point["start"])
                point["predictions"][module] = {"value": saved["predicted"], "raw": saved["raw_prediction"], "baseline": saved["baseline_value"], "correction": saved["correction"]} if saved else None
        ctx["context_key"] = digest({"source": sid, "day": day, "cutoff": cutoff, "mode": mode, "runs": {k: r["id"] for k, r in runs.items()}})
    modules = []
    for module, spec in MODULES.items():
        run = runs.get(module)
        predictions = [(p, p["predictions"].get(module)) for p in ctx["points"]]
        predictions = [(p, v) for p, v in predictions if v and number(v["value"])]
        pairs = [(v["value"], _actual(p.get("observation_values",{}), module)) for p, v in predictions if p["actual_visible"]]
        history, refs = _history(c, sid, day, cutoff, module, run) if run else ([], [])
        by_hour = defaultdict(list)
        for sample in history:
            by_hour[sample["start"][11:13]].append((sample["prediction"], sample["actual"]))
        ranges = []
        for p in ctx["points"]:
            saved = p["predictions"].get(module)
            prediction = saved["value"] if saved and number(saved["value"]) else None
            stats = error_statistics(by_hour[p["start"][11:13]])
            usable = stats["count"] >= 2 and prediction is not None
            ranges.append({
                "start": p["start"], "prediction": prediction, "sample_count": stats["count"],
                "lower": prediction - stats["error_q90"] if usable else None,
                "upper": prediction - stats["error_q10"] if usable else None,
                "kind": "historical_error_reference", "confidence": None,
            })
        current = error_statistics(pairs)
        item = {
            "module": module, "name": spec["name"], "unit": spec["unit"],
            "run_id": run["id"] if run else None, "model_id": run["model_id"] if run else None,
            "prediction_count": len(predictions), "expected": len(ctx["points"]),
            "current": current,
            "negative_predictions": [{"start": p["start"], "value": v["value"]} for p, v in predictions if v["value"] < 0],
            "history": {**error_statistics([(p["prediction"], p["actual"]) for p in history]),
                        "days": len({p["start"][:10] for p in history}),
                        "start": history[0]["start"] if history else None,
                        "end": history[-1]["start"] if history else None, "run_refs": refs,
                        "excludes_target_day": True, "same_model_only": True},
            "ranges": ranges,
            "model_interval": {"available": False, "reason": "当前保存执行未绑定原模型分位数，不以历史误差冒充"},
        }
        if module == "price_update":
            item["spread"] = error_statistics([
                (v.get("correction"), p.get("observation_values",{}).get("rt_minus_da_lmp"))
                for p, v in predictions if p["actual_visible"]
            ])
        modules.append(item)
    revisions = [_revision(ctx["points"], b, u) for b, u in (("pv_day", "pv_update"), ("price_day", "price_update"))]
    result = {
        "schema_version": 1, "source_id": sid, "day": day, "cutoff": cutoff, "mode": mode,
        "context_key": ctx["context_key"], "modules": modules, "revisions": revisions,
        "error_direction": "预测减实际；正值为高估，负值为低估",
        "history_method": "仅同来源、同模型、目标日之前且实际已到截止的保存结果；按UTC同小时描述历史误差中间80%范围",
        "history_is_forecast_interval": False, "strict_pit_verified": False,
        "money": {"available": False, "missing": ctx["money"]["missing"]},
    }
    result["snapshot_key"] = digest(result)
    return result


def evidence_facts(report):
    """Bounded facts suitable for the existing persisted plan/agent evidence."""
    facts = []
    for module in report["modules"]:
        if module["history"]["count"]:
            facts.append({
                "id": "risk-" + report["snapshot_key"][:12] + "-history-" + module["module"], "kind": "risk_statistic",
                "name": module["name"] + " · 历史绝对误差95分位",
                "value": module["history"]["absolute_error_p95"], "unit": module["unit"], "start": None,
                "text": f"同模型历史共同样本{module['history']['count']}点、{module['history']['days']}天；不含目标日，不是预测置信保证。",
                "risk_snapshot": report["snapshot_key"], "run_refs": module["history"]["run_refs"],
            })
        if module["negative_predictions"]:
            facts.append({
                "id": "risk-" + report["snapshot_key"][:12] + "-negative-" + module["module"], "kind": "risk_statistic",
                "name": module["name"] + " · 负值时段", "value": len(module["negative_predictions"]),
                "unit": "小时", "start": module["negative_predictions"][0]["start"],
                "text": "来自当前绑定模型结果；不推断真实成交或实际亏损。",
                "risk_snapshot": report["snapshot_key"],
            })
    return facts
