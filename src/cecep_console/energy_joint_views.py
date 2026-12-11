"""Business input labels and immutable dependency inspection for joint runs."""
from datetime import datetime,timedelta
from .energy_joint_contract import LABELS,PROTOCOL,READABLE_PROTOCOLS
import json


def interval(c,run,start,measure='adopted'):
    original=run;seen=set()
    while run:
        if run['origin']!='inference':return {'available':False,'reason':'当前区间没有同版本真实推理分位'}
        if run['id'] in seen:raise ValueError('分位区间来源链异常')
        seen.add(run['id']);data=json.loads(run['input_json'])
        original_data=json.loads(original['input_json'])
        if data.get('joint_protocol') not in READABLE_PROTOCOLS or data.get('joint_protocol')!=original_data.get('joint_protocol') or data.get('session_id')!=original_data.get('session_id') or (run['source_id'],run['day'],run['module'],run['model_id'])!=(original['source_id'],original['day'],original['module'],original['model_id']):raise ValueError('分位区间与固定运行不一致')
        point=next((p for p in data.get('native_output',{}).get('future_points',[]) if p['start']==start),None)
        if point and 'q50' in point:
            keys=('raw_lower','raw_q50','raw_upper') if measure=='correction' else ('lower','q50','upper')
            if any(point.get(k) is None for k in keys):return {'available':False,'reason':'该目标未保存完整原生分位'}
            return {'available':True,'q10':point[keys[0]],'q50':point[keys[1]],'q90':point[keys[2]],
                    'target':('功率残差' if run['module']=='pv_update' else '实时减日前价差') if measure=='correction' else '功率预测' if run['module'].startswith('pv') else '日前电价' if run['module']=='price_day' else '模型实时价格参考',
                    'conditional_on_upstream':True,'joint_calibration_claimed':False,'source_run_id':run['id']}
        rid=data.get('retained_run_id')
        run=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone() if rid else None
    return {'available':False,'reason':'该固定运行未保存此时段原生分位'}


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
        if name=='coupled_day_ahead_price':item['name']='日前电价初算反馈'
        if name=='coupled_solar_supply_mw':item['name']='日前出力协同终值'
        if model['module'].endswith('day'):item['unit']='W/m²' if 'radiation' in name else '无量纲' if name in ('hour','hour_sin','hour_cos','dayofweek') else 'MW' if '_mw' in name or name=='solar_actual_mw_clean' else '美元/MWh'
    result.update(input_kind='joint_multivariate',input_summary='冻结量价协同模型实际输入',groups=list(dict.fromkeys(i['group'] for i in result['items'])),
                  input_notice='上游预测、原来源字段与历史观测分别保留。',protocol=PROTOCOL)
    return result
