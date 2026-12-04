"""Authenticated read-only factor evidence; request paths and code are forbidden."""
from fastapi import HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict
from . import auth, energy_factor_evidence as factors
from .knowledge_core import Access, access_from_request


class Selection(BaseModel):
    model_config=ConfigDict(extra='forbid')
    payload:dict


def attach(app,path,read_access,write_actor):
    prefix='/api/v1/energy/factor-evidence'
    if any(getattr(r,'path','')==prefix for r in app.router.routes):return
    first=len(app.router.routes)

    @app.post(prefix)
    def read(body:Selection,request:Request,page:int=Query(0,ge=0),query:str=Query('',max_length=120),
             method:str='permutation',input_page:int=Query(0,ge=0),input_query:str=Query('',max_length=120),index:int|None=Query(None,ge=0)):
        auth.origin(request)
        granted=read_access(request)
        access=granted if isinstance(granted,Access) else access_from_request(request)
        try:
            return factors.evidence(path,body.payload,page=page,query=query,method=method,
                                    input_page=input_page,input_query=input_query,index=index,access=access)
        except ValueError as exc:raise HTTPException(422,str(exc)) from None
        except PermissionError as exc:raise HTTPException(403,str(exc)) from None

    added=app.router.routes[first:];del app.router.routes[first:]
    before=next((i for i,r in enumerate(app.router.routes) if ':path}' in getattr(r,'path','')),len(app.router.routes))
    for offset,route in enumerate(added):app.router.routes.insert(before+offset,route)
