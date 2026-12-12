"""Matched saved accounting runs with an additive, auditable difference bridge."""
import json,math
from .energy_store import opened,action,command_result,remember,ident,now,digest

KIND='business_accounting_comparison_v1'


def compare(left,right):
    for k in ('source_id','source_hash','program','phase','observed_until','currency','purpose','decision_cutoff','business_object'):
        if left.get(k)!=right.get(k):raise ValueError('候选核算必须同来源版本、程序、环节、观察截止及币种')
    if left['id']==right['id']:raise ValueError('请选择两个不同的已保存核算版本')
    if left['phase']=='expected':raise ValueError('当前价值对照须用已揭示研究核对或执行原件；预估情景不能当实际效果')
    a={r['start']:r for r in left['rows']};b={r['start']:r for r in right['rows']};rows=[];excluded=[]
    for start in sorted(set(a)|set(b)):
        x,y=a.get(start),b.get(start)
        if not x or not y or x['end']!=y['end']:
            excluded.append({'start':start,'reason':'缺相同原生区间'});continue
        if any(x['inputs'].get(k)!=y['inputs'].get(k) for k in ('target_quantity','day_price','rt_price')):
            excluded.append({'start':start,'reason':'目标实绩或价格版本不同'});continue
        if any(r['outputs'].get(k) is None for r in (x,y) for k in ('day_ahead','real_time_difference','contract_difference','cost','net_reference')):
            excluded.append({'start':start,'reason':'缺完整毛额、合同或费用口径'});continue
        parts={k:y['outputs'][k]-x['outputs'][k] for k in ('day_ahead','real_time_difference','contract_difference')}
        parts['green_attribute']=(y['outputs'].get('green_attribute') or 0)-(x['outputs'].get('green_attribute') or 0)
        parts['fees']=x['outputs']['cost']-y['outputs']['cost']
        delta=y['outputs']['net_reference']-x['outputs']['net_reference'];residual=delta-math.fsum(parts.values())
        if not math.isclose(residual,0.,abs_tol=1e-8):raise ValueError('金额差额无法与账本分项对平')
        rows.append({'start':start,'end':x['end'],'before':x['outputs']['net_reference'],'after':y['outputs']['net_reference'],'difference':delta,'parts':parts,'rounding_residual':residual})
    if not rows:raise ValueError('没有同实绩同价格且费用完整的共同样本')
    before=math.fsum(r['before'] for r in rows);after=math.fsum(r['after'] for r in rows)
    return {'currency':left['currency'],'rows':rows,'excluded':excluded,'count':len(rows),'before':before,'after':after,'difference':after-before,
        'relative_to_absolute_baseline':None if before==0 else (after-before)/abs(before),'ratio_basis':'差额除以基准绝对金额；基准为零时不计算比率',
        'attribution':{k:math.fsum(r['parts'][k] for r in rows) for k in ('day_ahead','real_time_difference','contract_difference','green_attribute','fees')},
        'research_only':True,'causal_claim':False,'formal_net':None,'qualification':'同实绩账本分项差额，不将预测误差变化直接换算收益'}


def directory(c,p):
    from .energy_decision_scope import round_id
    selected=round_id(c,p['id'])
    rows=c.execute("SELECT a.detail,p.version,p.day FROM energy_action a JOIN energy_plan p ON p.id=a.object_id WHERE a.kind='business_calculation_v1' AND p.source_id=? AND p.day=? AND p.mode=? ORDER BY a.id DESC",(p['source_id'],p['day'],p['mode']))
    result=[]
    for r in rows:
        value=json.loads(r['detail'])
        if round_id(c,value['plan_id'])!=selected:continue
        original=c.execute('SELECT purpose,cutoff_at FROM energy_plan WHERE id=?',(value['plan_id'],)).fetchone()
        draft=c.execute("SELECT detail FROM energy_action WHERE kind='plan_business_draft_v1' AND object_id=? AND json_extract(detail,'$.id')=?",(value['plan_id'],value['business_draft_id'])).fetchone()
        if not draft:continue
        value.update(plan_version=r['version'],purpose=original['purpose'],decision_cutoff=original['cutoff_at'],business_object=json.loads(draft['detail'])['body']['object_name'])
        result.append(value)
    return result


def view(c,pid):
    from .energy_plan_business import _plan
    p=_plan(c,pid);runs=directory(c,p)
    return {'calculations':[{'id':r['id'],'name':p['day']+' · 方案第'+str(r['plan_version'])+'版 · '+{'expected':'预估','observed':'研究回看','execution':'原件核对'}[r['phase']]+' · '+r['created_at'][:19].replace('T',' ')+' · 保存序号'+str(len(runs)-i),'phase':r['phase']} for i,r in enumerate(runs)],
        'saved':[json.loads(r['detail']) for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC',(KIND,pid))]}


def save(path,pid,body,actor,key):
    if set(body)-{'baseline_id','candidate_id','reason'} or not isinstance(body.get('reason'),str) or not 3<=len(body['reason'].strip())<=1200:raise ValueError('请选择原版、候选核算及比较依据')
    payload={'operation':KIND,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        from .energy_plan_business import _plan
        p=_plan(c,pid);available={r['id']:r for r in directory(c,p)}
        if any(body.get(k) not in available for k in ('baseline_id','candidate_id')):raise ValueError('所选核算不属于同来源、同日期与研究模式')
        a,b=(available[body[k]] for k in ('baseline_id','candidate_id'))
        if pid not in (a['plan_id'],b['plan_id']):raise ValueError('至少一份核算必须属于当前方案')
        result=compare(a,b)
        result.update(id=ident('business_comparison'),baseline_id=a['id'],candidate_id=b['id'],baseline_hash=a['content_hash'],candidate_hash=b['content_hash'],reason=body['reason'].strip(),created_at=now())
        result['content_hash']=digest(result);action(c,actor,KIND,pid,result);remember(c,key,actor,payload,result);return result
