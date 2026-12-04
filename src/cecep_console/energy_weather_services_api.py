"""Authenticated weather service routes; no adapter or asset registration."""
from fastapi import Request, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from . import auth, energy_weather_services as weather
from .knowledge_core import Access, access_from_request


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: str = Field(min_length=8,max_length=160)
    payload: dict


def attach(app,path,read_access,write_actor):
    prefix='/api/v1/energy/weather-services'
    if any(getattr(r,'path','')==prefix for r in app.router.routes):return
    first=len(app.router.routes)

    def access(request,write=False):
        try:
            granted=read_access(request)
            a=granted if isinstance(granted,Access) else access_from_request(request)
            if write:
                auth.origin(request);actor=write_actor(request);weather._access(a,actor,True);return a,actor
            return weather._access(a)
        except PermissionError as exc:raise HTTPException(403,str(exc)) from None

    def call(fn,*args):
        try:return fn(*args)
        except PermissionError as exc:raise HTTPException(403,str(exc)) from None
        except (ValueError,TypeError,KeyError) as exc:
            raise HTTPException(422,str(exc) if isinstance(exc,ValueError) else '气象请求格式无效，请核对固定产品与时间范围') from None

    @app.get(prefix)
    def catalog(request:Request,source_id:str):
        return call(weather.catalog,path,source_id,access(request))

    @app.get(prefix+'/receipts/{receipt_id}')
    def receipt(receipt_id:str,request:Request):
        return call(weather.get_receipt,path,receipt_id,access(request))

    @app.post(prefix+'/prepare')
    def prepare(b:Command,request:Request):
        a,actor=access(request,True);return call(weather.prepare,path,b.payload,actor,b.key,a)

    @app.post(prefix+'/execute')
    def execute(b:Command,request:Request):
        a,actor=access(request,True);return call(weather.execute,path,b.payload,actor,b.key,a)

    @app.post(prefix+'/evaluate')
    def evaluate(b:Command,request:Request):
        a,actor=access(request,True);return call(weather.evaluate,path,b.payload,actor,b.key,a)

    added=app.router.routes[first:];del app.router.routes[first:]
    index=next((i for i,r in enumerate(app.router.routes) if ':path}' in getattr(r,'path','')),len(app.router.routes))
    for offset,route in enumerate(added):app.router.routes.insert(index+offset,route)
