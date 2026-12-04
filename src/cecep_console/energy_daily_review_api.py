"""Independent routes for hourly adoption review; attached by the main app."""
from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from . import auth, energy_daily_review as review
from .knowledge_core import Access, access_from_request


class SnapshotPayload(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    source_id: str = Field(min_length=1, max_length=160)
    session_id: str = Field(min_length=1, max_length=160)
    observed_until: str = Field(min_length=20, max_length=64)
    reason: str = Field(min_length=3, max_length=1200)


class SnapshotCommand(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    key: str = Field(min_length=8, max_length=160)
    payload: SnapshotPayload


def attach(app, path, read_access, write_actor):
    prefix = '/api/v1/energy/daily-reviews'
    if any(getattr(route, 'path', '') == prefix for route in app.router.routes):
        return
    first = len(app.router.routes)

    def invoke(fn, *args):
        try:
            return fn(*args)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    def access(request):
        granted = read_access(request)
        return granted if isinstance(granted, Access) else access_from_request(request)

    @app.get(prefix + '/preview')
    def preview(request: Request, source_id: str, session_id: str, observed_until: str):
        return invoke(review.preview, path, source_id, session_id, observed_until, invoke(access, request))

    @app.get(prefix)
    def history(request: Request, source_id: str, session_id: str, page: int = Query(0, ge=0)):
        return invoke(review.listing, path, source_id, session_id, page, invoke(access, request))

    @app.post(prefix)
    def save(request: Request, command: SnapshotCommand):
        auth.origin(request)
        granted = invoke(access, request)
        actor = invoke(write_actor, request)
        return invoke(review.save, path, command.payload.model_dump(), actor, command.key, granted)

    @app.get(prefix + '/{snapshot_id}')
    def snapshot(request: Request, snapshot_id: str, source_id: str, session_id: str):
        return invoke(review.detail, path, snapshot_id, source_id, session_id, invoke(access, request))

    added = app.router.routes[first:]
    del app.router.routes[first:]
    index = next((i for i, route in enumerate(app.router.routes) if ':path}' in getattr(route, 'path', '')), len(app.router.routes))
    for offset, route in enumerate(added):
        app.router.routes.insert(index + offset, route)
