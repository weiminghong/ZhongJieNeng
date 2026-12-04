"""Authenticated M06 API and typed wire contracts; no execution endpoint."""
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import auth, energy_predeclaration as checks
from .knowledge_core import Access, access_from_request


class DTO(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Scope(DTO):
    source_id: str = Field(min_length=1, max_length=160)
    day: str
    cutoff: str
    mode: Literal["strict", "reconstruction"]
    context_key: str = Field(min_length=1, max_length=160)
    bundle_id: str = Field(min_length=1, max_length=160)
    decision_cutoff: str
    target_hours: list[str] | None = Field(default=None, min_length=1, max_length=24)
    output_target: Literal["rt_minus_da_lmp", "corrected_rt_price"] = "rt_minus_da_lmp"
    model_id: str | None = Field(default=None, min_length=1, max_length=160)
    family: Literal["registered_supervised", "original_timesfm3"] = "registered_supervised"
    asset_version: str | None = Field(default=None, min_length=1, max_length=128)


class Command(DTO):
    key: str = Field(min_length=8, max_length=160)
    payload: Scope


class Issue(DTO):
    code: str
    message: str


class InputItem(DTO):
    index: int
    name: str
    state: Literal["available", "missing", "blocked"]
    available_at: str | None
    reason: str


class Inputs(DTO):
    state: Literal["available", "missing", "blocked"]
    snapshot_id: str | None
    items: list[InputItem]
    issues: list[Issue]


class Hour(DTO):
    start: str
    end: str
    label: str
    lead_hours: float
    within_supported_horizon: bool
    state: Literal["available", "missing", "blocked"]
    inputs: Inputs
    issues: list[Issue]


class BoundScope(DTO):
    source_id: str
    day: str
    cutoff: str
    mode: Literal["strict", "reconstruction"]
    context_key: str
    bundle_id: str
    decision_cutoff: str
    target_hours: list[str]
    output_target: Literal["rt_minus_da_lmp", "corrected_rt_price"]


class Capability(DTO):
    family: Literal["registered_supervised", "original_timesfm3"]
    model_id: str | None
    name: str
    contract_hash: str | None = None
    asset_version: str | None = None
    native_horizon_hours: int | None
    weight_ready: bool
    strict_pit_supported: bool
    dispatch_supported: bool


class Output(DTO):
    target: str
    name: str
    unit: str


class Baseline(DTO):
    run_id: str
    model_id: str
    origin: Literal["recorded", "inference"]
    cutoff: str


class Summary(DTO):
    requested: int
    eligible: int
    blocked: int
    within_supported_horizon: int


class HistoricalPoint(DTO):
    start: str
    spread: float | None
    corrected_price: float | None


class HistoricalReference(DTO):
    name: str
    run_id: str | None
    model_id: str | None
    points: list[HistoricalPoint]
    eligible_for_predeclaration: Literal[False]
    asset_version: str | None = None
    recorded_points_in_scope: int | None = None


class LegalOutput(DTO):
    state: Literal["not_executed", "blocked"]
    points: list = Field(max_length=0)
    new_inference: Literal[False]
    message: str


class Report(DTO):
    operation: Literal["predeclaration_eligibility_v1"]
    scope: BoundScope
    source_name: str
    source_mode: str
    module: Literal["price_update"]
    output: Output
    capability: Capability
    baseline: Baseline | None
    state: Literal["available", "partial", "blocked"]
    summary: Summary
    hours: list[Hour]
    historical_reference: HistoricalReference
    legal_output: LegalOutput
    training: Literal[False]
    rsi: Literal[False]


class Receipt(DTO):
    receipt_id: str
    created_at: str
    operation: Literal["predeclaration_eligibility_v1"]
    state: Literal["checked"]
    result: Report


def attach(app, path, read_access, write_actor):
    prefix = "/api/v1/energy/predeclaration"
    if any(getattr(r, "path", "") == prefix + "/inspect" for r in app.router.routes):
        return
    first = len(app.router.routes)

    def access(request, write=False):
        granted = read_access(request)
        a = granted if isinstance(granted, Access) else access_from_request(request)
        if write:
            auth.origin(request)
            actor = write_actor(request)
            checks._access(a, actor, True)
            return a, actor
        return checks._access(a)

    def invoke(fn, *args):
        try:
            return fn(*args)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post(prefix + "/inspect", response_model=Report)
    def inspect(body: Command, request: Request):
        auth.origin(request)
        a = invoke(access, request)
        return invoke(checks.inspect, path, body.payload.model_dump(exclude_none=True), a)

    @app.post(prefix + "/checks", response_model=Receipt)
    def save(body: Command, request: Request):
        a, actor = invoke(access, request, True)
        return invoke(checks.save, path, body.payload.model_dump(exclude_none=True), actor, body.key, a)

    @app.get(prefix + "/receipts/{receipt_id}", response_model=Receipt)
    def receipt(receipt_id: str, request: Request):
        a = invoke(access, request)
        return invoke(checks.get_receipt, path, receipt_id, a.principal, a)

    # Keep late attachment ahead of the application's frontend catch-all route.
    added = app.router.routes[first:]
    del app.router.routes[first:]
    index = next((i for i, r in enumerate(app.router.routes) if ":path}" in getattr(r, "path", "")), len(app.router.routes))
    for offset, route in enumerate(added):
        app.router.routes.insert(index + offset, route)
