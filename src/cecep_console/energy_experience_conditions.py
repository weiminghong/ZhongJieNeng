"""Machine-readable applicability; unavailable context excludes rather than guesses."""
import math
FIELDS={'legal_entity':'交易主体','site':'场站','dispatch_unit':'调度单元','metering_point':'计量点','market_node':'市场节点','cloud_cover':'已揭示云量','temperature_2m':'已揭示温度','shortwave_radiation':'已揭示辐射','model_protocol':'模型协议','rule_version':'规则版本','lead_hours':'预测提前小时'}

def validate(rows):
    if not isinstance(rows,list) or len(rows)>12:raise ValueError('结构化经验条件最多十二项')
    seen=set();result=[]
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'field','operator','value'} or row['field'] not in FIELDS or row['operator'] not in ('eq','gte','lte'):raise ValueError('经验条件字段或比较方式未登记')
        pair=(row['field'],row['operator'])
        if pair in seen:raise ValueError('同一经验条件不能重复')
        seen.add(pair);value=row['value'];numeric=row['field'] in ('cloud_cover','temperature_2m','shortwave_radiation','lead_hours')
        if numeric:
            if type(value) not in (int,float) or not math.isfinite(value):raise ValueError('天气条件须明确有限数值')
        elif row['operator']!='eq' or not isinstance(value,str) or not 1<=len(value.strip())<=120:raise ValueError('主体及位置条件须明确相同名称')
        result.append({**row,'value':value if numeric else value.strip()})
    return result

def match(conditions,ctx):
    values=dict(ctx.get('business_profile',{}).get('values',{}));cutoff=ctx['cutoff']
    values.update({k:ctx[k] for k in ('model_protocol','rule_version','lead_hours') if k in ctx})
    known=[p for p in ctx.get('points',[]) if p['end']<=cutoff and p.get('actual_visible')]
    if known:values.update({k:known[-1].get('values',{}).get(k) for k in ('cloud_cover','temperature_2m','shortwave_radiation')})
    checks=[]
    for row in conditions:
        value=values.get(row['field']);ok=False
        if value is not None:
            try:ok=value==row['value'] if row['operator']=='eq' else value>=row['value'] if row['operator']=='gte' else value<=row['value']
            except TypeError:ok=False
        checks.append({'name':FIELDS[row['field']],'matched':ok,'reason':'符合已登记条件' if ok else '当前截止缺可核验值' if value is None else '当前值不符合条件'})
    return all(c['matched'] for c in checks),checks
