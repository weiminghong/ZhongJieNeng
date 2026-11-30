"""Typed operating facts. No imported data is silently replaced with examples."""
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .storage import instant

class Typed(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False,str_strip_whitespace=True)

class Evidence(Typed):
    source_ref: str=Field(min_length=1,max_length=1500)
    published_at: str|None=None
    available_at: str|None=None
    time_basis: Literal["observed_now","provided_time","verified_publication","unknown"]="unknown"
    @field_validator('source_ref')
    @classmethod
    def no_embedded_credentials(cls,v):
        from urllib.parse import urlsplit
        if '://' in v:
            parsed=urlsplit(v)
            if parsed.username or parsed.password:raise ValueError('来源说明不能包含嵌入凭据')
        return v
    @field_validator("published_at","available_at")
    @classmethod
    def evidence_time(cls,v):return instant(v) if v else None

class Profile(Evidence):
    name: str=Field(min_length=1,max_length=160)
    region: Literal["浙江"]="浙江"
    market_subject: str=""
    station: str=Field(min_length=1,max_length=160)
    dispatch_unit: str=""
    price_node: str=""
    meter_point: str=""
    measurement_boundary: str=""
    capacity_mw: Decimal|None=Field(default=None,gt=0)
    available_capacity_mw: Decimal|None=Field(default=None,ge=0)
    participation: Literal["unknown","bidder","price_taker"]="unknown"
    day_ahead_settlement: Literal["unknown","yes","no"]="unknown"
    effective_from: date
    effective_to: date|None=None
    qualification_basis: str=""
    @model_validator(mode="after")
    def bounds(self):
        if self.effective_to and self.effective_to<self.effective_from:raise ValueError("经营画像有效期结束不能早于开始")
        if self.available_capacity_mw is not None and self.capacity_mw is not None and self.available_capacity_mw>self.capacity_mw:raise ValueError("可用容量不能高于登记容量")
        return self

class Period(Evidence):
    period_start: date
    period_end: date
    name: str=Field(min_length=1,max_length=180)
    @model_validator(mode="after")
    def ordered(self):
        if self.period_end<self.period_start:raise ValueError("业务期间结束不能早于开始")
        return self

class Interval(Typed):
    start: str
    end: str
    @field_validator("start","end")
    @classmethod
    def aware(cls,v):return instant(v)
    @model_validator(mode="after")
    def ordered(self):
        if self.end<=self.start:raise ValueError("时段结束必须晚于开始")
        return self

class ContractPoint(Interval):
    quantity_mwh: Decimal=Field(ge=0)
    reference_price: Decimal|None=None

class Contract(Period):
    counterparty: str=Field(min_length=1,max_length=180)
    product: Literal["energy","green"]
    price_basis: Literal["energy_only","energy_environment_split","overall_and_environment"]
    price_yuan_mwh: Decimal
    environment_price_yuan_mwh: Decimal|None=None
    reference_price_type: str=Field(min_length=1,max_length=160)
    node: str=Field(min_length=1,max_length=160)
    tax_basis: Literal["inclusive","exclusive"]
    confirmation_ref: str=Field(min_length=1,max_length=400)
    rights_id: str|None=None
    rows: list[ContractPoint]=Field(min_length=1,max_length=20000)
    @model_validator(mode="after")
    def pricing(self):
        if self.product=="green" and (self.environment_price_yuan_mwh is None or self.price_basis=="energy_only"):raise ValueError("绿电合同须明确环境价值和电能价格表示口径")
        if self.product=="energy" and self.price_basis!="energy_only":raise ValueError("普通电能合同应选择电能价格口径")
        if self.environment_price_yuan_mwh is not None and self.environment_price_yuan_mwh<0:raise ValueError("环境价值不能为负")
        return self

class Right(Period):
    right_type: Literal["green_energy","certificate","mechanism"]
    unit: Literal["MWh","certificate"]
    granted_quantity: Decimal=Field(ge=0)
    used_quantity: Decimal=Field(ge=0)
    eligibility_ref: str=Field(min_length=1,max_length=1000)
    mechanism_price: Decimal|None=None
    mechanism_ratio: Decimal|None=Field(default=None,ge=0,le=1)
    annual_limit_mwh: Decimal|None=Field(default=None,ge=0)
    prior_settled_mwh: Decimal|None=Field(default=None,ge=0)
    annual_limit_basis: str=""
    @model_validator(mode="after")
    def balances(self):
        if self.used_quantity>self.granted_quantity:raise ValueError("已使用权益不能超过获配额度")
        if self.right_type=="mechanism" and self.unit!="MWh":raise ValueError("机制电量使用MWh口径")
        if self.right_type=="certificate" and self.unit!="certificate":raise ValueError("证书权益须使用证书数量口径")
        return self

