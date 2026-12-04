"""Versioned research adoption rules; no invented trading policy or fee defaults."""
from __future__ import annotations

import json

from .energy_contracts import finite, require_actor
from .energy_store import action, command_result, digest, encoded, ident, now, opened, remember, source


PROGRAMS = {
    "identity_reference": {"name": "按原参考值采用", "version": "1.0", "parameters": (), "description": "逐小时保留指定来源的功率与价格参考，不代表正式申报或最优交易。"},
    "manual_reference": {"name": "按固定人工版本采用", "version": "1.0", "parameters": (), "description": "只采用已保存人工版本中的数值，不改原模型值。"},
    "bounded_reference": {"name": "按明确边界形成研究参考", "version": "1.0", "parameters": ("pv_min", "pv_max", "price_min", "price_max"), "description": "只使用逐项声明并有依据的上下界；未填写的边界不生效。"},
}
ORIGINS = {"enterprise": "企业原策略", "project_agent": "智能体研究采用规则", "external_research": "外部研究对照规则", "research_reference": "技术研究采用规则"}
VARIABLES = {"pv": {"name": "功率参考", "unit": "MW"}, "price": {"name": "价格参考", "unit": "美元/MWh"}}


def text(value, label, *, minimum=3, maximum=1200):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise ValueError("请填写" + label + "，并说明具体业务内容")
    return value.strip()


def programs():
    return [{"key": key, **value, "parameters": list(value["parameters"]), "parameter_defaults": {}} for key, value in PROGRAMS.items()]


def _document(c, sid, oid):
    if not oid:
        return None
    if not isinstance(oid, str):
        raise ValueError("策略依据须引用具体原文版本")
    row = c.execute("SELECT * FROM energy_document WHERE id=? AND source_id=?", (oid, sid)).fetchone()
    if not row:
        raise ValueError("策略依据未绑定当前来源，不能引用另一来源的资料")
    if c.execute('SELECT 1 FROM energy_project_document WHERE knowledge_version_id=?',(row['knowledge_version_id'],)).fetchone():raise ValueError('开发资料不能作为业务策略依据')
    return {**dict(row), "applicability": json.loads(row["applicability_json"])}


def _definition(value):
    if not isinstance(value, dict) or set(value) - {"objective", "decision_variables", "triggers", "constraints", "missing", "next_actions"}:
        raise ValueError("策略需包含目的、决策变量、触发条件、约束、缺项与下一步")
    variables = value.get("decision_variables")
    if not isinstance(variables, list) or not variables or any(not isinstance(v, str) for v in variables) or len(set(variables)) != len(variables) or set(variables) - set(VARIABLES):
        raise ValueError("决策变量只接受明确选择的功率参考或价格参考")
    result = {"objective": text(value.get("objective"), "策略目的"), "decision_variables": variables}
    for key, label in (("triggers", "触发条件"), ("constraints", "约束"), ("missing", "缺项"), ("next_actions", "下一步")):
        values = value.get(key)
        if not isinstance(values, list) or len(values) > 12 or (key in ("triggers", "constraints", "next_actions") and not values):
            raise ValueError("请逐项填写策略的" + label)
        result[key] = [text(v, label) for v in values]
    return result


