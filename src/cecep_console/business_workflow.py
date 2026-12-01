"""Immutable public-data plans and versioned settlement, with no realized-price forecasts."""

from datetime import date
import json
import math
from urllib.parse import urlsplit

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import data_flow, learning as ml, task_catalog as tc
from .learning_api import store_dep
from .storage import Store
from .business_safety import require_research,assessment,RESEARCH_NOTICE

router = APIRouter(prefix="/api/v1/business", tags=["public-business-workflow"])
SOURCE = "market:shandong"
PV_TASK = "pv_day_ahead_reference"
NOTICE = "山东区域公开历史研究方案；原始发布时间未核验，不是岚能、凌光生产申报或浙江正式结算规则。"
RULE = "日前申报量×日前小时价＋逐15分钟偏差电量×实时价－实际电量绝对值×每MWh费用；不含正式合约与考核。"
PRICE_TASKS = {"da": "da_price_reference", "rt": tc.PRICE_TASK, "spread": "prebid_spread_reference"}


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str
    negative_power_handling: str
    bid_ratio: float = Field(ge=0, le=1.5, allow_inf_nan=False)
    fee_yuan_mwh: float = Field(ge=0, allow_inf_nan=False)
    min_ratio: float = Field(ge=0, le=1.5, allow_inf_nan=False)
    max_ratio: float = Field(ge=0, le=1.5, allow_inf_nan=False)
    spread_threshold: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    ratio_step: float | None = Field(default=None, ge=0, le=1.5, allow_inf_nan=False)
    max_bid_mwh: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    hourly_ratios: list[float] | None = Field(default=None, min_length=24, max_length=24)

    @model_validator(mode="after")
    def validate_parameters(self):
        if self.mode not in {"manual", "spread_rule"}:
            raise ValueError("选择手动申报系数或确定性价差规则")
        if self.negative_power_handling not in {'keep','clip_zero'}:raise ValueError('请明确选择负预测值的研究处理，原模型结果不会改写')
        if not self.min_ratio <= self.bid_ratio <= self.max_ratio:
            raise ValueError("申报系数必须位于设定的上下限内")
        if self.mode=="spread_rule" and (self.spread_threshold is None or self.ratio_step is None):
            raise ValueError("价差研究须明确填写阈值与调整步长，不能自动补值")
        if self.hourly_ratios is not None and (self.mode != "manual" or any(not math.isfinite(v) or not self.min_ratio <= v <= self.max_ratio for v in self.hourly_ratios)):
            raise ValueError("逐小时系数仅用于手动方案，且必须满足上下限")
        return self


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str
    source_key: str = SOURCE
    trading_date: str
    task_id: str = PV_TASK
    record_id: str = ""
    model_id: str = ""
    plan_id: str = ""
    da_record_id: str = ""
    rt_record_id: str = ""
    spread_record_id: str = ""
    observation_id: str = ""
    context_version: str = ""
    rule_bundle_id: str | None = None
    parameters: Parameters | None = None
    energy_assumption_confirmed: bool = False
    usage: str = "business"
    research_confirmed: bool = False
    assumption_basis: str = Field(default="",max_length=4000)
    actor: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=4000)
    key: str = Field(min_length=1, max_length=100)

    @field_validator("trading_date")
    @classmethod
    def valid_date(cls, value):
        return date.fromisoformat(value).isoformat()

    @field_validator("actor", "reason", "key")
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError("操作人、依据和提交标记不能为空")
        return value.strip()


def owned_plan(store, oid, source_key, day):
    obj = ml.get_object(store, oid, "business_plan")
    if obj["payload"]["source_key"] != source_key or obj["payload"]["date"] != day:
        raise ValueError("方案不属于当前数据范围和交易日期")
    return obj


def owned_settlement(store, oid, source_key, day):
    obj = ml.get_object(store, oid, "business_settlement")
    if obj["payload"]["source_key"] != source_key or obj["payload"]["date"] != day:
        raise ValueError("结算记录不属于当前数据范围和交易日期")
    return obj


def information_budget(model):
    return model["payload"]["policy"].get("information_budget", "d2_history")


def prediction(store, oid, task, day):
    obj = ml.get_object(store, oid, "prediction")
    p = obj["payload"]
    model = ml.get_object(store, p["model_id"], "model")
    if p.get("validation_only"):
        raise ValueError("调参验证预测不能作为事前申报方案输入，请选择选参边界之后的研究预测")
    if p["task"] != task or p["date"] != day or model["payload"]["task"] != task:
        raise ValueError("保存预测的任务或日期与当前方案不一致")
    if ml.job(store, model["payload"]["job_id"])["state"] != "succeeded":
        raise ValueError("保存预测所属作业没有真实成功退出记录")
    grid = tc.slots(task)
    points = p["points"]
    if sorted(v["slot"] for v in points) != grid or any(not math.isfinite(v["predicted"]) for v in points):
        raise ValueError("保存预测缺少完整且唯一的任务时段")
    if tc.spec(task)["intraday"]:
        raise ValueError("申报前方案不能使用后来滚动取得的日内信息")
    return obj, model


