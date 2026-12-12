"""Matched hourly diagnostics; empirical coverage is not joint calibration."""
from datetime import datetime
from collections import defaultdict
import math
import json

TARGETS=[('pv_day','baseline_pv','pv_actual','日前功率','MW'),('pv_update','updated_pv','pv_actual','日内功率','MW'),('price_day','baseline_price','day_price_actual','日前电价','美元/MWh'),('price_update','updated_price','rt_price_actual','日内模型价格','美元/MWh'),('price_predeclaration','predeclaration_spread','spread_actual','申报前独立价差','美元/MWh')]
def finite(v):return type(v) in (float,int) and math.isfinite(v)

def evaluate(c,snapshot):
    groups=defaultdict(list);excluded=[]
    from .energy_event_scores import diagnostic_events
    prior_points={p['end']:p for p in snapshot['points']}
    from .energy_joint_views import interval
    for point in snapshot['points']:
        for module,field,actual,name,unit in TARGETS:
            predicted,observed=point.get(field),point.get(actual);rid=point.get('prediction_refs',{}).get(module)
            if not finite(predicted) or not finite(observed) or not rid:continue
            run=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone()
            if not run:continue
            from .energy_joint_contract import READABLE_PROTOCOLS
            band=interval(c,run,point['start'],'correction' if module=='price_predeclaration' else 'adopted') if run['origin']=='inference' and json.loads(run['input_json']).get('joint_protocol') in READABLE_PROTOCOLS else {'available':False}
            original=run
            if band.get('source_run_id') and band['source_run_id']!=rid:original=c.execute('SELECT * FROM energy_run WHERE id=?',(band['source_run_id'],)).fetchone()
            lead=(datetime.fromisoformat(point['start'])-datetime.fromisoformat(original['cutoff_at'])).total_seconds()/3600
            if lead<0:
                excluded.append({'start':point['start'],'name':name,'reason':'不能确认此点原始起报时距'});continue
            state='负价时段' if finite(point.get('rt_price_actual')) and point['rt_price_actual']<0 else '零价时段' if point.get('rt_price_actual')==0 else '正价或无价格状态'
            row={'start':point['start'],'prediction':predicted,'actual':observed,'absolute_error':abs(predicted-observed),'lead_hours':lead,'run_id':original['id'],'interval':band}
            row['end']=point['end']
            if module.startswith('pv'):row['raw_actual']=point.get('raw_pv_actual')
            cloud=point.get('background_weather',{}).get('cloud_cover')
            weather='云量背景缺项' if not finite(cloud) else '云量为零' if cloud==0 else '云量满覆盖' if cloud==100 else '部分云量背景'
            prior=prior_points.get(point['start'],{}).get(actual)
            ramp='无连续实际' if not finite(prior) else '实际上行' if observed>prior else '实际下行' if observed<prior else '实际持平'
            season=('冬季','春季','夏季','秋季')[(datetime.fromisoformat(point['start']).month%12)//3]
            for dimension,label in [('season',season),('all','全部共同样本'),('lead','提前 '+format(lead,'.4g')+' 小时'),('price',state),('weather',weather),('ramp',ramp)]:groups[(module,name,unit,dimension,label)].append(row)
    results=[]
    for (module,name,unit,dimension,label),rows in groups.items():
        intervals=[r for r in rows if r['interval'].get('available')]
        coverage=sum(r['interval']['q10']<=r['actual']<=r['interval']['q90'] for r in intervals)/len(intervals) if intervals else None
        widths=sum(r['interval']['q90']-r['interval']['q10'] for r in intervals)/len(intervals) if intervals else None
        errors=[r['absolute_error']/abs(r['actual']) for r in rows if r['actual']!=0]
        weight=math.fsum(abs(r['actual']) for r in rows)
        results.append({'mape':math.fsum(errors)/len(errors) if errors else None,'mape_count':len(errors),
                        'wape':math.fsum(r['absolute_error'] for r in rows)/weight if weight else None,
                        'module':module,'name':name,'unit':unit,'dimension':dimension,'label':label,'count':len(rows),'mae':sum(r['absolute_error'] for r in rows)/len(rows),
                        'rmse':math.sqrt(sum(r['absolute_error']**2 for r in rows)/len(rows)),'interval_count':len(intervals),'q10_q90_empirical_coverage':coverage,'mean_interval_width':widths,
                        'joint_calibration_claimed':False,'rows':rows})
    spreads=[r for r in snapshot['points'] if finite(r.get('spread')) and finite(r.get('spread_actual'))]
    pre=[r for r in snapshot['points'] if finite(r.get('predeclaration_spread')) and finite(r.get('spread_actual'))]
    events=diagnostic_events(snapshot,results,snapshot.get('evaluation_policy'))
    from .energy_evaluation_policy import score
    return {'scoring':score(snapshot,snapshot.get('evaluation_policy'),results),'protocol':'fixed_forecast_diagnostics_v2','events':events,'monitor':snapshot.get('monitor'),'groups':results,'excluded':excluded,
            'predeclaration_sign':{'count':len(pre),'matches':sum(r['predeclaration_spread']*r['spread_actual']>0 for r in pre),'basis':'申报前独立截止，仅与已结束的同目标实际比较'},
            'spread_sign':{'count':len(spreads),'matches':sum(r['spread']*r['spread_actual']>0 for r in spreads),'basis':'预测与实绩同为正或同为负才命中，零值不计命中'},
            'interpretation':'分位覆盖为当前共同样本的单变量经验值，不代表量价联合概率已校准'}
