"""Bounded original uploads and permission-checked knowledge governance routes."""

import base64
import binascii
from dataclasses import replace
from datetime import date
import json
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.concurrency import run_in_threadpool

from . import knowledge_core as core
from .learning_api import store_dep
from .storage import Store, instant

router=APIRouter(prefix="/api/v1/knowledge",tags=["knowledge-governance"])


def access_dep(request: Request):
    return core.access_from_request(request)


def origin_guard(request):
    origin=request.headers.get("origin")
    if origin and urlsplit(origin).netloc!=request.headers.get("host"):
        raise HTTPException(403,"请从本站知识页面操作")


class Upload(BaseModel):
    model_config=ConfigDict(extra="forbid")
    title: str=Field(min_length=1,max_length=300)
    filename: str=Field(min_length=1,max_length=200)
    content_base64: str=Field(min_length=1,max_length=11184812)
    document_id: str|None=Field(default=None,max_length=100)
    parent_version_id: str|None=Field(default=None,max_length=100)
    issuer: str=Field(default="",max_length=300)
    document_number: str=Field(default="",max_length=200)
    source_url: str=Field(default="",max_length=2000)
    published_at: str|None=None
    effective_from: str=""
    effective_to: str|None=None
    region: str=Field(default="待核实",max_length=100)
    market: str=Field(default="待核实",max_length=100)
    scope: str=Field(default="unverified",max_length=150)
    authority: Literal["official","enterprise","confirmed_case","unverified"]="unverified"
    environment: Literal["production","research","synthetic"]="research"
    visibility: Literal["public","internal","restricted"]="internal"
    actor: str=Field(min_length=1,max_length=100)
    reason: str=Field(min_length=1,max_length=4000)
    key: str=Field(min_length=1,max_length=100)

    @field_validator("effective_from","effective_to")
    @classmethod
    def valid_day(cls,value,info):
        return date.fromisoformat(value).isoformat() if value else "" if info.field_name=="effective_from" else None

    @field_validator("published_at")
    @classmethod
    def valid_instant(cls,value):
        return instant(value) if value else None

    @field_validator("source_url")
    @classmethod
    def valid_url(cls,value):
        if value:
            p=urlsplit(value)
            if p.scheme not in ("https","http") or not p.hostname or p.username or p.password:
                raise ValueError("来源链接须为无嵌入凭据的网页地址；仅存引用，不自动抓取")
        return value

    @field_validator("title","actor","reason","key")
    @classmethod
    def not_blank(cls,value):
        if not value.strip():
            raise ValueError("必要信息不能为空白")
        return value.strip()

    @model_validator(mode="after")
    def period(self):
        if self.effective_from and self.effective_to and self.effective_to<self.effective_from:
            raise ValueError("失效日期不得早于生效日期")
        self.region=self.region.strip() or "待核实"
        self.market=self.market.strip() or "待核实"
        self.scope=self.scope.strip() or "unverified"
        return self


class Publication(BaseModel):
    model_config=ConfigDict(extra="forbid")
    version_id: str=Field(min_length=1,max_length=100)
    action: Literal["submit","approve","reject","publish","withdraw"]
    actor: str=Field(min_length=1,max_length=100)
    reason: str=Field(min_length=1,max_length=4000)
    key: str=Field(min_length=1,max_length=100)
    confirmed: bool=False

    @field_validator("actor","reason","key")
    @classmethod
    def not_blank(cls,value):
        if not value.strip():
            raise ValueError("审核信息不能为空白")
        return value.strip()


class IndexCommand(BaseModel):
    model_config=ConfigDict(extra="forbid")
    version_id: str
    actor: str=Field(min_length=1,max_length=100)
    reason: str=Field(min_length=1,max_length=4000)
    key: str=Field(min_length=1,max_length=100)


class StructureCommand(BaseModel):
    model_config=ConfigDict(extra="forbid")
    version_id: str=Field(min_length=1,max_length=100)
    actor: str=Field(min_length=1,max_length=100)
    reason: str=Field(min_length=1,max_length=4000)


class Relation(BaseModel):
    model_config=ConfigDict(extra="forbid")
    source_version_id: str
    target_version_id: str
    evidence_clause_id: str
    relation: Literal["supersedes","revokes","conflicts_with","references"]
    actor: str=Field(min_length=1,max_length=100)
    reason: str=Field(min_length=1,max_length=4000)
    key: str=Field(min_length=1,max_length=100)


