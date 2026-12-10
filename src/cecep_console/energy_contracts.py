"""Contracts for the original CAISO/Open-Meteo four-module application.

No dataset or model is inferred from a slide. The catalogue describes the approved
business dependency; installed manifests remain the authority for executable inputs.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone, date
from zoneinfo import ZoneInfo
import hashlib
import json
import math

PROFILE = "caiso_np15"
UTC = timezone.utc
MARKET_ZONE = "America/Los_Angeles"
MODULES = {
    "pv_day": dict(name="日前光伏功率", unit="MW", stage="day_ahead", output="pv_mw",
                   dependencies=[], inputs=["气象", "历史光伏出力", "系统负荷与风电", "时间与日历"],
                   purpose="确定目标日逐小时出力基线"),
    "price_day": dict(name="日前电价", unit="美元/MWh", stage="day_ahead", output="da_price",
                      dependencies=[], inputs=["CAISO光伏与风电源预报", "负荷与净负荷", "历史价格及分项", "气象与日历"],
                      purpose="与功率基线配对，定位量价重点时段"),
    "pv_update": dict(name="日内功率修正", unit="MW", stage="intraday", output="pv_mw",
                      dependencies=["pv_day"], inputs=["日前功率基线", "已到达运行观测", "滚动预报与气象"],
                      purpose="预测修正量，并保留原功率基线"),
    "price_update": dict(name="日内价差与价格修正", unit="美元/MWh", stage="intraday", output="rt_price",
                         dependencies=["price_day"], inputs=["日前价格基线", "CAISO功率和系统负荷", "新增市场信息"],
                         purpose="保存价差标签定义、修正量及采用价格"),
}
FIELD_GROUPS = [
    dict(key="power", name="光伏与系统运行", purpose="功率预测及净负荷分析"),
    dict(key="weather", name="气象", purpose="辐射、云量、温度等实际模型特征"),
    dict(key="price", name="市场价格", purpose="日前价格、价差及事后配对"),
    dict(key="forecast", name="外部预报", purpose="按发布时点选取功率与负荷预报"),
    dict(key="calendar", name="时间与日历", purpose="周期与节假日特征"),
]
EXTENSIONS = [
    dict(name="浙江场站实测与设备", status="预留", purpose="后续场站适配，不参与当前原型"),
    dict(name="场站调度与限电", status="预留", purpose="接入真实指令、有效时段与执行回执"),
    dict(name="NWP与云图产品", status="预留", purpose="接入起报、有效与到达时间及地点明确的气象产品"),
    dict(name="正式交易规则与费用", status="预留", purpose="接入原文版本、适用条件、主体权益及核算口径"),
    dict(name="合同与正式申报", status="预留", purpose="接入真实权益、申报与回执"),
    dict(name="出清、计量与账单", status="预留", purpose="正式经营核算与对账"),
    dict(name="精度训练与RSI", status="独立任务", purpose="本轮不运行训练或自我改进"),
]


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def instant(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError,TypeError):
        raise ValueError("时间格式不正确，请选择完整日期、时间与时区") from None
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("时间必须包含时区，不能混用北京时间与市场时间")
    return dt.astimezone(UTC).isoformat()


def finite(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError("数值必须为有限数字；缺项请保留为空")
    return float(value)


def hours(day, zone="UTC"):
    """Original model calendar is UTC; optional local display preserves DST."""
    try:
        d = date.fromisoformat(day)
    except (ValueError,TypeError):
        raise ValueError("业务日期无效，请在资料覆盖范围内选择日期") from None
    tz = ZoneInfo(zone)
    start = datetime.combine(d, datetime.min.time(), tz).astimezone(UTC)
    end = datetime.combine(d + timedelta(days=1), datetime.min.time(), tz).astimezone(UTC)
    result = []
    while start < end:
        stop = start + timedelta(hours=1)
        result.append(dict(start=start.isoformat(), end=stop.isoformat(),
                           label=start.astimezone(tz).strftime("%H:%M %z")))
        start = stop
    return result


def require_actor(actor):
    if not actor or not str(actor).strip():
        raise ValueError("操作必须关联已登录的用户")
    return str(actor).strip()


def validate_source(body):
    if body.get("market") != "CAISO" or body.get("region") != "NP15":
        raise ValueError("当前业务只接受已确认的CAISO NP15原型来源，不允许替换市场或给旧数据改名")
    if body.get("interval_minutes") != 60 or body.get("currency") != "USD":
        raise ValueError("原型采用小时粒度和美元口径；不能把小时结果扩成96个预测")
    if body.get("source_mode") != "public_reference":
        raise ValueError("当前来源必须为已核验的公开原型资料")
    if not body.get("provenance") or not body.get("name"):
        raise ValueError("必须保留来源说明与资料名称")
    ZoneInfo(body.get("timezone", MARKET_ZONE))
    fields = body.get("fields", [])
    if not fields or len({f.get("key") for f in fields}) != len(fields):
        raise ValueError("原始字段清单不可为空或重复")
    for f in fields:
        if not all(f.get(k) for k in ("key", "name", "unit", "group", "product", "role")):
            raise ValueError("每个字段须明确业务名称、单位、分组、产品与原始角色")
        if f["group"] not in {g["key"] for g in FIELD_GROUPS}:
            raise ValueError("字段分组不符合当前输入合同")
        if f["role"] not in {"actual", "forecast", "reanalysis", "calendar"}:
            raise ValueError("实际、外部预报、再分析与日历须分别登记")
    return body
