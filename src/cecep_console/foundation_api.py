"""Authenticated, idempotent product access to the existing simulation repository."""
import json
import sqlite3
import hashlib
from contextlib import closing
from datetime import datetime, date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request, HTTPException, Depends
from pydantic import BaseModel, ConfigDict, Field
from . import foundation_engine as engine
from .knowledge_core import access_from_request, require_role, get_clause, search
from .learning_api import store_dep
from .storage import Store

router = APIRouter(prefix="/api/v1/simulation", tags=["public-plant-workflow"])
NOTICE = "已有公开数据模拟电厂，保持区域数值尺度；没有场站天气、设备和原始发布时刻。研究参考不代表正式申报或经营收益。"


class AtomicConnection(sqlite3.Connection):
    def commit(self):
        pass
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False


def connect(write=False):
    path = engine.DB.resolve()
    if not path.is_file():
        raise HTTPException(503, "模拟电厂资料库尚未接入，请保留当前操作并联系维护人员核对。")
    c = sqlite3.connect(path.as_uri()+('?mode=rw' if write else '?mode=ro'), uri=True,
                        timeout=60, factory=AtomicConnection if write else sqlite3.Connection)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    if not c.execute("SELECT 1 FROM foundation_migration WHERE version=2").fetchone():
        c.close(); raise HTTPException(503, "模拟电厂资料结构尚未核验。")
    expected={1:hashlib.sha256(engine.schema().encode()).hexdigest(),2:hashlib.sha256((engine.BASE/'002_layer_guards.sql').read_text(encoding='utf-8').encode()).hexdigest()}
    for version,checksum in c.execute('SELECT version,checksum FROM foundation_migration WHERE version<=2'):
        if expected[version]!=checksum:
            c.close();raise HTTPException(503,'模拟电厂资料结构校验不一致，请联系维护人员核对。')
    return c


def identity(request, write=False):
    user = getattr(request.state, 'local_user', None)
    if not user:
        raise HTTPException(401, "请登录工作台后继续模拟电厂业务。")
    access = access_from_request(request)
    require_role(access, 'reader')
    if write:require_role(access,'editor')
    if 'research' not in access.environments or ('*' not in access.scopes and 'market:shandong' not in access.scopes):
        raise PermissionError('当前身份无权使用此公开数据研究范围')
    return user, access


def batch(c):
    r = c.execute('SELECT id FROM processing_batch ORDER BY rowid DESC LIMIT 1').fetchone()
    if not r: raise ValueError('尚无可用标准数据批次')
    return r[0]


def owned_batch(c,bid=None,day=None):
    if bid is None and day:
        eligible=c.execute("SELECT b.id FROM processing_batch b WHERE EXISTS(SELECT 1 FROM standard_interval s WHERE s.batch_id=b.id AND s.trading_date=?) ORDER BY b.rowid DESC LIMIT 1",(day,)).fetchone()
        if eligible:bid=eligible[0]
    if bid is None:bid=batch(c)
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='simulation_source'").fetchone():
        row=c.execute('SELECT b.id FROM processing_batch b JOIN simulation_site s ON s.source_version_id=b.source_version_id WHERE b.id=? AND s.site_id=?',(bid,'public-data-plant')).fetchone()
        if not row:raise ValueError('所选来源版本不属于当前公开数据工作区')
        return row[0]
    row=c.execute("SELECT b.id FROM processing_batch b JOIN simulation_source s ON s.source_version_id=b.source_version_id WHERE b.id=? AND s.site_id='public-data-plant' AND s.protocol='existing_public21'",(bid,)).fetchone()
    if not row:raise ValueError('所选来源版本不属于当前公开数据工作区')
    return row[0]


def cutoff(day, clock, complete=None):
    if complete:
        from .foundation_scope import BusinessScope
        return BusinessScope(day,complete).cutoff_at
    date.fromisoformat(day); t = datetime.strptime(clock, '%H:%M')
    return datetime.fromisoformat(day).replace(hour=t.hour,minute=t.minute,tzinfo=engine.TZ).isoformat()


