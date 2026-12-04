"""Decode source roles without changing raw cells or deciding time visibility.

Pass one energy_source metadata dictionary and ONE energy_interval values
dictionary from that same source/hour. The returned ``values`` contains only
qualified observations; ``qualifications`` explains each decision. Neither is
a replacement for original_json/values_json. Callers must separately apply their
cutoff, source/version selection, target definition and comparison transform.

No parent-source lookup, interpolation, zero clipping, forecast substitution or
derived-value fallback happens here. In particular, missing publication evidence
does not change an actual's role into a forecast, or prove it was known earlier.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
import math


ROLE_NAMES = {
    "actual": "实际值",
    "aggregated_actual": "实际统计",
    "derived_actual": "实际派生值",
    "external_forecast": "源预报",
    "reanalysis": "历史再分析",
    "historical_reanalysis": "历史再分析",
    "research_correction": "人工研究修正",
    "derived": "派生参考",
    "timestamp": "时间",
    "identity": "范围标识",
    "attribute": "来源属性",
    "location": "位置",
}
_ACTUAL_ROLES = {"actual", "aggregated_actual"}
_SPREADS = {
    "rt_minus_da_lmp" + suffix: ("rt_lmp" + suffix, "dam_lmp" + suffix)
    for suffix in ("", "_congestion", "_energy", "_loss", "_ghg")
}
_TARGET_UNITS = {
    "solar_actual_mw": "MW", "wind_actual_mw": "MW", "load_actual_mw": "MW",
    **{key: "USD/MWh" for pair in _SPREADS.values() for key in pair},
    **{key: "USD/MWh" for key in _SPREADS},
}
_REQUIRED_TARGETS = ("solar_actual_mw", "dam_lmp", "rt_lmp", "rt_minus_da_lmp")


def role_name(role):
    """Return a business label; unknown/mixed roles never become raw actuals."""
    return ROLE_NAMES.get(role, "角色未核验") if isinstance(role, str) else "角色未核验"


def _numeric(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, ValueError):
        return False


def _result(field, code, reason, eligible=False, provenance=None):
    role = field.get("role")
    return {
        "eligible": eligible, "role_name": role_name(role),
        "code": code, "reason": reason,
        "provenance": provenance,
    }


def _direct(field, value):
    role = field.get("role")
    if role == "research_correction":
        return _result(field, "research_reference", "人工研究修正仅作研究输入或采用参考，不能作为独立实际")
    if role == "external_forecast":
        return _result(field, "source_forecast", "源预报不是实际观测，也不是本模型输出")
    if role in ("reanalysis", "historical_reanalysis"):
        return _result(field, "historical_weather", "已有历史气象再分析，仅作气象背景；不是场站实测或当时发布的预报")
    if not isinstance(role, str) or role not in _ACTUAL_ROLES | {"derived_actual"}:
        return _result(field, "role_not_observation", "此字段未登记为合格实际观测角色")
    if field["key"] in _SPREADS and role != "derived_actual":
        return _result(field, "derivation_role_mismatch", "此价差字段须按实际派生值核验，不能仅按单项实际值放行")
    if value is None:
        return _result(field, "missing_value", "当前小时缺少原值，未补零或取其他来源")
    if not _numeric(value):
        return _result(field, "invalid_number", "原值不是有限数值，不能用于实绩配对")
    expected = _TARGET_UNITS.get(field["key"])
    if expected and field.get("unit") != expected:
        return _result(field, "unit_mismatch", "原值单位与当前目标不一致或尚未核验，未换算")
    return _result(field, "actual_role", "按源字段角色可作实际参考；时点与业务适用范围须另行核对", True,
                   {"kind": "source_value", "fields": [field["key"]]})


def _spread(field, value, fields, qualifications, metadata, values):
    """Validate the five existing source transforms; never evaluate free text."""
    pair = _SPREADS.get(field["key"])
    if not pair or field.get("product") != "original_rt_minus_da":
        return _result(field, "unsupported_derivation", "此派生实际尚无已核验的计算合同")
    rt, da = pair
    if field.get("transform") != f"{rt} - {da}":
        return _result(field, "transform_mismatch", "原价差公式与同分项实时减日前的合同不一致")
    if any(k not in fields or not qualifications[k]["eligible"] or fields[k].get("role") not in _ACTUAL_ROLES for k in pair):
        return _result(field, "unqualified_components", "价差所需的同小时日前或实时原值缺失、未核验或属于研究修正等非实际角色")
    components = [fields[rt], fields[da], field]
    if (any(f.get("provider") != "CAISO" for f in components)
            or fields[rt].get("product") != "PRC_INTVL_LMP_RTM"
            or fields[da].get("product") != "PRC_LMP_DAM"):
        return _result(field, "component_source_mismatch", "组成价格与原价差的来源产品合同不一致或尚未核验")
    if any(f.get("unit") != "USD/MWh" for f in components) or metadata.get("currency") != "USD":
        return _result(field, "currency_or_unit_mismatch", "价差与组成价格的币种或单位不一致或尚未核验")
    scopes = [f.get("spatial_scope") for f in components]
    if not all(isinstance(s, str) and s for s in scopes) or len(set(scopes)) != 1:
        return _result(field, "spatial_mismatch", "价差与组成价格的空间对象不一致或尚未核验")
    if values.get("node") != scopes[0]:
        return _result(field, "row_scope_mismatch", "当前行价格节点与字段登记空间不一致或尚未核验")
    if fields[rt].get("aggregation") != "mean" or fields[da].get("aggregation") != "value":
        return _result(field, "aggregation_mismatch", "价差须对应实时小时均价与日前小时原价，不能混用其他统计量")
    if (metadata.get("timezone") != "UTC" or metadata.get("interval_minutes") != 60
            or isinstance(metadata.get("interval_minutes"), bool)
            or any(f.get("native_time_semantics") != "hour_start_utc" for f in components)):
        return _result(field, "hour_alignment_unverified", "组成价格尚未核验为同一UTC小时起点与小时口径")
    time_column = metadata.get("time_column")
    clock = values.get(time_column) if isinstance(time_column, str) else None
    try:
        hour = datetime.fromisoformat(clock.replace("Z", "+00:00")) if isinstance(clock, str) else None
        aligned = (hour is not None and hour.utcoffset() == timedelta(0)
                   and not (hour.minute or hour.second or hour.microsecond))
    except ValueError:
        aligned = False
    if not aligned:
        return _result(field, "row_hour_unverified", "当前行没有可核验的UTC整小时标签，无法确认同小时价差")
    difference = values[rt] - values[da]
    # Fixed absolute tolerance covers serialization roundoff only, never a
    # percentage discrepancy or an alternative numerical target definition.
    if not _numeric(difference) or not math.isclose(value, difference, rel_tol=0, abs_tol=1e-9):
        return _result(field, "derived_value_mismatch", "原价差与同小时实时减日前原值不一致，未覆盖原值或自动重算")
    return _result(field, "verified_source_derivation", "原价差已与同小时、同节点及同币种的实际价格核对；仍需调用方核对可得时点", True,
                   {"kind": "verified_source_derivation", "fields": [field["key"], rt, da],
                    "transform": field["transform"], "recomputed": False})


def observation_values(metadata, values):
    """Return ``{values: {key: number|None}, qualifications: {key: decision}}``.

    Internal keys/codes/provenance are for consumers; business pages should show
    their existing field names plus role_name/reason, never raw technical codes.
    ``eligible`` means role/target eligibility, NOT visibility at a cutoff. The
    caller supplies one same-source, same-hour row; no timestamps are invented.
    Unknown and duplicate field declarations fail closed. Unmodified actual
    fields in a research-derived version keep their own roles; a corrected
    field's original_role never restores observation eligibility.
    """
    if not isinstance(metadata, Mapping) or not isinstance(values, Mapping):
        raise ValueError("请提供当前来源的字段说明与同小时原值")
    declarations = metadata.get("fields")
    fields, duplicates = {}, set()
    for field in declarations if isinstance(declarations, list) else []:
        if not isinstance(field, Mapping) or not isinstance(field.get("key"), str):
            continue
        key = field["key"]
        if key in fields:
            duplicates.add(key)
        fields[key] = field
    keys = dict.fromkeys([*_REQUIRED_TARGETS, *fields, *(k for k in values if isinstance(k, str))])
    qualifications = {}
    for key in keys:
        field = fields.get(key, {})
        if key in duplicates:
            decision = _result({}, "ambiguous_field", "此字段重复登记，角色或口径不能唯一确定")
        elif not field:
            decision = _result({}, "unknown_field", "当前来源未登记此字段，不能按字段名称推定为实际")
        else:
            decision = _direct(field, values.get(key))
        qualifications[key] = decision
    for key, field in fields.items():
        if field.get("role") == "derived_actual" and qualifications[key]["eligible"]:
            qualifications[key] = _spread(field, values[key], fields, qualifications, metadata, values)
    return {
        "values": {key: values.get(key) if q["eligible"] else None for key, q in qualifications.items()},
        "qualifications": qualifications,
    }
