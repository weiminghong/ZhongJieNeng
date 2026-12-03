"""A selected arrival simulation supplies inputs to the existing business pages.

The normal product routes and database stay unchanged. This adapter accepts the
same page/command contracts, but resolves every object inside its owner's copy.
"""
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
import json
from typing import Literal
from fastapi import APIRouter, Request, Depends
from . import foundation_api as api, replay_runtime as replay, foundation_engine as e
from . import simulation_views as views, task_catalog as tc, foundation_prediction as prediction
from .knowledge_core import require_role
from .learning_api import store_dep
from .storage import Store

router = APIRouter(prefix='/api/v1/replay/sessions/{sid}/workbench', tags=['arrival-business-input'])
NOTICE = '当前输入来自独立模拟会话。只使用已到达数据；人工录入标为模拟值，公开原件不改写。预测、方案和复盘沿用业务工作台，结果不混入普通历史记录。'


@contextmanager
def opened(sid, request, day=None, batch_id=None, cutoff_at=None):
    owner, access = api.identity(request)
    with closing(replay.connect(sid, owner['user_id'])) as c:
        s = replay.session(c)
        if day is not None and day != s['target_day']:
            raise ValueError('模拟会话只提供所选目标日输入，请回到模拟录入页切换场景')
        if batch_id is not None and batch_id != s['batch_id']:
            raise ValueError('数据版本与当前模拟会话不一致')
        if cutoff_at:
            end = replay.dt(cutoff_at)
            if not replay.dt(s['start_at']) <= end <= replay.dt(replay.clock(c)['clock_at']):
                raise ValueError('查看时刻超出已推进的模拟范围，请先在模拟录入页推进时钟')
        yield c, s, access


def run_map(c, end):
    result = {}
    for r in c.execute("SELECT task,run_id FROM replay_result WHERE state='succeeded' AND cutoff_at<=? ORDER BY seq DESC", (end,)):
        result.setdefault(r['task'], r['run_id'])
    return {task: result.get(task, '') for task in tc.TASKS}


def require_run(c, rid, day, task, end):
    row = c.execute("SELECT f.* FROM forecast_run f JOIN replay_result r ON r.run_id=f.id WHERE f.id=? AND f.day=? AND f.task_id=? AND r.state='succeeded' AND r.cutoff_at<=?", (rid, day, task, end)).fetchone()
    if not row:
        raise ValueError('所选预测不属于当前模拟会话、任务或查看时刻')
    return row


def update_points(task, days, day):
    for p in task['points']:
        value = tc.target(task['id'], days.get(day, {}), p['slot'])
        p.update(actual=value, error=p['prediction']-value if value is not None else None,
                 quality='paired' if value is not None else 'pending',
                 source_reference=days.get(day, {}).get(p['slot'], {}).get('pv_forecast_mw') if tc.spec(task['id'])['target']=='pv_actual_mw' else None)
    paired = [p for p in task['points'] if p['error'] is not None]
    task.update(paired=len(paired), mae=sum(abs(p['error']) for p in paired)/len(paired) if paired else None)


