"""Versioned quantity/price research: select results, edit, archive, review, learn."""
from __future__ import annotations

import json
import math
import sqlite3
from .energy_contracts import MODULES, finite, hours, instant, require_actor
from .energy_store import opened, now, ident, digest, encoded, action, command_result, remember, source
from .energy_views import context, run_points
from .energy_guidance import analyze


def reason(value):
    if not isinstance(value, str) or not 3 <= len(value.strip()) <= 1200:
        raise ValueError("请填写至少三个字的业务理由")
    return value.strip()


def check_context(c, body):
    if any(not isinstance(body.get(k),str) or not body[k] for k in ("source_id", "day", "cutoff", "mode", "context_key")):
        raise ValueError("请选择完整的来源、业务日期、信息截止与研究模式")
    ctx = context(c, body["source_id"], body["day"], body["cutoff"], body["mode"])
    if body.get("context_key") != ctx["context_key"]:
        raise ValueError("日期、来源或结果已变化，请核对当前画面后再操作")
    return ctx


def plan_detail(c, pid):
    row = c.execute("SELECT * FROM energy_plan WHERE id=?", (pid,)).fetchone()
    if not row:
        raise ValueError("此方案不存在")
    p = dict(row)
    for col in ("runs", "analysis", "points", "evidence", "adoption"):
        raw = p.pop(col+"_json")
        p[col] = json.loads(raw) if raw else None
    p["archive"] = dict(a) if (a := c.execute("SELECT * FROM energy_archive WHERE plan_id=?", (pid,)).fetchone()) else None
    p["reviews"] = [{**dict(r), "metrics": json.loads(r["metrics_json"]), "samples": json.loads(r["samples_json"])} for r in c.execute("SELECT * FROM energy_review WHERE plan_id=? ORDER BY rowid DESC", (pid,))]
    for r in p["reviews"]:
        r.pop("samples_json"); r.pop("metrics_json")
        e = c.execute("SELECT * FROM energy_experience WHERE review_id=?", (r["id"],)).fetchone()
        r["experience"] = dict(e) if e else None
    p["versions"] = [{"id": r["id"], "version": r["version"], "reason": r["reason"], "created_at": r["created_at"], "archived": bool(r["archived"])} for r in c.execute("SELECT p.*,(SELECT count(*) FROM energy_archive a WHERE a.plan_id=p.id) AS archived FROM energy_plan p WHERE family_id=? ORDER BY version", (p["family_id"],))]
    p["experience_uses"] = [dict(r) for r in c.execute("SELECT u.*,e.text,e.known_at FROM energy_experience_use u JOIN energy_experience e ON e.id=u.experience_id WHERE u.plan_id=?", (pid,))]
    p["comparison"] = candidate_summary(p["points"])
    p["money"] = {"available": False, "missing": ["可交易主体与权益", "适用核算规则及费用", "合同、计量和账单"]}
    return p


def candidate_summary(points):
    result = []
    for kind, pv, price in (("日前基线", "baseline_pv", "baseline_price"), ("日内修订", "updated_pv", "updated_price"), ("当前参考", "pv", "price")):
        ps = [p for p in points if p.get(pv) is not None and p.get(price) is not None]
        result.append({"name": kind, "count": len(ps), "power_max": max((p[pv] for p in ps), default=None), "price_min": min((p[price] for p in ps), default=None),
                       "price_max": max((p[price] for p in ps), default=None), "money": None})
    return result


