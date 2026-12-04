"""Authenticated read-only quality navigation adapter; no mutation routes."""
import sqlite3

from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict

from . import auth, energy_quality_navigation as quality
from .knowledge_core import Access, access_from_request


class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    payload: dict


def attach(app, path, read_access, write_actor):
    prefix = '/api/v1/energy/data/quality-navigation'
    if any(getattr(r, 'path', '') == prefix for r in app.router.routes):
        return
    first = len(app.router.routes)

    @app.post(prefix)
    def read(body: Selection, request: Request, page: int = Query(0, ge=0), query: str = Query('', max_length=120),
             field_page: int = Query(0, ge=0), field_query: str = Query('', max_length=120),
             cell_page: int = Query(0, ge=0), cell_query: str = Query('', max_length=120), cell_state: str | None = None,
             registered_page: int = Query(0, ge=0), registered_query: str = Query('', max_length=120),
             evidence_page: int = Query(0, ge=0), evidence_query: str = Query('', max_length=120),
             plan_page: int = Query(0, ge=0), plan_query: str = Query('', max_length=120),
             impact_page: int = Query(0, ge=0), impact_query: str = Query('', max_length=120)):
        try:
            auth.origin(request)
            granted = read_access(request)
            access = granted if isinstance(granted, Access) else access_from_request(request)
            return quality.navigation(path, body.payload, access=access, page=page, query=query,
                                      field_page=field_page, field_query=field_query, cell_page=cell_page,
                                      cell_query=cell_query, cell_state=cell_state, registered_page=registered_page,
                                      registered_query=registered_query, evidence_page=evidence_page,
                                      evidence_query=evidence_query, plan_page=plan_page, plan_query=plan_query,
                                      impact_page=impact_page, impact_query=impact_query)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except (OSError, sqlite3.Error):
            raise HTTPException(503, '质量资料暂不可读，请稍后重试或联系管理员核对资料版本') from None
        except (KeyError, TypeError):
            raise HTTPException(503, '当前字段或模型依赖登记不完整，请联系管理员核对资料版本') from None

    added = app.router.routes[first:]
    del app.router.routes[first:]
    before = next((i for i, r in enumerate(app.router.routes) if ':path}' in getattr(r, 'path', '')), len(app.router.routes))
    app.router.routes[before:before] = added
