"""Source-bound typed tools with Decimal arithmetic and independent sample tests."""
from decimal import Decimal,ROUND_HALF_UP,InvalidOperation
from datetime import date
from typing import Literal
from pydantic import Field,model_validator
from .operating_types import Typed
from .knowledge_core import get_clause
from . import operating_store as ledger

D=Decimal
class ForecastParameters(Typed):
    interval_minutes: int=Field(ge=1,le=1440)
    point_count: int=Field(ge=1,le=1440)
    unit: Literal["MW","MWh","元/MWh"]
class BidParameters(Typed):
    min_price: Decimal
    max_price: Decimal
    max_segments: int=Field(ge=1,le=100)
    interval_minutes: int=Field(ge=1,le=1440)
    point_count: int=Field(ge=1,le=1440)
    price_order: Literal["nondecreasing","nonincreasing","unspecified"]
    deadline_offset_days: int=Field(ge=-7,le=7)
    deadline_local: str=Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    @model_validator(mode='after')
    def limits(self):
        if self.max_price<self.min_price:raise ValueError('申报价上限不能低于下限')
        return self
class SpotParameters(Typed):
    method: Literal["da_rt_difference","real_time_only","monthly_reference"]
    reference_type: str|None=None
class ContractParameters(Typed):
    reference_type: str=Field(min_length=1,max_length=160)
class GreenParameters(Typed):
    period_basis: Literal["calendar_month"]
    allocation: Literal["minimum_of_three"]
class MechanismParameters(Typed):
    reference_type: str=Field(min_length=1,max_length=160)
    official_precision: bool=False
class RoundingParameters(Typed):
    quantity_places: int=Field(ge=0,le=9)
    price_places: int=Field(ge=0,le=9)
    amount_places: int=Field(ge=0,le=6)
    interval_minutes: int=Field(ge=1,le=1440)
    rounding: Literal["ROUND_HALF_UP"]
class FeeParameters(Typed):
    component: Literal["deviation_recovery","allocation","other_fee"]

PARAMETERS={'forecast_contract_v1':ForecastParameters,'bid_constraints_v1':BidParameters,'spot_energy_v1':SpotParameters,'contract_difference_v1':ContractParameters,'green_value_v1':GreenParameters,'mechanism_monthly_v1':MechanismParameters,'rounding_v1':RoundingParameters,'assessed_fee_v1':FeeParameters}
TOOL_NAMES={'forecast_contract_v1':'预测与时间规格','bid_constraints_v1':'报量报价约束','spot_energy_v1':'现货电能分项','contract_difference_v1':'合约电能差价','green_value_v1':'绿色权益分项','mechanism_monthly_v1':'月度机制差价','rounding_v1':'结算精度协议','assessed_fee_v1':'官方费用依据勾稽'}

class SpotInput(Typed):
    da_mwh: Decimal
    actual_mwh: Decimal
    da_price: Decimal
    rt_price: Decimal
class MonthlyInput(Typed):
    actual_mwh: Decimal
    reference_price: Decimal
class ContractInput(Typed):
    quantity_mwh: Decimal=Field(ge=0)
    energy_price: Decimal
    reference_price: Decimal
class GreenInput(Typed):
    contract_mwh: Decimal=Field(ge=0)
    remaining_export_mwh: Decimal=Field(ge=0)
    buyer_consumption_mwh: Decimal=Field(ge=0)
    environment_price: Decimal=Field(ge=0)
class MechanismInput(Typed):
    actual_export_mwh: Decimal=Field(ge=0)
    ratio: Decimal=Field(ge=0,le=1)
    mechanism_price: Decimal
    market_reference: Decimal
    annual_limit_mwh: Decimal=Field(ge=0)
    prior_settled_mwh: Decimal=Field(ge=0)
class RoundInput(Typed):
    quantity: Decimal
    price: Decimal
class ForecastInput(Typed):
    intervals: int=Field(ge=1)
    interval_minutes: int=Field(ge=1)
    unit: str
class BidInput(Typed):
    price: Decimal
    segments: int=Field(ge=1)
class FeeInput(Typed):
    amount: Decimal