def evidence_for(ctx, points, uses):
    facts = [{"id": "scope", "kind": "scope", "name": "来源与使用边界", "text": "CAISO NP15原型；UTC小时；原始保存结果的事后研究，非已发出申报。", "value": None, "unit": "", "start": None},
             {"id": "money", "kind": "gap", "name": "金额依据缺项", "text": "缺主体权益、适用结算规则和费用，仅提供量价参考。", "value": None, "unit": "", "start": None},
             {"id": "model", "kind": "model", "name": "原模型调用边界", "text": "原工程没有可加载估计器权重；此处使用真实保存预测，不声称重新推理。", "value": None, "unit": "", "start": None}]
    for key, label, unit in (("load_actual_mw", "系统实际负荷", "MW"), ("wind_actual_mw", "风电实际功率", "MW"), ("temperature_2m", "单点再分析温度", "°C"), ("cloud_cover", "单点再分析云量", "%"), ("shortwave_radiation", "单点再分析辐射", "W/m²")):
        valid = [p for p in ctx["points"] if p["actual_visible"] and isinstance(p["values"].get(key), (float, int))]
        if valid:
            peak = max(valid, key=lambda p:p["values"][key])
            facts.append({"id": "background-"+key, "kind": "background", "name": label+" · 当日最大值", "value": peak["values"][key], "unit": unit, "text": "事后背景，只说明同期状态，不是因果贡献或提前可得证明", "start": peak["start"], "source_field": key})
    for i, p in enumerate(points):
        for key, label, unit in (("pv", "功率参考", "MW"), ("price", "价格参考", "美元/MWh"), ("spread", "价差模型输出", "美元/MWh")):
            if p.get(key) is not None:
                facts.append({"id": f"point-{i}-{key}", "kind": "prediction", "name": p["start"][11:16]+" · 原模型"+label, "text": "原工程保存模型结果；人工参考另存，不改写此原值", "value": p[key], "unit": unit, "start": p["start"], "quantity": key})
    for i, u in enumerate(uses):
        if u["decision"] == "used":
            facts.append({"id": "experience-"+str(i), "kind": "experience", "name": "参考案例 · "+{"supported":"样本支持","counterexample":"反例","uncertain":"仍需观察"}[u["kind"]], "text": "人审结论："+{"supported":"样本支持","counterexample":"反例","uncertain":"仍需观察"}[u["kind"]]+"。仅作案例参考。"+u["text"], "value": None, "unit": "", "start": None})
    pv = [p for p in points if p["baseline_pv"] is not None]
    da = [p for p in points if p["baseline_price"] is not None]
    if pv and da:
        peak, low = max(pv,key=lambda p:p["baseline_pv"]), min(da,key=lambda p:p["baseline_price"])
        same = peak["start"] == low["start"]
        facts.append({"id":"relation-peak-low", "kind":"relationship", "name":"出力峰值与日前低价的时间关系", "text":("两者同在"+peak["start"][11:16]+" UTC" if same else "出力峰值在"+peak["start"][11:16]+"，日前低价在"+low["start"][11:16]+" UTC")+"；这是同点关系，不代表因果或成交收益。", "value":None,"unit":"","start":peak["start"]})
    for key, base, title, unit in (("updated_pv","baseline_pv","功率修订差量最大","MW"),("updated_price","baseline_price","价格修订差量最大","美元/MWh")):
        valid = [p for p in points if p[key] is not None and p[base] is not None]
        if valid:
            p = max(valid,key=lambda p:abs(p[key]-p[base]))
            facts.append({"id":"relation-"+key,"kind":"relationship","name":title,"text":"同小时修订值减日前基线；不同任务的量级不混合排序。","value":p[key]-p[base],"unit":unit,"start":p["start"]})
    valid = [p for p in points if p["spread"] is not None]
    if valid:
        for positive, title in ((True,"模型价差为正的小时"),(False,"模型价差为负的小时")):
            count = sum(p["spread"]>0 if positive else p["spread"]<0 for p in valid)
            facts.append({"id":"relation-spread-"+str(positive),"kind":"relationship","name":title,"text":"正值表示模型判断实时实际价差偏向高于日前实际；采用实时参考还需叠加本模型日前价。","value":count,"unit":"小时","start":None})
    return facts


