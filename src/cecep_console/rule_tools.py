"""Typed, policy-bound deterministic tools; no user-supplied executable code."""

from datetime import date
import json
import math
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .storage import encoded, digest
from .serving import now

TOOL = "hourly_pv_settlement_v1"
STATES = dict(draft="草稿", tested="样例测试通过", approved="已审核启用", rejected="已拒绝", retired="已停用")
NOTICE = "研究和合成规则不能作为正式市场规则；通过样例测试不等于完成真实市场结算验收。规则执行不修改预测、实绩、训练标签或历史方案。"


class Typed(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Parameters(Typed):
    fee_yuan_mwh: float = Field(default=0, ge=0, le=1000000)
    min_bid_mwh: float = Field(default=0, ge=0)
    max_bid_mwh: float | None = Field(default=None, ge=0)
    deviation_tolerance_mwh: float = Field(default=0, ge=0)
    penalty_yuan_mwh: float = Field(default=0, ge=0, le=1000000)

    @model_validator(mode="after")
    def ordered(self):
        if self.max_bid_mwh is not None and self.max_bid_mwh < self.min_bid_mwh:
            raise ValueError("申报电量上限不能小于下限")
        return self


class Hour(Typed):
    hour: int = Field(ge=0, le=23)
    bid_mwh: float = Field(ge=0)
    actual_mw: list[float | None] = Field(min_length=4, max_length=4)
    da_price: float | None
    rt_prices: list[float | None] = Field(min_length=4, max_length=4)


class Input(Typed):
    hours: list[Hour] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def unique(self):
        if len({h.hour for h in self.hours}) != len(self.hours):
            raise ValueError("规则输入不能包含重复小时")
        return self


class Expected(Typed):
    value: float
    reference: float | None = None
    delta: float | None = None
    fee: float | None = None
    penalty: float | None = None
    actual_mwh: float | None = None
    bid_mwh: float | None = None
    settled_hours: int | None = Field(default=None, ge=0, le=24)
    excluded_hours: int | None = Field(default=None, ge=0, le=24)


class Example(Typed):
    name: str = Field(min_length=1, max_length=160)
    input: Input
    expected: Expected


class Draft(Typed):
    name: str = Field(min_length=1, max_length=160)
    clause_id: str = Field(min_length=1, max_length=160)
    region: str = Field(min_length=1, max_length=160)
    market: str = Field(min_length=1, max_length=160)
    effective_from: date
    effective_to: date | None = None
    usage: Literal["research_only", "synthetic_only", "production"] = "research_only"
    tool_name: Literal["hourly_pv_settlement_v1"] = TOOL
    parameters: Parameters = Field(default_factory=Parameters)
    examples: list[Example] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def period(self):
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("规则有效期结束日期不能早于开始日期")
        return self


def access(principal=None):
    from .knowledge_core import Access
    return principal if principal is not None else Access()


def _role(principal, role):
    principal = access(principal)
    if role not in principal.roles:
        raise PermissionError("当前身份没有此规则操作权限")
    return principal


def _actor(actor, reason):
    if not actor.strip() or not reason.strip():
        raise ValueError("请填写规则操作人与依据")


def _clause(store, clause_id, principal, *, published=False, region=None, market=None, day=None):
    from .knowledge_core import get_clause, get_version
    clause = get_clause(store, clause_id, access(principal), require_published=published,
                        region=region, market=market, business_date=day)
    if published:
        for row in store.db.execute("SELECT source_version_id,target_version_id FROM knowledge_relation WHERE relation='conflicts_with' "
                                    "AND (source_version_id=? OR target_version_id=?) AND known_at<=?",
                                    (clause["version_id"], clause["version_id"], now())):
            other = row["target_version_id"] if row["source_version_id"] == clause["version_id"] else row["source_version_id"]
            try:
                peer = get_version(store, other, access(principal), False, region=region, market=market, business_date=day)
            except PermissionError:
                raise ValueError("依据存在当前身份无法核验的适用关系，不能启用规则") from None
            except ValueError:
                continue
            if peer["state"] == "published" and peer["environment"] == clause["environment"] and peer["scope"] == clause["scope"]:
                raise ValueError("所引用条款存在已确认且同时适用的政策冲突；请先明确依据，不能自动选择执行")
    return clause


def _production(clause, principal):
    p = access(principal)
    if (not p.verified or "publisher" not in p.roles
            or clause["authority"] not in {"official", "enterprise"}
            or clause["environment"] != "production"):
        raise ValueError("正式规则尚无经认证发布人及正式政策依据，不能启用生产用途")
    raise ValueError("当前结算工具尚未完成正式市场验收，生产规则执行保持停用")


def _event(store, rule_id, state, actor, reason, **detail):
    store.db.execute("INSERT INTO agent_rule_event VALUES(?,?,?,?,?,?,?)",
                     ("rule_event_"+uuid4().hex, rule_id, state, actor.strip(), reason.strip(), encoded(detail), now()))


def rule_detail(store, rule_id, principal=None):
    r = store.db.execute("SELECT * FROM agent_rule WHERE rule_id=?", (rule_id,)).fetchone()
    if not r:
        raise ValueError("规则包不存在")
    clause = _clause(store, r["clause_id"], principal)
    latest = store.db.execute("SELECT * FROM agent_rule_event WHERE rule_id=? ORDER BY rowid DESC LIMIT 1", (rule_id,)).fetchone()
    tests = [dict(test_id=t["test_id"], passed=bool(t["passed"]), actor=t["actor"], reason=t["reason"],
                  created_at=t["created_at"], **json.loads(t["report_json"]))
             for t in store.db.execute("SELECT * FROM agent_rule_test WHERE rule_id=? ORDER BY rowid DESC", (rule_id,))]
    state = latest["state"] if latest else "draft"
    return dict(id=r["rule_id"], name=r["name"], version=r["version"], clause_id=r["clause_id"],
                policy_version_id=r["policy_version_id"], region=r["region"], market=r["market"],
                effective_from=r["effective_from"], effective_to=r["effective_to"], usage=r["usage"], tool_name=r["tool_name"],
                parameters=json.loads(r["parameters_json"]), examples=json.loads(r["examples_json"]),
                definition_hash=r["definition_hash"], clause=clause, policy_snapshot=json.loads(r["policy_snapshot_json"]),
                state=state, state_name=STATES[state], production_eligible=False,
                actor=r["actor"], reason=r["reason"], created_at=r["created_at"], latest_test=tests[0] if tests else None,
                tests=tests, history=[dict(state=e["state"], state_name=STATES[e["state"]], actor=e["actor"], reason=e["reason"],
                                         created_at=e["created_at"], detail=json.loads(e["detail_json"]))
                                     for e in store.db.execute("SELECT * FROM agent_rule_event WHERE rule_id=? ORDER BY rowid", (rule_id,))],
                runs=[dict(id=e["run_id"], business_date=e["business_date"], source_mode=e["source_mode"], state=e["state"],
                           actor=e["actor"], reason=e["reason"], created_at=e["created_at"], business_object_id=e["business_object_id"],
                           result=json.loads(e["output_json"]))
                      for e in store.db.execute("SELECT * FROM agent_rule_run WHERE rule_id=? ORDER BY rowid DESC LIMIT 100", (rule_id,))],
                notice=NOTICE)


def create_rule(store, draft, actor, reason, principal=None):
    principal = _role(principal, "editor"); _actor(actor, reason)
    draft = Draft.model_validate(draft)
    clause = _clause(store, draft.clause_id, principal, published=True, region=draft.region,
                     market=draft.market, day=draft.effective_from.isoformat())
    if draft.usage == "production":
        _production(clause, principal)
    if draft.usage == "synthetic_only" and clause["environment"] != "synthetic":
        raise ValueError("合成示例规则必须引用明确标记的合成条款")
    end = draft.effective_to.isoformat() if draft.effective_to else None
    policy_end = clause.get("effective_to")
    if policy_end and (not end or end > str(policy_end)[:10]):
        raise ValueError("规则有效期不能超出所引用政策条款的有效期")
    p = draft.model_dump(mode="json")
    p["examples"] = [example.model_dump(mode="json", exclude_unset=True) for example in draft.examples]
    oid = "rule_"+uuid4().hex
    store.db.execute("BEGIN IMMEDIATE")
    try:
        version = store.db.execute("SELECT COALESCE(max(version),0)+1 FROM agent_rule WHERE name=? AND region=? AND market=?",
                                   (draft.name, draft.region, draft.market)).fetchone()[0]
        store.db.execute("INSERT INTO agent_rule VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (oid, draft.name, version, draft.clause_id, clause["version_id"], draft.region, draft.market,
                          draft.effective_from.isoformat(), end, draft.usage, TOOL, encoded(p["parameters"]), encoded(p["examples"]),
                          digest(p), encoded(clause), actor.strip(), reason.strip(), now()))
        _event(store, oid, "draft", actor, reason, actor_verification="verified" if principal.verified else "intranet_declared")
        store.db.commit()
    except Exception:
        store.db.rollback(); raise
    return rule_detail(store, oid, principal)