INPUTS={'spot_energy_v1':SpotInput,'contract_difference_v1':ContractInput,'green_value_v1':GreenInput,'mechanism_monthly_v1':MechanismInput,'rounding_v1':RoundInput,'forecast_contract_v1':ForecastInput,'bid_constraints_v1':BidInput,'assessed_fee_v1':FeeInput}

def quantize(value,places):return D(str(value)).quantize(D(1).scaleb(-places),rounding=ROUND_HALF_UP)

def evaluate(tool,parameters,inputs):
    params=PARAMETERS[tool].model_validate(parameters).model_dump(mode='json');model=MonthlyInput if tool=='spot_energy_v1' and params['method']=='monthly_reference' else INPUTS[tool];x=model.model_validate(inputs).model_dump()
    if tool=='spot_energy_v1':
        if params['method']=='monthly_reference':return dict(amount=str(x['actual_mwh']*x['reference_price']))
        value=x['actual_mwh']*x['rt_price'] if params['method']=='real_time_only' else x['da_mwh']*x['da_price']+(x['actual_mwh']-x['da_mwh'])*x['rt_price']
        return dict(amount=str(value))
    if tool=='contract_difference_v1':return dict(amount=str(x['quantity_mwh']*(x['energy_price']-x['reference_price'])))
    if tool=='green_value_v1':
        q=min(x['contract_mwh'],x['remaining_export_mwh'],x['buyer_consumption_mwh']);return dict(quantity=str(q),amount=str(q*x['environment_price']))
    if tool=='mechanism_monthly_v1':
        ratio=quantize(x['ratio']*100,2)/100 if params['official_precision'] else x['ratio']
        quantity=x['actual_export_mwh']*ratio
        if params['official_precision']:quantity=quantize(quantity*1000,0)/1000
        q=min(quantity,max(D(0),x['annual_limit_mwh']-x['prior_settled_mwh']));return dict(quantity=str(q),amount=str(q*(x['mechanism_price']-x['market_reference'])))
    if tool=='rounding_v1':return dict(amount=str(quantize(quantize(x['quantity'],params['quantity_places'])*quantize(x['price'],params['price_places']),params['amount_places'])))
    if tool=='forecast_contract_v1':return dict(passed=x['intervals']==params['point_count'] and x['interval_minutes']==params['interval_minutes'] and x['unit']==params['unit'])
    if tool=='bid_constraints_v1':return dict(passed=D(params['min_price'])<=x['price']<=D(params['max_price']) and x['segments']<=params['max_segments'])
    return dict(amount=str(x['amount']),independently_recalculated=False)

def validate_definition(store,p,source_kind,access):
    tool=p['tool'];params=PARAMETERS[tool].model_validate(p['parameters']).model_dump(mode='json')
    if tool=='spot_energy_v1' and params['method']=='monthly_reference' and not params.get('reference_type'):raise ValueError('月度价格路径须明确官方参考价格类型')
    for cid in p['clause_ids']:
        c=get_clause(store,cid,access,require_published=True,region=p['region'],business_date=p['period_start'])
        if source_kind!='synthetic' and c['authority']!='official':raise ValueError('实际资料与公开研究的业务规则必须引用已发布官方原文；内部研究说明不能冒充')
        if c.get('effective_to') and p['period_end']>c['effective_to']:raise ValueError('规则适用期不能超出引用条款有效期')
    sample_model=MonthlyInput if tool=='spot_energy_v1' and params['method']=='monthly_reference' else INPUTS[tool]
    sample_model.model_validate(p['example_input'])
    output=evaluate(tool,params,p['example_input'])
    if not p['expected'] or set(p['expected'])-set(output):raise ValueError('独立算例的预期指标不属于该工具输出')
    for key,value in p['expected'].items():
        if isinstance(output[key],bool):
            if not isinstance(value,bool):raise ValueError('算例布尔预期须明确选择通过或不通过')
        else:
            try: valid=D(str(value)).is_finite()
            except InvalidOperation: valid=False
            if not valid:raise ValueError('独立算例的预期数值须为有限数')
    return params

