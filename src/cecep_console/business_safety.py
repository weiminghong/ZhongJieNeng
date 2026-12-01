"""Keep public-data assumptions separate from verified station business facts."""

RESEARCH_NOTICE = "公开历史研究，未具备正式经营适用资格。申报系数、费用、功率转电量及负预测处理属于研究假设，不是官方规则或真实场站实绩。"
MISSING = ["场站与市场主体资格", "实际合同及申报回执", "出清与结算计量", "适用费用、核算规则及官方账单"]

def require_research(usage, confirmed, basis):
    if usage != "research" or not confirmed:
        raise ValueError("公开或合成数据不能直接用于正式申报与核算。请显式选择独立研究用途，并确认本次假设；场站业务须补齐真实资料和适用规则。")
    if not isinstance(basis,str) or len(basis.strip()) < 10:
        raise ValueError("请填写至少十字的研究假设来源与用途说明；不能把研究参数当成官方费率或真实经营依据。")

def assessment(payload):
    explicit=payload.get("research_contract_version")==2
    inherited=bool(payload.get('source_plan_assessment',{}).get('legacy_affected'))
    return dict(classification="explicit_research" if explicit else "legacy_unverified_research",
                name="已明确声明的独立研究假设" if explicit else "历史研究假设待重新确认",
                production_eligible=False,legacy_affected=not explicit or inherited,
                parameter_basis=payload.get("assumption_basis") or "历史记录未保存逐次确认的研究假设来源；不得将零费用视为已核验无费用。",
                missing=MISSING,notice=RESEARCH_NOTICE)