def detail(c, vid, access, main):
    row = c.execute("SELECT v.*,p.day,p.batch_id FROM plan_version v JOIN analysis_plan p ON p.id=v.plan_id WHERE v.id=? AND p.site_id='public-data-plant'",(vid,)).fetchone()
    if not row: raise ValueError('所选方案不存在')
    owned_batch(c,row['batch_id'])
    version=dict(row); candidates=[]
    def actor_name(actor):
        if actor.startswith('local:'):
            who=main.db.execute('SELECT display_name FROM auth_account WHERE user_id=?',(actor[6:],)).fetchone()
            if who:return who[0]
        return '历史记录操作人（身份待核）'
    history=[]
    for action in c.execute('SELECT h.*,v.version,p.version AS parent_version FROM human_action h JOIN plan_version v ON v.id=h.version_id LEFT JOIN plan_version p ON p.id=h.parent_version_id WHERE v.plan_id=? ORDER BY h.created_at',(version['plan_id'],)):
        history.append(dict(action={'revise':'人工另存','confirm':'确认归档','review_confirm':'确认复盘意见'}[action['action']],version=action['version'],parent_version=action['parent_version'],actor_name=actor_name(action['actor']),reason=action['reason'],created_at=action['created_at']))
    for candidate in c.execute('SELECT * FROM plan_candidate WHERE version_id=?',(vid,)):
        v=dict(candidate)
        v['advice']=[dict(r) for r in c.execute('SELECT a.*,r.task_id,r.id AS run_id,p.slot,p.target_start,p.prediction,t.name,t.unit FROM interval_advice a JOIN forecast_point p ON p.id=a.point_id JOIN forecast_run r ON r.id=p.run_id JOIN forecast_task t ON t.id=r.task_id WHERE a.candidate_id=? ORDER BY t.id,p.slot',(v['id'],))]
        for p in v['advice']:p['delta']=p['reference_value']-p['prediction'] if p['reference_value'] is not None else None
        from .forecast_diagnostics import price_comparison
        v['price_comparison']=price_comparison(v['advice'],version['logical_cutoff'])
        v['adopted_price_comparison']=price_comparison(v['advice'],version['logical_cutoff'],True)
        candidates.append(v)
    evidence=[]
    for r in c.execute('SELECT * FROM plan_evidence WHERE version_id=?',(vid,)):
        item=dict(r)
        if r['clause_id']:
            cr=c.execute('SELECT legacy_id FROM document_clause WHERE id=?',(r['clause_id'],)).fetchone()
            clause=get_clause(main,cr[0],access,require_published=False)
            item.update(title=clause['document_title'],text=clause['text'],citation=clause['citation'])
        if r['experience_id']:
            case=c.execute('SELECT * FROM experience_case WHERE id=?',(r['experience_id'],)).fetchone()
            item.update(title='已确认历史经验',text=case['text'],case_kind=case['case_kind'])
        if r['fact_id']:
            fact=c.execute('SELECT kind,value_json FROM analysis_fact WHERE id=?',(r['fact_id'],)).fetchone()
            item.update(title='数据分析依据',fact_kind=fact['kind'],facts=json.loads(fact['value_json']))
        evidence.append(item)
    archives=[dict(r) for r in c.execute('SELECT * FROM plan_archive WHERE version_id=?',(vid,))]
    reviews=[]
    for a in archives:
        for r in c.execute('SELECT * FROM review_record WHERE archive_id=? ORDER BY rowid DESC',(a['id'],)):
            v=dict(r);v['result']=json.loads(v.pop('result_json'))
            v['points']=[dict(x) for x in c.execute('''SELECT p.id AS point_id,r.task_id,p.slot,p.target_start,
                t.unit,p.prediction,coalesce(i.reference_value,p.prediction) AS reference_value,
                o.actual,p.prediction-o.actual AS model_error,
                coalesce(i.reference_value,p.prediction)-o.actual AS reference_error
                FROM review_match m JOIN observation_point o ON o.match_id=m.match_id
                JOIN forecast_point p ON p.id=o.point_id JOIN forecast_run r ON r.id=p.run_id
                JOIN forecast_task t ON t.id=r.task_id JOIN interval_advice i ON i.point_id=p.id
                WHERE m.review_id=? AND i.candidate_id=? ORDER BY r.task_id,p.slot''',(r['id'],a['candidate_id']))]
            for point in v['points']:
                point['modified']=point['reference_value']!=point['prediction']
                point['absolute_error_change']=abs(point['reference_error'])-abs(point['model_error']) if point['actual'] is not None else None
                revision=c.execute('SELECT r.status,p.prediction FROM revision_point r JOIN forecast_point p ON p.id=r.baseline_point_id WHERE r.point_id=?',(point['point_id'],)).fetchone()
                if revision:point.update(revision_status=revision['status'],baseline_prediction=revision['prediction'])
            from .forecast_diagnostics import revision_evaluation
            v['evaluations']={task:revision_evaluation([p for p in v['points'] if p['task_id']==task]) for task in v['result']['tasks'] if 'intraday' in task}
            v['cases']=[dict(x) for x in c.execute('SELECT e.id,e.case_kind,e.text,e.known_at,e.conditions_json,h.actor FROM experience_case e JOIN human_action h ON h.id=e.confirmation_id WHERE e.review_id=?',(r['id'],))]
            for case in v['cases']:
                case['actor_name']=actor_name(case.pop('actor'));case['conditions']=json.loads(case.pop('conditions_json')).get('user_conditions','本来源、任务与固定归档窗口，按共同样本核对')
            v['pairing']=[dict(x) for x in c.execute('SELECT t.name AS task_name,t.unit,b.created_at,COUNT(o.id) AS total,SUM(o.actual IS NOT NULL) AS paired FROM review_match m JOIN observation_batch b ON b.id=m.match_id JOIN forecast_run f ON f.id=b.run_id JOIN forecast_task t ON t.id=f.task_id JOIN observation_point o ON o.match_id=b.id WHERE m.review_id=? GROUP BY b.id',(r['id'],))]
            reviews.append(v)
    agent=c.execute('SELECT mode,result_json FROM agent_execution WHERE id=?',(version['agent_id'],)).fetchone()
    generated=json.loads(agent['result_json']) if agent else {}
    generated_ids={a['point_id'] for a in generated.get('advice',[])}
    for candidate in candidates:
        for item in candidate['advice']:
            item['reason_origin']='assistant_draft' if item['point_id'] in generated_ids else 'deterministic_tool'
            item['support_kind']='selected_support' if item['point_id'] in generated_ids and generated.get('protocol')=='evidence_selection_v1' else 'context_only' if item['point_id'] in generated_ids else 'tool_evidence'
    versions=[dict(r) for r in c.execute('SELECT id,version,logical_cutoff,summary,created_at FROM plan_version WHERE plan_id=? ORDER BY version DESC',(version['plan_id'],))]
    retrievals=[dict(r) for r in c.execute('SELECT r.disposition,r.reason,e.text,e.case_kind FROM experience_retrieval r JOIN experience_case e ON e.id=r.case_id WHERE r.version_id=?',(vid,))]
    business_evidence=[];saved_scope=None
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='workflow_scope'").fetchone():
        from .foundation_evidence import evidence_rows
        def clause_reader(cid):
            local=c.execute('SELECT legacy_id FROM document_clause WHERE id=?',(cid,)).fetchone()
            if not local:raise ValueError('原文条款不存在')
            return get_clause(main,local[0],access,require_published=False)
        business_evidence=evidence_rows(c,vid,clause_reader)
        scope_row=c.execute('SELECT s.* FROM plan_scope p JOIN workflow_scope s ON s.id=p.scope_id WHERE p.version_id=?',(vid,)).fetchone()
        saved_scope=dict(scope_row) if scope_row else None
        if saved_scope:
            from .foundation_scope import source_name
            saved_scope['source_name']=source_name(c,saved_scope['batch_id'])
        for candidate in candidates:
            for item in candidate['advice']:
                item['evidence_ids']=[r[0] for r in c.execute('SELECT evidence_id FROM advice_evidence WHERE advice_id=?',(item['id'],))]
    from .foundation_evidence import selected_summary
    selected_claims=selected_summary(c,vid,generated) if generated.get('protocol')=='evidence_selection_v1' else []
    return dict(version=version,history=history,candidates=candidates,evidence=evidence,business_evidence=business_evidence,scope=saved_scope,archives=archives,reviews=reviews,versions=versions,experience_retrievals=retrievals,notice=NOTICE,
                agent=dict(mode=agent['mode'],status=generated['status'],protocol=generated.get('protocol'),selected_claims=selected_claims,selected_advice_count=len(generated_ids)) if agent else None)


