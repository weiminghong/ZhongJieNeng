"""Read-only business views of the simulation repository, with explicit time bounds."""
import json
from datetime import datetime,timedelta,date
from . import task_catalog

def visible_end(day,end,view):
    return (datetime.fromisoformat(day)+timedelta(days=1)).replace(tzinfo=datetime.fromisoformat(end).tzinfo).isoformat() if view=='historical' else (datetime.fromisoformat(end)-timedelta(hours=1)).isoformat()


def history_calendar(c,bid,task_id,end,view,month,target_day=None,scoped=False,baseline_id=None):
    first=date.fromisoformat(month+'-01')
    t=c.execute('SELECT * FROM forecast_task WHERE id=?',(task_id,)).fetchone()
    if not t:raise ValueError('所选预测任务不存在')
    source_days=[r[0] for r in c.execute('SELECT DISTINCT trading_date FROM standard_interval WHERE batch_id=? ORDER BY trading_date',(bid,))]
    def day_cutoff(day):
        return (datetime.fromisoformat(day)+timedelta(days=(datetime.fromisoformat(end).date()-date.fromisoformat(target_day or end[:10])).days)).replace(hour=datetime.fromisoformat(end).hour,minute=datetime.fromisoformat(end).minute,tzinfo=datetime.fromisoformat(end).tzinfo).isoformat()
    latest={}
    for r in c.execute("SELECT * FROM forecast_run WHERE batch_id=? AND task_id=? AND site_id='public-data-plant' AND (SELECT state FROM run_event WHERE run_id=forecast_run.id ORDER BY rowid DESC LIMIT 1)='succeeded' ORDER BY rowid DESC",(bid,task_id)):
        cutoff=day_cutoff(r['day'])
        if scoped and t['intraday']:
            snapshot=json.loads(r['input_json'])
            if r['execution_kind']!='baseline_bound_revision_v2' or snapshot.get('information_cutoff')!=cutoff:continue
            if baseline_id and r['day']==target_day and snapshot.get('baseline_run_id')!=baseline_id:continue
        if not c.execute('SELECT 1 FROM forecast_point WHERE run_id=? AND logical_cutoff<=? LIMIT 1',(r['id'],cutoff)).fetchone():continue
        latest.setdefault(r['day'],r)
    days={};scale=[]
    for day,run in latest.items():
        target=day_cutoff(day)
        known=visible_end(day,target,view)
        values=[]
        points=c.execute('SELECT id,slot,prediction,target_end FROM forecast_point WHERE run_id=? AND logical_cutoff<=?',(run['id'],target)).fetchall()
        for p in points:
            value=actual(c,bid,day,p['slot'],t['target'],known)
            if value is not None:values.append(abs(p['prediction']-value))
        mae=sum(values)/len(values) if values else None
        if mae is not None:scale.append(mae)
        past=sum(p['target_end']<=known for p in points)
        state='paired' if values else 'pending_actual' if not past else 'missing_actual'
        days[day]=dict(day=day,state=state,mae=mae,paired=len(values),predicted=len(points),expected=len(task_catalog.slots(task_id)))
    result=[]
    next_month=(first.replace(day=28)+timedelta(days=4)).replace(day=1)
    cursor=first
    while cursor<next_month:
        day=cursor.isoformat()
        result.append(days.get(day,dict(day=day,state='raw' if day in source_days else 'unavailable',mae=None,paired=0,predicted=0,expected=len(task_catalog.slots(task_id)))))
        cursor+=timedelta(days=1)
    return dict(month=month,task_id=task_id,metric_kind='adopted_reference_mae' if scoped and t['intraday'] else 'prediction_mae',unit=t['unit'].replace('CNY','元'),days=result,scale_max=max(scale,default=0),first=source_days[0] if source_days else None,last=source_days[-1] if source_days else None)

