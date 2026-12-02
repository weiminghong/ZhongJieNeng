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
    if 'research' not in access.environments or ('*' not in access.scopes and 'market:shandong' not in access.scopes):
        raise PermissionError('当前身份无权使用此公开数据研究范围')
    return user, access


def batch(c):
    r = c.execute('SELECT id FROM processing_batch ORDER BY rowid DESC LIMIT 1').fetchone()
    if not r: raise ValueError('尚无可用标准数据批次')
    return r[0]


def cutoff(day, clock):
    date.fromisoformat(day); t = datetime.strptime(clock, '%H:%M')
    return datetime.fromisoformat(day).replace(hour=t.hour,minute=t.minute,tzinfo=engine.TZ).isoformat()


def detail(c, vid, access, main):
    row = c.execute('SELECT v.*,p.day,p.batch_id FROM plan_version v JOIN analysis_plan p ON p.id=v.plan_id WHERE v.id=?',(vid,)).fetchone()
    if not row: raise ValueError('所选方案不存在')
    version=dict(row); candidates=[]
    for candidate in c.execute('SELECT * FROM plan_candidate WHERE version_id=?',(vid,)):
        v=dict(candidate)
        v['advice']=[dict(r) for r in c.execute('SELECT a.*,r.task_id,r.id AS run_id,p.slot,p.target_start,p.prediction,t.name,t.unit FROM interval_advice a JOIN forecast_point p ON p.id=a.point_id JOIN forecast_run r ON r.id=p.run_id JOIN forecast_task t ON t.id=r.task_id WHERE a.candidate_id=? ORDER BY t.id,p.slot',(v['id'],))]
        for p in v['advice']:p['delta']=p['reference_value']-p['prediction'] if p['reference_value'] is not None else None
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
            v['cases']=[dict(x) for x in c.execute('SELECT id,case_kind,text,known_at FROM experience_case WHERE review_id=?',(r['id'],))];reviews.append(v)
    agent=c.execute('SELECT mode,result_json FROM agent_execution WHERE id=?',(version['agent_id'],)).fetchone()
    versions=[dict(r) for r in c.execute('SELECT id,version,logical_cutoff,summary,created_at FROM plan_version WHERE plan_id=? ORDER BY version DESC',(version['plan_id'],))]
    retrievals=[dict(r) for r in c.execute('SELECT r.disposition,r.reason,e.text,e.case_kind FROM experience_retrieval r JOIN experience_case e ON e.id=r.case_id WHERE r.version_id=?',(vid,))]
    return dict(version=version,candidates=candidates,evidence=evidence,archives=archives,reviews=reviews,versions=versions,experience_retrievals=retrievals,notice=NOTICE,
                agent=dict(mode=agent['mode'],status=json.loads(agent['result_json'])['status']) if agent else None)


def background(c,bid,day,end):
    observed=(datetime.fromisoformat(end)-engine.timedelta(hours=1)).isoformat()
    supply=[]
    pairs=[('直调负荷','load'),('联络线','import'),('风电','wind'),('核电','nuclear'),('自备机组','self'),('地方电厂','local')]
    for label,key in pairs:
        r=c.execute(f'SELECT count(b.{key}_actual) AS n,avg(b.{key}_actual) AS actual_mean,avg(abs(b.{key}_actual-b.{key}_source_forecast)) AS source_mae FROM supply_standard b JOIN standard_interval s ON s.id=b.interval_id WHERE s.batch_id=? AND s.trading_date=? AND s.end_at<=?',(bid,day,observed)).fetchone()
        supply.append(dict(name=label,**dict(r)))
    pump=c.execute('SELECT count(b.pump_actual) AS n,avg(b.pump_actual) AS actual_mean FROM supply_standard b JOIN standard_interval s ON s.id=b.interval_id WHERE s.batch_id=? AND s.trading_date=? AND s.end_at<=?',(bid,day,observed)).fetchone()
    supply.append(dict(name='抽蓄',source_mae=None,**dict(pump)))
    cal=c.execute('SELECT holiday,weekend FROM standard_interval WHERE batch_id=? AND trading_date=? LIMIT 1',(bid,day)).fetchone()
    history=c.execute('SELECT count(DISTINCT s.trading_date) AS days,avg(p.rt_price) AS mean_price,avg(p.pv_actual) AS mean_pv FROM standard_interval s JOIN plant_market p ON p.interval_id=s.id WHERE s.batch_id=? AND s.trading_date<? AND s.trading_date>=? AND s.holiday IS ? AND s.weekend IS ?', (bid,day,(date.fromisoformat(day)-engine.timedelta(days=28)).isoformat(),cal['holiday'],cal['weekend'])).fetchone()
    experiences=[dict(r) for r in c.execute("SELECT e.id,e.case_kind,e.text,e.known_at,p.day FROM experience_case e JOIN review_record r ON r.id=e.review_id JOIN plan_archive a ON a.id=r.archive_id JOIN plan_version v ON v.id=a.version_id JOIN analysis_plan p ON p.id=v.plan_id WHERE p.site_id='public-data-plant' AND p.day<? AND e.known_at<=? ORDER BY e.known_at DESC LIMIT 5",(day,engine.now()))]
    return dict(observed_until=observed,supply=supply,calendar=dict(history),historical_experiences=experiences,notice='均值及源预测误差仅描述已知背景；单位和物理边界待核的组不合计，不当作模型新增输入、重要性或已确认根因。历史意见用于复核参考，不作为训练标签或已证实的因果。')