def background(c,bid,day,end,knowledge_cutoff=None,task_ids=None):
    observed=(datetime.fromisoformat(end)-engine.timedelta(hours=1)).isoformat()
    context_day=day
    if knowledge_cutoff:
        latest=c.execute('SELECT max(trading_date) FROM standard_interval WHERE batch_id=? AND trading_date<=? AND end_at<=?',(bid,day,observed)).fetchone()[0]
        context_day=latest or day
    supply=[]
    pairs=[('直调负荷','load'),('联络线','import'),('风电','wind'),('核电','nuclear'),('自备机组','self'),('地方电厂','local')]
    for label,key in pairs:
        r=c.execute(f'SELECT count(b.{key}_actual) AS n,count(CASE WHEN b.{key}_actual IS NOT NULL AND b.{key}_source_forecast IS NOT NULL THEN 1 END) AS paired_n,avg(b.{key}_actual) AS actual_mean,avg(abs(b.{key}_actual-b.{key}_source_forecast)) AS source_mae FROM supply_standard b JOIN standard_interval s ON s.id=b.interval_id WHERE s.batch_id=? AND s.trading_date=? AND s.end_at<=?',(bid,context_day,observed)).fetchone()
        supply.append(dict(name=label,**dict(r)))
    pump=c.execute('SELECT count(b.pump_actual) AS n,avg(b.pump_actual) AS actual_mean FROM supply_standard b JOIN standard_interval s ON s.id=b.interval_id WHERE s.batch_id=? AND s.trading_date=? AND s.end_at<=?',(bid,context_day,observed)).fetchone()
    supply.append(dict(name='抽蓄',source_mae=None,**dict(pump)))
    cal=c.execute('SELECT holiday,weekend FROM standard_interval WHERE batch_id=? AND trading_date=? LIMIT 1',(bid,day)).fetchone()
    history=c.execute('SELECT count(DISTINCT s.trading_date) AS days,avg(p.rt_price) AS mean_price,avg(p.pv_actual) AS mean_pv FROM standard_interval s JOIN plant_market p ON p.interval_id=s.id WHERE s.batch_id=? AND s.trading_date<? AND s.trading_date>=? AND s.holiday IS ? AND s.weekend IS ? AND s.end_at<=?', (bid,day,(date.fromisoformat(day)-engine.timedelta(days=28)).isoformat(),cal['holiday'],cal['weekend'],observed)).fetchone()
    from .foundation_cases import candidates
    experiences=candidates(c,bid,'public-data-plant',day,knowledge_cutoff or engine.now(),task_ids)
    return dict(observed_until=observed,observed_date=context_day,window_start=context_day+'T00:00:00+08:00',supply=supply,calendar=dict(history),historical_experiences=experiences,notice='均值及源预测误差仅描述已知背景；单位和物理边界待核的组不合计，不当作模型新增输入、重要性或已确认根因。历史意见用于复核参考，不作为训练标签或已证实的因果。')


