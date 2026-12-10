"""Business input labels and immutable dependency inspection for joint runs."""
from datetime import datetime,timedelta
from .energy_joint_contract import LABELS,PROTOCOL


def input_detail(model,snapshot,data,start,cutoff,index=None):
    from .energy_intraday_forecaster import input_detail as multivariate_detail
    native=data['native_input'];material={**snapshot,'native_input':{**native,'target_index':snapshot['target_index'],
        'window_target_count':len(data['snapshots']),'horizon_end':(datetime.fromisoformat(cutoff)+timedelta(hours=native['horizon'])).isoformat()}}
    result=multivariate_detail(model,material,start,cutoff,index)
    labels={'direct_radiation':'历史直接辐射','dayofweek':'星期特征','hour_sin':'小时周期特征','hour':'原生小时',
            'solar_da_forecast_mw':'光伏日前源预报','wind_da_forecast_mw':'风电日前源预报','load_da_forecast_mw':'负荷日前源预报',
            'renewable_da_forecast_mw':'新能源日前源预报合计','net_load_da_forecast_mw':'原市场净负荷日前参考',**LABELS}
    for item,name in zip(result['items'],snapshot['feature_names']):
        if name in labels:item['name']=labels[name]
        if name in LABELS:item['group']='同轮协同模型输入'
        if model['module'].endswith('day'):item['unit']='W/m²' if 'radiation' in name else '无量纲' if name in ('hour','hour_sin','hour_cos','dayofweek') else 'MW' if '_mw' in name or name=='solar_actual_mw_clean' else '美元/MWh'
    result.update(input_kind='joint_multivariate',input_summary='冻结量价协同模型实际输入',groups=list(dict.fromkeys(i['group'] for i in result['items'])),
                  input_notice='上游预测、原来源字段与历史观测分别保留。',protocol=PROTOCOL)
    return result
