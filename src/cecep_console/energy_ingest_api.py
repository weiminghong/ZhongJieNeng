"""Authenticated data-version operations with opaque registered asset selection."""
from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from . import auth, energy_ingest as ingest


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=8, max_length=160)
    payload: dict


def attach(app, path, read_access, write_actor):
    if any(getattr(r, "path", "") == "/api/v1/energy/data/assets" for r in app.router.routes): return
    first = len(app.router.routes)
    def call(fn, *args, **kwargs):
        try: return fn(*args, **kwargs)
        except ValueError as exc: raise HTTPException(422, str(exc)) from None
        except PermissionError: raise
        except OSError: raise HTTPException(422, "授权原件暂不可读，未导入新版本；请核对服务器登记资料") from None
    def writer(request):
        read_access(request); auth.origin(request); return write_actor(request)

    @app.get("/api/v1/energy/data/assets")
    def assets(request: Request, source_id: str):
        read_access(request); return call(ingest.assets, path, source_id)

    @app.get("/api/v1/energy/data/inventory")
    def inventory(request: Request, source_id: str, day: str, kind: str = 'raw', page: int = Query(0, ge=0)):
        access = read_access(request)
        if not ({'*', 'energy_project', source_id} & set(access.scopes)):
            raise PermissionError('当前身份无权查看此来源的历史管理记录')
        from .energy_data_management import inventory as read_inventory
        return call(read_inventory, path, source_id, day, kind, page)

    @app.get("/api/v1/energy/data/integration-status")
    def integration_status(request: Request):
        read_access(request)
        from .energy_data_management import integration_status as read_status
        return read_status()

    @app.get("/api/v1/energy/sites")
    def sites(request: Request):
        read_access(request)
        from .energy_site_bindings import directory
        return call(directory,path)

    def site_access(request,source_id):
        from .knowledge_core import Access,access_from_request
        granted=read_access(request);access=granted if isinstance(granted,Access) else access_from_request(request)
        if not ({'*','energy_project',source_id}&set(access.scopes)):raise PermissionError('当前身份无权访问试点数据')
        return access

    @app.get('/api/v1/energy/sites/pilot')
    def pilot_site(request:Request):
        read_access(request)
        from .energy_site_bindings import descriptor
        from .energy_store import opened
        with opened(path) as c:
            c.execute('BEGIN');result=call(descriptor,c);access=site_access(request,result['source_id'])
            return {**result,'can_start':'editor' in access.roles}

    @app.get('/api/v1/energy/sites/{site_id}/context')
    def site_context(site_id:str,request:Request,view:str='current',source_id:str|None=None,day:str|None=None):
        read_access(request)
        from .energy_site_bindings import descriptor,context
        from .energy_store import opened
        with opened(path) as c:
            c.execute('BEGIN');binding=call(descriptor,c);access=site_access(request,binding['source_id'])
            result=call(context,c,site_id,view,source_id,day,binding['read_at'])
            if result.get('simulation'):result['simulation']['can_control']='editor' in access.roles
            return result

    @app.get('/api/v1/energy/sites/{site_id}/display')
    def site_display(site_id:str,request:Request):
        read_access(request)
        from .energy_site_bindings import display
        from .energy_store import opened
        with opened(path) as c:return call(display,c,site_id)

    @app.get("/api/v1/energy/sites/{site_id}/weather")
    def site_weather(site_id: str, request: Request):
        read_access(request)
        from .energy_site_weather import current
        return call(current, site_id,db_path=path)

    @app.post("/api/v1/energy/data/previews")
    def preview(b: Command, request: Request): return call(ingest.preview_asset, path, b.payload, writer(request), b.key)

    @app.post("/api/v1/energy/data/corrections/preview")
    def correction(b: Command, request: Request): return call(ingest.preview_correction, path, b.payload, writer(request), b.key)

    @app.get("/api/v1/energy/data/previews/{oid}")
    def detail(oid: str, request: Request, page: int = Query(0, ge=0), change_page: int = Query(0, ge=0)):
        read_access(request); return call(ingest.get_preview, path, oid, page, change_page)

    @app.post("/api/v1/energy/data/previews/{oid}/confirm")
    def confirm(oid: str, b: Command, request: Request): return call(ingest.confirm, path, oid, b.payload, writer(request), b.key)

    @app.get("/api/v1/energy/data/issues")
    def issues(request: Request, source_id: str, page: int = Query(0, ge=0), preview_id: str | None = None):
        read_access(request); return call(ingest.list_issues, path, source_id, page, preview_id)

    @app.post("/api/v1/energy/data/issues")
    def record(b: Command, request: Request): return call(ingest.record_issue, path, b.payload, writer(request), b.key)

    @app.post("/api/v1/energy/data/issues/{oid}/opinion")
    def opinion(oid: str, b: Command, request: Request): return call(ingest.record_opinion, path, oid, b.payload, writer(request), b.key)

    @app.get("/api/v1/energy/data/versions")
    def versions(request: Request, source_id: str, page: int = Query(0, ge=0)):
        read_access(request); return call(ingest.versions, path, source_id, page)

    @app.get("/api/v1/energy/data/impacts")
    def impacts(request: Request, source_id: str, page: int = Query(0, ge=0), application_id: str | None = None):
        read_access(request); return call(ingest.impacts, path, source_id, page, application_id)

    @app.get("/api/v1/energy/data/tasks")
    def tasks(request: Request, source_id: str, page: int = Query(0, ge=0)):
        read_access(request); return call(ingest.tasks, path, source_id, page)

    @app.get("/api/v1/energy/data/capabilities")
    def capabilities(request: Request, source_id: str):
        read_access(request); return call(ingest.capabilities, path, source_id)

    # Specific endpoints must precede the host's retired-API and SPA fallbacks.
    added = app.router.routes[first:]; del app.router.routes[first:]
    index = next((i for i, r in enumerate(app.router.routes) if ":path}" in getattr(r, "path", "")), len(app.router.routes))
    app.router.routes[index:index] = added