def _validated(c, body):
    if not isinstance(body, dict) or set(body) - {"source_id", "name", "origin", "purpose", "program", "definition", "parameters", "basis", "parent_id", "document_id", "project_document_id"}:
        raise ValueError("策略包含未登记字段，不能执行任意程序或隐藏参数")
    if not isinstance(body.get("source_id"), str) or not body["source_id"] or len(body["source_id"]) > 200:
        raise ValueError("策略须选择具体来源")
    for key in ("parent_id", "document_id", "project_document_id"):
        if body.get(key) is not None and (not isinstance(body[key], str) or not body[key] or len(body[key]) > 200):
            raise ValueError("策略关联对象须引用具体保存版本")
    sid = source(c, body.get("source_id"))["id"]
    if body.get("source_id") != sid:
        raise ValueError("策略须选择具体来源")
    origin, purpose, program = body.get("origin"), body.get("purpose"), body.get("program")
    if not isinstance(origin, str) or not isinstance(program, str) or origin not in ORIGINS or purpose not in ("day_ahead", "intraday") or program not in PROGRAMS:
        raise ValueError("请选择已登记的策略类型、业务用途和确定性程序")
    definition = _definition(body.get("definition"))
    basis = body.get("basis")
    if not isinstance(basis, dict) or set(basis) - {"kind", "description", "plan_id", "section"}:
        raise ValueError("每份采用规则须说明具体依据，不能以默认参数代替")
    basis = {**basis, "description": text(basis.get("description"), "策略依据")}
    for key in ("plan_id", "section"):
        if basis.get(key) is not None and (not isinstance(basis[key], str) or not basis[key] or len(basis[key]) > 300):
            raise ValueError("策略依据须定位具体方案或原文段落")
    if basis.get("kind") not in ("technical_contract", "document", "saved_plan", "declared_assumption"):
        raise ValueError("请区分程序合同、资料依据、固定方案与研究假设")
    document = _document(c, sid, body.get("document_id"))
    if body.get("project_document_id"):
        raise ValueError("开发项目书不能作为业务策略依据；企业策略须使用企业制度")
    if basis["kind"] == "document" and not document and not body.get("project_document_id"):
        raise ValueError("资料依据须绑定已保存的原文版本")
    if origin == "enterprise":
        policy = document["applicability"] if document else {}
        if not document or policy.get("role") != "enterprise_policy" or policy.get("verified") is not True or not policy.get("enterprise_name"):
            raise ValueError("企业原策略缺已核验的企业制度原文；项目书和CAISO公开预报不能代替")
        if basis["kind"] != "document":
            raise ValueError("企业原策略必须引用已核验企业制度，研究假设不能充作原策略")
        if policy.get("program") != program or policy.get("program_version") != PROGRAMS[program]["version"]:
            raise ValueError("企业原策略的程序和版本尚未与原文核验，不能自行选择替代程序")
    if origin == "project_agent" or basis.get("plan_id"):
        p = c.execute("SELECT * FROM energy_plan WHERE id=? AND source_id=?", (basis.get("plan_id"), sid)).fetchone()
        if not p or p["purpose"] != purpose:
            raise ValueError("智能体采用规则须绑定同来源、同用途的固定方案")
        analysis, points = json.loads(p["analysis_json"]), json.loads(p["points_json"])
        has_agent = analysis.get("status") == "succeeded" and bool(analysis.get("agent", {}).get("run_id"))
        has_manual = any(bool(x.get("manual")) for x in points)
        if origin == "project_agent" and not (has_agent or has_manual):
            raise ValueError("当前方案没有成功研判或已保存人工采用，不能登记为智能体策略")
        if origin == "project_agent" and program == "bounded_reference":
            raise ValueError("新增边界尚未作为该方案采用；可先登记技术研究候选，人工另存后再比较固定采用值")
        if basis["kind"] != "saved_plan":
            raise ValueError("采用规则须明确引用原方案，不能把文字建议冒充已采用策略")
    parameters = body.get("parameters", {})
    if not isinstance(parameters, dict) or set(parameters) - set(PROGRAMS[program]["parameters"]):
        raise ValueError("程序参数未登记；不接受默认比例、费用或任意公式")
    if program == "bounded_reference" and not parameters:
        raise ValueError("边界规则须逐项填写边界值和依据，不能以空规则冒充独立候选")
    clean = {}
    for key, param in parameters.items():
        unit = "MW" if key.startswith("pv_") else "美元/MWh"
        if not isinstance(param, dict) or set(param) != {"value", "unit", "basis", "kind"} or param["unit"] != unit or param["kind"] not in ("documented", "assumption"):
            raise ValueError("每个参数须明确数值、单位、依据及是否为研究假设")
        v = finite(param["value"])
        if key.startswith("pv_") and v < 0:
            raise ValueError("人工功率边界不可为负；原始负值仍由原件保留")
        if param["kind"] == "documented" and not document:
            raise ValueError("已核验参数须有绑定原文，不能只写已确认")
        if origin == "enterprise" and param["kind"] != "documented":
            raise ValueError("企业原策略不能混入未确认研究参数")
        clean[key] = {**param, "value": v, "basis": text(param["basis"], "参数依据")}
    for kind in ("pv", "price"):
        low, high = clean.get(kind+"_min"), clean.get(kind+"_max")
        if low and high and low["value"] > high["value"]:
            raise ValueError("策略下界不可高于上界")
    if origin == "enterprise" and policy.get("parameters") != clean:
        raise ValueError("企业原策略参数与原文核验记录不同，不能混入研究假设")
    if program == "manual_reference" and origin not in ("project_agent", "research_reference"):
        raise ValueError("固定人工版本不能冒充企业原策略或外部预报")
    return {"source_id": sid, "name": text(body.get("name"), "策略名称", maximum=120), "origin": origin, "purpose": purpose,
            "program": program, "program_version": PROGRAMS[program]["version"], "definition": definition, "parameters": clean,
            "basis": basis, "document_id": body.get("document_id"), "project_document_id": body.get("project_document_id"), "parent_id": body.get("parent_id")}


def _insert(c, value, actor):
    parent = None
    if value.get("parent_id"):
        parent = c.execute("SELECT * FROM energy_strategy_version WHERE id=?", (value["parent_id"],)).fetchone()
        if not parent or any(parent[k] != value[k] for k in ("source_id", "origin", "purpose")):
            raise ValueError("策略新版本与原来源或用途不一致")
        latest = c.execute("SELECT max(version) FROM energy_strategy_version WHERE family_id=?", (parent["family_id"],)).fetchone()[0]
        if parent["version"] != latest:
            raise ValueError("策略已有后续版本，请基于最新版本另存")
    oid, family, version = ident("strategy"), parent["family_id"] if parent else ident("strategy_family"), parent["version"]+1 if parent else 1
    c.execute("INSERT INTO energy_strategy_version VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (oid, family, version, value.get("parent_id"), now(), actor, value["source_id"], value["name"], value["origin"], value["purpose"], value["program"], value["program_version"], encoded(value["definition"]), encoded(value["parameters"]), encoded(value["basis"]), value.get("document_id"), value.get("project_document_id")))
    action(c, actor, "research_strategy_version_saved", oid, {"program": value["program"], "program_version": value["program_version"], "origin": value["origin"], "formal_trade_rule": False})
    return oid


def register_strategy(path, body, actor, key):
    actor = require_actor(actor)
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, body)
        if prior:
            return prior
        value = _validated(c, body)
        oid = _insert(c, value, actor)
        result = {"strategy_id": oid, "message": "研究采用规则已保存；不会自动归档方案或产生正式申报"}
        remember(c, key, actor, body, result)
        return result