def business_context(c, s, end, plan_version_id=None, candidate_id=None, knowledge_mode='as_known'):
    if plan_version_id:
        replay.require_object(c, 'plan', plan_version_id)
        saved = c.execute('SELECT logical_cutoff FROM plan_version WHERE id=?', (plan_version_id,)).fetchone()
        if not saved or saved[0] != end:
            raise ValueError('请恢复保存方案的信息截止后查看其固定预测')
    result = views.context(c, s['batch_id'], s['target_day'], end, 'as_of', plan_version_id, candidate_id, run_map(c, end))
    days = replay.visible_days(c, end)
    tasks = {t['id']: t for t in result['tasks']}
    for t in tasks.values():
        update_points(t, days, s['target_day'])
        t['execution_method'] = 'saved_day_ahead' if not t['intraday'] else 'needs_revision'
        if t['id'] in prediction.PAIRS:
            base = tasks[prediction.PAIRS[t['id']]]
            t['baseline'] = dict(options=[dict(id=base['run_id'], name=base['model_name'], created_at=base['created_at'])] if base['run_id'] else [],
                                 selected=dict(id=base['run_id'], name=base['model_name'], created_at=base['created_at'], points=base['points']) if base['run_id'] else None)
        rev = c.execute('SELECT * FROM intraday_revision WHERE run_id=?', (t['run_id'],)).fetchone() if t['run_id'] else None
        if rev:
            t['execution_method'] = 'baseline_revision'
            for p in t['points']:
                q = c.execute('SELECT v.*,p.prediction AS baseline_prediction FROM revision_point v JOIN forecast_point p ON p.id=v.baseline_point_id WHERE v.point_id=?', (p['id'],)).fetchone()
                if q:
                    p.update(baseline_prediction=q['baseline_prediction'], revision_status=q['status'], revision_reason=q['reason'], generated_prediction=p['prediction'] if q['status']=='revised' else None)
            t['revision'] = dict(id=rev['id'], baseline_run_id=rev['baseline_run_id'], cutoff_at=end, revised_points=sum(p.get('revision_status')=='revised' for p in t['points']))
    allowed = {r[0] for r in c.execute("SELECT object_id FROM replay_object WHERE kind='plan'")}
    result['plans'] = [dict(p, source_name='模拟输入 · 保存版本') for p in result['plans'] if p['id'] in allowed]
    result['observations'] = [dict(slot=slot, start_at=row.get('interval_start') or interval(s['target_day'], slot)[0], end_at=row['interval_end'], **{f:row.get(replay.MAP.get(f, f)) for f in e.NUMERIC}) for slot,row in sorted(days.get(s['target_day'], {}).items()) if row['interval_end'] <= views.visible_end(s['target_day'], end, 'as_of')]
    result['attention'] = []
    for t in tasks.values():
        paired = [p for p in t['points'] if p['error'] is not None]
        if paired:
            p = max(paired, key=lambda p:abs(p['error']))
            result['attention'].append(dict(task=t['id'],name=t['name'],unit=t['unit'],slot=p['slot'],time=p['target_start'][11:16],kind='deviation',value=p['error']))
    result['summary'].update(pending_plans=sum(not p['archived'] and p['is_latest'] for p in result['plans']), pending_reviews=sum(p['archived'] and not p['reviews'] for p in result['plans']), confirmed_experiences=sum(p['experiences'] for p in result['plans']))
    result.update(day=s['target_day'], until=end[11:16], cutoff_at=end, view_mode='as_of', notice=NOTICE,
                  source_mode='synthetic' if c.execute("SELECT 1 FROM replay_input WHERE kind='manual' AND available_at<=?",(end,)).fetchone() else 'public_reference',
                  scenario_mode='arrival_simulation', scope=dict(id=None,batch_id=s['batch_id'],target_date=s['target_day'],information_cutoff=end,knowledge_mode=knowledge_mode,knowledge_cutoff=end,source_name='模拟输入 · 已有公开数据'),
                  runtime=runtime(c,end))
    return result


def interval(day, slot):
    start = datetime.fromisoformat(day).replace(tzinfo=e.TZ)+timedelta(minutes=slot*15)
    return start.isoformat(), (start+timedelta(minutes=15)).isoformat()


def effective_rows(c, s, end):
    days = replay.visible_days(c, end)
    changed = {}
    for row in c.execute("SELECT slot,values_json FROM replay_input WHERE day=? AND available_at<=? AND kind='manual' ORDER BY available_at,seq", (s['target_day'], end)):
        changed.setdefault(row['slot'], set()).update(json.loads(row['values_json']))
    raw = e.days_from_l1(c, s['batch_id'], s['target_day'], s['target_day']).get(s['target_day'], {})
    known = views.visible_end(s['target_day'], end, 'as_of')
    rows = []
    for slot in range(96):
        start, stop = interval(s['target_day'], slot)
        r = days.get(s['target_day'], {}).get(slot, {})
        visible = stop <= known
        fields = e.NUMERIC+['holiday_flag','weekend_rest_flag']
        values = {key:r.get(replay.MAP.get(key, key)) if visible else None for key in fields}
        rows.append(dict(slot=slot,start=start,end=stop,date=s['target_day'],time=stop[11:16],visible=visible,
                         source_line=raw.get(slot, {}).get('source_line') if visible and slot not in changed else None,
                         source_mode='synthetic' if slot in changed else 'public_reference',
                         values=values,original_values={key:raw.get(slot, {}).get(replay.MAP.get(key, key)) if visible else None for key in fields},
                         injected_fields=sorted(changed.get(slot, []))))
    return days, rows


