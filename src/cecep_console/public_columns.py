"""Complete existing-source dictionary and native-hour analysis; no model changes."""
from collections import Counter
from datetime import date,timedelta
import math
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field


class AnalysisScope(BaseModel):
    model_config=ConfigDict(extra='forbid')
    group:Literal['all','load','import','wind','pv','nuclear','self','local','pump']='all'
    lookback:int=Field(default=28,ge=1,le=90)
    calendar_filter:Literal['all','holiday_rest','holiday_work','ordinary_rest','ordinary_work','unknown']='all'

EXTRA_FIELDS={
 'import_forecast':('联络线受电负荷(预测)','源值（单位待核）'),
 'nuclear_forecast':('非市场化核电总加(预测)','源值（单位待核）'),
 'self_forecast':('自备机组总加(预测)','源值（单位待核）'),
 'local_forecast':('地方电厂发电总加(预测)','源值（单位待核）'),
 'import_actual':('联络线受电负荷(实际)','源值（单位待核）'),
 'pump_actual':('抽蓄(实际)','源值（单位及方向待核）'),
 'local_actual':('地方电厂发电总加(实际)','源值（单位待核）'),
 'nuclear_actual':('非市场化核电总加(实际)','源值（单位待核）'),
 'self_actual':('自备机组总加(实际)','源值（单位待核）'),
}
CALENDARS={'holiday_flag':'是否节假日','weekend_rest_flag':'是否周末休息日'}
GROUPS={
 'load':('直调负荷','load_forecast_mw','load_actual_mw','MW'),
 'import':('联络线受电','import_forecast','import_actual','源值（单位待核）'),
 'wind':('风电总加','wind_forecast_mw','wind_actual_mw','MW'),
 'pv':('光伏总加','pv_forecast_mw','pv_actual_mw','MW'),
 'nuclear':('非市场化核电','nuclear_forecast','nuclear_actual','源值（单位待核）'),
 'self':('自备机组','self_forecast','self_actual','源值（单位待核）'),
 'local':('地方电厂','local_forecast','local_actual','源值（单位待核）'),
 'pump':('抽蓄源值',None,'pump_actual','源值（单位及方向待核）'),
}
CALENDAR_NAMES={'holiday_rest':'节假日且周末休息','holiday_work':'节假日且非周末休息','ordinary_rest':'非节假日且周末休息','ordinary_work':'非节假日且非周末休息','unknown':'源日历标记待核'}


def flag(value):
    if value is None or str(value).strip()=='':return None
    text=str(value).strip().lower()
    return True if text in {'是','1','true'} else False if text in {'否','0','false'} else None


def calendar_key(row):
    a,b=row.get('holiday_flag'),row.get('weekend_rest_flag')
    if a is None or b is None:return 'unknown'
    return ('holiday' if a else 'ordinary')+('_rest' if b else '_work')


def numeric_fields():
    from .public_data import FIELDS
    return {**FIELDS,**EXTRA_FIELDS}


def schema(metadata):
    columns=metadata.get('source_columns',[]);numeric=numeric_fields();lookup={v[0]:(k,v[1]) for k,v in numeric.items()}
    ordered=['日期','时刻','是否节假日','是否周末休息日','直调负荷(预测)','联络线受电负荷(预测)','风电总加(预测)','光伏总加(预测)','非市场化核电总加(预测)','自备机组总加(预测)','地方电厂发电总加(预测)','直调负荷(实际)','联络线受电负荷(实际)','风电总加(实际)','光伏总加(实际)','抽蓄(实际)','地方电厂发电总加(实际)','非市场化核电总加(实际)','自备机组总加(实际)','日前价格','实时价格']
    result=[]
    for name in ordered:
        if name in lookup:
            key,unit=lookup[name];role='源文件预测' if '(预测)' in name else '历史实际' if '(实际)' in name else '历史市场价格'
            use='历史对照、供需背景和证据；不直接加入现有权重' if key in EXTRA_FIELDS else '原有模型按冻结合同读取历史；源预测独立作对照'
            cadence='原生小时价格' if key=='da_price' else '15分钟源行'
        elif name in CALENDARS.values():
            key=next(k for k,v in CALENDARS.items() if v==name);unit='是 / 否 / 未知';role='源日历标记';use='日历分组、历史相似日及误差对照；不替换模型周期特征';cadence='按源交易日'
        else:key='date' if name=='日期' else 'time';unit='北京时间';role='时间定位';use='交易日、区间和原始行定位；不等于发布时间';cadence='交易日' if key=='date' else '15分钟区间终点'
        result.append(dict(key=key,name=name,unit=unit,role=role,use=use,cadence=cadence,present=name in columns,model_feature_frozen=True))
    return result


def value(row,key):
    if key=='date':return row['source_values']['日期']
    if key=='time':return row['source_time_label']
    return row.get(key)


