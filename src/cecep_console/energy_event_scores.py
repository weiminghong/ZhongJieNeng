"""Count only matched, ended hours. Unknowns do not become non-events."""
import math
from .energy_forecast_evaluation import finite


def _counts(rows, minimum):
    tp = sum(f and a for _, f, a in rows)
    fp = sum(f and not a for _, f, a in rows)
    fn = sum(not f and a for _, f, a in rows)
    tn = len(rows) - tp - fp - fn
    return dict(count=len(rows), hit=tp, false_alarm=fp, missed=fn, correct_negative=tn,
                precision=tp/(tp+fp) if tp+fp else None, recall=tp/(tp+fn) if tp+fn else None,
                accuracy=(tp+tn)/len(rows) if rows else None,
                minimum_met=len(rows)>=minimum if minimum else None,
                misses=[start for start, f, a in rows if not f and a])


def _price_events(rows, thresholds, minimum):
    previous = {r["end"]: r for r in rows}
    cases = []
    for key, label in (("high", "高价"), ("low", "低价"), ("ramp", "快速变化")):
        pairs, errors = [], []
        bound = thresholds[key]
        for r in rows:
            prior = previous.get(r["start"])
            if key == "ramp" and (not prior or prior["run_id"] != r["run_id"]):
                continue
            def flag(field):
                if key == "ramp":
                    return abs(r[field] - prior[field]) >= bound
                return r[field] >= bound if key == "high" else r[field] <= bound
            forecast, actual = flag("prediction"), flag("actual")
            pairs.append((r["start"], forecast, actual))
            if actual:
                errors.append(r["absolute_error"])
        cases.append(dict(name=label, threshold=bound, event_count=len(errors),
                          mae=math.fsum(errors)/len(errors) if errors else None,
                          rmse=math.sqrt(math.fsum(v*v for v in errors)/len(errors)) if errors else None,
                          **_counts(pairs, minimum)))
    return cases


def diagnostic_events(snapshot, groups, policy):
    minimum = (policy or {}).get("minimum_samples")
    thresholds = (policy or {}).get("price_thresholds")
    all_rows = {g["module"]:g["rows"] for g in groups if g["dimension"]=="all"}
    prices = all_rows.get("price_day", [])
    span = max(r["actual"] for r in prices)-min(r["actual"] for r in prices) if prices else None
    accuracy = 1-math.fsum(r["absolute_error"] for r in prices)/(len(prices)*span) if span else None
    price_events = _price_events(prices, thresholds, minimum) if thresholds else []
    # Same-time quantitative warnings, independently of whether a plan exists.
    # Compare deviations against the original DA quantity and RT minus DA.
    maps = {m:{r["start"]:r for r in entries} for m, entries in all_rows.items()}
    paired = []
    for p in snapshot["points"]:
        t = p["start"]
        if not all(t in maps.get(m,{}) for m in ("pv_day", "pv_update", "price_update")):
            continue
        if not all(finite(p.get(k)) for k in ("raw_pv_actual","spread_actual","spread")) or p["raw_pv_actual"]<0:
            continue
        power, price = maps["pv_update"][t], maps["price_update"][t]
        if power["lead_hours"] != price["lead_hours"]:
            continue
        baseline = maps["pv_day"][t]["prediction"]
        paired.append((t, power["prediction"]-baseline, p["spread"], p["raw_pv_actual"]-baseline, p["spread_actual"]))
    risks = []
    for sign, label in ((1,"少发且实时价高"),(-1,"多发且实时价低")):
        matching = [(t, q*sign<0 and r*sign>0, aq*sign<0 and ar*sign>0) for t,q,r,aq,ar in paired]
        risks.append(dict(name=label, **_counts(matching, minimum)))
    return {"price_events":price_events, "day_price_span":span, "day_price_accuracy":accuracy,
            "price_count":len(prices), "risk_events":risks,
            "basis":"按日前模型功率和实时减日前价差核对同一目标小时，缺实绩及原始负功率排除。该方向组合不等于成交损益。"}