@router.get('/context')
def context(request: Request, day: str, until: str='12:00', view_mode: Literal['as_of','historical']='as_of',plan_version_id:str|None=None,candidate_id:str|None=None):
    identity(request); end=cutoff(day,until)
    with closing(connect()) as c:
        bid=batch(c)
        if not c.execute('SELECT 1 FROM standard_interval WHERE batch_id=? AND trading_date=?',(bid,day)).fetchone():raise ValueError('所选日期不在已有数据范围内')
        from .simulation_views import context as business_context
        return dict(day=day,until=until,notice=NOTICE,source_mode='public_reference',scenario_mode='public_dataset_plant_simulation',**business_context(c,bid,day,end,view_mode,plan_version_id,candidate_id))


@router.get('/point')
def point(request: Request, day: str, task_id: str, slot: int, until: str='12:00',view_mode: Literal['as_of','historical']='as_of',run_id:str|None=None):
    identity(request)
    from .simulation_views import point as point_view
    with closing(connect()) as c:return point_view(c,batch(c),day,cutoff(day,until),task_id,slot,view_mode,run_id)


@router.get('/source')
def source(request: Request,day:str,until:str='12:00',view_mode:Literal['as_of','historical']='as_of'):
    identity(request)
    from .simulation_views import source_view
    with closing(connect()) as c:return source_view(c,batch(c),day,cutoff(day,until),view_mode)


@router.get('/calendar')
def calendar(request:Request,day:str,task_id:str,month:str,until:str='12:00',view_mode:Literal['as_of','historical']='as_of'):
    identity(request)
    from .simulation_views import history_calendar
    with closing(connect()) as c:return history_calendar(c,batch(c),task_id,cutoff(day,until),view_mode,month)


@router.get('/plans/{vid}')
def plan(vid: str, request: Request, main: Store=Depends(store_dep)):
    _,access=identity(request)
    with closing(connect()) as c:return detail(c,vid,access,main)


class Command(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action: Literal['predict','plan','revise','archive','review','confirm_review']
    day: str
    until: str='12:00'
    version_id: str|None=None
    candidate_id: str|None=None
    archive_id: str|None=None
    review_id: str|None=None
    reason: str=Field(min_length=1,max_length=4000)
    changes: list[dict]=Field(default_factory=list,max_length=360)
    text: str=Field(default='',max_length=4000)
    case_kind: Literal['supported','counterexample','uncertain']='uncertain'
    key: str=Field(min_length=8,max_length=100)


@router.post('/commands')
def command(b: Command, request: Request, main: Store=Depends(store_dep)):
    from urllib.parse import urlsplit
    if request.headers.get('origin') and urlsplit(request.headers['origin']).netloc!=request.headers.get('host'):raise HTTPException(403,'请从本站操作')
    user,access=identity(request,True); actor='local:'+user['user_id']
    if not b.reason.strip():raise ValueError('请填写本次操作依据')
    end=cutoff(b.day,b.until); signature=engine.digest(b.model_dump(exclude={'key'}))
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