def authorize_policy(store, payload, principal=None):
    from .knowledge_core import Access, get_clause
    for evidence in payload.get("knowledge_evidence", []):
        get_clause(store, evidence["id"], principal or Access(), require_published=False)


def public_object(obj):
    p = obj["payload"]
    return dict(p, usage_assessment=assessment(p),id=obj["id"], created_at=obj["created_at"], status="saved",
                parent_id=p.get("parent_plan_id") if obj["kind"] == "business_plan" else p["plan_id"])


def settlements(store, plan_id):
    rows = store.db.execute("SELECT object_id FROM ml_object WHERE kind='business_settlement' AND parent_id=? ORDER BY rowid DESC", (plan_id,))
    return [public_object(ml.get_object(store, r[0], "business_settlement")) for r in rows]


def plan_summary(store, obj):
    p = public_object(obj)
    result = {k: p[k] for k in ("id", "name", "version", "parent_id", "source_key", "date", "task", "model_id", "record_id", "status", "parameters", "estimated", "risk", "created_at", "actor", "reason")}
    latest = settlements(store, obj["id"])
    result["latest_settlement"] = latest[0] if latest else None
    result["parent_name"] = p.get("parent_name")
    result["usage_assessment"] = p["usage_assessment"]
    for key in ("rule_bundle_id", "rule_snapshot", "knowledge_evidence"):
        result[key] = p.get(key)
    return result


def list_plans(store, source_key, day, principal=None):
    result=[]
    for obj in ml.objects(store,"business_plan",10000):
        if obj["payload"]["source_key"] != source_key or obj["payload"]["date"] != day:continue
        try:authorize_policy(store,obj["payload"],principal)
        except PermissionError:continue
        result.append(plan_summary(store,obj))
    return result


def catalog_data(store, source_key, day, record_id="", principal=None):
    if source_key != SOURCE:
        return dict(source_key=source_key, date=day, context_version="", predictions=[], observations=[], plans=[], notice="申报与结算研究当前仅使用既有山东公开历史数据；此范围暂无可用业务链。")
    predictions, observations = [], []
    for obj in ml.objects(store, "prediction", 10000):
        p = obj["payload"]
        if p["date"] != day or p["task"] not in (PV_TASK, *PRICE_TASKS.values()):
            continue
        try:
            _, model = prediction(store, obj["id"], p["task"], day)
        except ValueError:
            continue
        predictions.append(dict(id=obj["id"], record_id=obj["id"], model_id=model["id"], task=p["task"], date=day,
                                name=model["display_name"]+" · "+obj["display_name"], unit=p["unit"],
                                information_budget=information_budget(model), input_source_hash=obj["source_hash"], cutoff_at=p["logical_cutoff"]))
    if record_id:
        prediction(store, record_id, PV_TASK, day)
        for row in store.db.execute("SELECT observation_id FROM ml_observations WHERE prediction_id=? ORDER BY created_at DESC,observation_id DESC", (record_id,)):
            obs = ml.get_object(store, row[0], "observation_match")
            source_name = ml.get_object(store, obs["payload"]["source_revision_id"], "source_revision")["display_name"]
            observations.append(dict(id=obs["id"], prediction_id=record_id, name=obs["display_name"], source_name=source_name, checked_at=obs["payload"]["checked_at"]))
    version = ml.digest(dict(source=source_key, day=day, record=record_id,
                             predictions=[v["id"] for v in predictions], observations=[v["id"] for v in observations]))
    return dict(source_key=source_key, date=day, context_version=version, predictions=predictions,
                observations=observations, plans=list_plans(store, source_key, day, principal), notice=NOTICE)


