"""Same-hour warnings for the displayed original forecasts, not human edits."""
from .energy_contracts import MODULES,digest
from .energy_context import checked_context
from .energy_plan_risk import evaluate,price_anchor
from .energy_time_policy import restrict_stage


def report(c,source_id,day,cutoff,mode,purpose,bundle_id=None):
    ctx=checked_context(c,dict(source_id=source_id,day=day,cutoff=cutoff,mode=mode,**({'bundle_id':bundle_id} if bundle_id else {})))
    restrict_stage(ctx,purpose)
    points=[]
    for row in ctx['points']:
        predictions=row['predictions']
        def value(module):return (predictions.get(module) or {}).get('value')
        updated=purpose=='intraday'
        points.append({'start':row['start'],'end':row['end'],'baseline_pv':value('pv_day'),
            'baseline_price':value('price_day'),'pv':value('pv_update') if updated and value('pv_update') is not None else value('pv_day'),
            'price':value('price_update') if updated and value('price_update') is not None else value('price_day'),
            'manual':{},'price_anchor':price_anchor(row,purpose=purpose,mode=mode)})
    result=evaluate(points,purpose=purpose,cutoff=ctx['cutoff'],intent='decision' if mode=='strict' else 'retrospective')
    warnings=result['warnings']
    for point,row in zip(points,ctx['points']):
        if mode=='strict' and point['start']<=ctx['cutoff']:
            continue
        for module in ('pv_update','price_update') if purpose=='intraday' else ():
            if row['predictions'][module] is None:
                quantity='pv' if module=='pv_update' else 'price'
                warnings.append({'key':digest([point['start'],module,'missing_update']),'rule':'missing_update','quantity':quantity,
                    'start':point['start'],'end':point['end'],'name':MODULES[module]['name']+'缺结果',
                    'text':'此小时没有与所选日前基线成对的修订结果；原基线保留，缺值不补零。',
                    'state':'missing','transition':'new','requires_human':True})
        if point['price'] is not None and point['price']<0:
            warnings.append({'key':digest([point['start'],'negative_price']),'rule':'negative_price','quantity':'price',
                'start':point['start'],'end':point['end'],'name':'预测价格为负',
                'text':'当前原模型价格参考为负，需结合可售电量和适用规则核对；不据此推定已成交或实际损失。',
                'state':'attention','transition':'new','requires_human':True})
    return {**{k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')},'purpose':purpose,
        'basis':'original_forecast','warnings':warnings,'automatic_actions':[],'new_inference':False}