@router.get("/catalog")
def catalog(region: str|None=None,market: str|None=None,business_date: str|None=None,knowledge_at: str|None=None,environment: str|None=None,
            access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    return core.catalog(store,access,region=region,market=market,business_date=business_date,knowledge_at=knowledge_at,environment=environment)


@router.post("/documents")
async def upload_document(request: Request,access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    origin_guard(request)
    core.require_role(access,"editor")
    limit=12*1024**2
    length=request.headers.get("content-length")
    if length and (not length.isdecimal() or int(length)>limit):
        raise HTTPException(413,"上传请求超过12MiB，请使用不超过8MiB的原件")
    body=bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body)>limit:
            raise HTTPException(413,"上传请求超过12MiB")
    try:
        b=Upload.model_validate_json(bytes(body))
        raw=base64.b64decode(b.content_base64,validate=True)
    except (ValueError,binascii.Error):
        raise HTTPException(422,"上传JSON或Base64原件无效，请检查必要元数据与文件限制") from None
    metadata=b.model_dump(exclude={"filename","content_base64","document_id","parent_version_id","actor","reason","key"})
    return await run_in_threadpool(core.upload,store,metadata,b.filename,raw,b.actor,b.reason,b.key,access,b.document_id,b.parent_version_id)


@router.get("/documents/{document_id}")
def document(document_id: str,access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    documents=core.catalog(store,access)["documents"]
    result=next((v for v in documents if v["id"]==document_id),None)
    if result is None:
        raise PermissionError("文档不存在或无权读取")
    return dict(document={k:v for k,v in result.items() if k!="versions"},versions=result["versions"],notice=core.NOTICE)


@router.get("/versions/{version_id}")
def version(version_id: str,access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    return core.version_detail(store,version_id,access)


@router.get("/versions/{version_id}/original")
def original(version_id: str,access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    version=core.get_version(store,version_id,access)
    row=store.db.execute("SELECT * FROM knowledge_version WHERE version_id=?",(version_id,)).fetchone()
    return FileResponse(core.original_path(store,dict(row)),media_type=version["media_type"],filename=version["filename"])


@router.get("/versions/{version_id}/structure")
def structure(version_id: str,access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    from .knowledge_structure import project
    return project(store,version_id,access)


@router.post("/structure-commands")
def structure_command(b: StructureCommand,request: Request,access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    origin_guard(request)
    from .knowledge_structure import project
    return project(store,b.version_id,access,persist=True,actor=b.actor,reason=b.reason)


@router.get("/clauses/{clause_id}")
def clause(clause_id: str,access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    return dict(clause=core.get_clause(store,clause_id,access,False),notice=core.NOTICE)


@router.post("/publication-commands")
def publication(b: Publication,request: Request,access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    origin_guard(request)
    return core.publish(store,b.version_id,b.action,b.actor,b.reason,b.key,access,b.confirmed)


@router.post("/index-commands")
def index(b: IndexCommand,request: Request,access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    origin_guard(request)
    result=core.index_version(store,b.version_id,access)
    request_hash=core.digest(b.model_dump())
    prior=store.db.execute("SELECT * FROM knowledge_event WHERE request_key=?",(b.key,)).fetchone()
    if prior and prior["request_hash"]!=request_hash:
        raise ValueError("提交标记已用于另一操作")
    if not prior:
        with store.db:
            store.db.execute("INSERT INTO knowledge_event VALUES(?,?,?,?,?,?,?,?,?,?,?)",("event_"+core.uuid4().hex,b.version_id,"index",result["status"],b.actor,b.reason,access.principal,int(access.verified),core.now(),b.key,request_hash))
    return dict(version_id=b.version_id,semantic=result)


@router.post("/relation-commands")
def relation(b: Relation,request: Request,access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    origin_guard(request)
    oid=core.relate(store,b.source_version_id,b.target_version_id,b.evidence_clause_id,b.relation,b.actor,b.reason,access,key=b.key)
    return dict(id=oid,status="confirmed",notice="关系为人工审核声明；未自动执行撤回或修改旧业务对象。")


@router.get("/search")
def search(q: str=Query(min_length=1,max_length=2000),region: str|None=None,market: str|None=None,business_date: str|None=None,
           knowledge_at: str|None=None,environment: str|None="research",limit: int=Query(default=10,ge=1,le=30),
           access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    return core.search(store,q,access,region=region,market=market,business_date=business_date,knowledge_at=knowledge_at,environment=environment,limit=limit)


@router.get("/graph")
def graph(version_id: str|None=None,object_id: str|None=None,region: str|None=None,market: str|None=None,
          business_date: str|None=None,knowledge_at: str|None=None,environment: str|None=None,access: core.Access=Depends(access_dep),store: Store=Depends(store_dep)):
    if environment:
        access=replace(access,environments=tuple(v for v in access.environments if v==environment))
    return core.graph(store,access,version_id,object_id,region=region,market=market,business_date=business_date,knowledge_at=knowledge_at)