def hours(rows,cursor=96):
    from .task_catalog import hour_value
    result=[]
    for h in range(24):
        end=h*4+3;visible=end<cursor;members=[rows.get(i,{}) for i in range(end-3,end+1)]
        da=[r.get('da_price') for r in members];count=sum(v is not None for v in da)
        method='未揭示' if not visible else '源文件缺少' if not count else '小时末单值' if count==1 and da[-1] is not None else '四季度均值' if count==4 else '不完整小时'
        da_price=hour_value(rows,end,'da_price') if visible else None
        rt_price=hour_value(rows,end,'rt_price') if visible else None
        result.append(dict(hour=h,time=f'{h:02d}:00–{h+1:02d}:00',visible=visible,da_price=da_price,rt_price=rt_price,spread=rt_price-da_price if rt_price is not None and da_price is not None else None,da_method=method,rt_quarters=sum(r.get('rt_price') is not None for r in members) if visible else None,interval_start=members[0].get('interval_start'),source_line=members[-1].get('source_line') if visible else None,source_lines=[r.get('source_line') for r in members] if visible else []))
    return result


def pair(rows,forecast,actual):
    values=[(r.get(forecast),r.get(actual)) for r in rows] if forecast else []
    values=[(a,b) for a,b in values if a is not None and b is not None]
    errors=[b-a for a,b in values]
    return dict(n=len(errors),mae=sum(abs(e) for e in errors)/len(errors) if errors else None,rmse=math.sqrt(sum(e*e for e in errors)/len(errors)) if errors else None,bias=sum(errors)/len(errors) if errors else None)


def analyze(metadata,days,day,cursor=96,lookback=28):
    if day not in days:raise ValueError('所选日期不在已有文件覆盖内')
    if not 0<=cursor<=96 or not 1<=lookback<=90:raise ValueError('回放位置或历史窗口超出范围')
    rows=days[day];visible=[rows[s] for s in sorted(rows) if s<cursor];hourly=hours(rows,cursor)
    groups=[]
    for key,(name,forecast,actual,unit) in GROUPS.items():
        groups.append(dict(key=key,name=name,forecast=forecast,actual=actual,unit=unit,**pair(visible,forecast,actual),notice='仅作同范围描述，不证明因果；单位/方向待核时不参与跨字段物理合计'))
    history=[];d=date.fromisoformat(day)
    for n in range(1,lookback+1):
        prior=(d-timedelta(days=n)).isoformat();prior_rows=days.get(prior)
        if not prior_rows:continue
        first=next(iter(prior_rows.values()));key=calendar_key(first);hh=hours(prior_rows)
        rt=[h['rt_price'] for h in hh if h['rt_price'] is not None];spread=[h['spread'] for h in hh if h['spread'] is not None]
        history.append(dict(date=prior,calendar_key=key,calendar_name=CALENDAR_NAMES[key],mean_rt=sum(rt)/len(rt) if rt else None,mean_spread=sum(spread)/len(spread) if spread else None,price_hours=len(rt),spread_hours=len(spread),pv_error=pair(list(prior_rows.values()),'pv_forecast_mw','pv_actual_mw')))
    calendar=[]
    for key,name in CALENDAR_NAMES.items():
        sample=[h for h in history if h['calendar_key']==key];p=[r['mean_rt'] for r in sample if r['price_hours']==24];e=[r['pv_error']['mae'] for r in sample if r['pv_error']['n']==96]
        calendar.append(dict(key=key,name=name,days=len(sample),complete_price_days=len(p),mean_rt=sum(p)/len(p) if p else None,paired_pv_days=len(e),source_pv_mae=sum(e)/len(e) if e else None))
    spreads=[h['spread'] for h in hourly if h['spread'] is not None]
    return dict(protocol='existing-21-columns-v2',date=day,cursor=cursor,visible_rows=len(visible),groups=groups,hours=hourly,calendar=calendar,history=history,calendar_name=CALENDAR_NAMES[calendar_key(visible[0])] if visible else '当前未揭示',complete_price_hours=len(spreads),mean_spread=sum(spreads)/len(spreads) if spreads else None,notice='只读取已有数据；源预测不是本系统模型输出。历史日历对照只取目标日之前；无原始发布时间，不声称严格在线可得。',physical_balance=dict(available=False,reason='供需列的统计边界未完整核验，不直接叠加成系统总供给；抽蓄无预测列，保留有符号源值。'))


def quality(metadata,days):
    rows=[r for day in days.values() for r in day.values()];fields=[]
    for item in schema(metadata):
        vals=[value(r,item['key']) for r in rows];valid=[v for v in vals if v is not None];numeric=item['key'] in numeric_fields()
        invalid=sum(r['source_values'].get(CALENDARS[item['key']],'').strip()!='' and r.get(item['key']) is None for r in rows) if item['key'] in CALENDARS else 0
        fields.append(dict(**item,invalid=invalid,valid=len(valid),missing=len(vals)-len(valid),zero=sum(v==0 for v in valid) if numeric else None,negative=sum(v<0 for v in valid) if numeric else None,minimum=min(valid) if numeric and valid else None,maximum=max(valid) if numeric and valid else None))
    methods=Counter(h['da_method'] for rows in days.values() for h in hours(rows))
    return dict(fields=fields,days=len(days),records=len(rows),day_ahead_hour_methods=[dict(name=k,count=v) for k,v in methods.items()],notice='全文件质量统计，不代表回放时点已经获知未来实际值；原始负值和零值保留。')
