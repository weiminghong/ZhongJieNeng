"""Typed T05 routes with existing identity and origin checks."""
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import auth, energy_business_clock as clock
from .knowledge_core import Access, access_from_request


class DTO(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Scope(DTO):
    plan_id: str = Field(min_length=1, max_length=160)
    source_id: str = Field(min_length=1, max_length=160)
    family_id: str = Field(min_length=1, max_length=160)


class Advance(Scope):
    clock_mode: Literal["simulation", "business"]
    advance_to: str | None = None
    expected_revision: int = Field(ge=0)
    reason: str = Field(min_length=3, max_length=1200)
    confirmed: bool


class AdvanceCommand(DTO):
    key: str = Field(min_length=8, max_length=160)
    payload: Advance


class Adjustment(Scope):
    target_hours: list[str] = Field(min_length=1, max_length=24)
    intent: Literal["execution", "counterfactual"] = "execution"


class Binding(DTO):
    anchor_plan_id: str
    family_id: str
    source_id: str
    day: str
    mode: str
    bundle_id: str
    runs_hash: str
    original_decision_cutoff: str


class ModelRecord(DTO):
    name: str
    origin: Literal["recorded", "inference"]
    model_executed_at: str | None
    recorded_at: str
    input_cutoff: str


class ClockState(DTO):
    scope: Scope
    binding: Binding
    counterfactual_lineage: bool
    initialized: bool
    revision: int
    event_id: str | None
    clock_mode: Literal["simulation", "business"] | None
    clock_name: str
    system_time: str
    persisted_time: str | None
    business_time: str | None
    adjustment_cutoff: str | None
    last_guard_cutoff: str | None
    original_decision_cutoff: str
    selected_decision_cutoff: str
    review_observed_until: str | None
    model_records: list[ModelRecord]
    publication_evidence_created: Literal[False]
    physical_execution_confirmed: Literal[False]
    notice: str


class Receipt(DTO):
    receipt_id: str
    operation: Literal["business_clock_advanced_v1"]
    state: Literal["advanced"]
    message: str
    clock: ClockState


class Hour(DTO):
    start: str
    end: str
    allowed: bool
    execution_time_allowed: bool
    state: Literal["counterfactual", "future", "locked"]
    reason: str


class Annotation(DTO):
    counterfactual: bool
    adjustment_kind: Literal["counterfactual_research", "simulated_future_revision", "business_future_revision"]
    clock_revision: int
    clock_event_id: str | None
    anchor_plan_id: str
    original_bundle_id: str
    business_time: str | None
    adjustment_cutoff: str | None
    publication_evidence_created: Literal[False]


class AdjustmentResult(DTO):
    scope: Scope
    clock: ClockState
    intent: Literal["execution", "counterfactual"]
    allowed: bool
    execution_time_allowed: bool
    hours: list[Hour]
    adjustment_kind: Literal["counterfactual_research", "simulated_future_revision", "business_future_revision"]
    required_annotation: Annotation
    requires_new_version: Literal[True]
    requires_input_model_rule_checks: Literal[True]
    physical_execution_confirmed: Literal[False]


def attach(app, path, read_access, write_actor):
    prefix = "/api/v1/energy/business-clock"
    if any(getattr(route, "path", "") == prefix for route in app.router.routes):
        return
    first = len(app.router.routes)

    def access(request, write=False):
        granted = read_access(request)
        a = granted if isinstance(granted, Access) else access_from_request(request)
        if write:
            auth.origin(request)
            actor = write_actor(request)
            clock._access(a, actor, True)
            return a, actor
        return clock._access(a)

    def invoke(fn, *args):
        try:
            return fn(*args)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get(prefix, response_model=ClockState)
    def current(request: Request, plan_id: str, source_id: str, family_id: str):
        return invoke(clock.get_state, path, {"plan_id": plan_id, "source_id": source_id, "family_id": family_id}, invoke(access, request))

    @app.post(prefix + "/advance", response_model=Receipt)
    def advance(body: AdvanceCommand, request: Request):
        a, actor = invoke(access, request, True)
        return invoke(clock.advance, path, body.payload.model_dump(exclude_none=True), actor, body.key, a)

    @app.post(prefix + "/can-adjust", response_model=AdjustmentResult)
    def can_adjust(body: Adjustment, request: Request):
        auth.origin(request)
        return invoke(clock.inspect_adjustment, path, body.model_dump(), invoke(access, request))

    added = app.router.routes[first:]
    del app.router.routes[first:]
    index = next((i for i, route in enumerate(app.router.routes) if ":path}" in getattr(route, "path", "")), len(app.router.routes))
    for offset, route in enumerate(added):
        app.router.routes.insert(index + offset, route)
