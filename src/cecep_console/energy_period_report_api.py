"""Authenticated period report routes, with a separately versioned additive schema."""
from contextlib import asynccontextmanager
import threading,json
from fastapi import Request,Query
from pydantic import BaseModel,ConfigDict,Field
from . import energy_period_report as reports
from .energy_store import opened,source

class Command(BaseModel):
    model_config=ConfigDict(extra='forbid')
    key:str=Field(min_length=8,max_length=160)
    payload:dict

def attach(app,path,read_access,write_actor,*,start_worker=True):
    if any(getattr(r,'path','')=='/api/v1/energy/period-reports' for r in app.router.routes):return
    previous=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(instance):
        async with previous(instance):
            reports.initialize(path);stop=threading.Event();runner=threading.Thread(target=reports.worker,args=(path,stop),daemon=True,name='energy-period-review')
            if start_worker:runner.start()
            try:yield
            finally:
                stop.set()
                if start_worker:runner.join(timeout=2)
    app.router.lifespan_context=lifespan
    first=len(app.router.routes)
    def access(request,sid,write=False):
        a=read_access(request);reports.authorize(a,sid,write);return a
    def report_access(request,rid,write=False):
        with opened(path) as c:d=reports.detail(c,rid)
        return d,access(request,d['source_id'],write)
    @app.post('/api/v1/energy/period-reports')
    def generate(command:Command,request:Request):
        a=access(request,command.payload.get('source_id'),True)
        return reports.enqueue(path,command.payload,write_actor(request),command.key,a)
    @app.get('/api/v1/energy/period-reports')
    def history(request:Request,source_id:str,page:int=Query(0,ge=0),period:str|None=None,date:str|None=None,mode:str|None=None,observed_until:str|None=None,simulation_id:str|None=None):
        access(request,source_id)
        with opened(path) as c:
            source(c,source_id);where=['r.source_id=?'];values=[source_id]
            if period is not None or date is not None:
                start,end=reports.bounds(period,date);where.extend(['r.period=?','r.period_start=?','r.period_end=?']);values.extend([period,start,end])
            if mode is not None:
                if mode not in ('reconstruction','strict'):raise ValueError('复盘模式不正确')
                where.append('r.mode=?');values.append(mode)
            if observed_until is not None:
                where.append('julianday(r.observed_until)<=julianday(?)');values.append(reports.instant(observed_until))
            order='r.rowid DESC';order_values=[]
            if simulation_id:
                from .energy_simulation import get_session
                if get_session(c,simulation_id)['source_id']!=source_id:raise PermissionError('模拟轮次与所选来源不一致')
                where.append('r.simulation_id=?');values.append(simulation_id)
            condition=' AND '.join(where)
            count=c.execute('SELECT count(*) FROM energy_period_report r WHERE '+condition,values).fetchone()[0]
            rows=c.execute('SELECT r.id,r.period,r.period_start,r.period_end,r.observed_until,r.mode,r.simulation_id,r.revision,r.created_at,a.confirmed_at FROM energy_period_report r LEFT JOIN energy_period_report_archive a ON a.report_id=r.id WHERE '+condition+' ORDER BY '+order+' LIMIT 5 OFFSET ?',values+order_values+[page*5]).fetchall()
            return {'items':[dict(r) for r in rows],'total':count,'page':page,'page_size':5}
    @app.get('/api/v1/energy/period-reports/jobs/{jid}')
    def job(jid:str,request:Request):
        with opened(path) as c:
            row=c.execute('SELECT * FROM energy_period_report_job WHERE id=?',(jid,)).fetchone()
            if not row:raise ValueError('复盘任务不存在')
            a=access(request,row['source_id'])
            if row['actor']!=a.principal:raise PermissionError('只能读取本人发起的复盘任务')
            return {'state':row['state'],'stage':row['stage'],'stages':reports.STAGES,'message':row['error'],'report_id':row['result_id']}
    @app.get('/api/v1/energy/period-reports/{rid}')
    def get_report(rid:str,request:Request):
        d,a=report_access(request,rid)
        with opened(path) as c:
            d['evidence']=reports.report_evidence(c,d)
            from .energy_report_instances import workspace
            d['instance_review']=workspace(c,d)
            from .energy_trade_api import summaries
            linked=summaries(c,rid,a)
            if linked:d['trade']=linked
        def display(principal):
            if principal.startswith('local:'):
                from .storage import Store
                with Store(readonly=True) as shared:
                    row=shared.db.execute('SELECT display_name FROM auth_account WHERE user_id=?',(principal.removeprefix('local:'),)).fetchone()
                    if row:return row['display_name']
            return '已登记操作人员'
        d['operator_name']=display(d.pop('actor'))
        if d['archive']:d['archive']['operator_name']=display(d['archive'].pop('actor'))
        for item in d['lessons']:item['operator_name']=display(item.pop('actor'))
        d['can_confirm']='editor' in a.roles and 'reviewer' in a.roles
        return d
    @app.get('/api/v1/energy/period-reports/{rid}/document')
    def export_report(rid:str,request:Request,workspace_hash:str,archived:bool,full:bool=False):
        _,a=report_access(request,rid)
        from .energy_office import report_file
        with opened(path) as c:return report_file(c,rid,workspace_hash,archived,full,access=a)

    @app.get('/api/v1/energy/period-reports/{rid}/trial')
    def trial_view(rid:str,request:Request):
        report,a=report_access(request,rid)
        from .energy_feedback_trial import view
        with opened(path) as c:return {**view(c,report),'can_decide':all(role in a.roles for role in ('editor','reviewer','publisher'))}

    @app.post('/api/v1/energy/period-reports/{rid}/trial')
    def trial_change(rid:str,command:Command,request:Request):
        report,a=report_access(request,rid,True)
        who=write_actor(request)
        if who!=a.principal or not all(role in a.roles for role in ('editor','reviewer','publisher')):
            raise PermissionError('须由有权审核和发布的人员确认试用')
        from .energy_feedback_trial import decide
        return decide(path,rid,command.payload,who,command.key)

    @app.post('/api/v1/energy/period-reports/{rid}/instances')
    def review_instance(rid:str,command:Command,request:Request):
        d,a=report_access(request,rid,True)
        from .energy_report_instances import mutate
        user=getattr(request.state,'local_user',None)
        return mutate(path,rid,command.payload,write_actor(request),command.key,a,operator_name=user.get('display_name') if user else '已登记操作人员')
    @app.post('/api/v1/energy/period-reports/{rid}/archive')
    def confirm(rid:str,command:Command,request:Request):
        d,a=report_access(request,rid,True)
        return reports.confirm(path,rid,command.payload,write_actor(request),command.key,a)
    @app.post('/api/v1/energy/period-reports/{rid}/lessons')
    def lesson(rid:str,command:Command,request:Request):
        d,a=report_access(request,rid,True)
        user=getattr(request.state,'local_user',None)
        return reports.keep_lesson(path,rid,command.payload,write_actor(request),command.key,a,actor_name=user.get('display_name') if user else '已登记操作人员')
    added=app.router.routes[first:];del app.router.routes[first:]
    i=next((i for i,r in enumerate(app.router.routes) if ':path}' in getattr(r,'path','')),len(app.router.routes));app.router.routes[i:i]=added
