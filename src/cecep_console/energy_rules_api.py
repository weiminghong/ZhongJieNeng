"""Authenticated rule and research-calculation routes, mounted by the main app."""
from fastapi import Request, Query, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import auth, energy_rules as rules
from .knowledge_core import Access, access_from_request


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: str = Field(min_length=8, max_length=160)
    payload: dict


def attach(app, path, read_access, write_actor):
    if any(getattr(r, 'path', '') == '/api/v1/energy/rules' for r in app.router.routes):
        return
    first = len(app.router.routes)

    def access(request, write=False):
        permitted = read_access(request)
        a = permitted if isinstance(permitted, Access) else access_from_request(request)
        if write:
            auth.origin(request)
            who = write_actor(request)
            rules._access(a, who, True)
            return a, who
        return rules._access(a)

    def invoke(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get('/api/v1/energy/rules')
    def catalog(request: Request, source_id: str, page: int = Query(0, ge=0), query: str = Query('', max_length=120)):
        return invoke(rules.catalog, path, source_id, page=page, query=query, access=access(request))

    @app.post('/api/v1/energy/rules/knowledge-role')
    def classify(b: Command, request: Request):
        a, who = access(request, True)
        return invoke(rules.classify_knowledge, path, b.payload, who, b.key, a)

    @app.post('/api/v1/energy/rules/register')
    def register(b: Command, request: Request):
        a, who = access(request, True)
        return invoke(rules.register_rule, path, b.payload, who, b.key, a)

    @app.post('/api/v1/energy/rules/preview')
    def preview(b: Command, request: Request):
        auth.origin(request)
        return invoke(rules.preview, path, b.payload, access(request))

    @app.post('/api/v1/energy/rules/execute')
    def execute(b: Command, request: Request):
        a, who = access(request, True)
        return invoke(rules.execute, path, b.payload, who, b.key, a)

    @app.post('/api/v1/energy/rules/search')
    def search(b: Command, request: Request):
        auth.origin(request)
        return invoke(rules.search_knowledge, path, b.payload, access(request))

    @app.get('/api/v1/energy/rules/receipts')
    def receipts(request: Request, source_id: str, plan_id: str | None = None, page: int = Query(0, ge=0)):
        return invoke(rules.list_receipts, path, source_id, plan_id=plan_id, page=page, access=access(request))

    @app.get('/api/v1/energy/rules/receipts/{receipt_id}')
    def receipt(receipt_id: str, request: Request):
        return invoke(rules.get_receipt, path, receipt_id, access(request))

    @app.get('/api/v1/energy/rules/receipts/{receipt_id}/relations')
    def relations(receipt_id: str, request: Request):
        return invoke(rules.relationships, path, receipt_id, access(request))

    @app.post('/api/v1/energy/rules/receipts/{receipt_id}/bind')
    def bind(receipt_id: str, b: Command, request: Request):
        a, who = access(request, True)
        invoke(rules._fields,b.payload, {'plan_id', 'reason'}, ('plan_id', 'reason'))
        return invoke(rules.bind_to_plan, path, receipt_id, b.payload['plan_id'], who, b.key, b.payload['reason'], a)

    @app.get('/api/v1/energy/rules/impacts')
    def impacts(request: Request, source_id: str, page: int = Query(0, ge=0)):
        return invoke(rules.list_impacts, path, source_id, page=page, access=access(request))

    @app.post('/api/v1/energy/rules/impacts/{impact_id}/resolve')
    def resolve(impact_id: str, b: Command, request: Request):
        a, who = access(request, True)
        return invoke(rules.resolve_impact, path, impact_id, b.payload, who, b.key, a)

    @app.post('/api/v1/energy/rules/{rule_id}/withdraw')
    def withdraw(rule_id: str, b: Command, request: Request):
        a, who = access(request, True)
        return invoke(rules.withdraw_rule, path, rule_id, b.payload, who, b.key, a)

    # Keep concrete endpoints reachable when a host attaches after its fallbacks.
    added = app.router.routes[first:]
    del app.router.routes[first:]
    index = next((i for i, r in enumerate(app.router.routes) if ':path}' in getattr(r, 'path', '')), len(app.router.routes))
    for offset, route in enumerate(added):
        app.router.routes.insert(index+offset, route)