class RightUse(Period):
    right_id: str
    contract_id: str|None=None
    reservation_id: str|None=None
    quantity: Decimal=Field(ge=0)
    buyer_consumption_mwh: Decimal|None=Field(default=None,ge=0)
    confirmation_ref: str=Field(min_length=1,max_length=400)

class Reservation(Period):
    right_id: str
    quantity: Decimal=Field(gt=0)
    purpose: str=Field(min_length=1,max_length=500)

class BidPoint(Interval):
    quantity_mwh: Decimal=Field(ge=0)
    price_yuan_mwh: Decimal|None=None
    segment: int=Field(default=1,ge=1,le=100)

class Bid(Period):
    forecast_id: str|None=None
    contract_ids: list[str]=Field(default_factory=list,max_length=100)
    reservation_ids: list[str]=Field(default_factory=list,max_length=100)
    rule_ids: list[str]=Field(default_factory=list,max_length=30)
    offer_type: Literal["draft","standing"]="draft"
    contract_scope: Literal["unknown","none_confirmed","bound"]="unknown"
    contract_basis: str=""
    rights_scope: Literal["unknown","none_confirmed","bound"]="unknown"
    rights_basis: str=""
    assumption: str=Field(min_length=1,max_length=2000)
    rows: list[BidPoint]=Field(min_length=1,max_length=20000)

class Submission(Period):
    bid_id: str
    channel: Literal["file_export","platform_record"]
    submitted_at: str|None=None
    platform_ref: str=""
    @field_validator("submitted_at")
    @classmethod
    def aware(cls,v):return instant(v) if v else None

class Receipt(Period):
    submission_id: str
    result: Literal["accepted","rejected","unknown","sealed","withdrawn"]
    platform_ref: str=Field(min_length=1,max_length=400)
    received_at: str
    effective_submission: bool=False
    message: str=Field(min_length=1,max_length=1000)
    @field_validator("received_at")
    @classmethod
    def aware(cls,v):return instant(v)

class ClearingPoint(Interval):
    quantity_mwh: Decimal
    price_yuan_mwh: Decimal

class Clearing(Period):
    stage: Literal["day_ahead","real_time"]
    node: str=Field(min_length=1,max_length=160)
    price_type: str=Field(min_length=1,max_length=160)
    result_ref: str=Field(min_length=1,max_length=400)
    submission_id: str|None=None
    finality: Literal["provisional","final"]
    tax_basis: Literal["inclusive","exclusive"]
    rows: list[ClearingPoint]=Field(min_length=1,max_length=20000)

class MeterPoint(Interval):
    export_mwh: Decimal=Field(ge=0)
    import_mwh: Decimal=Field(ge=0)

class Meter(Period):
    meter_point: str=Field(min_length=1,max_length=160)
    boundary: str=Field(min_length=1,max_length=160)
    multiplier: Decimal=Field(gt=0)
    loss_factor: Decimal=Field(gt=0,le=1)
    values_basis: Literal["register_delta","settlement_energy"]
    energy_direction: Literal["export","net_export"]
    finality: Literal["provisional","final"]
    correction_ref: str=""
    rows: list[MeterPoint]=Field(min_length=1,max_length=20000)
    @model_validator(mode="after")
    def factors(self):
        if self.values_basis=="settlement_energy" and (self.multiplier!=1 or self.loss_factor!=1):raise ValueError("已经是结算电量的记录不能重复乘倍率或损耗系数")
        return self

class ReferencePoint(Interval):
    price_yuan_mwh: Decimal

class Reference(Period):
    reference_type: str=Field(min_length=1,max_length=160)
    node: str=Field(min_length=1,max_length=160)
    price_yuan_mwh: Decimal|None=None
    rows: list[ReferencePoint]=Field(default_factory=list,max_length=20000)
    tax_basis: Literal["inclusive","exclusive"]
    finality: Literal["provisional","final"]
    @model_validator(mode="after")
    def prices(self):
        if (self.price_yuan_mwh is None)==(not self.rows):raise ValueError("参考价须且只能提供期间价格或逐时段价格之一")
        return self