def _get(c, oid):
    row = c.execute("SELECT * FROM energy_strategy_version WHERE id=?", (oid,)).fetchone()
    if not row:
        raise ValueError("此策略版本不存在")
    if row['project_document_id']:raise ValueError('采用规则引用了已排除的开发资料')
    s = dict(row)
    for key in ("definition", "parameters", "basis"):
        s[key] = json.loads(s.pop(key+"_json"))
    s["origin_name"] = ORIGINS[s["origin"]]
    s["program_name"] = PROGRAMS.get(s["program"], {}).get("name", "原保存程序")
    return s


def get_strategy(path, oid):
    with opened(path) as c:
        return _get(c, oid)


def list_strategies(path, source_id, purpose=None, page=0, query=""):
    if type(page) is not int or page < 0 or purpose not in (None, "day_ahead", "intraday"):
        raise ValueError("策略分页或用途不正确")
    query = str(query).strip()[:120]
    with opened(path) as c:
        source(c, source_id)
        where, args = "source_id=? AND project_document_id IS NULL", [source_id]
        if purpose:
            where += " AND purpose=?"; args.append(purpose)
        if query:
            where += " AND instr(name,?)>0"; args.append(query)
        total = c.execute("SELECT count(*) FROM energy_strategy_version WHERE "+where, args).fetchone()[0]
        pages = max(1, (total+4)//5); page = min(page, pages-1)
        ids = [r["id"] for r in c.execute("SELECT id FROM energy_strategy_version WHERE "+where+" ORDER BY rowid DESC LIMIT 5 OFFSET ?", args+[page*5])]
        return {"items": [_get(c, oid) for oid in ids], "page": page, "pages": pages, "total": total}


def apply_strategy(strategy, points):
    """Apply only registered reference transforms to supplied fixed values."""
    program = strategy["program"]
    if program not in PROGRAMS or strategy.get("program_version") != PROGRAMS[program]["version"]:
        raise ValueError("原采用程序版本不可用，不改用新程序重算旧快照")
    variables = strategy["definition"]["decision_variables"]
    result = []
    for point in points:
        row = {"start": point["start"], "end": point["end"], "pv": None, "price": None}
        for variable in variables:
            value = point.get(variable)
            if value is not None:
                value = finite(value)
                if program == "bounded_reference":
                    for suffix, fn in (("_min", max), ("_max", min)):
                        bound = strategy["parameters"].get(variable+suffix)
                        if bound is not None:
                            value = fn(value, bound["value"])
                row[variable] = value
        result.append(row)
    return result


def plan_strategy(c, plan):
    """Describe an actual saved adoption without inventing an optimized policy."""
    analysis = plan["analysis"]
    manual = any(bool(p.get("manual")) for p in plan["points"])
    success = analysis.get("status") == "succeeded" and bool(analysis.get("agent", {}).get("run_id"))
    if not (manual or success):
        return None
    body = {"source_id": plan["source_id"], "name": "固定人工方案研究参考" if manual else "智能体方案研究参考", "origin": "project_agent", "purpose": plan["purpose"],
            "program": "manual_reference" if manual else "identity_reference", "parameters": {}, "basis": {"kind": "saved_plan", "description": "采用已保存方案的明确量价参考；没有声明最优或已经正式交易。", "plan_id": plan["id"]},
            "definition": {"objective": "将当前固定方案的功率与价格参考用于量价研究比较", "decision_variables": ["pv", "price"],
                           "triggers": ["当前固定方案已有成功研判或真实保存的人工采用"], "constraints": ["模型原值不修改", "不产生正式申报、收益或已证实最优策略"],
                           "missing": ["正式交易规则、主体权益及费用依据尚未齐备"], "next_actions": ["按共同实绩核对研究参考，再由人工决定后续动作"]}}
    value = _validated(c, body)
    old = c.execute("SELECT id FROM energy_strategy_version WHERE source_id=? AND basis_json=? AND definition_json=? AND program=? ORDER BY rowid LIMIT 1", (plan["source_id"], encoded(value["basis"]), encoded(value["definition"]), value["program"])).fetchone()
    return _get(c, old["id"]) if old else {**value, "id": None, "version": 1, "origin_name": ORIGINS[value["origin"]], "program_name": PROGRAMS[value["program"]]["name"], "derived_from_plan": True}