@router.get('/catalog')
def source_catalog(request:Request):
    identity(request)
    with closing(connect()) as c:
        versions=[]
        for row in c.execute("SELECT b.* FROM processing_batch b JOIN simulation_source s ON s.source_version_id=b.source_version_id WHERE s.site_id='public-data-plant' AND s.protocol='existing_public21' ORDER BY b.rowid"):
            dates=[r[0] for r in c.execute('SELECT DISTINCT trading_date FROM standard_interval WHERE batch_id=? ORDER BY trading_date',(row['id'],))]
            versions.append(dict(id=row['id'],name='数据第'+str(len(versions)+1)+'版',dates=dates,created_at=row['created_at']))
        dates=sorted({day for version in versions for day in version['dates']})
        return dict(versions=versions,dates=dates,default_date=dates[-1] if dates else None,default_batch_id=versions[-1]['id'] if versions else None)


@router.get('/legacy-records')
def legacy_records(request:Request,day:str,task_id:str,model_id:str|None=None,record_id:str|None=None,main:Store=Depends(store_dep)):
    identity(request);date.fromisoformat(day)
    from . import learning as ml,task_catalog
    spec=task_catalog.spec(task_id)
    with closing(connect()) as c:
        hashes={r[0] for r in c.execute("SELECT v.content_sha256 FROM source_version v JOIN simulation_source s ON s.source_version_id=v.source_version_id WHERE s.site_id='public-data-plant'")}
        candidates=[obj for obj in ml.objects(main,'prediction',10000) if obj['source_hash'] in hashes and obj['payload']['task']==task_id and obj['payload']['date']==day]
        if record_id and not any(obj['id']==record_id for obj in candidates):raise ValueError('保存预测不属于所选来源、任务或日期')
        if model_id:candidates=[obj for obj in candidates if obj['payload']['model_id']==model_id]
        selected=next((obj for obj in candidates if obj['id']==record_id),None) if record_id else next(iter(candidates),None)
        models={obj['payload']['model_id']:ml.get_object(main,obj['payload']['model_id'],'model') for obj in ml.objects(main,'prediction',10000) if obj['source_hash'] in hashes and obj['payload']['task']==task_id and obj['payload']['date']==day}
        points=[]
        if selected:
            d=datetime.fromisoformat(day).replace(tzinfo=engine.TZ)
            for p in selected['payload']['points']:
                start=d+engine.timedelta(minutes=(p['slot']//4*4 if spec['hourly'] else p['slot'])*15)
                points.append(dict(slot=p['slot'],start=start.isoformat(),predicted=p['predicted'],actual=p.get('actual')))
        return dict(source=dict(unit=spec['display_unit']),models=[dict(id=mid,name=m['display_name'],created_at=m['created_at']) for mid,m in models.items()],records=[dict(id=obj['id'],name=obj['display_name']+(' · 验证记录' if obj['payload'].get('validation_only') else ''),created_at=obj['created_at']) for obj in candidates],record_id=selected['id'] if selected else None,points=points,readonly=True,notice='原保存预测及其原观测值；不随当前文件修订，不新运行模型或计算金额。')


@router.get('/context')
def context(request: Request, day: str, until: str='12:00', view_mode: Literal['as_of','historical']='as_of',plan_version_id:str|None=None,candidate_id:str|None=None,cutoff_at:str|None=None,knowledge_mode:Literal['as_known','retrospective_learning']='as_known',task_id:str|None=None,baseline_id:str|None=None,batch_id:str|None=None):
    _,access=identity(request); end=cutoff(day,until,cutoff_at)
    capabilities=dict(edit='editor' in access.roles,confirm='editor' in access.roles and 'reviewer' in access.roles)
    with closing(connect()) as c:
        bid=owned_batch(c,batch_id,day)
        if plan_version_id:
            saved=c.execute("SELECT p.batch_id FROM plan_version v JOIN analysis_plan p ON p.id=v.plan_id WHERE v.id=? AND p.site_id='public-data-plant'",(plan_version_id,)).fetchone()
            if not saved:raise ValueError('所选方案不存在')
            saved_bid=owned_batch(c,saved['batch_id'])
            if batch_id is not None and bid!=saved_bid:raise ValueError('当前数据版本与保存方案不一致，请恢复原方案的数据版本')
            bid=saved_bid
        if cutoff_at:
            from .foundation_scope import BusinessScope
            from .foundation_scoped_views import context as scoped_context
            from .forecast_diagnostics import context_diagnostics
            return dict(capabilities=capabilities,notice=NOTICE,source_mode='public_reference',scenario_mode='public_dataset_plant_simulation',**context_diagnostics(scoped_context(c,bid,BusinessScope(day,cutoff_at,knowledge_mode),view_mode,plan_version_id,candidate_id,task_id,baseline_id)))
        if not c.execute('SELECT 1 FROM standard_interval WHERE batch_id=? AND trading_date=?',(bid,day)).fetchone():raise ValueError('所选日期不在已有数据范围内')
        from .simulation_views import context as business_context
        return dict(capabilities=capabilities,day=day,until=until,notice=NOTICE,source_mode='public_reference',scenario_mode='public_dataset_plant_simulation',**business_context(c,bid,day,end,view_mode,plan_version_id,candidate_id))


@router.get('/point')
def point(request: Request, day: str, task_id: str, slot: int, until: str='12:00',view_mode: Literal['as_of','historical']='as_of',run_id:str|None=None,cutoff_at:str|None=None,batch_id:str|None=None):
    identity(request)
    from .simulation_views import point as point_view
    with closing(connect()) as c:
        bid=owned_batch(c,batch_id,day)
        if run_id:
            saved=c.execute("SELECT batch_id FROM forecast_run WHERE id=? AND site_id='public-data-plant'",(run_id,)).fetchone()
            if not saved:raise ValueError('所选预测执行不存在')
            saved_bid=owned_batch(c,saved['batch_id'])
            if batch_id is not None and bid!=saved_bid:raise ValueError('当前数据版本与保存预测不一致，请恢复原预测的数据版本')
            bid=saved_bid
        if cutoff_at and not run_id:
            from .foundation_scope import BusinessScope
            from .foundation_scoped_views import context as scoped_context
            current=scoped_context(c,bid,BusinessScope(day,cutoff_at),view_mode,task_id=task_id)
            run_id=next((t['run_id'] for t in current['tasks'] if t['id']==task_id),None)
            if not run_id:raise ValueError('此范围尚无可用预测或已执行修订')
        result=point_view(c,bid,day,cutoff(day,until,cutoff_at),task_id,slot,view_mode,run_id)
        if cutoff_at:
            rev=c.execute('SELECT r.*,p.prediction AS baseline_prediction FROM revision_point r JOIN forecast_point p ON p.id=r.baseline_point_id WHERE r.point_id=?',(result['point']['id'],)).fetchone()
            result['revision']=dict(rev) if rev else None
            if rev and rev['status']!='revised':
                baseline=c.execute('SELECT p.*,r.task_id FROM forecast_point p JOIN forecast_run r ON r.id=p.run_id WHERE p.id=?',(rev['baseline_point_id'],)).fetchone()
                original=point_view(c,bid,day,cutoff(day,until,cutoff_at),baseline['task_id'],baseline['slot'],view_mode,baseline['run_id'])
                result['inputs']=dict(original['inputs'],origin='day_ahead_baseline',input_run_id=baseline['run_id'],input_point_id=baseline['id'],logical_cutoff=baseline['logical_cutoff'])
                result['input_model_name']=original['model_name']
            else:result['inputs'].update(origin='selected_model',input_run_id=result['point']['run_id'],input_point_id=result['point']['id'],logical_cutoff=result['point']['logical_cutoff'])
            result.setdefault('input_model_name',result['model_name'])
        return result


@router.get('/source')
def source(request: Request,day:str,until:str='12:00',view_mode:Literal['as_of','historical']='as_of',cutoff_at:str|None=None,batch_id:str|None=None):
    identity(request)
    from .simulation_views import source_view
    with closing(connect()) as c:return source_view(c,owned_batch(c,batch_id,day),day,cutoff(day,until,cutoff_at),view_mode)


@router.get('/historical-backcasts')
def historical_backcasts(request:Request,day:str,batch_id:str|None=None):
    identity(request);date.fromisoformat(day)
    from .historical_backcasts import view
    with closing(connect()) as c:return view(c,owned_batch(c,batch_id,day),day)


@router.get('/calendar')
def calendar(request:Request,day:str,task_id:str,month:str,until:str='12:00',view_mode:Literal['as_of','historical']='as_of',cutoff_at:str|None=None,batch_id:str|None=None,baseline_id:str|None=None):
    identity(request)
    from .simulation_views import history_calendar
    with closing(connect()) as c:return history_calendar(c,owned_batch(c,batch_id,day),task_id,cutoff(day,until,cutoff_at),view_mode,month,day,bool(cutoff_at),baseline_id)


@router.get('/plans/{vid}')
def plan(vid: str, request: Request, main: Store=Depends(store_dep)):
    _,access=identity(request)
    with closing(connect()) as c:return detail(c,vid,access,main)


@router.get('/plans/{vid}/evidence/{eid}/components')
def evidence_components(vid:str,eid:str,request:Request,main:Store=Depends(store_dep)):
    _,access=identity(request)
    from .foundation_evidence import components
    with closing(connect()) as c:
        detail(c,vid,access,main)
        return components(c,vid,eid)


@router.get('/input-lineage')
def input_lineage(request:Request,day:str,task_id:str,slot:int,run_id:str,position:int,cutoff_at:str):
    identity(request)
    from .foundation_lineage import rows
    from .simulation_views import point as point_view
    with closing(connect()) as c:
        value=point_view(c,batch(c),day,cutoff(day,'12:00',cutoff_at),task_id,slot,'as_of',run_id)
        rev=c.execute('SELECT r.*,p.run_id AS baseline_run_id FROM revision_point r JOIN forecast_point p ON p.id=r.baseline_point_id WHERE r.point_id=?',(value['point']['id'],)).fetchone()
        point_id=value['point']['id']
        if rev and rev['status']!='revised':run_id=rev['baseline_run_id'];point_id=rev['baseline_point_id']
        return rows(c,run_id,point_id,position,value['observed_until'])


@router.get('/tasks')
def task_status(request:Request,day:str,cutoff_at:str,batch_id:str|None=None,knowledge_mode:Literal['as_known','retrospective_learning']='as_known'):
    identity(request)
    from . import foundation_scope,foundation_scheduler
    from .automatic_prediction import enabled
    with closing(connect()) as c:
        bid=owned_batch(c,batch_id,day);scope=foundation_scope.BusinessScope(day,cutoff_at,knowledge_mode)
        saved=foundation_scope.existing(c,bid,scope)
        result=foundation_scheduler.status(c,saved['id'] if saved else '__uncreated__')
        result['enabled']=enabled()
        return result


class Command(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action: Literal['predict','plan','revise','archive','review','confirm_review','configure_automatic','retry_task']
    day: str
    until: str='12:00'
    version_id: str|None=None
    candidate_id: str|None=None
    archive_id: str|None=None
    review_id: str|None=None
    reason: str=Field(min_length=1,max_length=4000)
    changes: list[dict]=Field(default_factory=list,max_length=360)
    text: str=Field(default='',max_length=4000)
    case_conditions: str=Field(default='',max_length=4000)
    case_kind: Literal['supported','counterexample','uncertain']='uncertain'
    key: str=Field(min_length=8,max_length=100)
    cutoff_at: str|None=None
    knowledge_mode: Literal['as_known','retrospective_learning']='as_known'
    baseline_ids: dict[str,str]=Field(default_factory=dict,max_length=2)
    batch_id: str|None=None
    task_id: str|None=None
    task_ids: list[str]=Field(default_factory=list,max_length=6)
    automatic_enabled: bool=True
    follow_latest: bool=False


@router.post('/commands')
def command(b: Command, request: Request, main: Store=Depends(store_dep)):
    from urllib.parse import urlsplit
    if request.headers.get('origin') and urlsplit(request.headers['origin']).netloc!=request.headers.get('host'):raise HTTPException(403,'请从本站操作')
    user,access=identity(request,True); actor='local:'+user['user_id']
    if b.action in {'archive','confirm_review'}:require_role(access,'reviewer')
    if not b.reason.strip():raise ValueError('请填写本次操作依据')
    if b.cutoff_at:
        from .foundation_commands import run_command
        return run_command(b,user,access,main)
    if b.case_conditions:raise ValueError('经验条件补充需要完整信息截止')
    if b.action in {'configure_automatic','retry_task'}:raise ValueError('此操作需要完整信息截止日期时间')
    end=cutoff(b.day,b.until); signature=engine.digest(b.model_dump(exclude={'key','cutoff_at','knowledge_mode','baseline_ids','batch_id','task_id','task_ids','case_conditions','automatic_enabled','follow_latest'}))
    c=connect(True)
    try:
        c.execute('BEGIN IMMEDIATE')
        script=(engine.BASE/'003_product_api.sql').read_text(encoding='utf-8');checksum=hashlib.sha256(script.encode()).hexdigest()
        migration=c.execute('SELECT checksum FROM foundation_migration WHERE version=3').fetchone()
        if migration and migration[0]!=checksum:raise ValueError('业务操作结构校验不一致')
        if not migration:
            statement=''
            for line in script.splitlines(True):
                statement+=line
                if sqlite3.complete_statement(statement):c.execute(statement);statement=''
            c.execute('INSERT INTO foundation_migration VALUES(?,?,?)',(3,checksum,engine.now()))
        previous=c.execute('SELECT * FROM product_command WHERE request_key=?',(b.key,)).fetchone()
        if previous:
            if previous['principal']!=actor or previous['request_hash']!=signature:raise ValueError('该操作标记已被其他请求使用，请重新执行')
            result=json.loads(previous['result_json'])
            if result.get('version_id'):detail(c,result['version_id'],access,main)
            return result
        bid=batch(c)
        if not c.execute('SELECT 1 FROM standard_interval WHERE batch_id=? AND trading_date=?',(bid,b.day)).fetchone():raise ValueError('当前来源不存在所选日期')
        if b.action in {'revise','archive'}:
            saved=detail(c,b.version_id,access,main)
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='plan_scope'").fetchone() and c.execute('SELECT 1 FROM plan_scope WHERE version_id=?',(b.version_id,)).fetchone():raise ValueError('该方案记录了完整信息截止，请提供截止日期与时间后操作')
            if saved['version']['day']!=b.day:raise ValueError('方案日期与当前日期不一致')
            if saved['version']['logical_cutoff'][11:16]!=b.until:raise ValueError('当前截止与保存方案不一致，请恢复方案截止后操作')
        if b.action=='predict':result=dict(runs=engine.run_predictions(c,bid,b.day))
        elif b.action=='plan':
            policy=search(main,'光伏预测 电价 信息披露',access,region='全国',business_date=b.day,knowledge_at=engine.now(),environment='research',limit=4)
            clauses=[]
            for hit in policy['hits']:
                local=c.execute('SELECT id FROM document_clause WHERE legacy_id=?',(hit['id'],)).fetchone()
                if local:clauses.append(dict(id=local[0],title=hit['document_title'],text=hit['text'],role='background_only_scope_not_executable'))
            result=engine.create_plan(c,bid,b.day,end,clauses=clauses,facts=background(c,bid,b.day,end))
        elif b.action=='revise':
            if not b.changes:raise ValueError('请至少修改一个时段并填写修改依据')
            result=engine.revise(c,b.version_id,actor,b.reason,b.changes)
        elif b.action=='archive':result=dict(archive_id=engine.archive(c,b.version_id,b.candidate_id,actor,b.reason),version_id=b.version_id)
        else:
            aid=b.archive_id
            if b.action=='confirm_review':
                r=c.execute('SELECT archive_id FROM review_record WHERE id=?',(b.review_id,)).fetchone()
                if not r:raise ValueError('所选复盘不存在')
                aid=r[0]
            a=c.execute('SELECT a.version_id,p.day FROM plan_archive a JOIN plan_version v ON v.id=a.version_id JOIN analysis_plan p ON p.id=v.plan_id WHERE a.id=?',(aid,)).fetchone()
            if not a or a['day']!=b.day:raise ValueError('归档记录与当前日期不一致')
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='plan_scope'").fetchone() and c.execute('SELECT 1 FROM plan_scope WHERE version_id=?',(a['version_id'],)).fetchone():raise ValueError('该归档记录了完整信息截止，请提供截止日期与时间后操作')
            detail(c,a['version_id'],access,main)
            if b.action=='review':result=dict(review_id=engine.review(c,aid),version_id=a['version_id'])
            else:result=dict(case_id=engine.confirm_review(c,b.review_id,actor,b.reason,b.case_kind,b.text),version_id=a['version_id'])
        c.execute('INSERT INTO product_command VALUES(?,?,?,?,?)',(b.key,actor,signature,engine.enc(result),engine.now()))
        sqlite3.Connection.commit(c)
        return result
    except (AssertionError,sqlite3.IntegrityError):
        c.rollback();raise ValueError('对象版本、时段、修改值或状态不符合操作条件，请核对后重试。') from None
    except BaseException:
        c.rollback();raise
    finally:c.close()