def experience_choices(c, ctx):
    result = []
    for e in c.execute("SELECT * FROM energy_experience ORDER BY rowid DESC LIMIT 80"):
        scope = json.loads(e["scope_json"])
        match = scope.get("source_id") == ctx["source_id"]
        purpose_match=scope.get("purpose")==ctx.get("purpose")
        mode_match=scope.get("mode")==ctx["mode"]
        known = e["known_at"] <= ctx["cutoff"]
        used = match and purpose_match and mode_match and (known or ctx["mode"] == "reconstruction")
        conclusion={"supported":"有共同样本支持，仍需核对本次适用性","counterexample":"反例仅作风险参考","uncertain":"仍需观察，未证实为有效策略"}[e["kind"]]
        result.append({"experience_id": e["id"], "text": e["text"], "decision": "used" if used else "excluded",
                       "reason": (("同源事后研究案例，非当时已知；" if not known else "同源且截止前已确认；")+conclusion+"，只引用案例，不自动采纳策略") if used else "来源不匹配" if not match else "原用途不匹配" if not purpose_match else "研究模式不匹配" if not mode_match else "晚于严格信息截止", "known_at": e["known_at"],"kind":e["kind"],"purpose":scope.get("purpose")})
    return result


def create_plan(path, body, actor, key, *, llm=True, access=None):
    actor = require_actor(actor)
    why = reason(body.get("reason"))
    if body.get("purpose") not in ("day_ahead", "intraday"):
        raise ValueError("请选择日前量价或日内修订用途")
    with opened(path) as c:
        prior = command_result(c, key, actor, body)
        if prior:
            return prior
        ctx = check_context(c, body)
        ctx["purpose"]=body["purpose"]
        runs = run_points(c, ctx["source_id"], ctx["day"],ctx["mode"])
        uses = experience_choices(c, ctx)
        points = []
        for row in ctx["points"]:
            ps = row["predictions"]
            val = lambda k, field="value": (ps[k] or {}).get(field)
            updated = body["purpose"] == "intraday"
            points.append({"start": row["start"], "end": row["end"], "baseline_pv": val("pv_day"), "baseline_price": val("price_day"), "updated_pv": val("pv_update"), "updated_price": val("price_update"),
                           "pv": val("pv_update") if updated and val("pv_update") is not None else val("pv_day"),
                           "price": val("price_update") if updated and val("price_update") is not None else val("price_day"),
                           "spread": val("price_update", "correction"), "model_pv": val("pv_update") if updated and val("pv_update") is not None else val("pv_day"),
                           "model_price": val("price_update") if updated and val("price_update") is not None else val("price_day"), "manual": {}})
        facts = evidence_for(ctx, points, uses)
    from .energy_knowledge import retrieve
    try:
        retrieval = retrieve(path, ctx["source_id"], "光伏 功率 电价 价差 日前 日内 智能体 方案 风险", mode=ctx["mode"], cutoff=ctx["cutoff"], access=access)
        facts += retrieval["facts"]
    except (ValueError, OSError, sqlite3.Error):
        retrieval = {"facts": [], "gaps": ["项目原文检索未完成，保留数值证据；需核对已绑定资料"]}
    selected = [f for f in facts if f["kind"] not in ("prediction","project_document")]
    selected += [f for f in facts if f["kind"]=="project_document"][:3]
    quant = [f for f in facts if f["kind"] == "prediction"]
    # Bound external context; every numeric recommendation stays in the tool-owned point set.
    for quantity in ("pv", "price", "spread"):
        group = [f for f in quant if f.get("quantity") == quantity]
        important = sorted(group, key=lambda f: abs(f["value"]), reverse=True)[:3] + sorted(group, key=lambda f: f["value"])[:2]
        selected += list({f["id"]:f for f in important}.values())
    if llm:
        from . import energy_agent
        from .knowledge_core import Access
        agent_access=access or Access(principal=actor,environments=('research',),scopes=('energy_project',))
        if body.get('agent_run_id'):
            saved=energy_agent.get_result(path,body['agent_run_id'],actor,agent_access)
            scoped=saved['scope']
            if saved['status']!='succeeded' or not saved['can_save_draft'] or scoped.get('plan_id') or any(scoped.get(k)!=ctx[k] for k in ('source_id','day','cutoff','mode','context_key')) or scoped.get('purpose')!=body['purpose']:
                raise ValueError('该研判尚未完成或业务范围已变化，不能保存为当前方案')
            result=saved['result']
        else:
            scope={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')}
            scope.update(purpose=body['purpose'],skill='plan_research',question=why)
            rid=energy_agent.start(path,scope,actor,'plan-agent:'+key,agent_access)
            result=energy_agent.execute(path,rid,agent_access)
        analysis=result['analysis']
        facts=list({f['id']:f for f in facts+result['evidence']}.values())
    else:
        analysis=analyze(selected,{"day":ctx['day'],"mode":ctx['mode'],"purpose":body['purpose'],"cutoff":ctx['cutoff']},enabled=False)
    analysis["retrieval"] = {"gaps": retrieval.get("gaps", []), "document_facts": sum(f['kind']=='project_document' for f in facts), "channels": retrieval.get("channels", [])}
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, body)
        if prior:
            return prior
        check_context(c, body)
        pid, family = ident("plan"), ident("family")
        bundle = ident("bundle")
        c.execute("INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)", (bundle, now(), actor, ctx["source_id"], ctx["day"], ctx["cutoff"], ctx["mode"], body["purpose"], digest({"key": key, "actor": actor, "body": body})))
        chosen = {}
        for module in MODULES:
            run = runs.get(module) if ctx["mode"] == "reconstruction" else None
            chosen[module] = run["id"] if run else None
            c.execute("INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)", (bundle, module, chosen[module], "succeeded" if run else "blocked" if ctx["mode"] == "strict" else "missing", "历史保存结果" if run else "缺严格发布时点与可加载权重" if ctx["mode"] == "strict" else "原工程未保存此日输出"))
        c.execute("INSERT INTO energy_plan VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pid, family, 1, now(), actor, ctx["source_id"], bundle, ctx["day"], ctx["cutoff"], ctx["mode"], body["purpose"], points[0]["start"], points[-1]["end"], encoded(chosen), None, why, encoded(analysis), encoded(points), encoded(facts), None))
        for u in uses:
            c.execute("INSERT INTO energy_experience_use VALUES(?,?,?,?)", (pid, u["experience_id"], u["decision"], u["reason"]))
        action(c, actor, "plan_created", pid, {"analysis_status": analysis["status"], "mode": ctx["mode"], "money": "missing_basis"})
        result = {"plan_id": pid, "message": "研究方案已保存，可核对量价参考和依据后修改"}
        remember(c, key, actor, body, result)
        return result


def revise(c, pid, body, actor):
    p = plan_detail(c, pid)
    require_plan_context(p, body)
    if p["archive"]:
        raise ValueError("已归档版本不可修改，请保留原有记录")
    latest = c.execute("SELECT max(version) FROM energy_plan WHERE family_id=?", (p["family_id"],)).fetchone()[0]
    if latest != p["version"]:
        raise ValueError("此版本已有后续修改，请先查看最新版本")
    why = reason(body.get("reason"))
    changes = body.get("changes")
    if not isinstance(changes, list) or not changes or len(changes) > 24:
        raise ValueError("请选择要修改的小时，最多一次修改全天二十四个小时")
    bytime = {x["start"]: x for x in p["points"]}
    seen = set()
    effective = 0
    for change in changes:
        if not isinstance(change,dict):
            raise ValueError("每个修改项须指定小时与要修改的参考数值")
        if set(change) - {"start", "pv", "price"}:
            raise ValueError("只能修改功率和价格参考，不可修改模型输出")
        start = instant(change["start"])
        if start not in bytime or start in seen:
            raise ValueError("修改时段重复或不属于当前方案")
        seen.add(start)
        point = bytime[start]
        for field in ("pv", "price"):
            if field not in change:
                continue
            v = finite(change[field])
            if field == "pv" and v < 0:
                raise ValueError("人工功率参考不可为负；原始负值仍保留在原件")
            original = point["model_"+field]
            if original is None:
                raise ValueError("此分项缺模型参考，不能用人工数值冒充补齐模型")
            if v == point[field]:
                continue
            effective += 1
            point[field] = v
            point["manual"][field] = {"original": original, "value": v, "delta": v-original, "reason": why, "actor": actor}
    if not effective:
        raise ValueError("没有有效数值变更，不另存空版本")
    new_id = ident("plan")
    facts = [f for f in p["evidence"] if f["kind"] != "manual"]
    for point in p["points"]:
        for field, m in point["manual"].items():
            for metric, value, title in (("value", m["value"], "当前采用值"), ("delta", m["delta"], "相对模型差量")):
                facts.append({"id": "manual-"+digest([point["start"], field, metric])[:16], "kind": "manual", "name": point["start"][11:16]+(" · 人工功率" if field == "pv" else " · 人工价格")+title, "value": value, "unit": "MW" if field == "pv" else "美元/MWh", "text": m["reason"], "start": point["start"]})
    c.execute("INSERT INTO energy_plan VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (new_id, p["family_id"], p["version"]+1, now(), actor, p["source_id"], p["bundle_id"], p["day"], p["cutoff_at"], p["mode"], p["purpose"], p["coverage_start"], p["coverage_end"], encoded(p["runs"]), pid, why, encoded({**p["analysis"], "manual_revision": True}), encoded(p["points"]), encoded(facts), encoded(candidate_summary(p["points"]))))
    c.execute("INSERT INTO energy_experience_use SELECT ?,experience_id,decision,reason FROM energy_experience_use WHERE plan_id=?", (new_id, pid))
    action(c, actor, "plan_revised", new_id, {"parent": pid, "reason": why, "changes": changes})
    return {"plan_id": new_id, "message": "人工参考已另存新版本，原模型输出保持可追溯"}


def require_plan_context(p, body):
    expected = {"source_id": p["source_id"], "day": p["day"], "cutoff": p["cutoff_at"], "mode": p["mode"]}
    given = {k: instant(body[k]) if k == "cutoff" and k in body else body.get(k) for k in expected}
    if given != expected:
        raise ValueError("当前日期或信息截止与方案快照不同，请回到该方案上下文操作")


def archive(c, pid, body, actor):
    p = plan_detail(c, pid)
    require_plan_context(p, body)
    why = reason(body.get("reason"))
    if body.get("confirmed") is not True:
        raise ValueError("请明确确认归档当前版本")
    if p["archive"]:
        raise ValueError("当前版本已归档")
    if not any(x["pv"] is not None or x["price"] is not None for x in p["points"]):
        raise ValueError("缺少可归档的量价结果；缺项报告保留，不能标为已完成方案")
    latest = c.execute("SELECT max(version) FROM energy_plan WHERE family_id=?", (p["family_id"],)).fetchone()[0]
    if latest != p["version"]:
        raise ValueError("此方案已有更新版本，请核对后再归档")
    c.execute("INSERT INTO energy_archive VALUES(?,?,?,?,?)", (pid, now(), actor, why, digest({k: p[k] for k in ("points", "runs", "evidence", "analysis")})))
    action(c, actor, "plan_archived", pid, {"reason": why})
    return {"plan_id": pid, "message": "当前版本已确认归档，可进行同区间复盘"}


def metrics(samples, field):
    paired = [x for x in samples if x[field+"_actual"] is not None and x.get(field) is not None and x.get("model_"+field) is not None]
    if not paired:
        return {"count": 0, "model_mae": None, "reference_mae": None, "change": None}
    model = sum(abs(x[field+"_actual"]-x["model_"+field]) for x in paired)/len(paired)
    ref = sum(abs(x[field+"_actual"]-x[field]) for x in paired)/len(paired)
    return {"count": len(paired), "model_mae": model, "reference_mae": ref, "change": ref-model}


def review(c, pid, body, actor):
    p = plan_detail(c, pid)
    require_plan_context(p, body)
    if not p["archive"]:
        raise ValueError("请先确认归档，再对固定版本复盘")
    observed = instant(body["observed_until"])
    samples = []
    price_key = "dam_lmp" if p["purpose"] == "day_ahead" else "rt_lmp"
    for point in p["points"]:
        row = c.execute("SELECT * FROM energy_interval WHERE source_id=? AND start_at=?", (p["source_id"], point["start"])).fetchone()
        values = json.loads(row["values_json"])
        available = row["available_at"] is not None and row["available_at"] <= observed if p["mode"] == "strict" else row["end_at"] <= observed
        actual = values.get("solar_actual_mw") if available else None
        samples.append({**point, "pv_actual": max(0, actual) if actual is not None else None, "raw_pv_actual": actual,
                        "price_actual": values.get(price_key) if available else None,
                        "spread_actual": values.get("rt_minus_da_lmp") if available else None,
                        "baseline_pv_error": point["baseline_pv"]-max(0, actual) if actual is not None and point["baseline_pv"] is not None else None,
                        "updated_pv_error": point["updated_pv"]-max(0, actual) if actual is not None and point["updated_pv"] is not None else None,
                        "reference_pv_error": point["pv"]-max(0, actual) if actual is not None and point["pv"] is not None else None,
                        "price_error_parts": {"day": point["baseline_price"]-values.get("dam_lmp"), "spread": point["spread"]-values.get("rt_minus_da_lmp"),"manual":point["price"]-point["model_price"] if point["price"] is not None and point["model_price"] is not None else None} if p["purpose"]=="intraday" and available and values.get("dam_lmp") is not None and values.get("rt_minus_da_lmp") is not None and point["baseline_price"] is not None and point["spread"] is not None else None})
    summary = {"pv": metrics(samples, "pv"), "price": metrics(samples, "price")}
    if not any(x["count"] for x in summary.values()):
        raise ValueError("当前观察范围没有同点实际值，不能生成成功复盘")
    sh = digest({"source": source(c, p["source_id"])["content_hash"], "samples": samples, "observed_until": observed})
    prior = c.execute("SELECT id FROM energy_review WHERE plan_id=? AND source_hash=?", (pid, sh)).fetchone()
    rid = prior["id"] if prior else ident("review")
    if not prior:
        c.execute("INSERT INTO energy_review VALUES(?,?,?,?,?,?,?,?,?)", (rid, pid, now(), actor, observed, p["mode"], encoded(samples), encoded(summary), sh))
        action(c, actor, "review_created", rid, {"plan_id": pid, "matched": {k: v["count"] for k, v in summary.items()}})
    return {"plan_id": pid, "review_id": rid, "message": "同区间复盘已保存，模型、修订与人工参考分别比较"}


def confirm_review(c, rid, body, actor):
    r = c.execute("SELECT * FROM energy_review WHERE id=?", (rid,)).fetchone()
    if not r:
        raise ValueError("此复盘不存在")
    p = plan_detail(c, r["plan_id"])
    require_plan_context(p, body)
    why = reason(body.get("reason"))
    text = reason(body.get("text"))
    if body.get("confirmed") is not True:
        raise ValueError("请确认将复盘意见留作研究经验")
    if c.execute("SELECT 1 FROM energy_experience WHERE review_id=?", (rid,)).fetchone():
        raise ValueError("此复盘已确认经验，请勿重复确认")
    ms = json.loads(r["metrics_json"])
    if not any(v["count"] for v in ms.values()):
        raise ValueError("没有有效配对样本，不能生成经验")
    kind = body.get("kind")
    if kind not in ("supported", "counterexample", "uncertain"):
        raise ValueError("请选择经验的核对结论")
    eid = ident("experience")
    t = now()
    c.execute("INSERT INTO energy_experience VALUES(?,?,?,?,?,?,?,?,?)", (eid, rid, t, t, actor, why, kind, text, encoded({"source_id": p["source_id"], "mode": p["mode"], "purpose": p["purpose"], "metrics": ms})))
    action(c, actor, "experience_confirmed", eid, {"review_id": rid, "reason": why})
    return {"plan_id": p["id"], "experience_id": eid, "message": "经验已确认，后续同源研究会显示引用或排除理由"}


def mutate(path, kind, oid, body, actor, key):
    require_actor(actor)
    payload = {"kind": kind, "id": oid, "body": body}
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, payload)
        if prior:
            return prior
        fn = {"revise": revise, "archive": archive, "review": review, "confirm_review": confirm_review}.get(kind)
        if fn is None:
            raise ValueError("业务操作不存在")
        result = fn(c, oid, body, actor)
        remember(c, key, actor, payload, result)
        return result
