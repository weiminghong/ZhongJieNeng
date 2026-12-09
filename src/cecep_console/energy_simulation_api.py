"""Authenticated in-business session actions; no caller-provided forecasts."""
from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from . import energy_simulation as simulation
from .energy_simulation_views import raw_detail, input_detail
from .energy_store import opened
from .knowledge_core import Access, access_from_request, require_role


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: str = Field(min_length=8, max_length=160)
    payload: dict


def attach(app, path, read_access, write_actor):
    if any(getattr(r,'path','') == '/api/v1/energy/simulations/start' for r in app.router.routes): return
    first = len(app.router.routes)

    def scoped(request, source_id, write=False):
        granted = read_access(request)
        access = granted if isinstance(granted, Access) else access_from_request(request)
        require_role(access, 'editor' if write else 'reader')
        if 'internal' not in access.visibilities or not ({'*','energy_project',source_id} & set(access.scopes)):
            raise PermissionError('当前身份无权访问此来源的仿真业务')
        return access

    def session_access(request, sid, write=False):
        with opened(path) as c: session = simulation.get_session(c, sid)
        return scoped(request, session['source_id'], write)

    @app.get('/api/v1/energy/simulations/current')
    def current(request:Request, source_id:str):
        access = scoped(request, source_id)
        with opened(path) as c:
            session = simulation.latest_session(c, source_id)
            return {'session_id': session['id'] if session else None, 'can_start': 'editor' in access.roles}

    @app.get('/api/v1/energy/sources/{source_id}/auto-plan')
    def auto_plan(source_id: str, request: Request):
        access = scoped(request, source_id)
        from .energy_auto_plan import read
        with opened(path) as c:
            return {**read(c, source_id), 'can_control': 'editor' in access.roles}

    @app.post('/api/v1/energy/sources/{source_id}/auto-plan')
    def set_auto_plan(source_id: str, command: Command, request: Request):
        scoped(request, source_id, True)
        from .energy_auto_plan import update
        return update(path, source_id, command.payload, write_actor(request), command.key)

    @app.post('/api/v1/energy/simulations/start')
    def start(command:Command, request:Request):
        scoped(request, command.payload.get('source_id'), True)
        if 'step_seconds' in command.payload or 'clock_policy' in command.payload:
            raise ValueError('业务仿真固定按北京时间运行，不能改成加速回放')
        body={k:v for k,v in command.payload.items() if k!='confirmed'}
        return simulation.start(path,body,write_actor(request),command.key)

    @app.get('/api/v1/energy/simulations/{sid}/context')
    def context(sid:str, request:Request):
        access = session_access(request, sid)
        with opened(path) as c: result = simulation.current_context(c, sid)
        result['simulation']['can_control'] = 'editor' in access.roles
        return result

    @app.post('/api/v1/energy/simulations/{sid}/control')
    def control(sid:str, command:Command, request:Request):
        session_access(request, sid, True)
        return simulation.control(path, sid, command.payload, write_actor(request), command.key)

    @app.post('/api/v1/energy/simulations/{sid}/retry')
    def retry(sid:str, command:Command, request:Request):
        session_access(request, sid, True)
        return simulation.retry(path, sid, command.payload, write_actor(request), command.key)

    @app.get('/api/v1/energy/simulations/{sid}/raw')
    def raw(sid:str, start:str, request:Request,run_id:str|None=None,target_start:str|None=None,bundle_id:str|None=None):
        session_access(request, sid)
        with opened(path) as c:
            cutoff=None
            if bundle_id:
                from .energy_context import bundle_context
                ctx=bundle_context(c,bundle_id)
                if ctx.get('simulation',{}).get('id')!=sid:raise ValueError('原值与固定轮次不一致')
                cutoff=ctx['cutoff']
            return raw_detail(c,sid,start,cutoff,input_run_id=run_id,target_start=target_start)

    @app.get('/api/v1/energy/simulations/{sid}/inputs')
    def inputs(sid:str, module:str, start:str, request:Request, run_id:str|None=None, index:int|None=None):
        session_access(request, sid)
        with opened(path) as c: return input_detail(c, sid, module, start, run_id, index)

    added = app.router.routes[first:]; del app.router.routes[first:]
    index = next((i for i,r in enumerate(app.router.routes) if ':path}' in getattr(r,'path','')), len(app.router.routes))
    app.router.routes[index:index] = added
