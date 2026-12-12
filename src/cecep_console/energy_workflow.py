"""Versioned quantity/price research: select results, edit, archive, review, learn."""
from __future__ import annotations

import json
import math
import sqlite3
from .energy_contracts import MODULES, finite, hours, instant, require_actor
from .energy_store import opened, now, ident, digest, encoded, action, command_result, remember, source
from .energy_views import context, run_points
from .energy_guidance import analyze
from .energy_business_materials import contains,business_facts,inactive_analysis,require_business_facts,NOTICE


def reason(value):
    if not isinstance(value, str) or not 3 <= len(value.strip()) <= 1200:
        raise ValueError("请填写至少三个字的业务理由")
    return value.strip()


def check_context(c, body):
    if any(not isinstance(body.get(k),str) or not body[k] for k in ("source_id", "day", "cutoff", "mode", "context_key")):
        raise ValueError("请选择完整的来源、业务日期、信息截止与研究模式")
    from .energy_context import checked_context
    ctx = checked_context(c, body)
    from .energy_time_policy import analysis_intent
    ctx['analysis_intent']=analysis_intent(body)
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
    if contains(p['evidence']):
        p['evidence']=business_facts(p['evidence']);p['analysis']=inactive_analysis(p['analysis']);p['reason']=NOTICE
    p["archive"] = dict(a) if (a := c.execute("SELECT * FROM energy_archive WHERE plan_id=?", (pid,)).fetchone()) else None
    p["reviews"] = [{**dict(r), "metrics": json.loads(r["metrics_json"]), "samples": json.loads(r["samples_json"])} for r in c.execute("SELECT * FROM energy_review WHERE plan_id=? ORDER BY rowid DESC", (pid,))]
    for r in p["reviews"]:
        r.pop("samples_json"); r.pop("metrics_json")
        e = c.execute("SELECT * FROM energy_experience WHERE review_id=?", (r["id"],)).fetchone()
        r["experience"] = dict(e) if e else None
    p["versions"] = [{"id": r["id"], "version": r["version"], "reason": r["reason"], "created_at": r["created_at"], "archived": bool(r["archived"])} for r in c.execute("SELECT p.*,(SELECT count(*) FROM energy_archive a WHERE a.plan_id=p.id) AS archived FROM energy_plan p WHERE family_id=? ORDER BY version", (p["family_id"],))]
    p["experience_uses"] = [dict(r) for r in c.execute("SELECT u.*,e.text,e.known_at,e.kind FROM energy_experience_use u JOIN energy_experience e ON e.id=u.experience_id WHERE u.plan_id=?", (pid,))]
    from .energy_lifecycle import case_state
    for use in p["experience_uses"]:
        use["current_lifecycle"]=case_state(c,use["experience_id"])
    p["comparison"] = candidate_summary(p["points"])
    from .energy_research_comparison import compare as research_compare
    p['research_comparison']=research_compare(p)
    for review in p['reviews']:
        review['research_comparison']=research_compare(p,review)
    p["money"] = {"available": False, "missing": ["可交易主体与权益", "适用核算规则及费用", "合同、计量和账单"]}
    from .energy_simulation_effects import plan_scope
    p['simulation']=plan_scope(c,p)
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
    if ctx.get('simulation'):
        facts[0]['text']='本轮逐时揭示业务仿真；按冻结输入截止引用新预测，不代表真实市场申报。'
        facts[2]['text']='只引用此轮真实调用保存的模型输出；缺输入或资产的分项保留缺项，不读取原D日曲线补齐。'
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
        parent=c.execute('SELECT p.evidence_json FROM energy_review r JOIN energy_plan p ON p.id=r.plan_id WHERE r.id=?',(e['review_id'],)).fetchone()
        if parent and contains(json.loads(parent['evidence_json'])):
            result.append({'experience_id':e['id'],'text':'该案例的原分析已停用，不带入当前业务','decision':'excluded','reason':'源方案引用了已排除的开发资料','known_at':e['known_at'],'kind':e['kind'],'purpose':None,'lifecycle':None})
            continue
        scope = json.loads(e["scope_json"])
        match = scope.get("source_id") == ctx["source_id"]
        purpose_match=scope.get("purpose")==ctx.get("purpose")
        mode_match=scope.get("mode")==ctx["mode"]
        known = e["known_at"] <= ctx["cutoff"]
        if ctx.get('simulation'):
            same_round=scope.get('simulation_id')==ctx['simulation']['id']
            known=same_round and scope.get('simulated_confirmed_at','~')<=ctx['cutoff']
        used = match and purpose_match and mode_match and (known or ctx["mode"] == "reconstruction" and not ctx.get('simulation'))
        from .energy_lifecycle import eligibility
        lifecycle=eligibility(c,e["id"],ctx) if match else None
        lifecycle_blocked=bool(used and lifecycle and not lifecycle["usable"])
        used=used and not lifecycle_blocked
        conclusion={"supported":"有共同样本支持，仍需核对本次适用性","counterexample":"反例仅作风险参考","uncertain":"仍需观察，未证实为有效策略"}[e["kind"]]
        result.append({"experience_id": e["id"], "text": e["text"] if match else "其他来源的经验，未带入本次分析", "decision": "used" if used else "excluded",
                       "reason": (("同源事后研究案例，非当时已知；" if not known else "同源且截止前已确认；")+conclusion+"，只引用案例，不自动采纳策略") if used else lifecycle["reason"] if lifecycle_blocked else "来源不匹配" if not match else "原用途不匹配" if not purpose_match else "研究模式不匹配" if not mode_match else "晚于严格信息截止", "known_at": e["known_at"],"kind":e["kind"],"purpose":scope.get("purpose"),"lifecycle":lifecycle})
    return result


