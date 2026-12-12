"""Versioned scoring definitions, with explicit denominators and neutral bands."""
import json,math
from .energy_forecast_evaluation import TARGETS
from .energy_store import opened,action,remember,command_result,now,source,digest
KIND='forecast_evaluation_policy_v1'

def current(c,sid):
    r=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(KIND,sid)).fetchone()
    return json.loads(r['detail']) if r else None

def save(path,sid,body,actor,key):
    if 'price_thresholds' in body:
        limits=body['price_thresholds']
        if (not isinstance(limits,dict) or set(limits)!={'high','low','ramp'}
            or not all(type(v) in (int,float) and math.isfinite(v) for v in limits.values())
            or limits['low']>=limits['high'] or limits['ramp']<=0):
            raise ValueError('请同时明确高价、低价和连续区间变化幅度，高价须大于低价，变化幅度须为正')
    if set(body)-{'price_thresholds'}!={'expected_revision','neutral_band','power_denominator','capacity_mw','minimum_samples','target_joint_coverage','reason'}:raise ValueError('请明确评分分母、中性带、最少样本和联合覆盖目标')
    for k in ('neutral_band','minimum_samples','target_joint_coverage'):
        if type(body[k]) not in (float,int) or not math.isfinite(body[k]) or body[k]<0:raise ValueError('评分参数须为明确非负数值')
    if type(body['minimum_samples']) is not int or body['minimum_samples']<1 or not 0<body['target_joint_coverage']<=1:raise ValueError('最少样本为正整数，覆盖目标须大于零且不超过一')
    if body['power_denominator'] not in ('actual_energy','capacity'):raise ValueError('请选择功率归一化分母')
    if body['power_denominator']=='capacity' and (type(body['capacity_mw']) not in (int,float) or not math.isfinite(body['capacity_mw']) or body['capacity_mw']<=0):raise ValueError('容量归一化须明确正容量')
    if body['power_denominator']=='actual_energy' and body['capacity_mw'] is not None:raise ValueError('按实际量归一化时请清空容量')
    if not isinstance(body['reason'],str) or len(body['reason'].strip())<3:raise ValueError('请填写评分协议依据')
    payload={'operation':KIND,'source_id':sid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        source(c,sid);prior=current(c,sid)
        if body['expected_revision']!=(prior or {}).get('revision',0):raise ValueError('评分口径版本已变化')
        r={k:v for k,v in body.items() if k!='expected_revision'};r.update(scoring_protocol='fixed_thresholds_v2',revision=(prior or {}).get('revision',0)+1,registered_at=now(),qualification='research_evaluation_definition')
        r['content_hash']=digest(r);action(c,actor,KIND,sid,r);remember(c,key,actor,payload,r);return r

def score(snapshot,policy,groups):
    result={'policy':policy,'marginal_nominal_coverage':.8,'joint':[],'normalized':[],'direction':[],'acceptance_qualified':False}
    minimum=(policy or {}).get('minimum_samples')
    target=(policy or {}).get('target_joint_coverage')
    for module,_,actual,name,unit in TARGETS:
        g=next((r for r in groups if r['module']==module and r['dimension']=='all'),None)
        if not g:continue
        if module.startswith('pv') and policy:
            rows=[r for r in g['rows'] if r.get('raw_actual',r['actual']) is not None and r.get('raw_actual',r['actual'])>=0]
            errors=math.fsum(r['absolute_error'] for r in rows)
            denominator=sum(abs(r['actual']) for r in rows) if policy['power_denominator']=='actual_energy' else policy['capacity_mw']*len(rows)
            result['normalized'].append({'name':name,'count':len(rows),'excluded_negative_or_missing':len(g['rows'])-len(rows),'denominator':denominator,'normalized_mae':errors/denominator if denominator else None,'minimum_met':len(rows)>=policy['minimum_samples']})
    for power,price,name in [('pv_day','price_day','日前量价'),('pv_update','price_update','日内量价')]:
        a=next((r for r in groups if r['module']==power and r['dimension']=='all'),None);b=next((r for r in groups if r['module']==price and r['dimension']=='all'),None)
        if not a or not b:continue
        known={r['start']:r for r in a['rows']};pairs=[(known[r['start']],r) for r in b['rows'] if r['start'] in known and r['interval'].get('available') and known[r['start']]['interval'].get('available')]
        covered=sum(x['interval']['q10']<=x['actual']<=x['interval']['q90'] and y['interval']['q10']<=y['actual']<=y['interval']['q90'] for x,y in pairs)
        result['joint'].append({'name':name,'count':len(pairs),'covered':covered,'minimum_met':len(pairs)>=minimum if minimum else None,
                                'target':target,'target_met':covered/len(pairs)>=target if target and minimum and len(pairs)>=minimum else None,'empirical_coverage':covered/len(pairs) if pairs else None,'method':'同点两个边际区间同时覆盖的经验频率','calibrated':False})
    if policy:
        for field,name in [('predeclaration_spread','申报前价差'),('spread','日内价差')]:
            samples=[p for p in snapshot['points'] if type(p.get(field)) in (float,int) and type(p.get('spread_actual')) in (float,int)]
            included=[p for p in samples if abs(p['spread_actual'])>=policy['neutral_band']]
            matches=sum(p[field]*p['spread_actual']>0 for p in included)
            result['direction'].append({'name':name,'positive':sum(p[field]>0 for p in included),
                                        'negative':sum(p[field]<0 for p in included),'actual_positive':sum(p['spread_actual']>0 for p in included),
                                        'actual_negative':sum(p['spread_actual']<0 for p in included),'count':len(included),'matches':matches,'zero_count':sum(p[field]==0 or p['spread_actual']==0 for p in included),
                                        'minimum_met':len(included)>=minimum,'neutral':len(samples)-len(included),'accuracy':matches/len(included) if included else None})
    return result

