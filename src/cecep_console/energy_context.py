"""Immutable forecast selections shared by pages, agents, plans and input views."""
import json

from .energy_contracts import MODULES, digest, instant, require_actor
from .energy_store import action, command_result, ident, now, opened, remember
from .energy_views import context


def retained_runs(c, scope, references):
    if set(references) - set(MODULES):
        raise ValueError("固定结果含未知任务，不能混用预测")
    selected = {}
    for module, rid in references.items():
        if rid is None:
            continue
        r = c.execute("SELECT * FROM energy_run WHERE id=?", (rid,)).fetchone()
        if not r or (r["source_id"], r["day"], r["mode"], r["module"]) != (scope["source_id"], scope["day"], scope["mode"], module):
            raise ValueError("固定预测与来源、日期或任务不一致")
        if module.endswith("update") and r["baseline_id"] != references.get("pv_day" if module == "pv_update" else "price_day"):
            raise ValueError("固定修订与原日前基线不一致")
        selected[module] = dict(r)
    return selected


def bundle_context(c, bundle_id):
    row = c.execute("SELECT * FROM energy_bundle WHERE id=?", (bundle_id,)).fetchone()
    if not row:
        raise ValueError("此固定结果不存在，请从已保存方案或预测记录重新进入")
    ctx = context(c, row["source_id"], row["day"], row["cutoff_at"], row["mode"])
    refs = {m["module"]: m["run_id"] for m in c.execute("SELECT * FROM energy_bundle_module WHERE bundle_id=?", (bundle_id,))}
    if set(refs) != set(MODULES):
        raise ValueError("此固定结果的任务目录不完整，不能改用最新预测补齐")
    runs = retained_runs(c, ctx, refs)
    from .energy_prediction_qualification import qualified_run
    qualified={k for k,r in runs.items() if ctx['mode']!='strict' or qualified_run(c,r,ctx['cutoff'])}
    points = {module: {p["start_at"]: dict(p) for p in c.execute("SELECT * FROM energy_prediction WHERE run_id=?", (r["id"],))}
              for module, r in runs.items()}
    joint_modules={module for module,r in runs.items() if json.loads(r['input_json']).get('joint_protocol')}
    for p in ctx["points"]:
        p["predictions"] = {}
        for module in MODULES:
            saved = points.get(module, {}).get(p["start"])
            p["predictions"][module] = {"value": saved["predicted"], "raw": saved["raw_prediction"], "baseline": saved["baseline_value"], "correction": saved["correction"],
                                         'lower':saved['lower_value'],'upper':saved['upper_value'],'interval_target':'adopted','interval_kind':'conditional_quantiles_10_90' if module in joint_modules else 'saved_range'} if saved and module in qualified else None
    for coverage in ctx["coverage"]:
        module = coverage["key"]
        # Keep the exact reference for diagnostic tools; qualification controls
        # numerical exposure, and consumers must not confuse a reference with a
        # usable forecast. This lets them explain an invalid snapshot precisely.
        coverage["run_id"] = refs[module]
        coverage["count"] = sum(p["predictions"][module] is not None for p in ctx["points"])
        coverage["status"] = "固定原保存结果" if coverage["count"] else "固定范围内缺结果"
    ctx["context_key"] = digest({"source": ctx["source_id"], "day": ctx["day"], "cutoff": ctx["cutoff"], "mode": ctx["mode"], "runs": {k: r["id"] for k, r in runs.items()}})
    ctx["bundle_id"] = bundle_id
    ctx["binding"] = {"name": "固定研究结果", "created_at": row["created_at"], "purpose": row["purpose"]}
    from .energy_simulation_effects import project_bundle
    ctx = project_bundle(c, bundle_id, ctx)
    return ctx


def checked_context(c, body):
    if not body.get("bundle_id"):
        from .energy_simulation import latest_session, current_context
        session=latest_session(c,body['source_id']) if body.get('mode')=='reconstruction' else None
        if body.get('simulation_id') and (not session or session['id']!=body['simulation_id']):
            raise ValueError('模拟轮次已经变化，请返回当前轮次核对')
        if session and session['day']==body['day']:
            ctx=current_context(c,session['id'])
            if instant(body['cutoff'])!=ctx['cutoff']: raise ValueError('模拟业务时钟已推进，请核对当前时点后操作')
            return ctx
        return context(c, body["source_id"], body["day"], body["cutoff"], body["mode"])
    ctx = bundle_context(c, body["bundle_id"])
    if (ctx["source_id"], ctx["day"], ctx["cutoff"], ctx["mode"]) != (body["source_id"], body["day"], instant(body["cutoff"]), body["mode"]):
        raise ValueError("筛选与固定结果的范围不同，请返回原范围或明确选择当前预测")
    return ctx


def freeze(path, body, actor, key):
    actor = require_actor(actor)
    allowed = {"source_id", "day", "cutoff", "mode", "context_key", "purpose", "reason", "simulation_id"}
    if set(body) - allowed:
        raise ValueError("固定请求含未登记字段，身份和预测由系统提供")
    if body.get("purpose") not in ("day_ahead", "intraday"):
        raise ValueError("请选择日前量价或日内修订用途")
    from .energy_workflow import check_context, reason
    reason(body.get("reason"))
    request={"operation":"freeze_selection","body":body}
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, request)
        if prior:
            return prior
        ctx = check_context(c, body)
        if not any(x["count"] for x in ctx["coverage"]):
            raise ValueError("当前没有可固定的模型结果，不能把空范围标为基线就绪")
        oid = ident("bundle")
        c.execute("INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)", (oid, now(), actor, ctx["source_id"], ctx["day"], ctx["cutoff"], ctx["mode"], body["purpose"], digest({"actor": actor, "key": key, "body": body})))
        for coverage in ctx["coverage"]:
            c.execute("INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)", (oid, coverage["key"], coverage["run_id"], "succeeded" if coverage["count"] else "missing", "固定原保存结果" if coverage["count"] else "原范围缺项"))
        action(c, actor, "forecast_selection_frozen", oid, {"day": ctx["day"], "purpose": body["purpose"], "context_key": ctx["context_key"]})
        if ctx.get('simulation'):
            from .energy_simulation_effects import BINDING
            action(c,actor,BINDING,oid,{**ctx['simulation'],'session_id':ctx['simulation']['id'],'cutoff':ctx['cutoff']})
        result = {"bundle_id": oid, "message": "当前预测与原基线已固定，后续新结果不会替换此选择"}
        remember(c, key, actor, request, result)
        return result
