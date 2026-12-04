"""Authenticated read-only native-grid preflight. No claims of model capability accepted."""
from fastapi import Request, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from . import auth, energy_native_grid as grid
from .knowledge_core import Access, access_from_request


class Preflight(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    source_id: str = Field(min_length=1, max_length=160)
    day: str = Field(min_length=10, max_length=10)
    timezone: str = Field(min_length=1, max_length=100)
    interval_minutes: int = Field(ge=1, le=1440)
    field: str = Field(min_length=1, max_length=160)
    expected_unit: str = Field(min_length=1, max_length=80)
    spatial_scope: str | None = Field(default=None, max_length=160)
    model_id: str | None = Field(default=None, max_length=160)
    run_id: str | None = Field(default=None, max_length=160)
    bundle_id: str | None = Field(default=None, max_length=160)
    window_start: str | None = Field(default=None, max_length=64)
    window_end: str | None = Field(default=None, max_length=64)
    cutoff: str | None = Field(default=None, max_length=64)


def attach(app, path, read_access, write_actor):
    # write_actor remains deliberately unused: preflight creates no business action.
    prefix='/api/v1/energy/native-grid/preflight'
    if any(getattr(r,'path','')==prefix for r in app.router.routes):return
    first=len(app.router.routes)

    @app.post(prefix)
    def preflight(body:Preflight,request:Request):
        auth.origin(request)
        granted=read_access(request)
        access=granted if isinstance(granted,Access) else access_from_request(request)
        try:return grid.inspect(path,body.model_dump(exclude_none=True),access)
        except PermissionError as exc:raise HTTPException(403,str(exc)) from None
        except ValueError as exc:raise HTTPException(422,str(exc)) from None

    added=app.router.routes[first:];del app.router.routes[first:]
    index=next((i for i,r in enumerate(app.router.routes) if ':path}' in getattr(r,'path','')),len(app.router.routes))
    for offset,route in enumerate(added):app.router.routes.insert(index+offset,route)
