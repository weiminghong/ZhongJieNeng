"""Authenticated routes for plan item checks; identity comes from the server."""
from fastapi import Query, Request


def attach(app, path, plan_access, actor, command_type):
    from .energy_plan_checks import listing, save

    @app.get('/api/v1/energy/plans/{pid}/checks')
    def get_checks(pid: str, request: Request, page: int = Query(0, ge=0)):
        access=plan_access(request, pid)
        return {**listing(path, pid, page),'can_review':'editor' in access.roles and 'reviewer' in access.roles}

    @app.post('/api/v1/energy/plans/{pid}/checks')
    def check_item(pid: str, b: command_type, request: Request):
        who = actor(request)
        plan_access(request, pid)
        local = getattr(request.state, 'local_user', None)
        name = local.get('display_name') if local else '姓名未提供'
        return save(path, pid, b.payload, who, b.key, name)
