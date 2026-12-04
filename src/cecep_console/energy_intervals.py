"""Original model quantiles with explicit target and matched-sample diagnostics."""
from .energy_risk import model_interval,number


def shared_interval(module,quantiles,*,baseline=None,measure='adopted'):
    raw=model_interval(quantiles.get('q10'),quantiles.get('q50'),quantiles.get('q90'))
    if module.endswith('update') and measure=='correction':
        return {**raw,'target':'功率残差' if module=='pv_update' else '实时减日前价差','origin':'original_model_quantiles'}
    if module.endswith('update') and baseline is None:
        return {'available':False,'reason':'缺此原目标绑定基线，保留原始分位，不伪造加回区间','raw':raw,'target':'修订后采用值'}
    result=model_interval(quantiles.get('q10'),quantiles.get('q50'),quantiles.get('q90'),
        baseline=baseline if module.endswith('update') else None,clip_zero=module.startswith('pv_'))
    return {**result,'target':{'pv_day':'日前功率','pv_update':'日内更新功率','price_day':'日前价格','price_update':'组合实时价格研究参考'}[module],
        'origin':'derived_reference' if module=='price_update' else 'original_model_quantiles',
        'confidence_claim':False}


def matched_interval_metrics(points):
    samples=[]
    for point in points:
        interval=point.get('display_interval') or {}
        actual=point.get('actual')
        if not interval.get('available') or not point.get('actual_visible') or not number(actual):continue
        lo,hi=interval.get('q10'),interval.get('q90')
        if not number(lo) or not number(hi) or lo>hi:continue
        samples.append((lo,hi,actual))
    n=len(samples);covered=sum(lo<=actual<=hi for lo,hi,actual in samples)
    return {'count':n,'covered':covered,'empirical_coverage_percent':100*covered/n if n else None,
        'mean_width':sum(hi-lo for lo,hi,_ in samples)/n if n else None,
        'calibrated':False,'coverage_guaranteed':False,
        'scope':'当前同目标可见配对样本；历史覆盖统计不等于未来覆盖保证'}