def create_plan(path, body, actor, key, *, llm=True, access=None):
    actor = require_actor(actor)
    from .energy_auto_plan import guard as guard_automatic_plan
    why = reason(body.get("reason"))
    if body.get("purpose") not in ("day_ahead", "intraday"):
        raise ValueError("请选择日前量价或日内修订用途")
    with opened(path) as c:
        prior = command_result(c, key, actor, body)
        if prior:
            return prior
        guard_automatic_plan(c, body)
        ctx = check_context(c, body)
        ctx["purpose"]=body["purpose"]
        from .energy_time_policy import restrict_stage
        restrict_stage(ctx,body['purpose'])
        if ctx['analysis_intent']=='decision' and not any(x['count'] for x in ctx['coverage']):
            raise ValueError('当前缺少通过截止核验的预测，不能生成事前可执行方案；原结果仍可独立研究')
        from .energy_context import retained_runs
        runs = retained_runs(c, ctx, {x["key"]: x["run_id"] if x['count'] else None for x in ctx["coverage"]})
        uses = experience_choices(c, ctx)
        points = []
        from .energy_plan_risk import price_anchor
        for row in ctx["points"]:
            ps = row["predictions"]
            val = lambda k, field="value": (ps[k] or {}).get(field)
            updated = body["purpose"] == "intraday"
            points.append({"start": row["start"], "end": row["end"], "baseline_pv": val("pv_day"), "baseline_price": val("price_day"), "updated_pv": val("pv_update"), "updated_price": val("price_update"),
                           "pv": val("pv_update") if updated and val("pv_update") is not None else val("pv_day"),
                           "price": val("price_update") if updated and val("price_update") is not None else val("price_day"),
                           "spread": val("price_update", "correction"), "model_pv": val("pv_update") if updated and val("pv_update") is not None else val("pv_day"),
                           "model_price": val("price_update") if updated and val("price_update") is not None else val("price_day"),
                           "price_anchor":price_anchor(row,purpose=body["purpose"],mode=ctx["mode"]), "manual": {}})
        plan_input=None
        if ctx.get('simulation'):
            from .energy_simulation_plan import make_plan_input
            plan_input=make_plan_input(ctx,body['purpose'])
            points=plan_input['points']
        facts = evidence_for(ctx, points, uses)
        if plan_input:
            facts=[f for f in facts if f['kind']!='prediction']+plan_input['evidence_facts']
        from .energy_risk import context_report, evidence_facts
        risk_snapshot = None if plan_input else context_report(c, ctx["source_id"], ctx["day"], ctx["cutoff"], ctx["mode"], run_ids={k: r["id"] for k, r in runs.items()})
        if risk_snapshot: facts += evidence_facts(risk_snapshot)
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
            if ctx.get('bundle_id'):scope['bundle_id']=ctx['bundle_id']
            scope.update(purpose=body['purpose'],skill='plan_research',question=why)
            if ctx.get('simulation'):
                from .energy_agent_tools import analysis_start
                scope['selected_start']=analysis_start(ctx,body['purpose'])
            rid=energy_agent.start(path,scope,actor,'plan-agent:'+key,agent_access)
            result=energy_agent.execute(path,rid,agent_access)
        require_business_facts(result.get('evidence'))
        if result.get('analysis',{}).get('material_excluded'):raise ValueError(NOTICE)
        analysis=result['analysis']
        facts=list({f['id']:f for f in facts+result['evidence']}.values())
    else:
        analysis=analyze(selected,{"day":ctx['day'],"mode":ctx['mode'],"purpose":body['purpose'],"cutoff":ctx['cutoff']},enabled=False)
    analysis["retrieval"] = {"gaps": retrieval.get("gaps", []), "document_facts": sum(f['kind']=='project_document' for f in facts), "channels": retrieval.get("channels", [])}
    analysis["risk_snapshot"] = risk_snapshot
    analysis['intent']=ctx['analysis_intent']
    analysis['reference_digest']=digest(points)
    if plan_input:
        analysis['simulation_basis']=plan_input['basis']
        analysis['missing_items']=plan_input['missing']
        analysis['simulated_adoption']=True
    decision_points=[p for p in points if p['start']>=ctx['cutoff']] if plan_input else [p for p in points if p['start']>ctx['cutoff']]
    complete=bool(decision_points) and all(p['pv'] is not None and p['price'] is not None for p in decision_points)
    analysis['decision_eligible']=ctx['analysis_intent']=='decision' and complete
    analysis['decision_qualification']={'complete_reference':complete,'future_points':len(decision_points),
        'paired_points':sum(p['pv'] is not None and p['price'] is not None for p in decision_points),
        'execution_authorized':False,'reason':'量价参考完整仍须核对规则、权限与人工确认' if complete else '未来范围量价参考未完整配对，仅保留不完整草案'}
    from .energy_plan_risk import evaluate as evaluate_plan_risk, facts as plan_risk_facts
    analysis['adopted_risk']=evaluate_plan_risk(points,purpose=body['purpose'],cutoff=ctx['cutoff'],intent=ctx['analysis_intent'])
    if plan_input:
        from .energy_simulation_risk import report
        ctx['analysis_reference_digest']=digest(points)
        analysis['adopted_risk']=report(ctx,body['purpose'],points=points)
    facts+=plan_risk_facts(analysis['adopted_risk'])
    analysis["input_selection"] = {"bundle_id": body.get("bundle_id"), "context_key": ctx["context_key"]}
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, body)
        if prior:
            return prior
        guard_automatic_plan(c, body)
        check_context(c, body)
        pid, family = ident("plan"), ident("family")
        bundle = ident("bundle")
        c.execute("INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)", (bundle, now(), actor, ctx["source_id"], ctx["day"], ctx["cutoff"], ctx["mode"], body["purpose"], digest({"key": key, "actor": actor, "body": body})))
        chosen = {}
        for module in MODULES:
            run = runs.get(module)
            chosen[module] = run["id"] if run else None
            c.execute("INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)", (bundle, module, chosen[module], "succeeded" if run else "blocked" if ctx["mode"] == "strict" else "missing", "历史保存结果" if run else "缺严格发布时点与可加载权重" if ctx["mode"] == "strict" else "原工程未保存此日输出"))
        if ctx.get('simulation'):
            from .energy_simulation_effects import BINDING
            action(c,actor,BINDING,bundle,{**ctx['simulation'],'session_id':ctx['simulation']['id'],'cutoff':ctx['cutoff']})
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
    if p["archive"] and not p.get('simulation'):
        raise ValueError("已归档版本不可修改，请保留原有记录")
    latest = c.execute("SELECT max(version) FROM energy_plan WHERE family_id=?", (p["family_id"],)).fetchone()[0]
    if latest != p["version"]:
        raise ValueError("此版本已有后续修改，请先查看最新版本")
    why = reason(body.get("reason"))
    changes = body.get("changes")
    if not isinstance(changes, list) or not changes or len(changes) > 24:
        raise ValueError("请选择要修改的小时，最多一次修改全天二十四个小时")
    from .energy_business_clock import guard_adjustment
    plan_intent=p["analysis"].get("intent","decision" if p["mode"]=="strict" else "retrospective")
    adjustment_intent=body.get("adjustment_intent","execution" if plan_intent=="decision" else "counterfactual")
    if plan_intent!="decision" and adjustment_intent=="execution":
        raise ValueError("事后研究方案只能另存反事实研究，不能转为执行调整")
    if any(not isinstance(x,dict) or not isinstance(x.get("start"),str) for x in changes):
        raise ValueError("每个修改项须指定当前方案内的小时")
    from .energy_simulation_effects import guard_plan
    simulation_scope=guard_plan(c,p,body,[instant(x['start']) for x in changes])
    clock={'required_annotation':{'simulated_adoption':True,'counterfactual':False}} if simulation_scope else guard_adjustment(c,{"plan_id":pid,"source_id":p["source_id"],"family_id":p["family_id"]},
                           [x["start"] for x in changes],intent=adjustment_intent)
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
        from .energy_time_policy import guard_edit
        guard_edit(start,p['cutoff_at'],intent=p['analysis'].get('intent','decision' if p['mode']=='strict' else 'retrospective'),purpose=p['purpose'])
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
            previous=point[field]
            point[field] = v
            point["manual"][field] = {"original": original, "value": v, "delta": v-original, "reason": why, "actor": actor,
                                      'previous_adopted_value':previous,'adopted_change':v-previous if previous is not None else None,'model_difference':v-original}
    if not effective:
        raise ValueError("没有有效数值变更，不另存空版本")
    new_id = ident("plan")
    facts = [f for f in p["evidence"] if f["kind"] not in ("manual","adopted_risk")]
    for point in p["points"]:
        for field, m in point["manual"].items():
            for metric, value, title in (("value", m["value"], "当前采用值"), ("delta", m["delta"], "相对模型差量")):
                facts.append({"id": "manual-"+digest([point["start"], field, metric])[:16], "kind": "manual", "name": point["start"][11:16]+(" · 人工功率" if field == "pv" else " · 人工价格")+title, "value": value, "unit": "MW" if field == "pv" else "美元/MWh", "text": m["reason"], "start": point["start"]})
    revised_analysis={**p["analysis"],"manual_revision":True,**clock["required_annotation"]}
    from .energy_plan_risk import evaluate as evaluate_plan_risk, facts as plan_risk_facts
    revised_analysis['adopted_risk']=evaluate_plan_risk(p['points'],purpose=p['purpose'],cutoff=p['cutoff_at'],
        intent=plan_intent,parent=p['analysis'].get('adopted_risk'),analysis_current=False)
    if simulation_scope:
        from .energy_context import bundle_context
        from .energy_simulation_risk import report
        scope_ctx=bundle_context(c,p['bundle_id'])
        scope_ctx['simulation']['business_time']=simulation_scope['current_business_time'];scope_ctx['cutoff']=simulation_scope['current_business_time']
        scope_ctx['analysis_current']=False
        revised_analysis['adopted_risk']=report(scope_ctx,p['purpose'],previous=p['analysis'].get('adopted_risk'),points=p['points'])
    facts+=plan_risk_facts(revised_analysis['adopted_risk'])
    if clock["required_annotation"]["counterfactual"]:
        revised_analysis["decision_eligible"]=False
    family,version,parent=(ident('family'),1,None) if p['archive'] else (p['family_id'],p['version']+1,pid)
    c.execute("INSERT INTO energy_plan VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (new_id, family, version, now(), actor, p["source_id"], p["bundle_id"], p["day"], p["cutoff_at"], p["mode"], p["purpose"], p["coverage_start"], p["coverage_end"], encoded(p["runs"]), parent, why, encoded(revised_analysis), encoded(p["points"]), encoded(facts), encoded(candidate_summary(p["points"]))))
    from .energy_plan_business import inherit
    inherit(c,pid,new_id,actor)
    if p['archive']:action(c,actor,'simulation_plan_forked_from_archive',new_id,{'archived_plan_id':pid,'session_id':simulation_scope['id'],'decision_time':simulation_scope['current_business_time'],'future_starts':[x['start'] for x in changes]})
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
    from .energy_simulation_effects import guard_plan
    simulation_scope=guard_plan(c,p,body)
    if p["analysis"].get("material_excluded"):raise ValueError(NOTICE)
    if (p['mode']=='strict' or simulation_scope) and (p['analysis'].get('manual_revision') or p['analysis'].get('reference_digest')!=digest(p['points'])):
        raise ValueError('当前采用值尚无匹配的新分析，不能归档为已核对事前方案')
    if not any(x["pv"] is not None or x["price"] is not None for x in p["points"]):
        raise ValueError("缺少可归档的量价结果；缺项报告保留，不能标为已完成方案")
    latest = c.execute("SELECT max(version) FROM energy_plan WHERE family_id=?", (p["family_id"],)).fetchone()[0]
    if latest != p["version"]:
        raise ValueError("此方案已有更新版本，请核对后再归档")
    from .energy_plan_checks import require_adoption_checks
    require_adoption_checks(c, pid)
    from .energy_plan_business import require_archive,archived
    business_draft=require_archive(c,p,body)
    from .energy_adoption_scope import require as require_scope
    require_scope(p,business_draft,body)
    future=None
    if simulation_scope:
        from .energy_simulation_effects import adoption_window
        window=adoption_window(p['points'],p['purpose'],simulation_scope['current_business_time'])
        if not window['allowed']:raise ValueError(window['reason'])
        selection=body.get('adoption_scope','revised_only' if p['purpose']=='intraday' else 'day_ahead')
        if selection not in (('revised_only','with_retained') if p['purpose']=='intraday' else ('day_ahead',)):
            raise ValueError('请选择本次实际采用范围')
        if selection=='with_retained' and body.get('retained_confirmed') is not True:
            raise ValueError('请明确确认：修订范围外沿用日前参考，不计为新的日内预测')
        future=window['eligible_starts'] if selection=='with_retained' else window['starts']
    if business_draft:
        from .energy_contract_ledger import check
        check(c,p,business_draft,future if future is not None else [x['start'] for x in p['points']])
    c.execute("INSERT INTO energy_archive VALUES(?,?,?,?,?)", (pid, now(), actor, why, digest({k: p[k] for k in ("points", "runs", "evidence", "analysis")})))
    archived(c,pid,business_draft,actor,why)
    if business_draft:
        from .energy_contract_ledger import allocation_state
        allocation_state(c,p,business_draft,'adopted',actor,why)
    action(c, actor, "plan_archived", pid, {"reason": why})
    if simulation_scope:
        action(c,actor,'simulation_adoption_confirmed_v1',pid,{'session_id':simulation_scope['id'],'plan_id':pid,'starts':future,
            'scope_protocol':'explicit_revision_and_retention_v1','adoption_scope':selection,
            'revised_starts':[s for s in window['revised_starts'] if s in future],
            'retained_starts':[s for s in window['retained_starts'] if s in future] if p['purpose']=='intraday' else [],
            'simulated_confirmed_at':simulation_scope['current_business_time'],'actual_confirmed_at':now(),'reason':why,'market_submission_confirmed':False})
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
    simulation_scope=p.get('simulation')
    if simulation_scope and observed>simulation_scope['current_business_time']:
        raise ValueError('观察截止不能越过本轮模拟业务时钟，未来实际尚未揭示')
    samples = []
    price_key = "dam_lmp" if p["purpose"] == "day_ahead" else "rt_lmp"
    from .energy_observations import observation_values
    metadata=source(c,p['source_id'])['metadata']
    for point in p["points"]:
        row = c.execute("SELECT * FROM energy_interval WHERE source_id=? AND start_at=?", (p["source_id"], point["start"])).fetchone()
        raw_values=json.loads(row['values_json'])
        if p['mode']=='strict':
            from .energy_time_policy import qualify_field
            timing=json.loads(row['availability_json'])
            visible={f['key']:qualify_field(raw_values.get(f['key']),f,timing.get(f['key']),target_start=row['start_at'],target_end=row['end_at'],cutoff=observed)['value'] for f in metadata['fields']}
            identities={f['key']:raw_values.get(f['key']) for f in metadata['fields'] if f.get('role') in ('timestamp','identity','location') or f['key'] in ('node','hub')}
            values=observation_values(metadata,{**visible,**identities})['values']
            available=True  # Every value has already passed its own release check.
        elif simulation_scope:
            from .energy_simulation import get_session
            from .energy_simulation_time import disclose
            policy=get_session(c,simulation_scope['id'])['policy']
            values=observation_values(metadata,disclose(row,observed,policy)['values'])['values']
            available=row['end_at']<=observed
        else:
            values=observation_values(metadata,raw_values)['values']
            available=row['end_at']<=observed
        actual = values.get("solar_actual_mw") if available else None
        residual_row=c.execute("SELECT q.correction FROM energy_prediction q JOIN energy_run r ON r.id=q.run_id WHERE q.run_id=? AND q.start_at=? AND r.source_id=? AND r.module='pv_update'",(p["runs"].get("pv_update"),point["start"],p["source_id"])).fetchone()
        samples.append({**point, "pv_actual": max(0, actual) if actual is not None else None, "raw_pv_actual": actual,
                        "price_actual": values.get(price_key) if available else None,
                        "day_price_actual":values.get("dam_lmp") if available else None,
                        "rt_price_actual":values.get("rt_lmp") if available else None,
                        "power_residual_prediction":residual_row["correction"] if residual_row else None,
                        "power_residual_actual":max(0,actual)-point["baseline_pv"] if actual is not None and point["baseline_pv"] is not None else None,
                        "spread_actual": values.get("rt_minus_da_lmp") if available else None,
                        "baseline_pv_error": point["baseline_pv"]-max(0, actual) if actual is not None and point["baseline_pv"] is not None else None,
                        "updated_pv_error": point["updated_pv"]-max(0, actual) if actual is not None and point["updated_pv"] is not None else None,
                        "reference_pv_error": point["pv"]-max(0, actual) if actual is not None and point["pv"] is not None else None,
                        "price_error_parts": {"day": point["baseline_price"]-values.get("dam_lmp"), "spread": point["spread"]-values.get("rt_minus_da_lmp"),"manual":point["price"]-point["model_price"] if point["price"] is not None and point["model_price"] is not None else None} if p["purpose"]=="intraday" and available and values.get("dam_lmp") is not None and values.get("rt_minus_da_lmp") is not None and point["baseline_price"] is not None and point["spread"] is not None else None})
    summary = {"pv": metrics(samples, "pv"), "price": metrics(samples, "price")}
    if not any(x["count"] for x in summary.values()):
        raise ValueError("当前观察范围没有同点实际值，不能生成成功复盘")
    from .energy_risk import error_statistics
    targets={}
    for key,name,unit,predicted,actual_key in (
        ("pv_baseline","日前功率","MW","baseline_pv","pv_actual"),
        ("pv_residual","原始功率残差","MW","power_residual_prediction","power_residual_actual"),
        ("pv_updated","日内更新功率","MW","updated_pv","pv_actual"),
        ("pv_reference","人工采用功率","MW","pv","pv_actual"),
        ("price_day","日前模型价格","美元/MWh","baseline_price","day_price_actual"),
        ("price_spread","实时减日前价差","美元/MWh","spread","spread_actual"),
        ("price_updated","加回后的实时价格","美元/MWh","updated_price","rt_price_actual"),
        ("price_reference","当前采用价格","美元/MWh","price","price_actual"),
    ):
        targets[key]={"name":name,"unit":unit,**error_statistics([(s.get(predicted),s.get(actual_key)) for s in samples])}
    summary["targets"]=targets
    summary["protocol"]="separate_targets_v1"
    from .energy_project_metrics import review_metrics
    summary["project_metrics"]=review_metrics(samples,body.get('direction_policy'))
    sh = digest({"source": source(c, p["source_id"])["content_hash"], "samples": samples, "observed_until": observed,"protocol":summary["protocol"],"metrics_contract":summary["project_metrics"]["contract"],"direction_policy":body.get('direction_policy')})
    prior = c.execute("SELECT id FROM energy_review WHERE plan_id=? AND source_hash=?", (pid, sh)).fetchone()
    rid = prior["id"] if prior else ident("review")
    if not prior:
        c.execute("INSERT INTO energy_review VALUES(?,?,?,?,?,?,?,?,?)", (rid, pid, now(), actor, observed, p["mode"], encoded(samples), encoded(summary), sh))
        action(c, actor, "review_created", rid, {"plan_id": pid, "matched": {k: summary[k]["count"] for k in ("pv","price")},"target_counts":{k:v["count"] for k,v in targets.items()},"protocol":summary["protocol"]})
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
    if not any(ms.get(k,{}).get("count",0) for k in ("pv","price")):
        raise ValueError("没有有效配对样本，不能生成经验")
    kind = body.get("kind")
    if kind not in ("supported", "counterexample", "uncertain"):
        raise ValueError("请选择经验的核对结论")
    eid = ident("experience")
    t = now()
    scope={"source_id": p["source_id"], "mode": p["mode"], "purpose": p["purpose"], "metrics": ms}
    if p.get('simulation'):scope.update(simulation_id=p['simulation']['id'],simulated_confirmed_at=p['simulation']['current_business_time'])
    c.execute("INSERT INTO energy_experience VALUES(?,?,?,?,?,?,?,?,?)", (eid, rid, t, t, actor, why, kind, text, encoded(scope)))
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
