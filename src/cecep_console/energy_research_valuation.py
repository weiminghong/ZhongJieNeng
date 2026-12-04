"""Explicit research arithmetic from a saved plan, never formal settlement."""
from datetime import datetime
import json
import math

from .energy_contracts import instant,finite,require_actor
from .energy_store import opened,source,digest,encoded,ident,now,action,remember,command_result
from .knowledge_core import require_role

OPERATION='saved_plan_research_valuation_v1'
CANDIDATES={'baseline':('日前基线','baseline_pv','baseline_price'),'updated':('日内修订','updated_pv','updated_price'),'adopted':('当前采用','pv','price')}


def calculate(c,pid,body):
    from .energy_workflow import plan_detail,require_plan_context,reason
    allowed={'source_id','day','cutoff','mode','candidate','starts','power_is_interval_average','include_gross','gross_is_unsettled','reason'}
    if not isinstance(body,dict) or set(body)-allowed:raise ValueError('研究计算只接受固定方案、选中时段及明确假设')
    plan=plan_detail(c,pid);require_plan_context(plan,body);why=reason(body.get('reason'))
    candidate=body.get('candidate')
    if not isinstance(candidate,str) or candidate not in CANDIDATES:raise ValueError('请选择日前基线、日内修订或当前采用')
    if plan['purpose']=='day_ahead' and candidate=='updated':raise ValueError('日前方案不使用日内修订')
    if body.get('power_is_interval_average') is not True:raise ValueError('请明确确认按区间平均功率乘时长估算电量')
    if type(body.get('include_gross')) is not bool:raise ValueError('请明确选择是否计算未结算毛额参考')
    if body['include_gross'] and body.get('gross_is_unsettled') is not True:raise ValueError('请明确确认毛额参考未扣费用，不是结算净收益')
    starts=body.get('starts')
    if not isinstance(starts,list) or not starts or len(starts)>len(plan['points']) or any(not isinstance(s,str) for s in starts):raise ValueError('请选择当前方案内的实际时段')
    starts=[instant(s) for s in starts]
    if len(set(starts))!=len(starts):raise ValueError('研究计算时段不能重复')
    by={instant(p['start']):p for p in plan['points']}
    if set(starts)-set(by):raise ValueError('所选时段不属于当前固定方案')
    metadata=source(c,plan['source_id'])['metadata'];currency=metadata.get('currency')
    if body['include_gross'] and currency!='USD':raise ValueError('当前量价原型未登记此币种的研究价格合同，不自动换汇')
    name,pv_key,price_key=CANDIDATES[candidate];points=[];missing=[]
    for start in sorted(starts):
        p=by[start];power=p.get(pv_key);price=p.get(price_key)
        hours=(datetime.fromisoformat(instant(p['end']))-datetime.fromisoformat(start)).total_seconds()/3600
        if hours<=0:raise ValueError('原方案区间时长无效')
        if power is None:missing.append({'start':start,'field':'power','reason':'所选参考缺此时段功率，不补零'})
        energy=finite(finite(power)*hours) if power is not None else None
        if power is not None and power<0:raise ValueError('负功率原记录不能当作可售电量，请核对参考口径')
        gross=None
        if body['include_gross']:
            if price is None:missing.append({'start':start,'field':'price','reason':'所选参考缺此时段价格，不补其他版本'})
            elif energy is not None:gross=finite(energy*finite(price))
        points.append({'start':start,'end':p['end'],'power_mw':power,'duration_h':hours,'estimated_energy_mwh':energy,
                       'price_usd_mwh':price if body['include_gross'] else None,'unsettled_gross_usd':gross})
    energy_values=[p['estimated_energy_mwh'] for p in points if p['estimated_energy_mwh'] is not None]
    gross_values=[p['unsettled_gross_usd'] for p in points if p['unsettled_gross_usd'] is not None]
    try:energy_total=finite(math.fsum(energy_values)) if energy_values else None;gross_total=finite(math.fsum(gross_values)) if gross_values else None
    except ArithmeticError:raise ValueError('研究合计超出有限数值范围，未保存金额') from None
    return {'protocol':OPERATION,'source_id':plan['source_id'],'plan_id':pid,'plan_version':plan['version'],
        'reference_digest':digest(plan['points']),'day':plan['day'],'cutoff':plan['cutoff_at'],'mode':plan['mode'],
        'candidate':candidate,'candidate_name':name,'reason':why,'points':points,'missing':missing,
        'state':'partial' if missing else 'available','selected_count':len(starts),'energy_count':len(energy_values),'gross_count':len(gross_values),
        'estimated_energy_mwh':energy_total,'unsettled_gross_usd':gross_total,'include_gross':body['include_gross'],
        'power_is_interval_average':True,'is_whole_saved_day':len(starts)==len(plan['points']),
        'net_revenue':None,'formal_settlement':False,'research_assumption':True,
        'formula':'所选功率 × 原区间小时数'+(' × 所选价格' if body['include_gross'] else ''),
        'notice':'按明确假设估算；部分时段只显示小计，未扣费用，不代表计量、申报或经营收益。'}


def save(path,pid,body,actor,key,access):
    require_role(access,'editor');require_actor(actor)
    if access.principal!=actor or 'internal' not in access.visibilities or 'research' not in access.environments:raise PermissionError('当前登录身份无权保存内部研究计算')
    request={'operation':OPERATION,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,request)
        if prior:return prior
        result=calculate(c,pid,body)
        if not ({'*','energy_project',result['source_id']} & set(access.scopes)):raise PermissionError('当前身份不在此来源范围')
        result.update(id=ident('valuation'),created_at=now())
        result['snapshot_hash']=digest(result)
        action(c,actor,OPERATION,pid,result);remember(c,key,actor,request,result);return result


def listing(path,pid,page=0):
    if type(page) is not int or page<0:raise ValueError('页码无效')
    with opened(path) as c:
        if not c.execute('SELECT 1 FROM energy_plan WHERE id=?',(pid,)).fetchone():raise ValueError('所选方案不存在')
        count=c.execute('SELECT count(*) FROM energy_action WHERE kind=? AND object_id=?',(OPERATION,pid)).fetchone()[0]
        records=[json.loads(r[0]) for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 5 OFFSET ?',(OPERATION,pid,page*5))]
        for record in records:
            if digest({k:v for k,v in record.items() if k!='snapshot_hash'})!=record['snapshot_hash']:raise ValueError('原研究回执校验失败')
    return {'items':records,'total':count,'page':page,'page_size':5}
