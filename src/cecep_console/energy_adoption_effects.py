"""Separate the saved model, automatic clearing reference and user edits."""
from .energy_project_metrics import _finite


def reference(point, field):
    model = point.get("model_" + field)
    if field == "pv" and point.get("constraint_reference"):
        return point["constraint_reference"]["adopted"]
    if field == "price":
        anchor = point.get("price_anchor") or {}
        if anchor.get("kind") == "cleared_day_ahead":
            return anchor.get("business_value")
    return model


def changed(point, field):
    edit = (point.get("manual") or {}).get(field)
    before, after = reference(point, field), point.get(field)
    return (isinstance(edit, dict) and _finite(before) and _finite(after)
            and edit.get("value") == after and before != after)


def price_parts(point, values):
    before = reference(point, "price")
    adopted, model = point.get("price"), point.get("model_price")
    if not all(_finite(v) for v in (before, adopted, model, point.get("baseline_price"),
                                    point.get("spread"), values.get("dam_lmp"), values.get("rt_minus_da_lmp"))):
        return None
    manual = adopted - before if changed(point, "price") else 0.
    return {"day": point["baseline_price"] - values["dam_lmp"],
            "spread": point["spread"] - values["rt_minus_da_lmp"],
            "automatic": before - model, "manual": manual,
            "unattributed": adopted - before - manual}


def comparisons(samples, stats):
    result = {}
    for field, name in (("pv", "power_manual"), ("price", "price_manual")):
        rows = [dict(s, before_edit=reference(s, field)) for s in samples if changed(s, field)]
        result[name] = dict(stats(rows, "before_edit", field, field + "_actual"),
                            unit="MW" if field == "pv" else "美元/MWh")
    anchored = [dict(s, automatic=reference(s, "price")) for s in samples
                if (s.get("price_anchor") or {}).get("kind") == "cleared_day_ahead"]
    result["price_anchor"] = dict(stats(anchored, "model_price", "automatic", "rt_price_actual"), unit="美元/MWh")
    return result