def hours(days, day, end):
    result = []
    known = views.visible_end(day, end, 'as_of')
    for hour in range(24):
        slot = hour*4+3; visible = interval(day,slot)[1] <= known
        rows = days.get(day, {})
        da_values = [rows.get(q,{}).get('da_price') for q in range(slot-3,slot+1)]
        rt_values = [rows.get(q,{}).get('rt_price') for q in range(slot-3,slot+1)]
        da = tc.hour_value(rows,slot,'da_price') if visible else None
        rt = tc.hour_value(rows,slot,'rt_price') if visible else None
        result.append(dict(hour=hour,visible=visible,da=da,rt=rt,spread=rt-da if rt is not None and da is not None else None,
                           da_count=sum(v is not None for v in da_values) if visible else None,rt_count=sum(v is not None for v in rt_values) if visible else None,
                           method='尚未到可见时点' if not visible else '原生小时末单值' if da is not None and sum(v is not None for v in da_values)==1 else '四季度均值' if da is not None else '季度不完整'))
    return result


@router.get('/catalog')
def catalog(sid:str,request:Request):
    with opened(sid,request) as (c,s,_):
        cl=replay.clock(c)
        return dict(dates=[s['target_day']],versions=[dict(id=s['batch_id'],name='模拟输入',dates=[s['target_day']],created_at=s['created_at'])],default_date=s['target_day'],default_batch_id=s['batch_id'],replay=dict(clock_at=cl['clock_at'],state=cl['state'],start_at=s['start_at'],target_day=s['target_day']))


@router.get('/context')
def context(sid:str,request:Request,day:str,cutoff_at:str,batch_id:str|None=None,plan_version_id:str|None=None,candidate_id:str|None=None,knowledge_mode:Literal['as_known','retrospective_learning']='as_known',baseline_id:str|None=None,task_id:str|None=None):
    end=replay.dt(cutoff_at).isoformat()
    with opened(sid,request,day,batch_id,end) as (c,s,access):
        if baseline_id and baseline_id!=run_map(c,end).get(prediction.PAIRS.get(task_id,'')):raise ValueError('基线不属于当前模拟会话的对应任务')
        result=business_context(c,s,end,plan_version_id,candidate_id,knowledge_mode)
        result['capabilities']=dict(edit='editor' in access.roles,confirm='editor' in access.roles and 'reviewer' in access.roles)
        return result


@router.get('/source')
def source(sid:str,request:Request,day:str,cutoff_at:str,batch_id:str|None=None):
    from .public_columns import schema
    cutoff_at=replay.dt(cutoff_at).isoformat()
    with opened(sid,request,day,batch_id,cutoff_at) as (c,s,_):
        days,rows=effective_rows(c,s,cutoff_at)
        groups=[]
        for group,name,keys in [('calendar','时间与日历',['holiday_flag','weekend_rest_flag']),('renewable','光伏与风电',['pv_source_forecast','pv_actual','wind_source_forecast','wind_actual']),('load','负荷与联络线',['load_source_forecast','load_actual','import_source_forecast','import_actual']),('other','核电、自备及地方电厂',['nuclear_source_forecast','nuclear_actual','self_source_forecast','self_actual','local_source_forecast','local_actual']),('pump','抽蓄',['pump_actual']),('price','日前与实时价格',['da_price','rt_price'])]:
            groups.append(dict(id=group,name=name,fields=[dict(key=k,name=replay.LABELS.get(k,{'holiday_flag':'节假日源标记','weekend_rest_flag':'周末休息源标记'}.get(k,'输入数据'))) for k in keys]))
        reverse={v:k for k,v in replay.MAP.items()}
        columns=[dict(col,key=reverse.get(col['key'],col['key'])) for col in schema({'source_columns':[]})]
        return dict(rows=rows,hours=hours(days,day,cutoff_at),groups=groups,columns=columns,column_count=21,quality_records=[],visible_rows=sum(r['visible'] for r in rows),observed_until=views.visible_end(day,cutoff_at,'as_of'),
                    metadata=dict(name='模拟输入 · 公开历史与明确录入',version_name='当前隔离会话',source_mode='synthetic' if any(r['injected_fields'] for r in rows) else 'public_reference',first_date=day,last_date=day,days=1,row_count=96,column_count=21,publication_time_verified=False),
                    notice=NOTICE,replay=True)


