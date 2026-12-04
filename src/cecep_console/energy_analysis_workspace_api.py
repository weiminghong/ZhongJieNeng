"""Authenticated advice entry; no free-text prerequisite or model side effects."""
from fastapi import Request
from pydantic import BaseModel,ConfigDict,Field

from .energy_analysis_workspace import open_workspace
from . import auth
from .knowledge_core import Access,access_from_request,require_role


class Command(BaseModel):
    model_config=ConfigDict(extra='forbid')
    key:str=Field(min_length=8,max_length=160)
    payload:dict


def attach(app,path,read_access,write_actor):
    if any(getattr(r,'path','')=='/api/v1/energy/analysis-workspace' for r in app.router.routes):return
    first=len(app.router.routes)

    @app.post('/api/v1/energy/analysis-workspace')
    def advice(command:Command,request:Request):
        auth.origin(request)
        granted=read_access(request)
        access=granted if isinstance(granted,Access) else access_from_request(request)
        try:require_role(access,'editor');can_create=True
        except PermissionError:can_create=False
        who=write_actor(request) if can_create else access.principal
        return open_workspace(path,command.payload,who,command.key,allow_create=can_create)

    added=app.router.routes[first:];del app.router.routes[first:]
    index=next((i for i,r in enumerate(app.router.routes) if ':path}' in getattr(r,'path','')),len(app.router.routes))
    app.router.routes[index:index]=added
