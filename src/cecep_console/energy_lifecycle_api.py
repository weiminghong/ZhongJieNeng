"""Human-confirmed experience and improvement operations, with existing guards."""
from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from . import energy_lifecycle as lifecycle
from .energy_store import opened


class Command(BaseModel):
    model_config=ConfigDict(extra="forbid")
    key:str=Field(min_length=8,max_length=160)
    payload:dict


def attach(app,path,read_access,write_actor):
    def improvement_access(request,source_id):
        access=read_access(request)
        if not isinstance(source_id,str) or not source_id:raise ValueError("请选择明确的改进意见来源")
        if "internal" not in access.visibilities or not ({"*","energy_project",source_id}&set(access.scopes)):raise PermissionError("当前身份无权访问此来源的改进意见")

    @app.get("/api/v1/energy/experiences")
    def experiences(request:Request,source_id:str,page:int=0):
        improvement_access(request,source_id)
        with opened(path) as c:return lifecycle.list_cases(c,source_id,page)

    @app.get("/api/v1/energy/experiences/{oid}")
    def experience(oid:str,request:Request):
        with opened(path) as c:item=lifecycle.case_detail(c,oid)
        improvement_access(request,item["source_id"])
        return item

    @app.post("/api/v1/energy/experiences/{oid}/events")
    def experience_event(oid:str,b:Command,request:Request):
        with opened(path) as c:item=lifecycle.case_detail(c,oid)
        improvement_access(request,item["source_id"])
        return lifecycle.case_event(path,oid,b.payload,write_actor(request),b.key)

    @app.get("/api/v1/energy/improvements")
    def improvements(request:Request,source_id:str,page:int=0,plan_id:str|None=None):
        improvement_access(request,source_id)
        with opened(path) as c:return lifecycle.list_improvements(c,source_id,page,plan_id)

    @app.get("/api/v1/energy/improvements/{oid}")
    def improvement(oid:str,request:Request):
        with opened(path) as c:
            item=lifecycle.improvement_detail(c,oid)
            improvement_access(request,item["source_id"])
            return item

    @app.post("/api/v1/energy/improvements")
    def new_improvement(b:Command,request:Request):
        improvement_access(request,b.payload.get("source_id"))
        return lifecycle.create_improvement(path,b.payload,write_actor(request),b.key)

    @app.post("/api/v1/energy/improvements/{oid}/events")
    def improvement_event(oid:str,b:Command,request:Request):
        with opened(path) as c:item=lifecycle.improvement_detail(c,oid)
        improvement_access(request,item["source_id"])
        return lifecycle.transition(path,oid,b.payload,write_actor(request),b.key)

    @app.post('/api/v1/energy/improvements/{oid}/validations')
    def validate(oid:str,b:Command,request:Request):
        with opened(path) as c:item=lifecycle.improvement_detail(c,oid)
        improvement_access(request,item['source_id'])
        from .energy_improvement_validation import save
        return save(path,oid,b.payload,write_actor(request),b.key)

    @app.post('/api/v1/energy/improvements/{oid}/acceptance')
    def accept_candidate(oid:str,b:Command,request:Request):
        with opened(path) as c:item=lifecycle.improvement_detail(c,oid)
        improvement_access(request,item['source_id'])
        from .energy_candidate_acceptance import save
        return save(path,oid,b.payload,write_actor(request),b.key)

    @app.post('/api/v1/energy/improvements/{oid}/release')
    def release_candidate(oid:str,b:Command,request:Request):
        with opened(path) as c:item=lifecycle.improvement_detail(c,oid)
        improvement_access(request,item['source_id'])
        who=write_actor(request)
        from .knowledge_core import access_from_request,require_role
        require_role(access_from_request(request),'publisher')
        from .energy_change_release import save
        return save(path,oid,b.payload,who,b.key)
