"""Distinguish an internal reference from a timely market declaration."""
def view(p,draft):
    from .energy_business_profiles import component
    at=(p.get('simulation') or {}).get('current_business_time',p['cutoff_at'])
    supplied=component((draft or {}).get('body',{}),'quotation').get('values',{}).get('deadline')
    deadline=supplied or p['coverage_start']
    late=at>=deadline or p['cutoff_at']>=p['coverage_start']
    return dict(state='research_only' if late else 'before_declared_deadline' if supplied else 'deadline_unverified',
                name='事后研究参考' if late else '声明截止前参考' if supplied else '待核实申报截止',
                deadline=deadline,declared_deadline=bool(supplied),evaluated_at=at,
                declaration_performed=False,formal_market_eligible=False)


def require(p,draft):
    result=view(p,draft)
    if p['mode']=='strict' and result['state']!='before_declared_deadline':
        raise ValueError('缺已核实的申报截止或已超时，不能按申报前方案确认')
    return result
