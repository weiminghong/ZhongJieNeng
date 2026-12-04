"""Authenticated opt-in scheduler commands; no browser-controlled tick/clock."""
from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from . import auth, energy_scheduler as scheduler
from .knowledge_core import Access, access_from_request


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: str = Field(min_length=8, max_length=160)
    payload: dict


def attach(app, path, read_access, write_actor):
    prefix = '/api/v1/energy/schedules'
    if any(getattr(r, 'path', '') == prefix for r in app.router.routes): return
    first = len(app.router.routes)

    def access(request, write=False):
        granted = read_access(request)
        current = granted if isinstance(granted, Access) else access_from_request(request)
        if write:
            auth.origin(request)
            actor = write_actor(request)
            try: scheduler._access(actor, current, True)
            except PermissionError: raise HTTPException(403, '当前身份无权修改持续计划') from None
            return actor, current
        return current.principal, current

    def call(fn, *args, **kwargs):
        try: return fn(*args, **kwargs)
        except ValueError as exc: raise HTTPException(422, str(exc)) from None
        except PermissionError: raise HTTPException(403, '当前身份无权操作此持续计划') from None

    @app.get(prefix)
    def listing(request: Request, source_id: str | None = None, page: int = Query(0, ge=0)):
        actor, current = access(request)
        return call(scheduler.listing, path, actor, current, source_id=source_id, page=page)

    @app.post(prefix)
    def create(command: Command, request: Request):
        actor, current = access(request, True)
        return call(scheduler.create, path, command.payload, actor, command.key, current)

    @app.get(prefix+'/{schedule_id}')
    def detail(schedule_id: str, request: Request, page: int = Query(0, ge=0)):
        actor, current = access(request)
        return call(scheduler.detail, path, schedule_id, actor, current, page=page)

    @app.post(prefix+'/{schedule_id}/control')
    def control(schedule_id: str, command: Command, request: Request):
        actor, current = access(request, True)
        return call(scheduler.control, path, schedule_id, command.payload, actor, command.key, current)

    added = app.router.routes[first:]; del app.router.routes[first:]
    index = next((i for i, r in enumerate(app.router.routes) if ':path}' in getattr(r, 'path', '')), len(app.router.routes))
    app.router.routes[index:index] = added