def calculate_hourly(payload, hours):
    """Same base identity as business_workflow; configured penalties are explicit."""
    if payload.get("tool_name", TOOL) != TOOL:
        raise ValueError("规则工具不在已登记的确定性工具列表")
    parameters = Parameters.model_validate(payload["parameters"])
    typed = Input.model_validate(dict(hours=hours))
    result = []
    for h in typed.hours:
        if h.bid_mwh < parameters.min_bid_mwh or (parameters.max_bid_mwh is not None and h.bid_mwh > parameters.max_bid_mwh):
            raise ValueError("申报电量超出规则包设定的边界，不自动裁剪或改写申报")
        if h.da_price is None or any(v is None for v in [*h.actual_mw, *h.rt_prices]):
            result.append(dict(hour=h.hour, complete=False, value=None, missing_reason="实际出力或小时价格不完整；该小时不结算，不以零填充。"))
            continue
        q = [v*.25 for v in h.actual_mw]
        da = h.bid_mwh*h.da_price
        real_time = sum((v-h.bid_mwh/4)*price for v, price in zip(q, h.rt_prices))
        fee = sum(abs(v) for v in q)*parameters.fee_yuan_mwh
        error = sum(q)-h.bid_mwh
        penalty = max(abs(error)-parameters.deviation_tolerance_mwh, 0)*parameters.penalty_yuan_mwh
        value = da+real_time-fee-penalty
        reference = sum(v*price for v, price in zip(q, h.rt_prices))-fee
        if not all(math.isfinite(v) for v in (sum(q), da, real_time, fee, error, penalty, value, reference)):
            raise ValueError("输入量级导致非有限计算结果，拒绝保存无效金额")
        result.append(dict(hour=h.hour, complete=True, actual_mwh=sum(q), bid_mwh=h.bid_mwh, day_ahead_value=da,
                           real_time_value=real_time, fee=fee, penalty=penalty, deviation_mwh=error, value=value,
                           reference=reference, delta=value-reference, negative_intervals=sum(v<0 for v in h.actual_mw)))
    valid = [h for h in result if h["complete"]]
    totals = {k: sum(h[k] for h in valid) if valid else None for k in
              ("actual_mwh", "bid_mwh", "fee", "penalty", "value", "reference", "delta")}
    return dict(**totals, hours=result, supplied_hours=len(result), settled_hours=len(valid), excluded_hours=24-len(valid),
                available=bool(valid), formula="日前申报电量×日前价＋实时偏差电量×实时价－费用－显式配置的偏差费用。",
                notice="负价和源负出力保留；费用与偏差费用完全来自该规则版本，不等同正式市场政策。")


