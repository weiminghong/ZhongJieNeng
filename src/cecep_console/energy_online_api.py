"""Read current automatic-business receipts, never expose a playback controller."""
from fastapi import Request
from . import energy_online
from .knowledge_core import access_from_request,require_role


def attach(app,path,read_access):
    if any(getattr(r,'path','')=='/api/v1/energy/online-status' for r in app.router.routes):return
    first=len(app.router.routes)

    @app.get('/api/v1/energy/online-status')
    def current(request:Request,source_id:str):
        read_access(request)
        access=access_from_request(request);require_role(access,'reader')
        if 'internal' not in access.visibilities or not ({'*','energy_project',source_id}&set(access.scopes)):
            raise PermissionError('当前身份无权读取此来源的自动业务状态')
        return energy_online.status(path,source_id)

    added=app.router.routes[first:];del app.router.routes[first:]
    i=next((i for i,r in enumerate(app.router.routes) if ':path}' in getattr(r,'path','')),len(app.router.routes))
    app.router.routes[i:i]=added
