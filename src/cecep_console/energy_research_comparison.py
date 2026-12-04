"""Matched technical alternatives from one saved plan and one review snapshot."""
from datetime import datetime
import math

from .energy_store import digest
from .energy_contracts import instant


def number(v):return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)


def compare(plan,review=None):
    points=plan['points'];samples={s['start']:s for s in review['samples']} if review else {}
    if review and review['plan_id']!=plan['id']:raise ValueError('复盘必须属于当前固定方案版本')
    definitions=[('baseline','日前基线','baseline_pv','baseline_price')]
    if plan['purpose']=='intraday':definitions.append(('updated','日内修订','updated_pv','updated_price'))
    definitions.append(('adopted','当前采用','pv','price'))
    candidates=[]
    for key,name,power,price in definitions:
        candidates.append({'key':key,'name':name,'points':[
            {'start':p['start'],'end':p['end'],'pv':p.get(power),'price':p.get(price)} for p in points]})
    pairs=[]
    for left_index,left in enumerate(candidates):
        for right in candidates[left_index+1:]:
            targets={}
            for variable,unit in [('pv','MW'),('price','美元/MWh')]:
                shared=[];excluded=[];delta_points=[]
                for a,b in zip(left['points'],right['points']):
                    av,bv=a[variable],b[variable]
                    if not number(av) or not number(bv):
                        excluded.append({'start':a['start'],'reason':'一侧缺少此分项预测或采用值'});continue
                    delta_points.append({'start':a['start'],'end':a['end'],'left':av,'right':bv,'delta':bv-av})
                    sample=samples.get(a['start']);actual=sample.get(variable+'_actual') if sample else None
                    if not number(actual):
                        excluded.append({'start':a['start'],'reason':'未选固定复盘或该观察范围尚无合格实际'});continue
                    shared.append({'start':a['start'],'end':a['end'],'left':av,'right':bv,'actual':actual,
                        'left_error':av-actual,'right_error':bv-actual,'absolute_error_change':abs(bv-actual)-abs(av-actual)})
                n=len(shared)
                left_mae=math.fsum(abs(p['left_error']) for p in shared)/n if n else None
                right_mae=math.fsum(abs(p['right_error']) for p in shared)/n if n else None
                energy_delta=None
                if variable=='pv' and delta_points:
                    energy_delta=math.fsum(p['delta']*(datetime.fromisoformat(instant(p['end']))-datetime.fromisoformat(instant(p['start']))).total_seconds()/3600 for p in delta_points)
                targets[variable]={'unit':unit,'target':'光伏实际功率（原模型截零比较口径）' if variable=='pv' else '实时实际小时价格' if plan['purpose']=='intraday' else '日前实际小时价格',
                    'count':n,'covered_points':len(delta_points),'expected':len(points),'points':shared,'delta_points':delta_points,'excluded':excluded,
                    'left_mae':left_mae,'right_mae':right_mae,'mae_change':right_mae-left_mae if n else None,
                    'left_rmse':math.sqrt(math.fsum(p['left_error']**2 for p in shared)/n) if n else None,
                    'right_rmse':math.sqrt(math.fsum(p['right_error']**2 for p in shared)/n) if n else None,
                    'improved_count':sum(p['absolute_error_change']<0 for p in shared),
                    'degraded_count':sum(p['absolute_error_change']>0 for p in shared),
                    'unchanged_count':sum(p['absolute_error_change']==0 for p in shared),
                    'estimated_energy_delta_mwh':energy_delta,
                    'energy_note':'对应已配对功率差乘原区间时长的研究估算，非计量或结算电量' if variable=='pv' else None}
            pairs.append({'key':left['key']+'_'+right['key'],'left':left['name'],'right':right['name'],
                          'direction':'右侧减左侧；误差变化为负表示改善','targets':targets})
    return {'protocol':'matched_research_alternatives_v1','plan_id':plan['id'],'review_id':review['id'] if review else None,
            'observed_until':review['observed_until'] if review else None,'purpose':plan['purpose'],
            'candidates':[{k:c[k] for k in ('key','name')} for c in candidates],'pairs':pairs,
            'reference_digest':digest(points),'samples_digest':digest(review['samples']) if review else None,
            'formal_revenue':False,'notice':'同一方案技术对照，不作为企业A/B/C经营收益或验收成绩。'}