def test_rule(store, rule_id, actor, reason, principal=None):
    principal = _role(principal, "reviewer"); _actor(actor, reason)
    rule = rule_detail(store, rule_id, principal)
    if rule["state"] not in {"draft", "tested"}:
        raise ValueError("仅草稿或已测试规则可以执行发布前样例测试")
    reports = []
    for example in rule["examples"]:
        sample = Example.model_validate(example)
        try:
            output = calculate_hourly(rule, sample.input.model_dump()["hours"])
            comparisons = []
            for key, expected in sample.expected.model_dump(exclude_unset=True).items():
                actual = output.get(key)
                matched = actual is None and expected is None or (actual is not None and expected is not None and
                           math.isclose(actual, expected, abs_tol=1e-6, rel_tol=1e-10))
                comparisons.append(dict(metric=key, expected=expected, actual=actual, passed=matched))
            passed = output["available"] and all(c["passed"] for c in comparisons)
            reports.append(dict(name=sample.name, passed=passed, comparisons=comparisons, result=output))
        except ValueError:
            reports.append(dict(name=sample.name, passed=False, reason="样例输入不符合规则的类型、完整性或申报边界"))
    passed = bool(reports) and all(r["passed"] for r in reports)
    report = dict(examples_passed=sum(r["passed"] for r in reports), examples_total=len(reports), examples=reports,
                  tolerance="预设绝对误差0.000001、相对误差0.0000000001，不能按测试结果放宽。")
    tid = "rule_test_"+uuid4().hex
    store.db.execute("BEGIN IMMEDIATE")
    try:
        current = rule_detail(store, rule_id, principal)
        if current["state"] not in {"draft", "tested"}:
            raise ValueError("规则状态已变化，请刷新后测试")
        store.db.execute("INSERT INTO agent_rule_test VALUES(?,?,?,?,?,?,?,?)",
                         (tid, rule_id, rule["definition_hash"], int(passed), encoded(report), actor.strip(), reason.strip(), now()))
        _event(store, rule_id, "tested" if passed else "draft", actor, reason, test_id=tid, passed=passed)
        store.db.commit()
    except Exception:
        store.db.rollback(); raise
    return rule_detail(store, rule_id, principal)