def training_risk(model, negative_power_handling="clip_zero"):
    """Training-only residual description, without tune/promotion/final labels."""
    p = model["payload"]
    arrays = ml.read_npz(p["arrays"])
    required = ["train_"+k for k in ("x", "y", "days", "slots")]
    if not all(k in arrays for k in required):
        return dict(available=False, sample_hours=0, lower_error_mwh=None, upper_error_mwh=None, mean_error_mwh=None,
                    notice="此模型未保存可核验的训练期残差，风险区间留空。")
    data = {k: arrays["train_"+k] for k in ("x", "y", "days", "slots")}
    start = p.get("effective_training_start", p["splits"]["train"][0])
    end = p.get("effective_training_end", p["splits"]["train"][1])
    mask = (data["days"] >= start) & (data["days"] <= end)
    data = {k: v[mask] for k, v in data.items()}
    predicted = ml.predict_payload(p, data)
    groups = {}
    for d, slot, actual, value in zip(data["days"], data["slots"], data["y"], predicted):
        groups.setdefault((str(d), int(slot)//4), []).append((int(slot), float(actual), max(float(value), 0) if negative_power_handling=="clip_zero" else float(value)))
    residuals = [sum((a-v)*.25 for _,a,v in values) for values in groups.values() if len(values)==4 and len({s for s,_,_ in values})==4]
    if not residuals:
        return dict(available=False, sample_hours=0, lower_error_mwh=None, upper_error_mwh=None, mean_error_mwh=None,
                    notice="训练期没有完整小时残差，风险区间留空。")
    low, high = np.quantile(residuals, [.1,.9])
    return dict(available=True, sample_hours=len(residuals), lower_error_mwh=float(low), upper_error_mwh=float(high),
                mean_error_mwh=float(np.mean(residuals)), training_start=start, training_end=end,
                notice="仅为训练期拟合残差的10%至90%描述范围；没有使用目标日实际值，不是已校准的预测置信区间。")


def hour_prices(price_objects, end):
    da = next((v["predicted"] for v in price_objects["da"]["payload"]["points"] if v["slot"]==end), None) if price_objects.get("da") else None
    spread = next((v["predicted"] for v in price_objects["spread"]["payload"]["points"] if v["slot"]==end), None) if price_objects.get("spread") else None
    rt = None
    if price_objects.get("rt"):
        byslot = {v["slot"]:v["predicted"] for v in price_objects["rt"]["payload"]["points"]}
        rt = [byslot[s] for s in range(end-3,end+1)]
    if da is not None and rt is not None:
        spread = sum(rt)/4-da
    elif da is not None and spread is not None:
        rt = [da+spread]*4
    elif rt is not None and spread is not None:
        da = sum(rt)/4-spread
    return da, rt, spread


def create_plan(store, b, principal=None):
    require_research(b.usage,b.research_confirmed,b.assumption_basis)
    if b.parameters is None:raise ValueError("请逐项填写研究参数，不使用默认申报系数或默认费用，也不静默继承历史假设")
    if not b.energy_assumption_confirmed:raise ValueError("请先明确确认区域功率作为平均功率估算电量的研究假设；未确认时不生成方案金额")
    if b.source_key != SOURCE or b.task_id != PV_TASK:
        raise ValueError("当前申报方案仅支持山东区域光伏日前保存预测")
    parent = owned_plan(store, b.plan_id, b.source_key, b.trading_date) if b.action=="derive_plan" else None
    if parent:
        prior = parent["payload"]
        record_id = b.record_id or prior["record_id"]
        ids = {k: getattr(b,k+"_record_id") if k+"_record_id" in b.model_fields_set else prior["price_records"].get(k,{}).get("record_id", "") for k in PRICE_TASKS}
        parameters = b.parameters
    else:
        record_id = b.record_id
        ids = {k:getattr(b,k+"_record_id") for k in PRICE_TASKS}
        parameters = b.parameters
    rule_id = b.rule_bundle_id if "rule_bundle_id" in b.model_fields_set else (parent["payload"].get("rule_bundle_id") if parent else None)
    rule = None
    if rule_id:
        from .rule_tools import validate_for_scope
        rule = validate_for_scope(store, rule_id, "现货", b.trading_date, "research", principal, region="山东")
        explicit = b.parameters.model_fields_set if b.parameters else set()
        if "fee_yuan_mwh" in explicit and parameters.fee_yuan_mwh != rule["parameters"]["fee_yuan_mwh"]:
            raise ValueError("方案费用必须与所选规则一致，请修改费用或选择对应规则")
        parameters = Parameters(**{**parameters.model_dump(), "fee_yuan_mwh": rule["parameters"]["fee_yuan_mwh"]})
    pv, model = prediction(store, record_id, PV_TASK, b.trading_date)
    if b.model_id and b.model_id != model["id"]:
        raise ValueError("光伏模型与保存预测不一致")
    prices = {}
    if sum(bool(v) for v in ids.values())>2:
        raise ValueError("最多选择两类价格预测，避免三个独立预测的价差口径冲突")
    for role, oid in ids.items():
        if not oid:
            continue
        obj, price_model = prediction(store, oid, PRICE_TASKS[role], b.trading_date)
        if obj["source_hash"] != pv["source_hash"] or information_budget(price_model) != information_budget(model) or obj["payload"]["logical_cutoff"] != pv["payload"]["logical_cutoff"]:
            raise ValueError("量价预测必须绑定同一输入版本、交易日、信息预算和预测截止时点")
        prices[role] = obj
    risk = training_risk(model,parameters.negative_power_handling)
    byslot = {v["slot"]:v["predicted"] for v in pv["payload"]["points"]}
    hours = []
    for end in range(3,96,4):
        raw = [byslot[s]*.25 for s in range(end-3,end+1)]
        q = [max(v,0) for v in raw] if parameters.negative_power_handling=='clip_zero' else raw
        quantity = sum(q)
        da, rt, spread = hour_prices(prices,end)
        ratio = parameters.hourly_ratios[end//4] if parameters.hourly_ratios else parameters.bid_ratio
        if parameters.mode == "spread_rule":
            if spread is None:
                raise ValueError("确定性价差规则需要申报前价差预测，或同时选择日前与实时价格预测")
            ratio += (-parameters.ratio_step if spread>parameters.spread_threshold else parameters.ratio_step if spread < -parameters.spread_threshold else 0)
        ratio = min(parameters.max_ratio,max(parameters.min_ratio,ratio))
        bid = quantity*ratio
        if parameters.max_bid_mwh is not None:
            bid = min(bid,parameters.max_bid_mwh)
        fee = sum(abs(v) for v in q)*parameters.fee_yuan_mwh
        value = bid*da+sum((v-bid/4)*p for v,p in zip(q,rt))-fee if da is not None and rt is not None else None
        penalty = 0
        if rule:
            from .rule_tools import calculate_hourly
            measured = calculate_hourly(rule, [dict(hour=end//4, bid_mwh=bid, actual_mw=[v*4 for v in q], da_price=da, rt_prices=rt or [None]*4)])
            value, penalty = measured["value"], measured["penalty"]
        hours.append(dict(hour=end//4,time=f"{end//4:02d}:00–{end//4+1:02d}:00",forecast_mwh=quantity,raw_forecast_mwh=sum(raw),bid_mwh=bid,bid_ratio=ratio,
                          da_forecast=da,rt_forecast=sum(rt)/4 if rt is not None else None,spread_forecast=spread,expected_fee=fee,expected_penalty=penalty,expected_value=value,
                          risk_lower_mwh=(max(0,quantity+risk["lower_error_mwh"]) if parameters.negative_power_handling=="clip_zero" else quantity+risk["lower_error_mwh"]) if risk["available"] else None,
                          risk_upper_mwh=(max(0,quantity+risk["upper_error_mwh"]) if parameters.negative_power_handling=="clip_zero" else quantity+risk["upper_error_mwh"]) if risk["available"] else None,
                          missing_reason=None if value is not None else "缺少两类可还原完整价格的保存预测，预计金额留空",
                          quarter_forecast_mwh=q,quarter_rt_forecast=rt))
    priced = [h for h in hours if h["expected_value"] is not None]
    estimated = dict(forecast_mwh=sum(h["forecast_mwh"] for h in hours),bid_mwh=sum(h["bid_mwh"] for h in hours),expected_fee=sum(h["expected_fee"] for h in hours),
                     expected_penalty=sum(h["expected_penalty"] for h in priced) if priced else None,
                     expected_value=sum(h["expected_value"] for h in priced) if priced else None,priced_hours=len(priced),total_hours=24,
                     notice="仅使用保存预测和明确研究费用，负预测按本方案明确选择处理；这不是正式申报量。实际电价与目标日实绩未用于预计。")
    version = parent["payload"]["version"]+1 if parent else 1
    serial = store.db.execute("SELECT count(*) FROM ml_object WHERE kind='business_plan'").fetchone()[0]+1
    payload = dict(name=f"{b.trading_date} · 申报方案{serial}",version=version,parent_plan_id=parent["id"] if parent else None,parent_name=parent["payload"]["name"] if parent else None,
                   source_key=b.source_key,date=b.trading_date,task=PV_TASK,model_id=model["id"],record_id=record_id,input_source_hash=pv["source_hash"],information_budget=information_budget(model),cutoff_at=pv["payload"]["logical_cutoff"],
                   energy_assumption_confirmed=True,energy_basis="research_assumed_average_power",parameters=parameters.model_dump(),price_records={k:dict(record_id=o["id"],model_id=o["payload"]["model_id"],name=o["display_name"]) for k,o in prices.items()},
                   hours=hours,estimated=estimated,risk=risk,rule=RULE,actor=b.actor,reason=b.reason,actor_verification="intranet_declared",production_eligible=False,time_policy="historical_assumed",notice=NOTICE)
    payload.update(research_contract_version=2,assumption_basis=b.assumption_basis,usage="research",research_confirmed=True)
    payload.update(rule_bundle_id=rule_id, rule_snapshot=rule, knowledge_evidence=[rule["clause"]] if rule else [])
    if rule:
        payload["rule"] = "审核通过的研究规则：日前申报与逐15分钟实时偏差核算，扣除规则版本约定的费用及偏差费用。"
    return payload, pv["source_hash"], parent["id"] if parent else record_id


def calculate_settlement(store, plan, observation, actor, reason):
    p, o = plan["payload"], observation["payload"]
    if observation["parent_id"] != p["record_id"] or o["prediction_id"] != p["record_id"] or o["date"] != p["date"]:
        raise ValueError("实际核对记录不属于方案绑定的预测与交易日")
    _, _, days = data_flow.source_version(store, observation["source_hash"])
    rows = days.get(p["date"],{})
    observed = {v["slot"]:v["actual"] for v in o["points"]}
    if len(observed) != len(o["points"]):
        raise ValueError("实际核对记录存在重复时段")
    for slot, value in observed.items():
        if value != tc.target(PV_TASK,rows,slot):
            raise ValueError("核对实际值与所绑定的原始归档不一致")
    fee_rate = p["parameters"]["fee_yuan_mwh"]
    hours = []
    for saved in p["hours"]:
        h = dict(hour=saved["hour"],time=saved["time"],bid_mwh=saved["bid_mwh"],complete=False,missing_reason=None,
                 actual_mwh=None,da_price=None,rt_price=None,fee=None,penalty=None,value=None,reference=None,expected_value=saved["expected_value"],variance=None,power_effect=None,price_effect=None,fee_effect=None,penalty_effect=None)
        end = saved["hour"]*4+3
        da = tc.hour_value(rows,end,"da_price")
        actual = [observed.get(s) for s in range(end-3,end+1)]
        rt = [rows.get(s,{}).get("rt_price") for s in range(end-3,end+1)]
        if da is None or any(v is None for v in actual+rt):
            h["missing_reason"]="实际功率、实时价格或日前小时价格缺失；整小时不结算，不补零"
            hours.append(h)
            continue
        q = [v*.25 for v in actual]
        fee = sum(abs(v) for v in q)*fee_rate
        bid = saved["bid_mwh"]
        value = bid*da+sum((v-bid/4)*price for v,price in zip(q,rt))-fee
        reference = sum(v*price for v,price in zip(q,rt))-fee
        penalty = 0
        if p.get("rule_snapshot"):
            from .rule_tools import calculate_hourly
            measured = calculate_hourly(p["rule_snapshot"], [dict(hour=saved["hour"], bid_mwh=bid, actual_mw=actual, da_price=da, rt_prices=rt)])
            value, reference, fee, penalty = (measured[k] for k in ("value", "reference", "fee", "penalty"))
        h.update(complete=True,actual_mwh=sum(q),da_price=da,rt_price=sum(rt)/4,fee=fee,penalty=penalty,value=value,reference=reference,negative_intervals=sum(v<0 for v in actual))
        if saved["expected_value"] is not None:
            qhat,rthat = saved["quarter_forecast_mwh"],saved["quarter_rt_forecast"]
            power=sum((a-f)*price for a,f,price in zip(q,qhat,rthat))
            price=bid*(da-saved["da_forecast"])+sum((a-bid/4)*(real-forecast) for a,real,forecast in zip(q,rt,rthat))
            fees=saved["expected_fee"]-fee
            penalties=(saved.get("expected_penalty") or 0)-penalty
            variance=value-saved["expected_value"]
            if not math.isclose(power+price+fees+penalties,variance,rel_tol=1e-10,abs_tol=1e-6):
                raise ValueError("逐小时量价费用分解未与总差额核平")
            h.update(variance=variance,power_effect=power,price_effect=price,fee_effect=fees,penalty_effect=penalties)
        hours.append(h)
    complete=[h for h in hours if h["complete"]]
    matched=[h for h in complete if h["expected_value"] is not None]
    def total(key, group):
        return sum(h[key] for h in group) if group else None
    actual=dict(full_day_value=total("value",complete) if len(complete)==24 else None,complete=len(complete)==24,value=total("value",complete),reference=total("reference",complete),delta=sum(h["value"]-h["reference"] for h in complete) if complete else None,
                actual_mwh=total("actual_mwh",complete),bid_mwh=total("bid_mwh",complete),fee=total("fee",complete),penalty=total("penalty",complete),settled_hours=len(complete),excluded_hours=24-len(complete),negative_intervals=sum(h.get("negative_intervals",0) for h in complete))
    comparison=dict(expected_value=total("expected_value",matched),actual_value=total("value",matched),delta=total("variance",matched),power_effect=total("power_effect",matched),price_effect=total("price_effect",matched),fee_effect=total("fee_effect",matched),penalty_effect=total("penalty_effect",matched),matched_hours=len(matched),unmatched_hours=24-len(matched),notice="仅比较预计与实际都完整的同一小时；正负差额为代数分解，不是天气或设备的因果诊断。")
    return dict(source_key=p["source_key"],date=p["date"],task=PV_TASK,plan_id=plan["id"],record_id=p["record_id"],model_id=p["model_id"],observation_id=observation["id"],observation_name=observation["display_name"],
                observation_source_hash=observation["source_hash"],source_revision_id=o["source_revision_id"],hours=hours,actual=actual,comparison=comparison,parameters=p["parameters"],rule=p["rule"],rule_bundle_id=p.get("rule_bundle_id"),rule_snapshot=p.get("rule_snapshot"),knowledge_evidence=p.get("knowledge_evidence",[]),
                research_contract_version=p.get("research_contract_version"),assumption_basis=p.get("assumption_basis"),source_plan_assessment=assessment(p),
                actor=actor,reason=reason,actor_verification="intranet_declared",production_eligible=False,time_policy="historical_assumed",notice=NOTICE)


def plan_detail(store, oid, source_key, day, principal=None):
    plan=owned_plan(store,oid,source_key,day)
    authorize_policy(store,plan["payload"],principal)
    return dict(plan=public_object(plan),settlements=settlements(store,oid),notice=NOTICE)


@router.get("/catalog")
def catalog(request: Request,source_key: str=SOURCE,trading_date: str="",record_id: str="",usage: str="business",store: Store=Depends(store_dep)):
    date.fromisoformat(trading_date)
    from .knowledge_core import access_from_request
    if usage!="research":return dict(source_key=source_key,date=trading_date,context_version="",predictions=[],observations=[],plans=[],notice="默认场站业务不使用公开研究方案或合成金额；请在场站业务中核对真实资料与规则。",blocked=True)
    return catalog_data(store,source_key,trading_date,record_id,access_from_request(request))


@router.get("/plans")
def plans(request: Request,source_key: str=SOURCE,trading_date: str="",usage: str="business",store: Store=Depends(store_dep)):
    date.fromisoformat(trading_date)
    from .knowledge_core import access_from_request
    return dict(plans=list_plans(store,source_key,trading_date,access_from_request(request)) if usage=="research" else [],notice=RESEARCH_NOTICE)


@router.get("/plans/{oid}")
def detail(oid: str,request: Request,source_key: str=SOURCE,trading_date: str="",store: Store=Depends(store_dep)):
    from .knowledge_core import access_from_request
    return plan_detail(store,oid,source_key,trading_date,access_from_request(request))


@router.post("/commands")
def command(b: Command,request: Request,store: Store=Depends(store_dep)):
    from .knowledge_core import access_from_request
    principal=access_from_request(request)
    origin=request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403,"请从本站申报与结算页面操作")
    return command_for_actor(b,store,principal)


def command_for_actor(b,store,principal):
    require_research(b.usage,b.research_confirmed,b.assumption_basis)
    if b.action not in {"create_plan","derive_plan","settle"}:
        raise ValueError("未登记的申报与结算操作")
    fingerprint=ml.digest(dict(command=b.model_dump(),supplied=sorted(b.model_fields_set)))
    subject="business-command:"+ml.digest(b.key)
    previous=ml.state(store,subject)
    if previous["state"]=="saved":
        if previous["detail"]["request_hash"]!=fingerprint:
            raise ValueError("提交标记已用于另一业务操作")
        oid=previous["detail"]["plan_id"]
        result=plan_detail(store,oid,b.source_key,b.trading_date,principal)
        saved=ml.get_object(store,previous["detail"]["object_id"])
        if saved["kind"]=="business_settlement":
            result["settlement"]=public_object(saved)
        return result
    if b.context_version and b.context_version!=catalog_data(store,b.source_key,b.trading_date,b.record_id,principal)["context_version"]:
        raise ValueError("预测或观测范围已变化，请刷新业务数据后重试")
    if b.action in {"create_plan","derive_plan"}:
        payload,source_hash,parent=create_plan(store,b,principal)
        kind="business_plan"
    else:
        plan=owned_plan(store,b.plan_id,b.source_key,b.trading_date)
        authorize_policy(store,plan["payload"],principal)
        if assessment(plan["payload"])["legacy_affected"]:
            raise ValueError("历史方案尚未逐项确认假设；请带入并核对全部参数，派生新的研究方案后再核算，原金额保持不变")
        if b.record_id and b.record_id!=plan["payload"]["record_id"]:
            raise ValueError("方案与当前选中预测不一致")
        if not b.observation_id:
            raise ValueError("实际结算必须选择已保存的实际核对版本")
        observation=ml.get_object(store,b.observation_id,"observation_match")
        payload=calculate_settlement(store,plan,observation,b.actor,b.reason)
        payload.update(research_contract_version=2,assumption_basis=b.assumption_basis,usage="research",research_confirmed=True,source_plan_assessment=assessment(plan["payload"]))
        count=store.db.execute("SELECT count(*) FROM ml_object WHERE kind='business_settlement' AND parent_id=?",(plan["id"],)).fetchone()[0]+1
        payload.update(name=plan["payload"]["name"]+f" · 实际结算{count}",version=count)
        source_hash,parent,kind=observation["source_hash"],plan["id"],"business_settlement"
    store.db.execute("BEGIN IMMEDIATE")
    try:
        prior=ml.state(store,subject)
        if prior["state"]=="saved":
            if prior["detail"]["request_hash"]!=fingerprint:
                raise ValueError("提交标记已用于另一业务操作")
            store.db.rollback()
            result=plan_detail(store,prior["detail"]["plan_id"],b.source_key,b.trading_date,principal)
            saved=ml.get_object(store,prior["detail"]["object_id"])
            if saved["kind"]=="business_settlement":
                result["settlement"]=public_object(saved)
            return result
        if kind=="business_plan":
            serial=store.db.execute("SELECT count(*) FROM ml_object WHERE kind='business_plan'").fetchone()[0]+1
            payload["name"]=f"{b.trading_date} · 申报方案{serial}"
        else:
            count=store.db.execute("SELECT count(*) FROM ml_object WHERE kind='business_settlement' AND parent_id=?",(parent,)).fetchone()[0]+1
            payload.update(name=plan["payload"]["name"]+f" · 实际结算{count}",version=count)
        oid=ml.add_object(store,kind,payload,source_hash,parent)
        stored=store.db.execute("SELECT payload_json FROM ml_object WHERE object_id=?",(oid,)).fetchone()[0]
        store.db.execute("INSERT INTO business_usage_assessment VALUES(?,?,?,?,?,?)",("usage:"+oid,oid,"explicit_research",RESEARCH_NOTICE,stored,ml.now()))
        plan_id=oid if kind=="business_plan" else payload["plan_id"]
        ml.event(store,oid,"saved",actor=b.actor,reason=b.reason)
        ml.event(store,subject,"saved",request_hash=fingerprint,plan_id=plan_id,object_id=oid)
        store.db.commit()
    except Exception:
        store.db.rollback()
        raise
    result=plan_detail(store,plan_id,b.source_key,b.trading_date,principal)
    if kind=="business_settlement":
        result["settlement"]=public_object(ml.get_object(store,oid,"business_settlement"))
    return result


@router.get("/plan-comparison")
def compare_saved_plans(request: Request, source_key: str, trading_date: str, plan_id: str, comparison_id: str, store: Store=Depends(store_dep)):
    """Compare fixed expected outputs only when their source and forecasts match."""
    from .knowledge_core import access_from_request
    principal=access_from_request(request)
    objects=[owned_plan(store,oid,source_key,trading_date) for oid in (plan_id,comparison_id)]
    for obj in objects:authorize_policy(store,obj["payload"],principal)
    return comparison_data(objects[0],objects[1])


def comparison_data(left,right):
    a,b=left["payload"],right["payload"]
    reasons=[]
    if left['id']==right['id']:reasons.append('请选择不同方案')
    if any(assessment(p)['legacy_affected'] for p in (a,b)):reasons.append('历史假设尚未逐项确认，不能直接作效果比较')
    for key,label in [('source_key','数据来源'),('date','交易日期'),('input_source_hash','数据版本'),('record_id','功率预测'),('information_budget','信息条件'),('cutoff_at','决策时点'),('price_records','价格预测'),('rule_bundle_id','研究规则'),('rule','计算口径')]:
        if a.get(key)!=b.get(key):reasons.append(label+'不一致')
    hours=[]
    for x,y in zip(a.get('hours',[]),b.get('hours',[])):
        if x['hour']!=y['hour']:reasons.append('小时顺序不一致');break
        av,bv=x.get('expected_value'),y.get('expected_value')
        hours.append(dict(hour=x['hour'],time=x['time'],left=av,right=bv,delta=bv-av if av is not None and bv is not None else None,left_mwh=x.get('bid_mwh'),right_mwh=y.get('bid_mwh')))
    if len(a.get('hours',[]))!=24 or len(b.get('hours',[]))!=24:reasons.append('方案未保存完整24小时结构')
    paired=[h for h in hours if h['delta'] is not None]
    return dict(comparable=not reasons,reasons=reasons,left=dict(name=a['name'],version=a['version']),right=dict(name=b['name'],version=b['version']),hours=hours if not reasons else [],matched_hours=len(paired) if not reasons else 0,delta=sum(h['delta'] for h in paired) if paired and not reasons else None,notice='对照方案减当前方案，仅比较共同有预测价格的小时。结果是已声明假设下的预计差异，不是实际经营增益。')


@router.get("/study-report")
def study_report(request: Request,source_key:str,trading_date:str,plan_id:str,store:Store=Depends(store_dep)):
    from .knowledge_core import access_from_request
    obj=owned_plan(store,plan_id,source_key,trading_date);p=obj['payload']
    authorize_policy(store,p,access_from_request(request))
    prediction=ml.get_object(store,p['record_id'],'prediction');model=ml.get_object(store,p['model_id'],'model')
    latest=settlements(store,plan_id);actual=latest[0] if latest else None
    states={}
    for row in store.db.execute("SELECT object_id FROM ml_object WHERE kind='business_review_issue' AND json_extract(payload_json,'$.plan_id')=?",(plan_id,)):
        state=ml.get_object(store,row[0])['state'];states[state]=states.get(state,0)+1
    return dict(date=p['date'],name=p['name'],version=p['version'],source_name='山东区域公开历史数据',model_name=model['display_name'],prediction_name=prediction['display_name'],created_at=obj['created_at'],parameter_basis=assessment(p)['parameter_basis'],qualification=assessment(p),parameters=p['parameters'],estimated=p['estimated'],settlement=dict(name=actual['name'],created_at=actual['created_at'],actual=actual['actual'],comparison=actual['comparison'],qualification=actual['usage_assessment']) if actual else None,review=dict(total=sum(states.values()),verified=states.get('verified',0),pending=sum(v for k,v in states.items() if k!='verified')),notice='摘要只读取此方案保存的输入、预计结果及其最新保存核算。已验证表示完成对照，不等于效果改善；研究金额不代表正式经营业绩。')


def price_preparation(store,record_id,day):
    """List compatible saved predictions and eligible existing weights, without inference."""
    from datetime import timedelta
    from . import public_data,task_catalog
    pv,model=prediction(store,record_id,PV_TASK,day)
    budget=information_budget(model)
    current_hash=public_data.dataset()[0]['source_hash']
    expected_cutoff=(date.fromisoformat(day)-timedelta(days=1)).isoformat()+'T09:00:00+08:00'
    source_current=pv['source_hash']==current_hash
    groups=[]
    saved=catalog_data(store,SOURCE,day)['predictions']
    for role,task in PRICE_TASKS.items():
        records=[r for r in saved if r['task']==task and r['input_source_hash']==pv['source_hash'] and r['information_budget']==budget and r['cutoff_at']==pv['payload']['logical_cutoff']]
        candidates=[]
        for obj in ml.objects(store,'model',10000):
            p=obj['payload']
            if p['task']!=task or information_budget(obj)!=budget or obj['state']=='rejected':continue
            if not ml.is_trained_algorithm(p['algorithm']) or p.get('selected_recipe',{}).get('kind')=='reference':continue
            reason=''
            if not source_current:reason='当前原文件版本已变化，保留旧预测；不能借新源生成旧范围结果'
            elif pv['payload']['logical_cutoff']!=expected_cutoff:reason='功率预测的决策时点与现有价格任务不一致'
            elif ml.job(store,p['job_id'])['state']!='succeeded':reason='模型没有成功完成记录'
            elif day<p['splits']['tune'][0] or date.fromisoformat(day)<=date.fromisoformat(p['selection_end'])+timedelta(days=1):reason='日期不满足模型训练与选择边界'
            elif p['splits']['final_audit'][0]<=day<=p['splits']['final_audit'][1] and not (ml.state(store,task_catalog.seal(obj))['state']=='consumed' and ml.state(store,task_catalog.seal(obj))['detail'].get('model_id')==obj['id']):reason='该日期在此模型尚未启封的最终评估范围'
            candidates.append(dict(id=obj['id'],name=obj['display_name'],available=not reason,reason=reason))
        groups.append(dict(role=role,name=tc.spec(task)['name'],records=records,models=candidates))
    return dict(record_id=record_id,date=day,source_current=source_current,groups=groups,notice='只复用或运行同数据版本、同信息条件、同决策时点的已有模型。最多组合两类价格；不训练、不自动切换功率模型、不生成方案金额。')


@router.get('/price-preparation')
def price_preparation_api(request:Request,record_id:str,trading_date:str,store:Store=Depends(store_dep)):
    from .knowledge_core import access_from_request,require_role
    require_role(access_from_request(request),'reader')
    return price_preparation(store,record_id,trading_date)


class PricePreparationCommand(BaseModel):
    model_config=ConfigDict(extra='forbid')
    record_id:str
    trading_date:str
    models:dict[str,str]
    actor:str=Field(min_length=1,max_length=100)
    reason:str=Field(min_length=10,max_length=4000)


@router.post('/prepare-prices')
def prepare_prices(body:PricePreparationCommand,request:Request,store:Store=Depends(store_dep)):
    from .knowledge_core import access_from_request,require_role
    require_role(access_from_request(request),'reader')
    origin=request.headers.get('origin')
    if origin and urlsplit(origin).netloc!=request.headers.get('host'):raise HTTPException(403,'请从本站操作')
    if not body.actor.strip() or len(body.reason.strip())<10:raise ValueError('请填写操作人与至少十字的组合准备依据')
    return prepare_price_records(store,body.record_id,body.trading_date,body.models,body.actor,body.reason)


def prepare_price_records(store,record_id,day,chosen,actor,reason):
    if not 1<=len(chosen)<=2 or any(role not in PRICE_TASKS for role in chosen):raise ValueError('请明确选择一到两类价格模型')
    ready=price_preparation(store,record_id,day);pv,_=prediction(store,record_id,PV_TASK,day)
    groups={g['role']:g for g in ready['groups']}
    for role,mid in chosen.items():
        candidate=next((m for m in groups[role]['models'] if m['id']==mid),None)
        if not candidate or not candidate['available']:raise ValueError((candidate or {}).get('reason') or '所选价格模型不属于当前兼容范围')
    results=[]
    for role,mid in chosen.items():
        existing=next((r for r in groups[role]['records'] if r['model_id']==mid),None)
        try:
            if existing:obj=ml.get_object(store,existing['record_id'],'prediction');state='reused'
            else:obj=ml.prediction(store,mid,day,input_source_hash=pv['source_hash']);state='created'
            validated,model=prediction(store,obj['id'],PRICE_TASKS[role],day)
            if validated['source_hash']!=pv['source_hash'] or validated['payload']['logical_cutoff']!=pv['payload']['logical_cutoff']:raise ValueError('运行结果与绑定功率预测的来源或时点不一致，未带入方案')
            data_flow.reconcile(store,obj['source_hash'])
            ml.event(store,'price-preparation:'+obj['id'],'price_prepared',actor=actor,reason=reason,power_prediction_id=record_id,reused=state=='reused');store.db.commit()
            results.append(dict(role=role,status=state,name=model['display_name']+' · '+obj['display_name'],record_id=obj['id']))
        except (ValueError,OSError) as exc:
            results.append(dict(role=role,status='failed',name=tc.spec(PRICE_TASKS[role])['name'],reason=str(exc)))
    return dict(complete=all(r['status']!='failed' for r in results),results=results,notice='已完成结果独立保存，失败项不补造、不生成方案；可修正后再次准备，已有同版本结果会复用。')
