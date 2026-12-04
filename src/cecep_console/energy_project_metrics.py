"""Deterministic metrics from the supplied trading-agent application.

These are measured results, never achievement guarantees. The application and
the group application use different improvement conventions; retain both names
instead of silently converting a percentage-point difference to relative gain.
"""
from __future__ import annotations

import math


CONTRACT = "trading_application_metrics_v2"


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def forecast_error(pairs):
    samples = [(float(p), float(a)) for p, a in pairs if _finite(p) and _finite(a)]
    n = len(samples)
    errors = [p-a for p, a in samples]
    return {"count": n, "mae": sum(abs(e) for e in errors)/n if n else None,
            "rmse": math.sqrt(sum(e*e for e in errors)/n) if n else None}


def electricity_accuracy(rows):
    """Rows are (forecast MW, actual MW, hours); compare integrated MWh.

    Signed residuals and negative power records are not electricity observations.
    No capacity normalization, epsilon denominator or accuracy clipping is used.
    """
    samples = [(float(p), float(a), float(h)) for p, a, h in rows
               if all(_finite(x) for x in (p, a, h)) and p >= 0 and a >= 0 and h > 0]
    actual = sum(a*h for _, a, h in samples)
    error = sum(abs(p-a)*h for p, a, h in samples)
    return {"count": len(samples), "actual_mwh": actual, "absolute_error_mwh": error,
            "accuracy_percent": 100*(1-error/actual) if actual > 0 else None,
            "state": "available" if actual > 0 else "missing",
            "reason": "" if actual > 0 else "有效实际电量合计为零或无配对，不能计算电量准确率"}


def spread_direction(pairs, *, neutral_threshold=None, basis=None):
    """RT-minus-DA on both sides is equivalent to DA-minus-RT on both sides.

    The basic indicator uses a strictly positive product. The application also
    permits a separately approved neutral threshold on the ACTUAL spread. Do not
    invent that threshold or silently classify this basic statistic as acceptance.
    """
    if neutral_threshold is not None and (not _finite(neutral_threshold) or neutral_threshold<0 or not isinstance(basis,str) or not 3<=len(basis.strip())<=1200):
        raise ValueError("中性价差阈值须为非负有限值，并填写已核对的口径依据")
    all_samples = [(p, a) for p, a in pairs if _finite(p) and _finite(a)]
    samples = [(p,a) for p,a in all_samples if neutral_threshold is None or abs(a)>=neutral_threshold]
    correct = sum(p*a > 0 for p, a in samples)
    return {"count": len(samples), "correct": correct,
            "zero_count": sum(p == 0 or a == 0 for p, a in samples),
            "accuracy_percent": 100*correct/len(samples) if samples else None,
            "zero_policy": "strict_positive_product", "paired_count":len(all_samples),
            "neutral_count":len(all_samples)-len(samples),"neutral_threshold":neutral_threshold,
            "basis":basis.strip() if basis else None,"scope":"研究统计，非申报前验收成绩"}


def matched_comparison(rows):
    """Rows are (baseline, project, actual); all statistics use identical points."""
    samples = [(b, p, a) for b, p, a in rows if all(_finite(x) for x in (b, p, a))]
    before = forecast_error([(b, a) for b, _, a in samples])
    after = forecast_error([(p, a) for _, p, a in samples])
    return {"count": len(samples), "baseline": before, "project": after,
            "mae_reduction_percent": 100*(before["mae"]-after["mae"])/before["mae"]
            if before["mae"] is not None and before["mae"] > 0 else None,
            "rmse_reduction_percent": 100*(before["rmse"]-after["rmse"])/before["rmse"]
            if before["rmse"] is not None and before["rmse"] > 0 else None}


def review_metrics(samples, direction_policy=None):
    """Evaluate fixed review points; an hour is derived from each actual interval.

    The existing model comparison deliberately clips PV actuals. Publish that
    comparison separately and exclude raw negative observations from application
    electricity metrics instead of silently converting them to measured energy.
    """
    from .energy_contracts import instant
    from datetime import datetime

    policy={} if direction_policy is None else direction_policy
    if not isinstance(policy,dict) or set(policy)-{'neutral_threshold','basis'}:
        raise ValueError("价差方向口径只接受明确阈值和依据")
    if policy and set(policy)!={'neutral_threshold','basis'}:
        raise ValueError("请同时填写中性价差阈值和口径依据")

    power = []
    day_power = []
    for s in samples:
        try:
            duration = (datetime.fromisoformat(instant(s["end"]).replace("Z", "+00:00"))-
                        datetime.fromisoformat(instant(s["start"]).replace("Z", "+00:00"))).total_seconds()/3600
        except (KeyError, ValueError, TypeError):
            continue
        actual = s.get("raw_pv_actual")
        if all(_finite(v) for v in (s.get("baseline_pv"), actual, duration)):
            day_power.append((s["baseline_pv"], actual, duration))
        if not all(_finite(v) for v in (s.get("baseline_pv"), s.get("updated_pv"), actual, duration)):
            continue
        if actual < 0 or s["baseline_pv"] < 0 or s["updated_pv"] < 0 or duration <= 0:
            continue
        power.append((s["baseline_pv"], s["updated_pv"], actual, duration))
    baseline = electricity_accuracy([(b, a, h) for b, _, a, h in power])
    updated = electricity_accuracy([(p, a, h) for _, p, a, h in power])
    a, b = baseline["accuracy_percent"], updated["accuracy_percent"]
    return {"contract": CONTRACT,
            "power_day": electricity_accuracy(day_power),
            "power_revision": {"baseline": baseline, "updated": updated,
                "accuracy_change_percentage_points": b-a if a is not None and b is not None else None,
                "scope": "同点日前与日内修订比较，不是相对企业现有系统的验收提升"},
            "price_day": forecast_error([(s.get("baseline_price"), s.get("day_price_actual")) for s in samples]),
            "spread_direction": spread_direction([(s.get("spread"), s.get("spread_actual")) for s in samples],**policy),
            "price_revision": matched_comparison([(s.get("baseline_price"), s.get("updated_price"), s.get("rt_price_actual")) for s in samples]),
            "enterprise_acceptance": {"state": "missing", "reason": "未绑定同样本企业现有预测基准，不能宣称达到申报书提升目标"},
            "revenue_acceptance": {"state": "missing", "reason": "预测复盘不包含独立计量、结算及费用依据，不能生成收益达标结论"}}
