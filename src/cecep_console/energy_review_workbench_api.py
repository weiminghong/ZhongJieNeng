"""Source-scoped authenticated business record and report-experience routes."""
from fastapi import Request, Query


def attach(app,path,scoped_access,actor,Command):
    @app.get('/api/v1/energy/evaluation-policy')
    def evaluation_policy(request:Request,source_id:str):
        a=scoped_access(request,source_id)
        from .energy_evaluation_policy import current
        from .energy_store import opened
        with opened(path) as c:return {'policy':current(c,source_id),'can_write':'editor' in a.roles}
    @app.post('/api/v1/energy/evaluation-policy')
    def set_evaluation_policy(b:Command,request:Request,source_id:str):
        a=scoped_access(request,source_id);who=actor(request)
        if who!=a.principal:raise PermissionError('评分协议身份与授权不一致')
        from .energy_evaluation_policy import save
        return save(path,source_id,b.payload,who,b.key)
    from . import energy_business_records as records,energy_report_experiences as experiences
    @app.post('/api/v1/energy/monitor-policy/feedback')
    def monitor_feedback(b:Command,request:Request,source_id:str):
        who=actor(request);a=scoped_access(request,source_id)
        if a.principal!=who:raise PermissionError('监测反馈身份与来源授权不一致')
        if 'reviewer' not in a.roles:raise PermissionError('请由具有复核权限的人员核对监测事件')
        from .energy_monitor_policy import feedback
        return feedback(path,source_id,b.payload,who,b.key)
    @app.get('/api/v1/energy/monitor-policy')
    def monitor_policy(request:Request,source_id:str):
        a=scoped_access(request,source_id)
        from .energy_monitor_policy import view
        from .energy_store import opened
        with opened(path) as c:return {**view(c,source_id),'can_write':'editor' in a.roles,'can_review':'editor' in a.roles and 'reviewer' in a.roles}
    @app.post('/api/v1/energy/monitor-policy')
    def save_monitor(b:Command,request:Request,source_id:str):
        who=actor(request);a=scoped_access(request,source_id)
        if a.principal!=who:raise PermissionError('监测配置身份与来源授权不一致')
        from .energy_monitor_policy import save
        return save(path,source_id,b.payload,who,b.key)
    @app.get('/api/v1/energy/input-contracts')
    def input_contracts(request:Request,source_id:str):
        scoped_access(request,source_id)
        from .energy_input_contracts import view
        from .energy_store import opened
        with opened(path) as c:return view(c,source_id)
    @app.post('/api/v1/energy/input-contracts')
    def input_sample(b:Command,request:Request,source_id:str):
        who=actor(request);a=scoped_access(request,source_id)
        if a.principal!=who:raise PermissionError('资料接入身份与来源授权不一致')
        from .energy_input_contracts import save
        return save(path,source_id,b.payload,who,b.key)
    @app.post('/api/v1/energy/business-records/{rid}/lifecycle')
    def contract_lifecycle(rid:str,b:Command,request:Request,source_id:str):
        who=actor(request);a=scoped_access(request,source_id)
        if a.principal!=who:raise PermissionError('合同状态变更身份与当前授权不一致')
        from .energy_contract_ledger import lifecycle
        return lifecycle(path,source_id,rid,b.payload,who,b.key)
    @app.post('/api/v1/energy/business-records/{rid}/pricing')
    def price_clause(rid:str,b:Command,request:Request,source_id:str):
        who=actor(request);a=scoped_access(request,source_id)
        if a.principal!=who:raise PermissionError('合同计价身份与当前授权不一致')
        from .energy_contract_pricing import save
        return save(path,source_id,rid,b.payload,who,b.key)
    @app.get('/api/v1/energy/business-records')
    def directory(request:Request,source_id:str,day:str,page:int=Query(0,ge=0),kind:str='',q:str=''):
        a=scoped_access(request,source_id);return {**records.listing(path,source_id,day,page,kind,q),'can_write':'editor' in a.roles,'can_review':'editor' in a.roles and 'reviewer' in a.roles}
    @app.get('/api/v1/energy/business-records/{rid}')
    def record(rid:str,request:Request,source_id:str,page:int=Query(0,ge=0)):
        scoped_access(request,source_id);return records.detail(path,source_id,rid,page)
    @app.post('/api/v1/energy/business-records')
    def save_record(b:Command,request:Request):
        who=actor(request);a=scoped_access(request,b.payload.get('source_id'));user=getattr(request.state,'local_user',None)
        if a.principal!=who:raise PermissionError('记录身份与当前授权不一致')
        return records.save(path,b.payload,who,b.key,user.get('display_name') if user else '已登记操作人员')
    @app.post('/api/v1/energy/business-records/{rid}/check')
    def check_record(rid:str,b:Command,request:Request,source_id:str):
        who=actor(request);a=scoped_access(request,source_id);user=getattr(request.state,'local_user',None)
        if a.principal!=who:raise PermissionError('原件核对身份与当前授权不一致')
        from .energy_business_evidence import check
        return check(path,source_id,rid,b.payload,who,b.key,user.get('display_name') if user else '已登记操作人员')
    @app.get('/api/v1/energy/report-experiences')
    def cases(request:Request,source_id:str,page:int=Query(0,ge=0)):
        a=scoped_access(request,source_id);return {**experiences.listing(path,source_id,page),'can_write':'editor' in a.roles,'can_review':'editor' in a.roles and 'reviewer' in a.roles}
    @app.get('/api/v1/energy/report-experiences/{lid}/references')
    def case_references(lid:str,request:Request,source_id:str,page:int=Query(0,ge=0)):
        scoped_access(request,source_id);return experiences.references(path,source_id,lid,page)
    @app.post('/api/v1/energy/report-experiences/{lid}')
    def change_case(lid:str,b:Command,request:Request,source_id:str):
        who=actor(request);a=scoped_access(request,source_id);user=getattr(request.state,'local_user',None)
        if a.principal!=who:raise PermissionError('经验操作身份与当前授权不一致')
        return experiences.change(path,source_id,lid,b.payload,who,b.key,user.get('display_name') if user else '已登记操作人员')