def test_rule(store,oid,access,actor,reason):
    ledger.permission(access,'reviewer');obj=ledger.get(store,oid,access,'rule')
    if obj['state'] not in {'draft','checked'}:raise ValueError('仅待核验或已核对规则可执行发布前算例')
    p=obj['payload'];validate_definition(store,p,obj['source_kind'],access);actual=evaluate(p['tool'],p['parameters'],p['example_input'])
    matched={k:(actual[k]==v if isinstance(actual[k],bool) else D(str(actual[k]))==D(str(v))) for k,v in p['expected'].items()}
    report=dict(passed=all(matched.values()),actual=actual,expected=p['expected'],matched=matched,notice='实际运行固定工具后比较独立预期；样例通过不等于主体资格和真实资料已经核准。')
    with store.db:ledger.event(store,oid,obj['state'],access,actor,reason,test=report)
    return report

def usable(store,oid,profile,day,access,tool=None,period_end=None):
    obj=ledger.get(store,oid,access,'rule');p=obj['payload'];q=profile['payload']
    if p['region']!=q['region']:raise ValueError('规则适用地区与经营画像不一致，不能按数据集地域替代业务适用范围')
    if obj['profile_id'] not in (None,ledger.profile_root(store,profile['record_id'])) or (obj['source_kind']!=profile['source_kind'] and not shared_official(store,obj,profile['source_kind'],access)):raise ValueError('规则用途或经营画像不一致')
    if obj['state']!='approved':raise ValueError('规则尚未完成实际算例测试及内容审核')
    if tool and p['tool']!=tool:raise ValueError('所选规则的计算工具不匹配')
    if not p['period_start']<=day<=p['period_end']:raise ValueError('规则不适用于当前业务日期')
    if p['subject_type']=='统调光伏' and (q['participation']!='bidder' or not q['dispatch_unit']):raise ValueError('尚无与统调光伏规则对应的参与及调度单元资料')
    if p['subject_type']=='价格接受光伏' and q['participation']!='price_taker':raise ValueError('规则与经营画像的参与方式不一致')
    validate_definition(store,p,obj['source_kind'],access)
    end=period_end or day
    if end<day or end>p['period_end']:raise ValueError('规则有效期不能覆盖全部业务期间')
    if not q['effective_from']<=day<=end<=(q.get('effective_to') or '9999-12-31'):raise ValueError('经营画像有效期不能覆盖全部业务期间')
    # Check revision boundaries inside the period as well as both endpoints.
    # A superseding version can apply for only part of the selected interval.
    dates={day,end}
    for row in store.db.execute('SELECT effective_from,effective_to FROM knowledge_version'):
        for boundary in row:
            if boundary and day<=boundary<=end:dates.add(boundary)
    environment='synthetic' if obj['source_kind']=='synthetic' else 'research'
    for cid in p['clause_ids']:
        for check_day in sorted(dates):
            c=get_clause(store,cid,access,require_published=True,region=p['region'],business_date=check_day)
            if c['environment']!=environment:raise ValueError('政策证据用途与业务规则不一致')
            if p['market'] not in {'通用','全部'} and c['market'] not in {p['market'],'全部'}:raise ValueError('政策原文不适用于规则所声明市场')
    return obj


def shared_official(store,obj,target_source,access):
    """Only independently verified public rule definitions may bind actual inputs."""
    if obj['kind']!='rule' or obj['profile_id'] is not None or obj['source_kind']!='public_reference' or target_source!='actual_declared' or obj['state']!='approved':return False
    if not store.db.execute("SELECT 1 FROM sqlite_master WHERE name='policy_clause_review'").fetchone():return False
    verified={r[0]:r[1] for r in store.db.execute("SELECT clause_id,clause_hash FROM policy_clause_review r WHERE rule_id=? AND decision='executable' AND r.rowid=(SELECT MAX(x.rowid) FROM policy_clause_review x WHERE x.clause_id=r.clause_id)",(obj['record_id'],))}
    if not set(obj['payload']['clause_ids'])<=set(verified):return False
    for cid in verified:
        c=get_clause(store,cid,access,require_published=True)
        import hashlib
        if hashlib.sha256(c['text'].encode()).hexdigest()!=verified[cid]:return False
        if c['authority']!='official' or c['environment']!='research':return False
    return True
