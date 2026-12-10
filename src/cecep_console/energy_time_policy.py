"""Shared decision-time qualification; archive browsing is a separate operation."""
from datetime import datetime
import math
from .energy_contracts import instant


def qualify_value(value, *, role, target_start, target_end, cutoff,
                  published_at=None, arrived_at=None, deterministic_calendar=False, released_result=False):
    def result(available, reason):
        return {"available":available,"value":value if available else None,"reason":reason,
                "published_at":published_at,"arrived_at":arrived_at}
    if not isinstance(value,(int,float)) or isinstance(value,bool) or not math.isfinite(value):
        return result(False,"原值缺失或不是有效数值")
    bound=datetime.fromisoformat(instant(cutoff))
    start,end=datetime.fromisoformat(instant(target_start)),datetime.fromisoformat(instant(target_end))
    if end<=start:raise ValueError("数据有效区间无效")
    if role=="calendar" and deterministic_calendar:
        return result(True,"确定性日历，不包含未来观测")
    if role in ("research_correction","synthetic"):
        return result(False,"人工研究或合成输入，不升级为独立事前事实")
    if role not in ("actual","aggregated_actual","reanalysis","historical_reanalysis","forecast","external_forecast"):
        return result(False,"未登记的决策数据角色")
    if role not in ("forecast","external_forecast") and not released_result and end>bound:
        return result(False,"目标区间尚未结束，完整观测或统计不可用于此前决策")
    if not published_at or not arrived_at:
        return result(False,"缺原发布时间或系统到达时间证据")
    if datetime.fromisoformat(instant(published_at))>bound:
        return result(False,"此版本晚于决策截止发布")
    if datetime.fromisoformat(instant(arrived_at))>bound:
        return result(False,"此版本晚于决策截止到达")
    if datetime.fromisoformat(instant(arrived_at))<datetime.fromisoformat(instant(published_at)):
        return result(False,"系统到达时间早于原发布时间，时序证据不一致")
    return result(True,"此版本的发布时间、到达时间与角色通过截止校验")


def qualify_field(value, definition, timing, *, target_start, target_end, cutoff):
    """Only a verified DAM product can be a published result for a future hour.

    The per-field issued/available timestamps are distinct existing provenance
    fields. Missing timestamps are not replaced with the target or import time.
    """
    timing=timing if isinstance(timing,dict) else {}
    released=(definition.get('key')=='dam_lmp' and definition.get('provider')=='CAISO'
              and definition.get('product')=='PRC_LMP_DAM' and definition.get('role')=='actual'
              and definition.get('unit')=='USD/MWh')
    return qualify_value(value,role=definition.get('role'),target_start=target_start,target_end=target_end,
        cutoff=cutoff,published_at=timing.get('issued_at'),arrived_at=timing.get('available_at'),released_result=released)


def stage_modules(purpose,ctx=None):
    if purpose=="day_ahead":
        pre=next((x for x in (ctx or {}).get('coverage',[]) if x['key']=='price_update'),{})
        qualified=(ctx or {}).get('mode')=='reconstruction' and pre.get('stage')=='pre_declaration' and pre.get('pre_declaration_qualified') is True and pre.get('input_qualified') is True and bool(pre.get('run_id'))
        return ('pv_day','price_day','price_update') if qualified else ('pv_day','price_day')
    if purpose=="intraday":return ("pv_day","price_day","pv_update","price_update")
    raise ValueError("请选择已登记的日前或日内用途")


def analysis_intent(body):
    intent=body.get('analysis_intent') or ('decision' if body.get('mode')=='strict' else 'retrospective')
    if intent not in ('decision','retrospective'):
        raise ValueError('请选择事前决策或事后研究用途')
    if intent=='decision' and body.get('mode')!='strict':
        raise ValueError('事前决策不能使用事后研究取数规则，请核验严格信息截止')
    return intent


def guard_edit(start, decision_at, *, intent, purpose):
    if intent=='decision' and purpose=='intraday' and datetime.fromisoformat(instant(start))<=datetime.fromisoformat(instant(decision_at)):
        raise ValueError('该区间已经开始，不能作为新的日内可执行调整；反事实研究需另行明确选择')


def restrict_stage(ctx, purpose):
    allowed=stage_modules(purpose,ctx)
    for point in ctx["points"]:
        for module in point["predictions"]:
            if module not in allowed:point["predictions"][module]=None
    for item in ctx["coverage"]:
        if item["key"] not in allowed:
            item.update(count=0,run_id=None,status="此阶段不使用日内结果")
    return ctx


def validate_feature_times(names, values, provenance, cutoff, *, missing_allowed=False):
    evidence=provenance.get('time_evidence')
    if not isinstance(evidence,list) or len(evidence)!=len(names):
        raise ValueError('缺少逐项输入来源与可得时间证据，不能以矩阵形状代替事前资格')
    for name,value,item in zip(names,values,evidence):
        if not isinstance(item,dict) or item.get('feature')!=name:
            raise ValueError('输入时间证据与实际特征顺序不一致')
        if value is None and missing_allowed and item.get('state')=='missing':
            continue
        try:
            qualified=qualify_value(value,role=item.get('role'),target_start=item['target_start'],target_end=item['target_end'],cutoff=cutoff,published_at=item.get('published_at'),arrived_at=item.get('arrived_at'),deterministic_calendar=item.get('deterministic_calendar') is True)
        except (KeyError,TypeError):raise ValueError('输入时间证据缺少有效区间或合法数据角色') from None
        if not qualified['available']:
            raise ValueError('实际模型输入未通过决策截止核验：'+qualified['reason'])
