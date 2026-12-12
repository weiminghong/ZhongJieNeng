"""Authenticated plan-specific business draft and execution associations."""
from fastapi import Request

def attach(app,path,plan_access,actor,Command):
    from . import energy_plan_business as business
    from .energy_store import opened
    @app.get('/api/v1/energy/plans/{pid}/business/optimization')
    def optimization_view(pid:str,request:Request):
        access=plan_access(request,pid)
        from .energy_dispatch_search import view
        with opened(path) as c:return {**view(c,pid),'can_write':'editor' in access.roles}

    @app.post('/api/v1/energy/plans/{pid}/business/optimization')
    def optimization(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if who!=access.principal or 'editor' not in access.roles:raise PermissionError('请由有权编辑方案的人员操作')
        from .energy_dispatch_search import execute
        return execute(path,pid,b.payload,who,b.key)

    @app.get('/api/v1/energy/plans/{pid}/business/rolling')
    def rolling_view(pid:str,request:Request):
        from .energy_rolling_business import view
        access=plan_access(request,pid)
        with opened(path) as c:return {**view(c,pid),'can_write':'editor' in access.roles,'plan_id':pid}

    @app.post('/api/v1/energy/plans/{pid}/business/rolling')
    def rolling_draft(pid:str,b:Command,request:Request):
        from .energy_rolling_business import prepare
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who or 'editor' not in access.roles:raise PermissionError('须由有权编辑该方案的人员另存调整')
        return prepare(path,pid,b.payload,who,b.key)

    @app.post('/api/v1/energy/plans/{pid}/business/performance')
    def settle(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if who!=access.principal or 'reviewer' not in access.roles:raise PermissionError('请由有权复核本方案的人员登记')
        from .energy_performance import save
        user=getattr(request.state,'local_user',None) or {}
        return save(path,pid,b.payload,who,b.key,user.get('display_name') or '复核人员')

    @app.get('/api/v1/energy/plans/{pid}/document')
    def export_plan(pid:str,request:Request,revision:int,checks:int,archived:bool):
        plan_access(request,pid)
        from .energy_office import plan_file
        with opened(path) as c:return plan_file(c,pid,revision,checks,archived)

    @app.post('/api/v1/energy/plans/{pid}/business/execution-lines')
    def execution_lines(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('原件分配身份与授权不一致')
        from .energy_execution_lines import save
        return save(path,pid,b.payload,who,b.key)
    @app.get('/api/v1/energy/plans/{pid}/business/day')
    def day_archive(pid:str,request:Request):
        access=plan_access(request,pid)
        from .energy_operating_day import view
        with opened(path) as c:return {**view(c,pid),'can_write':'editor' in access.roles}
    @app.post('/api/v1/energy/plans/{pid}/business/day')
    def bind_day(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('运行日登记身份与授权不一致')
        from .energy_operating_day import save
        return save(path,pid,b.payload,who,b.key)
    @app.get('/api/v1/energy/plans/{pid}/business/strategies')
    def strategies(pid:str,request:Request):
        access=plan_access(request,pid)
        from .energy_strategy import catalog
        with opened(path) as c:return {**catalog(c,pid),'can_write':'editor' in access.roles}
    @app.post('/api/v1/energy/plans/{pid}/business/strategies')
    def strategy(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('策略身份与授权不一致')
        from .energy_strategy import save
        return save(path,pid,b.payload,who,b.key)
    @app.post('/api/v1/energy/plans/{pid}/business/strategies/evaluate')
    def evaluate_strategy(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('策略评价身份与授权不一致')
        from .energy_strategy import evaluate
        return evaluate(path,pid,b.payload,who,b.key)
    @app.get('/api/v1/energy/plans/{pid}/business/stress')
    def stress_history(pid:str,request:Request):
        access=plan_access(request,pid)
        from .energy_business_stress import history
        with opened(path) as c:return {'items':history(c,pid),'can_write':'editor' in access.roles}
    @app.post('/api/v1/energy/plans/{pid}/business/stress')
    def stress(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('压力情景身份与授权不一致')
        from .energy_business_stress import save
        return save(path,pid,b.payload,who,b.key)
    @app.post('/api/v1/energy/plans/{pid}/business/rules')
    def bind_rules(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('规则绑定身份与授权不一致')
        from .energy_business_rules import save
        return save(path,pid,b.payload,who,b.key)
    @app.post('/api/v1/energy/plans/{pid}/business/quotation')
    def quotation(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('报量报价身份与授权不一致')
        from .energy_quotation import save
        return save(path,pid,b.payload,who,b.key)
    @app.get('/api/v1/energy/plans/{pid}/business/comparisons')
    def comparisons(pid:str,request:Request):
        access=plan_access(request,pid)
        from .energy_business_comparison import view
        with opened(path) as c:return {**view(c,pid),'can_write':'editor' in access.roles}
    @app.post('/api/v1/energy/plans/{pid}/business/comparisons')
    def save_comparison(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('方案比较身份与授权不一致')
        from .energy_business_comparison import save
        return save(path,pid,b.payload,who,b.key)
    @app.get('/api/v1/energy/plans/{pid}/business/profile')
    def profile(pid:str,request:Request):
        access=plan_access(request,pid)
        from .energy_business_profiles import view
        with opened(path) as c:return {**view(c,pid),'can_write':'editor' in access.roles}
    @app.post('/api/v1/energy/plans/{pid}/business/profile')
    def save_profile(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('业务任务身份与授权不一致')
        from .energy_business_profiles import save
        return save(path,pid,b.payload,who,b.key)
    @app.post('/api/v1/energy/plans/{pid}/business/allocations')
    def allocations(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('合同占用身份与授权不一致')
        from .energy_contract_ledger import change
        return change(path,pid,b.payload,who,b.key)
    @app.post('/api/v1/energy/plans/{pid}/business/reconciliation')
    def reconciliation(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('执行对账身份与授权不一致')
        from .energy_execution_reconciliation import execute
        return execute(path,pid,b.payload,who,b.key)
    @app.post('/api/v1/energy/plans/{pid}/business/calculations')
    def calculate(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('核算身份与授权不一致')
        from .energy_business_calculation import execute
        return execute(path,pid,b.payload,who,b.key)
    @app.get('/api/v1/energy/plans/{pid}/business')
    def get(pid:str,request:Request,draft_id:str|None=None):
        access=plan_access(request,pid)
        with opened(path) as c:return {**business.current(c,pid,draft_id),'can_write':'editor' in access.roles,'can_review':'editor' in access.roles and 'reviewer' in access.roles}
    @app.post('/api/v1/energy/plans/{pid}/business')
    def save(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('业务草案身份与授权不一致')
        return business.save(path,pid,b.payload,who,b.key)
    @app.post('/api/v1/energy/plans/{pid}/business/executions')
    def link(pid:str,b:Command,request:Request):
        access=plan_access(request,pid);who=actor(request)
        if access.principal!=who:raise PermissionError('执行关联身份与授权不一致')
        return business.link(path,pid,b.payload,who,b.key)