class Assessment(Period):
    component: Literal["deviation_recovery","allocation","other_fee"]
    amount_yuan: Decimal
    assessment_ref: str=Field(min_length=1,max_length=400)
    formula_status: Literal["external_assessed"]
    rule_id: str|None=None
    finality: Literal["provisional","final"]

class BillLine(Typed):
    line_ref: str=Field(min_length=1,max_length=200)
    component: Literal["spot_energy","contract_difference","green_value","mechanism_difference","deviation_recovery","allocation","other_fee"]
    amount_yuan: Decimal
    origin_period: str=Field(min_length=1,max_length=160)
    source_component_name: str|None=None

class Bill(Period):
    bill_ref: str=Field(min_length=1,max_length=400)
    meter_id: str|None=None
    tax_basis: Literal["inclusive","exclusive"]
    finality: Literal["provisional","final"]
    correction_of: str|None=None
    rows: list[BillLine]=Field(min_length=1,max_length=20000)
    @model_validator(mode="after")
    def unique(self):
        if len({r.line_ref for r in self.rows})!=len(self.rows):raise ValueError("账单行编号不能重复")
        return self

class FeaturePoint(Interval):
    features: list[float|None]=Field(min_length=1,max_length=100)

class ModelInput(Period):
    model_id: str
    cutoff_at: str
    feature_names: list[str]=Field(min_length=1,max_length=100)
    feature_basis: str=Field(min_length=1,max_length=2000)
    rows: list[FeaturePoint]=Field(min_length=1,max_length=1000)
    @field_validator("cutoff_at")
    @classmethod
    def aware(cls,v):return instant(v)

class Rule(Period):
    region: Literal["浙江"]="浙江"
    market: Literal["现货","中长期","绿电","机制","通用"]
    subject_type: Literal["光伏","统调光伏","价格接受光伏"]
    tool: Literal["forecast_contract_v1","bid_constraints_v1","spot_energy_v1","contract_difference_v1","green_value_v1","mechanism_monthly_v1","rounding_v1","assessed_fee_v1"]
    clause_ids: list[str]=Field(min_length=1,max_length=12)
    parameters: dict=Field(default_factory=dict)
    applicability_basis: str=Field(min_length=1,max_length=2000)
    exceptions: str=Field(min_length=1,max_length=2000)
    example_source: Literal["explicit_test"]
    example_input: dict
    expected: dict

class Review(Period):
    target_id: str
    category: Literal["data","dispatch","forecast","submission","contract","settlement","other"]
    evidence: str=Field(min_length=1,max_length=3000)
    comparison_id: str|None=None

MODELS={"profile":Profile,"contract":Contract,"right":Right,"reservation":Reservation,"right_use":RightUse,"bid":Bid,"submission":Submission,"receipt":Receipt,"clearing":Clearing,"meter":Meter,"reference":Reference,"assessment":Assessment,"bill":Bill,"model_input":ModelInput,"rule":Rule,"review":Review}
NAMES={"receipt_batch":"资料接入批次","profile":"经营画像","contract":"合同成交与分解","right":"权益与机制资格","reservation":"权益在途占用","right_use":"权益履约分配","bid":"报价方案","submission":"实际申报记录","receipt":"平台回执","clearing":"市场出清","meter":"结算计量","reference":"结算参考价格","assessment":"官方费用依据","bill":"官方账单","model_input":"模型输入快照","rule":"业务规则卡","review":"业务复核","forecast":"模型预测","calculation":"分项核算","reconciliation":"账单对账","workflow_task":"智能体业务任务"}
STATES={"queued":"排队中","running":"执行中","waiting_data":"等待资料补齐","waiting_permission":"等待授权核验","interrupted":"执行中断","failed":"未完成","cancel_requested":"正在取消","cancelled":"已取消","draft":"待核验","checked":"资料已核对","approved":"内容已审核","rejected":"已退回","withdrawn":"已撤回","released":"已释放","closed":"对账已归档","disputed":"差异待处理","verified":"对账核验已记录","tested":"算例通过","completed":"已生成"}