@router.get('/point')
def point(sid:str,request:Request,day:str,task_id:str,slot:int,cutoff_at:str,run_id:str|None=None,batch_id:str|None=None):
    cutoff_at=replay.dt(cutoff_at).isoformat()
    with opened(sid,request,day,batch_id,cutoff_at) as (c,s,_):
        rid=run_id or run_map(c,cutoff_at).get(task_id)
        if not rid:raise ValueError('当前模拟时点尚无此任务结果')
        require_run(c,rid,day,task_id,cutoff_at)
        result=views.point(c,s['batch_id'],day,cutoff_at,task_id,slot,'as_of',rid)
        days,rows=effective_rows(c,s,cutoff_at)
        update_points(dict(id=task_id,points=[result['point']]),days,day)
        members=rows[slot//4*4:slot+1] if tc.spec(task_id)['hourly'] else [rows[slot]]
        result['original_rows']=[dict(start=r['start'],end=r['end'],source_line=r['source_line']) for r in members]
        result['fields']=[];result['background']=[]
        for name,key in [('光伏','pv'),('直调负荷','load'),('风电','wind'),('联络线','import'),('核电','nuclear'),('自备机组','self'),('地方电厂','local'),('抽蓄','pump')]:
            unit='MW' if key in {'pv','load','wind'} else '源值（口径待核）'
            values=[r['values'].get(key+'_actual') for r in members]
            result['background'].append(dict(name=name,unit=unit,actual=sum(values)/len(values) if values and all(v is not None for v in values) else None,observed_quarters=sum(v is not None for v in values),expected_quarters=len(members)))
            result['fields'].extend(dict(name=name,time=r['start'][11:16],source_reference=r['values'].get(key+'_source_forecast'),actual=r['values'].get(key+'_actual'),unit=unit,visible=r['visible'],model_input_notice='本时段模拟输入背景；是否进入模型请核对保存输入。') for r in members)
        for name,key in [('日前价格原值','da_price'),('实时价格原值','rt_price')]:
            result['fields'].extend(dict(name=name,time=r['start'][11:16],source_reference=None,actual=r['values'][key],unit='元/MWh',visible=r['visible'],model_input_notice='已到达的模拟输入，小时派生另列。') for r in members)
        h=hours(days,day,cutoff_at)[slot//4]
        result['alignment']=dict(h,da_price=h['da'],rt_price=h['rt'],notice='由本会话已到达输入按既有小时口径对齐。')
        rev=c.execute('SELECT r.*,p.run_id AS baseline_run_id FROM revision_point r JOIN forecast_point p ON p.id=r.baseline_point_id WHERE r.point_id=?',(result['point']['id'],)).fetchone()
        result['revision']=dict(rev) if rev else None
        if rev and rev['status']!='revised':
            base=c.execute('SELECT p.*,r.task_id FROM forecast_point p JOIN forecast_run r ON r.id=p.run_id WHERE p.id=?',(rev['baseline_point_id'],)).fetchone()
            original=views.point(c,s['batch_id'],day,cutoff_at,base['task_id'],slot,'as_of',base['run_id'])
            result['inputs']=dict(original['inputs'],origin='day_ahead_baseline',input_run_id=base['run_id'],input_point_id=base['id'],logical_cutoff=base['logical_cutoff']);result['input_model_name']=original['model_name']
        else:result['inputs'].update(origin='selected_model',input_run_id=rid,input_point_id=result['point']['id'],logical_cutoff=result['point']['logical_cutoff'])
        result.setdefault('input_model_name',result['model_name']);result['notice']=NOTICE
        return result


@router.get('/input-lineage')
def lineage(sid:str,request:Request,day:str,task_id:str,slot:int,run_id:str,position:int,cutoff_at:str):
    from .foundation_lineage import rows
    cutoff_at=replay.dt(cutoff_at).isoformat()
    with opened(sid,request,day,None,cutoff_at) as (c,s,_):
        saved=require_run(c,run_id,day,task_id,cutoff_at)
        p=c.execute('SELECT * FROM forecast_point WHERE run_id=? AND slot=?',(run_id,slot)).fetchone()
        if not p:raise ValueError('该时段不属于所选模拟预测')
        rev=c.execute('SELECT status,baseline_point_id FROM revision_point WHERE point_id=?',(p['id'],)).fetchone()
        if rev and rev['status']!='revised':
            p=c.execute('SELECT * FROM forecast_point WHERE id=?',(rev['baseline_point_id'],)).fetchone()
            saved=c.execute('SELECT * FROM forecast_run WHERE id=?',(p['run_id'],)).fetchone()
        snap=json.loads(saved['input_json']);seq=snap.get('replay_event_seq')
        if seq is None:return dict(verified=False,formula='旧模拟快照未保存到达批次，保留输入原值，不补造来源',rows=[])
        at=snap.get('information_cutoff') or p['logical_cutoff'];days=replay.visible_days(c,at,seq)
        def raw_reader(d,q,field):
            row=days.get(d,{}).get(q)
            if not row:return None
            key=next((k for k,v in replay.MAP.items() if v==field),field)
            injected=c.execute("SELECT 1 FROM replay_input WHERE day=? AND slot=? AND kind='manual' AND available_at<=? AND seq<=? AND json_type(values_json,?) IS NOT NULL",(d,q,at,seq,'$.'+key)).fetchone()
            start,stop=interval(d,q)
            return dict(start_at=start,end_at=stop,source_line_no=None if injected else row.get('source_line'),original=row.get(field),source_mode='synthetic' if injected else 'public_reference')
        return dict(rows(c,saved['id'],p['id'],position,views.visible_end(day,at,'as_of'),days,raw_reader),notice='按本次模型保存的到达批次重建；人工模拟值不标作原件行。')


@router.get('/calendar')
def calendar(sid:str,request:Request,day:str,task_id:str,month:str,cutoff_at:str,batch_id:str|None=None):
    cutoff_at=replay.dt(cutoff_at).isoformat()
    with opened(sid,request,day,batch_id,cutoff_at) as (c,s,_):
        data=business_context(c,s,cutoff_at);task=next(t for t in data['tasks'] if t['id']==task_id)
        first=date.fromisoformat(month+'-01');stop=(first.replace(day=28)+timedelta(days=4)).replace(day=1);items=[];cursor=first
        while cursor<stop:
            active=cursor.isoformat()==day
            items.append(dict(day=cursor.isoformat(),state=('paired' if task['paired'] else 'pending_actual') if active and task['points'] else 'unavailable',mae=task['mae'] if active else None,paired=task['paired'] if active else 0,predicted=len(task['points']) if active else 0,expected=task['expected']))
            cursor+=timedelta(days=1)
        return dict(month=month,task_id=task_id,metric_kind='adopted_reference_mae' if task['intraday'] else 'prediction_mae',unit=task['unit'],days=items,scale_max=task['mae'] or 0,first=day,last=day,notice='当前模拟会话只展示本目标日；不混入普通历史预测。')


def runtime(c,end):
    tasks=[]
    for t in tc.TASKS:
        row=c.execute('SELECT * FROM replay_result WHERE task=? AND cutoff_at<=? ORDER BY seq DESC LIMIT 1',(t,end)).fetchone()
        if row:tasks.append(dict(id=t,task_id=t,name=tc.spec(t)['name'],state=row['state'],message=row['message'],updated_at=row['created_at'],result_saved_at=row['created_at'],attempts=1,result=dict(reused=bool(row['reused'])),source_name='模拟输入',retry_at=None))
    return dict(enabled=False,tasks=tasks,checked_at=max((t['updated_at'] for t in tasks),default=None),automatic=None,replay=True)


@router.get('/tasks')
def tasks(sid:str,request:Request,day:str,cutoff_at:str,batch_id:str|None=None):
    cutoff_at=replay.dt(cutoff_at).isoformat()
    with opened(sid,request,day,batch_id,cutoff_at) as (c,_,__):return runtime(c,cutoff_at)


@router.get('/plans/{vid}')
def plan(sid:str,vid:str,request:Request,main:Store=Depends(store_dep)):
    with opened(sid,request) as (c,_,access):
        replay.require_object(c,'plan',vid)
        return dict(api.detail(c,vid,access,main),notice=NOTICE)


@router.get('/plans/{vid}/evidence/{eid}/components')
def evidence(sid:str,vid:str,eid:str,request:Request,main:Store=Depends(store_dep)):
    from .foundation_evidence import components
    with opened(sid,request) as (c,s,access):
        replay.require_object(c,'plan',vid);api.detail(c,vid,access,main)
        saved=c.execute('SELECT f.value_json,v.logical_cutoff FROM plan_evidence p JOIN analysis_fact f ON f.id=p.fact_id JOIN plan_version v ON v.id=p.version_id WHERE p.version_id=? AND p.id=?',(vid,eid)).fetchone()
        value=json.loads(saved['value_json']) if saved else {}
        if value.get('replay'):
            seq=value.get('replay_event_seq')
            if seq is None:raise ValueError('旧模拟依据未记录到达批次，不能补造统计组成')
            days=replay.visible_days(c,saved['logical_cutoff'],seq)
            if e.digest(days)!=value.get('replay_input_hash'):raise ValueError('保存模拟输入与统计快照不一致，请核对原记录')
            rows=[]
            for slot,row in sorted(days.get(s['target_day'],{}).items()):
                if row['interval_end']>value['observed_until']:continue
                synthetic=c.execute("SELECT 1 FROM replay_input WHERE day=? AND slot=? AND kind='manual' AND seq<=? AND available_at<=?",(s['target_day'],slot,seq,saved['logical_cutoff'])).fetchone()
                rows.append(dict(start_at=interval(s['target_day'],slot)[0],slot=slot,source_line_no=None if synthetic else row.get('source_line'),**{f:row.get(replay.MAP.get(f,f)) for f in e.NUMERIC}))
            return dict(title='保存模拟背景的已到达组成',rows=rows,calendar_rows=[],source='固定模拟到达批次；人工值不标作公开原件',cutoff_at=saved['logical_cutoff'])
        return components(c,vid,eid)


@router.post('/commands')
def command(sid:str,b:api.Command,request:Request,main:Store=Depends(store_dep)):
    owner,access=api.identity(request,True)
    from urllib.parse import urlsplit
    if request.headers.get('origin') and urlsplit(request.headers['origin']).netloc!=request.headers.get('host'):raise PermissionError('请从本站业务页面操作')
    if b.action in {'archive','review','confirm_review'}:require_role(access,'reviewer')
    if b.action in {'configure_automatic','retry_task'}:raise ValueError('模拟输入由模拟页时钟控制，不修改普通业务自动目标')
    if not b.reason.strip() or not b.cutoff_at:raise ValueError('请填写依据并保留完整模拟截止')
    with replay.lock(sid),opened(sid,request,b.day,b.batch_id,b.cutoff_at) as (c,s,_):
        signature=e.digest(b.model_dump());previous=c.execute('SELECT * FROM replay_command WHERE key=?',(b.key,)).fetchone()
        if previous:
            if previous['actor']!=owner['user_id'] or previous['digest']!=signature:raise ValueError('此操作标记已用于其他内容')
            result=json.loads(previous['result_json'])
            if result.get('_pending'):raise ValueError('前次操作结果待核对，请勿重复执行')
            return result
        if replay.clock(c)['state']=='playing':raise ValueError('请先在模拟录入页暂停，再处理业务对象')
        end=replay.dt(b.cutoff_at).isoformat()
        if b.action in {'plan','predict'} and end!=replay.clock(c)['clock_at']:raise ValueError('模拟时钟已变化，请返回模拟页按当前时刻进入业务工作台')
        if b.action in {'revise','archive','review','confirm_review'}:
            vid=b.version_id
            if b.action=='review':
                replay.require_object(c,'archive',b.archive_id)
                vid=c.execute('SELECT version_id FROM plan_archive WHERE id=?',(b.archive_id,)).fetchone()[0]
            elif b.action=='confirm_review':
                replay.require_object(c,'review',b.review_id)
                vid=c.execute('SELECT a.version_id FROM review_record r JOIN plan_archive a ON a.id=r.archive_id WHERE r.id=?',(b.review_id,)).fetchone()[0]
            replay.require_object(c,'plan',vid)
            if c.execute('SELECT logical_cutoff FROM plan_version WHERE id=?',(vid,)).fetchone()[0]!=end:raise ValueError('请恢复所选方案的保存截止后操作')
        if b.baseline_ids and any(rid!=run_map(c,end).get(prediction.PAIRS.get(task,'')) for task,rid in b.baseline_ids.items()):raise ValueError('所选基线不属于当前模拟会话的对应任务')
        c.execute('INSERT INTO replay_command VALUES(?,?,?,?,?)',(b.key,owner['user_id'],signature,e.enc(dict(_pending=True)),e.now()));c.commit()
        if b.action=='predict':
            replay.run(c);result=dict(tasks=[dict(task_id=t,run_id=rid) for t,rid in run_map(c,end).items() if rid])
        else:
            payload=b.model_dump();payload['conditions']=b.case_conditions
            result=replay.business(c,b.action,'local:'+owner['user_id'],b.reason,payload,main,access)
        c.execute('UPDATE replay_command SET result_json=? WHERE key=?',(e.enc(result),b.key));c.commit()
        return result
