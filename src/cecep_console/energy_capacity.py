"""Explicit hourly restrictions over immutable forecasts."""
import math
from .energy_contracts import instant


def values_at(values,start):
    row=next((x for x in values.get('capacity_periods',[]) if x['start']==start),{})
    return {**values,**row}


def validate(values,p,d):
    rows=values.get('capacity_periods')
    if rows is None:return []
    if not isinstance(rows,list) or len(rows)>len(p['points']):raise ValueError('分时限制行数超过所选方案')
    points={x['start']:x for x in p['points']}
    from .energy_business_profiles import component
    old=component(d['body'],'generation').get('values',{})
    previous={x['start']:x for x in old.get('capacity_periods',[])}
    clean=[];seen=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'start','available_capacity','dispatch_limit','basis'}:
            raise ValueError('分时限制须有原生时段、可用容量、调度上限和依据')
        start=instant(row['start'])
        if start not in points or start in seen:raise ValueError('分时限制的时段重复或不属于本方案')
        if any(type(row[k]) not in (int,float) or not math.isfinite(row[k]) or row[k]<0 for k in ('available_capacity','dispatch_limit')):
            raise ValueError('分时容量及调度上限须为非负数，零值表示该时段不可上网')
        if not isinstance(row['basis'],str) or not 3<=len(row['basis'].strip())<=1200:raise ValueError('请填写分时限制依据')
        entry={**row,'start':start,'basis':row['basis'].strip()}
        if p.get('simulation') and start<=p['simulation']['current_business_time'] and entry!=previous.get(start):
            raise ValueError('已开始的容量限制不能追改，请保留历史记录')
        clean.append(entry);seen.add(start)
    if p.get('simulation') and any(t<=p['simulation']['current_business_time'] and t not in seen for t in previous):
        raise ValueError('已开始的分时限制不能删除')
    return sorted(clean,key=lambda x:x['start'])


def upper(body,start):
    from .energy_business_profiles import component
    values=values_at(component(body,'generation').get('values',{}),start)
    limits=[values[k] for k in ('available_capacity','dispatch_limit') if k in values]
    return min(limits) if limits else None


def evidence(body,point):
    from .energy_business_profiles import component
    values=values_at(component(body,'generation').get('values',{}),point['start'])
    bound=upper(body,point['start'])
    value=point.get('pv')
    return dict(start=point['start'],end=point['end'],limit=bound,
                forecast=value,excess=max(0.,value-bound) if value is not None and bound is not None else None,
                basis=values.get('basis') or values.get('constraint_basis'))