def decide_rule(store, rule_id, action, actor, reason, principal=None):
    principal = _role(principal, "publisher" if action == "approve" else "reviewer"); _actor(actor, reason)
    store.db.execute("BEGIN IMMEDIATE")
    try:
        rule = rule_detail(store, rule_id, principal)
        allowed = {"approve": ({"tested"}, "approved"), "reject": ({"draft", "tested"}, "rejected"), "retire": ({"approved"}, "retired")}
        if action not in allowed or rule["state"] not in allowed[action][0]:
            raise ValueError("当前规则阶段不允许此审核操作")
        if action == "approve":
            clause = _clause(store, rule["clause_id"], principal, published=True, region=rule["region"], market=rule["market"], day=rule["effective_from"])
            if rule["usage"] == "production":
                _production(clause, principal)
            conflicts = store.db.execute("SELECT r.rule_id FROM agent_rule r WHERE r.rule_id<>? AND r.region=? AND r.market=? AND r.usage=? AND r.tool_name=? "
                                         "AND r.effective_from<=COALESCE(?,'9999-12-31') AND COALESCE(r.effective_to,'9999-12-31')>=? "
                                         "AND (SELECT state FROM agent_rule_event e WHERE e.rule_id=r.rule_id ORDER BY e.rowid DESC LIMIT 1)='approved'",
                                         (rule_id, rule["region"], rule["market"], rule["usage"], TOOL, rule["effective_to"], rule["effective_from"])).fetchall()
            if conflicts:
                raise ValueError("同一市场和生效期间已有启用的同用途规则；请先明确停用旧版，不能同时启用冲突规则")
        _event(store, rule_id, allowed[action][1], actor, reason,
               actor_verification="verified" if principal.verified else "intranet_declared", production_approved=rule["usage"] == "production")
        store.db.commit()
    except Exception:
        store.db.rollback(); raise
    return rule_detail(store, rule_id, principal)


