"""Authenticated plan-specific business draft and execution associations."""
from fastapi import Request

def attach(app,path,plan_access,actor,Command):
    from . import energy_plan_business as business
    from .energy_store import opened
    @app.get('/api/v1/energy/plans/{pid}/business')
    def get(pid:str,request:Request):
        access=plan_access(request,pid)
        with opened(path) as c:return {**business.current(c,pid),'can_write':'editor' in access.roles}
    @app.post('/api/v1/energy/plans/{pid}/business')
    def save(pid:str,b:Command,request:Request):
        plan_access(request,pid);return business.save(path,pid,b.payload,actor(request),b.key)
    @app.post('/api/v1/energy/plans/{pid}/business/executions')
    def link(pid:str,b:Command,request:Request):
        plan_access(request,pid);return business.link(path,pid,b.payload,actor(request),b.key)
