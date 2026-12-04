"""Authenticated model-service routes; no file paths or deserializers accepted."""
from fastapi import Request, Query, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import auth, energy_model_services as models
from .knowledge_core import Access, access_from_request


class Command(BaseModel):
    model_config=ConfigDict(extra='forbid')
    key:str=Field(min_length=8,max_length=160)
    payload:dict


def attach(app,path,read_access,write_actor):
    prefix='/api/v1/energy/model-services'
    if any(getattr(r,'path','')==prefix for r in app.router.routes):return
    first=len(app.router.routes)
    def access(request,write=False):
        granted=read_access(request)
        a=granted if isinstance(granted,Access) else access_from_request(request)
        if write:
            auth.origin(request);actor=write_actor(request);models._access(a,actor,True);return a,actor
        return models._access(a)
    def invoke(fn,*args,**kwargs):
        try:return fn(*args,**kwargs)
        except ValueError as exc:raise HTTPException(422,str(exc)) from None

    @app.get(prefix)
    def catalog(request:Request,source_id:str,page:int=Query(0,ge=0),query:str=Query('',max_length=120)):
        return invoke(models.catalog,path,source_id,page=page,query=query,access=access(request))

    @app.post(prefix+'/inspect')
    def inspect(b:Command,request:Request):
        auth.origin(request);return invoke(models.inspect,path,b.payload,access(request))

    @app.post(prefix+'/results')
    def results(b:Command,request:Request):
        auth.origin(request);return invoke(models.read_results,path,b.payload,access(request))

    @app.post(prefix+'/inputs')
    def inputs(b:Command,request:Request):
        auth.origin(request);return invoke(models.read_inputs,path,b.payload,access(request))

    @app.post(prefix+'/compare')
    def compare(b:Command,request:Request):
        auth.origin(request);return invoke(models.compare,path,b.payload,access(request))

    @app.post(prefix+'/prepare')
    def prepare(b:Command,request:Request):
        a,actor=access(request,True);return invoke(models.prepare,path,b.payload,actor,b.key,a)

    @app.post(prefix+'/execute')
    def execute(b:Command,request:Request):
        a,actor=access(request,True);return invoke(models.request_execution,path,b.payload,actor,b.key,a)

    @app.get(prefix+'/receipts/{receipt_id}')
    def receipt(receipt_id:str,request:Request):
        a=access(request)
        return invoke(models.get_receipt,path,receipt_id,a.principal,a)

    @app.post(prefix+'/receipts/{receipt_id}/retry')
    def retry(receipt_id:str,b:Command,request:Request):
        a,actor=access(request,True)
        if b.payload:raise HTTPException(422,'恢复沿用原固定委托，不接受更换模型、来源或输入')
        return invoke(models.retry,path,receipt_id,actor,b.key,a)

    @app.get(prefix+'/receipts/{receipt_id}/results')
    def execution_results(receipt_id:str,request:Request,selected_start:str|None=None):
        a=access(request)
        return invoke(models.execution_results,path,receipt_id,a.principal,selected_start=selected_start,access=a)

    added=app.router.routes[first:];del app.router.routes[first:]
    index=next((i for i,r in enumerate(app.router.routes) if ':path}' in getattr(r,'path','')),len(app.router.routes))
    for offset,route in enumerate(added):app.router.routes.insert(index+offset,route)