def validate_for_scope(store, rule_id, market, business_date, environment="research", principal=None, region=None):
    rule = rule_detail(store, rule_id, principal)
    day = date.fromisoformat(str(business_date)).isoformat()
    if rule["state"] != "approved" or not rule["latest_test"] or not rule["latest_test"]["passed"]:
        raise ValueError("规则尚未完成样例测试及发布审核，不能用于方案或结算")
    if rule["market"] != market or (region and rule["region"] != region) or not rule["effective_from"] <= day <= (rule["effective_to"] or "9999-12-31"):
        raise ValueError("规则的市场、地区或生效时间不属于当前业务范围")
    _clause(store, rule["clause_id"], principal, published=True, region=rule["region"], market=market, day=day)
    if environment not in {"research", "synthetic", "production"}:
        raise ValueError("规则使用环境未登记")
    if environment == "production":
        if rule["usage"] != "production":
            raise ValueError("研究或合成规则不能用于生产结算")
        _production(rule["clause"], principal)
    elif rule["usage"] == "production" or (rule["usage"] == "synthetic_only" and environment != "synthetic"):
        raise ValueError("规则用途与当前数据环境不匹配")
    return rule


def business_market(source_key):
    if source_key != "market:shandong":
        raise ValueError("此规则工具尚未接入所选业务来源")
    return dict(source_key=source_key, region="山东", market="现货")


def run_rule(store, rule_id, inputs, market, business_date, actor, reason, source_mode="public_reference",
             business_object_id=None, principal=None, region=None):
    principal = _role(principal, "reader"); _actor(actor, reason)
    environments = {"public_reference":"research", "synthetic":"synthetic", "production":"production"}
    if source_mode not in environments:
        raise ValueError("规则执行数据口径未登记")
    typed = Input.model_validate(inputs).model_dump()
    oid = "rule_run_"+uuid4().hex
    if business_object_id:
        from . import learning as ml
        from .rules_api import business_inputs
        business = ml.get_object(store, business_object_id, "business_settlement")
        scope = business_market(business["payload"]["source_key"])
        if scope["market"] != market or (region and region != scope["region"]) or source_mode != "public_reference":
            raise ValueError("规则与保存业务对象的市场、地区或数据环境不一致")
        region = scope["region"]
        original = Input.model_validate(business_inputs(store, business_object_id, market, str(business_date))).model_dump()
        if digest(typed) != digest(original):
            raise ValueError("规则输入不等于保存业务对象的观测与申报快照，不能伪挂关联")
    store.db.execute("BEGIN IMMEDIATE")
    try:
        rule = validate_for_scope(store, rule_id, market, business_date, environments[source_mode], principal, region)
        try:
            result = calculate_hourly(rule, typed["hours"])
            state = "succeeded"
        except ValueError:
            result, state = dict(available=False, notice="规则输入超出已批准的类型或申报边界，未生成结算结果。"), "failed"
        store.db.execute("INSERT INTO agent_rule_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (oid, rule_id, rule["definition_hash"], business_object_id, rule["region"], market, str(business_date), source_mode,
                          encoded(typed), encoded(result), state, actor.strip(), reason.strip(), now()))
        store.db.commit()
    except Exception:
        store.db.rollback(); raise
    if state == "failed":
        raise ValueError("规则执行未完成；失败记录已保存，请核对已批准规则与输入")
    return dict(id=oid, rule_id=rule_id, rule_name=rule["name"], rule_version=rule["version"], state=state,
                usage=rule["usage"], production_eligible=rule["production_eligible"], business_object_id=business_object_id,
                source_mode=source_mode, market=market, region=rule["region"], business_date=str(business_date),
                input_notice="恢复已保存业务结算的原观测与申报快照" if business_object_id else "本次为用户声明输入的研究运行，输入来源未据此变成生产观测",
                result=result, evidence=rule["policy_snapshot"], notice=NOTICE)
