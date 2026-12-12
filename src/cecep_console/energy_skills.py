"""Versioned business skills for the current four-module research system."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Skill:
    name:str
    purpose:str
    tools:tuple[str,...]
    required:tuple[str,...]
    version:str='1.3'
    max_turns:int=6
    max_calls:int=12
    max_seconds:int=180


COMMON=('inspect_context','model_readiness','search_documents','read_experiences','check_rules','model_intervals')
SKILLS={
 'prediction_execution':Skill('执行当前专业预测业务','按已授权的固定来源、模型、输入与基线组织专业预测工具；提交与真正完成分开。',('inspect_context','source_quality','check_rules','search_documents','inspect_prediction','prepare_prediction_inputs','execute_prediction','read_prediction_receipt'),('inspect_context','source_quality','search_documents','inspect_prediction','prepare_prediction_inputs','execute_prediction','read_prediction_receipt'),version='1.4',max_calls=10,max_turns=12),
 'plan_reassessment':Skill('重新核查当前方案','读取指定人工版本的当前采用值、原模型及依据；不把原文字或原模型风险称为人工修改后的新结论。',COMMON+('read_plan','read_forecasts','quantity_price_facts','assess_risk'),('inspect_context','read_plan','assess_risk','search_documents','read_experiences'),version='1.4',max_turns=8),
 'data_check':Skill('核对运行数据','检查已有资料、缺值、范围与真实可用性，不补造资料。',COMMON+('source_quality','read_series','model_inputs'),('inspect_context','source_quality','model_readiness')),
 'day_ahead':Skill('研判日前量价','核对日前功率与价格的重点小时，说明当前研究边界。',COMMON+('read_forecasts','model_inputs','quantity_price_facts','read_series','assess_risk'),('inspect_context','read_forecasts','quantity_price_facts','search_documents','assess_risk'),version='1.3'),
 'intraday':Skill('核对日内修订','比较原基线、原始修正量与采用值，分开价格和价差目标。',COMMON+('read_forecasts','model_inputs','compare_updates','quantity_price_facts','read_series','assess_risk'),('inspect_context','read_forecasts','compare_updates','search_documents','assess_risk'),version='1.3'),
 'plan_research':Skill('研究量价方案','综合量价事实、原文和参考案例提出建议与备选，金额缺项单独说明。',COMMON+('read_forecasts','model_inputs','compare_updates','quantity_price_facts','read_series','read_plan','assess_risk'),('inspect_context','read_forecasts','quantity_price_facts','search_documents','assess_risk'),version='1.4',max_turns=8),
 'review':Skill('复盘与案例核对','对固定方案检查共同样本和人工差量，案例不自动变成策略。',COMMON+('read_plan','read_review','compare_updates','quantity_price_facts','assess_risk'),('inspect_context','read_plan','read_review','read_experiences'),version='1.3'),
}


def spec(key):
    if key not in SKILLS:raise ValueError('请选择已登记的业务任务')
    return SKILLS[key]


def catalog():
    return [{'key':k,'name':s.name,'purpose':s.purpose,'version':s.version,'human_confirmation':'人工修改、归档及确认经验由现有业务页面明确确认，智能体只读核查与形成草案'} for k,s in SKILLS.items()]
