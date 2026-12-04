"""Authenticated strategy and comparison endpoints, attached to the current app."""
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from . import auth
from .energy_store import opened
from .knowledge_core import access_from_request, require_role


class DecisionCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=8, max_length=160)
    payload: dict


def attach(app, path: Path, read_access, write_actor):
    """Keep existing authentication and append-only domain commands authoritative."""
    if any(getattr(r, "path", None) == "/api/v1/energy/comparisons/preview" for r in app.router.routes):
        return
    from . import energy_comparisons as comparisons
    from . import energy_strategies as strategies
    prior = {id(r) for r in app.router.routes}

    def access(request, write=False):
        read_access(request)
        current = access_from_request(request)
        require_role(current, "editor" if write else "reader")
        if "internal" not in current.visibilities:
            raise PermissionError("方案与采用规则包含内部资料，当前身份只能查看公开运行数据")
        if request.method == "POST":
            auth.origin(request)
        return current

    def required(payload, keys):
        names = {"source_id":"来源", "day":"业务日期", "cutoff":"观察截止", "mode":"研究模式", "context_key":"当前结果范围", "purpose":"研究用途", "name":"规则名称", "program":"采用程序"}
        missing = [names.get(k, "必要内容") for k in keys if not isinstance(payload.get(k), str) or not payload[k].strip()]
        if missing:
            raise HTTPException(422, "请补全" + "、".join(missing))

    scope = ("source_id", "day", "cutoff", "mode", "context_key")

    @app.get("/api/v1/energy/strategies/programs")
    def programs(request: Request):
        access(request)
        return strategies.programs()

    @app.get("/api/v1/energy/strategies")
    def strategy_list(request: Request, source_id: str, purpose: Literal["day_ahead", "intraday"] | None = None,
                      page: int = Query(0, ge=0), query: str = Query("", max_length=120)):
        access(request)
        return strategies.list_strategies(path, source_id, purpose=purpose, page=page, query=query)

    @app.get("/api/v1/energy/strategies/{oid}")
    def strategy_detail(oid: str, request: Request):
        access(request)
        return strategies.get_strategy(path, oid)

    @app.post("/api/v1/energy/strategies")
    def register_strategy(b: DecisionCommand, request: Request):
        access(request, True)
        required(b.payload, ("source_id", "name", "purpose", "program"))
        return strategies.register_strategy(path, b.payload, write_actor(request), b.key)

    @app.post("/api/v1/energy/comparisons/preview")
    def preview(b: DecisionCommand, request: Request):
        access(request)
        required(b.payload, scope)
        return comparisons.preview(path, b.payload)

    @app.post("/api/v1/energy/comparisons")
    def capture(b: DecisionCommand, request: Request):
        access(request, True)
        required(b.payload, scope)
        return comparisons.capture(path, b.payload, write_actor(request), b.key)

    @app.get("/api/v1/energy/comparisons")
    def snapshots(request: Request, source_id: str, plan_id: str | None = None,
                  page: int = Query(0, ge=0), query: str = Query("", max_length=120)):
        access(request)
        return comparisons.list_snapshots(path, source_id, plan_id=plan_id, page=page, query=query)

    @app.get("/api/v1/energy/plans/{pid}/comparisons")
    def plan_snapshots(pid: str, request: Request, page: int = Query(0, ge=0), query: str = Query("", max_length=120)):
        access(request)
        with opened(path) as c:
            row = c.execute("SELECT source_id FROM energy_plan WHERE id=?", (pid,)).fetchone()
        if not row:
            raise HTTPException(404, "当前保存方案不存在，请返回方案列表选择")
        return comparisons.list_snapshots(path, row["source_id"], plan_id=pid, page=page, query=query)

    @app.get("/api/v1/energy/comparisons/{oid}")
    def snapshot_detail(oid: str, request: Request):
        access(request)
        return comparisons.get(path, oid)

    @app.post("/api/v1/energy/comparison-risk-actions")
    def risk_action(b: DecisionCommand, request: Request):
        access(request, True)
        return comparisons.record_risk_action(path, b.payload, write_actor(request), b.key)

    @app.get("/api/v1/energy/plans/{pid}/comparison-risk-actions")
    def risk_actions(pid: str, request: Request, page: int = Query(0, ge=0)):
        access(request)
        return comparisons.risk_actions(path, pid, page=page)

    # Concrete routes remain reachable when attached after the app's fallbacks.
    added = [r for r in app.router.routes if id(r) not in prior]
    app.router.routes[:] = [r for r in app.router.routes if id(r) in prior]
    index = next((i for i, r in enumerate(app.router.routes) if ":path}" in getattr(r, "path", "")), len(app.router.routes))
    app.router.routes[index:index] = added