def actual(c,bid,day,slot,target,known_end):
    if target in {'da_price','spread'}:
        r=c.execute('SELECT * FROM hourly_market WHERE batch_id=? AND trading_date=? AND hour=?',(bid,day,slot//4)).fetchone()
        interval=c.execute('SELECT end_at FROM standard_interval WHERE batch_id=? AND trading_date=? AND slot=?',(bid,day,slot//4*4+3)).fetchone()
        if not r or not interval or interval['end_at']>known_end:return None
        return r['da' if target=='da_price' else 'spread']
    r=c.execute('SELECT s.end_at,p.* FROM standard_interval s JOIN plant_market p ON p.interval_id=s.id WHERE s.batch_id=? AND s.trading_date=? AND s.slot=?',(bid,day,slot)).fetchone()
    return r['pv_actual' if target=='pv_actual_mw' else 'rt_price'] if r and r['end_at']<=known_end else None

def task_view(c,bid,day,end,known,t,run_id=None):
    run=c.execute("SELECT r.*,m.name AS model_name,m.payload_json,m.selection_reason FROM forecast_run r JOIN forecast_model m ON m.id=r.model_id WHERE r.site_id='public-data-plant' AND r.batch_id=? AND r.day=? AND r.task_id=? AND (? IS NULL OR r.id=?) AND (SELECT state FROM run_event WHERE run_id=r.id ORDER BY rowid DESC LIMIT 1)='succeeded' ORDER BY r.rowid DESC LIMIT 1",(bid,day,t['id'],run_id,run_id)).fetchone()
    if run_id and not run:raise ValueError('指定预测执行不属于当前数据、日期或任务')
    points=[]
    if run:
        for p in c.execute('SELECT * FROM forecast_point WHERE run_id=? AND logical_cutoff<=? ORDER BY slot',(run['id'],end)):
            q=dict(p);q['actual']=actual(c,bid,day,p['slot'],t['target'],known)
            source=c.execute('SELECT s.end_at,p.pv_source_forecast FROM standard_interval s JOIN plant_market p ON p.interval_id=s.id WHERE s.batch_id=? AND s.trading_date=? AND s.slot=?',(bid,day,p['slot'])).fetchone()
            # The original publication time is absent; the source comparator obeys the same simulated visibility bound.
            q['source_reference']=source['pv_source_forecast'] if t['target']=='pv_actual_mw' and source and source['end_at']<=known else None
            q['error']=q['prediction']-q['actual'] if q['actual'] is not None else None
            q['quality']='paired' if q['actual'] is not None else 'pending' if p['target_end']>known else 'missing'
            points.append(q)
    paired=[p for p in points if p['error'] is not None]
    payload=json.loads(run['payload_json']) if run else {}
    features=payload.get('policy',{}).get('features',[])
    inputs=json.loads(run['input_json']) if run else {}
    name={'rt_price_day_ahead_reference':'实时价格的历史记录和周期信息','pv_day_ahead_reference':'历史光伏、负荷、风电和价格记录','pv_intraday_reference':'历史光伏、延迟观测和周期信息'}.get(t['id'],'目标量的历史记录与周期信息')
    state=c.execute('SELECT state FROM run_event WHERE run_id=? ORDER BY rowid DESC LIMIT 1',(run['id'],)).fetchone() if run else None
    availability=inputs.get('availability') if isinstance(inputs.get('availability'),dict) else {}
    execution=dict(saved_at=run['created_at'] if run else None,state='已保存' if state and state[0]=='succeeded' else '尚无执行结果',model_type={'ridge':'已训练线性模型','controlled_optimization':'已训练优化模型'}.get(payload.get('algorithm'),'按保存模型记录核对'),input_start=availability.get('source_window_start'),observed_until=availability.get('observed_until'),logical_first=min((p['logical_cutoff'] for p in points),default=None),logical_last=max((p['logical_cutoff'] for p in points),default=None),source_version=bid,original_publication_verified=False)
    return dict(t,execution=execution,unit=t['unit'].replace('CNY','元'),points=points,expected=len(task_catalog.slots(t['id'])),paired=len(paired),mae=sum(abs(p['error']) for p in paired)/len(paired) if paired else None,
                model_name=run['model_name'] if run else None,run_id=run['id'] if run else None,model_id=run['model_id'] if run else None,created_at=run['created_at'] if run else None,
                inputs=dict(feature_count=len(features),description=name,rows=len(inputs.get('x',[])),notice='当前时段供需只作背景；核电、联络线、自备、地方电厂和抽蓄未自动加入现有权重。特征构成不等于因果贡献。'))

def context(c,bid,day,end,view,plan_version_id=None,candidate_id=None,run_map=None):
    known=visible_end(day,end,view)
    runs={};binding=None
    if plan_version_id:
        plan=c.execute("SELECT v.*,p.day,p.batch_id FROM plan_version v JOIN analysis_plan p ON p.id=v.plan_id WHERE v.id=? AND p.site_id='public-data-plant'",(plan_version_id,)).fetchone()
        if not plan or plan['day']!=day:raise ValueError('保存方案不属于当前日期')
        bid=plan['batch_id']
        candidate=c.execute('SELECT id FROM plan_candidate WHERE version_id=? AND (? IS NULL OR id=?) ORDER BY rowid LIMIT 1',(plan_version_id,candidate_id,candidate_id)).fetchone()
        if not candidate:raise ValueError('所选候选不属于当前方案版本')
        for t in c.execute('SELECT DISTINCT r.task_id,r.id FROM interval_advice a JOIN forecast_point p ON p.id=a.point_id JOIN forecast_run r ON r.id=p.run_id WHERE a.candidate_id=?',(candidate[0],)):
            if t['task_id'] in runs and runs[t['task_id']]!=t['id']:raise ValueError('此候选在同一任务引用多次执行，请分别核对保存明细，不能合成一条曲线')
            runs[t['task_id']]=t['id']
        binding=dict(version_id=plan_version_id,version=plan['version'],until=plan['logical_cutoff'][11:16])
    tasks=[task_view(c,bid,day,end,known,t,run_map.get(t['id'],'') if run_map is not None else runs.get(t['id'],'') if binding else None) for t in c.execute('SELECT * FROM forecast_task ORDER BY id')]
    plans=[dict(r) for r in c.execute("SELECT v.id,v.plan_id,v.version,v.summary,v.created_at,p.day,p.batch_id,v.logical_cutoff,(v.version=(SELECT max(version) FROM plan_version WHERE plan_id=p.id)) AS is_latest,(SELECT count(*) FROM plan_archive a WHERE a.version_id=v.id) AS archived,(SELECT count(*) FROM review_record r JOIN plan_archive a ON a.id=r.archive_id WHERE a.version_id=v.id) AS reviews,(SELECT count(*) FROM experience_case e JOIN review_record r ON r.id=e.review_id JOIN plan_archive a ON a.id=r.archive_id WHERE a.version_id=v.id) AS experiences FROM plan_version v JOIN analysis_plan p ON p.id=v.plan_id WHERE p.day=? AND p.site_id='public-data-plant' AND p.batch_id=? AND (v.version=(SELECT max(version) FROM plan_version WHERE plan_id=p.id) OR EXISTS(SELECT 1 FROM plan_archive WHERE version_id=v.id)) ORDER BY v.created_at DESC",(day,bid))]
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='simulation_source'").fetchone():
        from .foundation_scope import source_name
        for plan in plans:plan['source_name']=source_name(c,plan['batch_id'])
    observations=[dict(r) for r in c.execute('SELECT s.slot,s.start_at,s.end_at,p.* FROM standard_interval s JOIN plant_market p ON p.interval_id=s.id WHERE s.batch_id=? AND s.trading_date=? AND s.end_at<=? ORDER BY s.slot',(bid,day,known))]
    pv=next((t for t in tasks if t['id']=='pv_day_ahead_reference'),None);da=next((t for t in tasks if t['id']=='da_price_reference'),None);sp=next((t for t in tasks if t['id']=='prebid_spread_reference'),None)
    def average(t):return sum(p['prediction'] for p in t['points'])/len(t['points']) if t and len(t['points'])==t['expected'] else None
    attention=[]
    for t in tasks:
        paired=[p for p in t['points'] if p['error'] is not None]
        if paired:
            p=max(paired,key=lambda p:abs(p['error']));attention.append(dict(task=t['id'],name=t['name'],unit=t['unit'],slot=p['slot'],time=p['target_start'][11:16],kind='deviation',value=p['error']))
    peak=max(pv['points'],key=lambda p:p['prediction']) if pv and pv['points'] else None
    return dict(tasks=tasks,observations=observations,plans=plans,view_mode=view,observed_until=known,prediction_binding=binding,
                summary=dict(estimated_energy=sum(p['prediction']*.25 for p in pv['points']) if pv and len(pv['points'])==96 else None,peak_power=peak['prediction'] if peak else None,peak_time=peak['target_start'][11:16] if peak else None,mean_da=average(da),mean_spread=average(sp),pending_plans=sum(not p['archived'] and p['is_latest'] for p in plans),pending_reviews=sum(p['archived'] and not p['reviews'] for p in plans),confirmed_experiences=sum(p['experiences'] for p in plans)),attention=attention,
                price_notice='价格与价差是独立任务输出，不能默认认为实时价格预测等于日前价格预测加价差预测。')

def point(c,bid,day,end,task_id,slot,view,run_id=None):
    t=c.execute('SELECT * FROM forecast_task WHERE id=?',(task_id,)).fetchone()
    if not t or slot not in task_catalog.slots(task_id):raise ValueError('所选时段不属于当前预测任务')
    if run_id:
        saved=c.execute("SELECT batch_id FROM forecast_run WHERE id=? AND day=? AND task_id=? AND site_id='public-data-plant'",(run_id,day,task_id)).fetchone()
        if not saved:raise ValueError('保存预测不属于当前日期或任务')
        bid=saved['batch_id']
    known=visible_end(day,end,view);task=task_view(c,bid,day,end,known,t,run_id)
    p=next((p for p in task['points'] if p['slot']==slot),None)
    if not p:raise ValueError('该预测尚未在当前截止产生，请选择已可用时段')
    from .operating_imports import FEATURE_LABELS
    run=c.execute('SELECT input_json FROM forecast_run WHERE id=?',(p['run_id'],)).fetchone()
    snapshot=json.loads(run['input_json'])
    rows=snapshot.get('slots',[])
    feature_values=snapshot.get('x',[])[rows.index(slot)] if slot in rows else []
    from .foundation_lineage import feature_group
    input_features=[dict(name=FEATURE_LABELS.get(key,'保存的历史输入项'),group=feature_group(key),position=i+1,value=feature_values[i] if i<len(feature_values) else None) for i,key in enumerate(snapshot.get('features',[]))]
    hourly=bool(t['hourly']);start_slot=slot//4*4 if hourly else slot
    fields=[];original_rows=[]
    for q in c.execute('SELECT s.slot,s.start_at,s.end_at,r.source_line_no,p.*,b.* FROM standard_interval s JOIN raw_interval r ON r.interval_id=s.raw_interval_id JOIN plant_market p ON p.interval_id=s.id JOIN supply_standard b ON b.interval_id=s.id WHERE s.batch_id=? AND s.trading_date=? AND s.slot BETWEEN ? AND ? ORDER BY s.slot',(bid,day,start_slot,slot)):
        visible=q['end_at']<=known
        original_rows.append(dict(start=q['start_at'],end=q['end_at'],source_line=q['source_line_no'] if visible else None))
        for label,key in [('光伏','pv'),('直调负荷','load'),('风电','wind'),('联络线','import'),('核电','nuclear'),('自备机组','self'),('地方电厂','local')]:
            fields.append(dict(name=label,time=q['start_at'][11:16],source_reference=q[key+'_source_forecast'] if visible else None,actual=q[key+'_actual'] if visible else None,unit='MW' if key in {'pv','load','wind'} else '源值（口径待核）',visible=visible,model_input_notice='本行是当前时段背景，不代表已被模型读取为特征。'))
        fields.append(dict(name='抽蓄',time=q['start_at'][11:16],source_reference=None,actual=q['pump_actual'] if visible else None,unit='源值（口径待核）',visible=visible,model_input_notice='原数据没有抽蓄预测列。'))
        for label,key in [('日前价格原值','da_price'),('实时价格原值','rt_price')]:
            fields.append(dict(name=label,time=q['start_at'][11:16],source_reference=None,actual=q[key] if visible else None,unit='元/MWh',visible=visible,model_input_notice='原始季度空白保留，不能用小时对齐值覆盖。'))
    hour=c.execute('SELECT * FROM hourly_market WHERE batch_id=? AND trading_date=? AND hour=?',(bid,day,slot//4)).fetchone()
    last=c.execute('SELECT end_at FROM standard_interval WHERE batch_id=? AND trading_date=? AND slot=?',(bid,day,slot//4*4+3)).fetchone()
    aligned_visible=bool(hour and last and last['end_at']<=known)
    background=[]
    for name in ['光伏','直调负荷','风电','联络线','核电','自备机组','地方电厂','抽蓄']:
        group=[f for f in fields if f['name']==name]
        finite=[f['actual'] for f in group if f['actual'] is not None]
        expected=4 if hourly else 1
        background.append(dict(name=name,actual=sum(finite)/expected if len(finite)==expected else None,
            observed_quarters=len(finite),expected_quarters=expected,unit=group[0]['unit'] if group else '源值（口径待核）'))
    method={'hour_end_single':'源文件小时末单值','four_quarter_mean':'四个季度均值','four_quarters':'四个季度均值','missing':'小时价格缺失','incomplete':'原始季度不完整'}.get(hour['da_method'],'按保存的小时对齐记录') if hour else '暂无小时对齐记录'
    alignment=dict(visible=aligned_visible,da_price=hour['da'] if aligned_visible else None,rt_price=hour['rt'] if aligned_visible else None,spread=hour['spread'] if aligned_visible else None,da_count=hour['da_count'] if aligned_visible else None,rt_count=hour['rt_count'] if aligned_visible else None,method=method if aligned_visible else '完整小时尚未可见',notice='日前价保留原生小时口径；实时均价要求四个季度齐备，价差为实时小时均价减日前小时价。')
    return dict(point=p,task=dict(id=task_id,name=t['name'],unit=task['unit']),inputs=dict(task['inputs'],features=input_features),model_name=task['model_name'],fields=fields,background=background,original_rows=original_rows,alignment=alignment,observed_until=known,
                notice='数据点、原始区间和背景使用同一数据批次。没有气象与设备记录，不能由偏差确认原因。')


def source_view(c,bid,day,end,view):
    known=visible_end(day,end,view)
    groups=[dict(id='calendar',name='时间与日历',fields=[('holiday_flag','节假日源标记'),('weekend_rest_flag','周末休息源标记')]),dict(id='renewable',name='光伏与风电',fields=[('pv_source_forecast','光伏源预测'),('pv_actual','光伏源实际'),('wind_source_forecast','风电源预测'),('wind_actual','风电源实际')]),dict(id='load',name='负荷与联络线',fields=[('load_source_forecast','直调负荷源预测'),('load_actual','直调负荷源实际'),('import_source_forecast','联络线源预测'),('import_actual','联络线源实际')]),dict(id='other',name='核电、自备及地方电厂',fields=[('nuclear_source_forecast','核电源预测'),('nuclear_actual','核电源实际'),('self_source_forecast','自备机组源预测'),('self_actual','自备机组源实际'),('local_source_forecast','地方电厂源预测'),('local_actual','地方电厂源实际')]),dict(id='pump',name='抽蓄',fields=[('pump_actual','抽蓄源实际')]),dict(id='price',name='日前与实时价格',fields=[('da_price','日前价格原值'),('rt_price','实时价格原值')])]
    fields=[key for group in groups for key,_ in group['fields']];rows=[]
    output='source_plant_output' if c.execute("SELECT 1 FROM sqlite_master WHERE name='source_plant_output'").fetchone() else 'plant_output'
    for r in c.execute('SELECT s.slot,s.start_at,s.end_at,r.source_date,r.source_time,r.source_line_no,r.holiday_flag,r.weekend_rest_flag,p.pv_source_forecast,p.pv_actual,m.da_price,m.rt_price,b.* FROM standard_interval s JOIN raw_interval r ON r.interval_id=s.raw_interval_id JOIN '+output+' p ON p.interval_id=r.interval_id JOIN market_price m ON m.interval_id=r.interval_id JOIN market_supply_background b ON b.interval_id=r.interval_id WHERE s.batch_id=? AND s.trading_date=? ORDER BY s.slot',(bid,day)):
        visible=r['end_at']<=known
        rows.append(dict(slot=r['slot'],start=r['start_at'],end=r['end_at'],date=r['source_date'],time=r['source_time'],source_line=r['source_line_no'] if visible else None,visible=visible,values={key:r[key] if visible else None for key in fields}))
    hours=[]
    for h in c.execute('SELECT * FROM hourly_market WHERE batch_id=? AND trading_date=? ORDER BY hour',(bid,day)):
        last=c.execute('SELECT end_at FROM standard_interval WHERE batch_id=? AND trading_date=? AND slot=?',(bid,day,h['hour']*4+3)).fetchone()
        visible=bool(last and last[0]<=known)
        hours.append(dict(hour=h['hour'],visible=visible,da=h['da'] if visible else None,rt=h['rt'] if visible else None,spread=h['spread'] if visible else None,da_count=h['da_count'] if visible else None,rt_count=h['rt_count'] if visible else None,method={'hour_end_single':'原生小时末单值','four_quarter_mean':'四季度均值','missing':'缺少小时价格','incomplete':'季度不完整'}.get(h['da_method'],'已保存的对齐方式') if visible else '尚未到可见时点'))
    from .foundation_scope import source_name
    from .public_columns import schema
    batch=c.execute('SELECT * FROM processing_batch WHERE id=?',(bid,)).fetchone()
    contract=json.loads(batch['field_contract_json'])
    columns=contract if isinstance(contract,list) else schema({'source_columns':[]})
    mapping={'pv_forecast_mw':'pv_source_forecast','pv_actual_mw':'pv_actual','load_forecast_mw':'load_source_forecast','load_actual_mw':'load_actual','wind_forecast_mw':'wind_source_forecast','wind_actual_mw':'wind_actual','import_forecast':'import_source_forecast','nuclear_forecast':'nuclear_source_forecast','self_forecast':'self_source_forecast','local_forecast':'local_source_forecast'}
    columns=[dict(col,key=mapping.get(col['key'],col['key'])) for col in columns]
    span=c.execute('SELECT min(trading_date),max(trading_date),count(DISTINCT trading_date),count(*) FROM standard_interval WHERE batch_id=?',(bid,)).fetchone()
    metadata=dict(name='山东区域公开历史数据',version_name=source_name(c,bid),source_mode='public_reference',first_date=span[0],last_date=span[1],days=span[2],row_count=span[3],column_count=len(columns),publication_time_verified=False)
    labels={col['key']:col['name'] for col in columns};issues=[]
    for issue in c.execute('SELECT q.*,s.slot,s.start_at FROM quality_issue q JOIN standard_interval s ON s.id=q.interval_id WHERE q.batch_id=? AND s.trading_date=? AND s.end_at<=? ORDER BY s.slot,q.field',(bid,day,known)):
        sparse=issue['field']=='da_price' and next((h['method'] for h in hours if h['hour']==issue['slot']//4),None)=='原生小时末单值'
        group=next((g['id'] for g in groups if any(key==issue['field'] for key,_ in g['fields'])),'calendar')
        issues.append(dict(slot=issue['slot'],time=issue['start_at'][11:16],group=group,field_name=labels.get(issue['field'],'源字段'),kind='原生小时稀疏' if sparse else {'parse_failed':'无法解析','missing':'源值为空','negative_source':'源值为负','unknown_calendar':'日历待核'}.get(issue['kind'],'待核'),raw_value=issue['raw_value'],explanation=issue['explanation'],state='按小时对齐核对' if sparse else '保留有符号原值' if issue['kind']=='negative_source' else '待核对；未登记人工处理'))
    return dict(quality_records=issues,metadata=metadata,columns=columns,groups=[dict(g,fields=[dict(key=key,name=name) for key,name in g['fields']]) for g in groups],rows=rows,hours=hours,observed_until=known,visible_rows=sum(r['visible'] for r in rows),column_count=21,notice='日期与时刻为源字段；所有原值来自同一归档版本，原始空白保留，小时对齐值另列。')
