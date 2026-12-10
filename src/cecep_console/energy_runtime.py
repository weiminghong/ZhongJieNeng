"""Persistent, idempotent frozen inference. Missing assets fail, never trigger fit."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import math
import threading
import os

from .energy_contracts import MODULES, instant, require_actor
from .energy_imports import checked_file
from .energy_store import opened, source, now, encoded, digest, ident, action
from .energy_views import models, context

BOUND_MODEL_SERVICE_PROTOCOL = 'bound_model_job_v1'


def validate_features(model, snapshots, cutoff, mode):
    if not snapshots:
        raise ValueError("尚无经过核验的模型输入快照")
    ordered = model["manifest"]["feature_names"]
    missing_allowed = model["manifest"].get("feature_reconstruction", {}).get("native_missing_allowed", False)
    output = []
    seen = set()
    for s in snapshots:
        if s["start_at"] in seen or s["source_id"] != model["source_id"] or s["module"] != model["module"]:
            raise ValueError("输入时段重复或跨来源、跨模块")
        seen.add(s["start_at"])
        names = json.loads(s["feature_names_json"])
        values = json.loads(s["values_json"])
        availability = json.loads(s["availability_json"])
        if names != ordered or len(values) != len(ordered):
            raise ValueError("模型输入的字段顺序或数量与原模型不一致")
        if any(isinstance(v, bool) or v is not None and (not isinstance(v, (float, int)) or not math.isfinite(v)) for v in values):
            raise ValueError("模型输入含非法数字")
        if not missing_allowed and any(v is None for v in values):
            raise ValueError("此模型未确认支持原生缺值，不能补零推理")
        if mode == "strict" and (s["mode"] != "strict" or len(availability) != len(values) or any((v is not None or not missing_allowed) and (not t or instant(t) > instant(cutoff)) for v,t in zip(values,availability))):
            raise ValueError("部分特征缺发布时间或晚于信息截止，严格事前推理已阻断")
        if mode == 'strict':
            from .energy_time_policy import validate_feature_times
            validate_feature_times(names,values,json.loads((s['provenance_json'] if 'provenance_json' in s.keys() else None) or '{}'),cutoff,missing_allowed=missing_allowed)
        output.append(values)
    return output


def enqueue(path, body, actor, key):
    require_actor(actor)
    if body.get('mode')=='strict':
        raise ValueError('严格预测须通过固定模型、基线与输入的模型服务提交，不能使用旧的最新模型执行入口')
    if body.get("module") not in MODULES:
        raise ValueError("请选择原型的四个模型模块之一")
    with opened(path, write=True) as c:
        ctx = context(c, body["source_id"], body["day"], body["cutoff"], body["mode"])
        if body.get("context_key") != ctx["context_key"]:
            raise ValueError("当前上下文已变化，请先核对日期和截止")
        payload = {k: body[k] for k in ("source_id", "day", "cutoff", "mode", "module", "context_key")}
        prior = c.execute("SELECT * FROM energy_job WHERE request_key=?", (key,)).fetchone()
        if prior:
            if prior["actor"] != actor or json.loads(prior["payload_json"]) != payload:
                raise ValueError("该任务标记已用于其他内容")
            return {"job_id": prior["id"], "state": prior["state"]}
        # Identical already completed work is reused without creating another run.
        match = c.execute("SELECT * FROM energy_job WHERE payload_json=? AND state IN ('pending','running','succeeded') ORDER BY rowid DESC LIMIT 1", (encoded(payload),)).fetchone()
        if match:
            return {"job_id": match["id"], "state": match["state"]}
        jid = ident("job"); t = now()
        c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'pending',NULL,NULL,0,NULL)", (jid, t, t, actor, key, encoded(payload)))
        c.execute("INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)", (jid, t, "pending", "已保存执行请求，等待检查权重及输入"))
        action(c, actor, "prediction_enqueued", jid, payload)
        return {"job_id": jid, "state": "pending"}


def enqueue_report(path, body, actor, key):
    from .energy_workflow import check_context, reason
    require_actor(actor);reason(body.get("reason"))
    if set(body)-{"source_id","day","cutoff","mode","context_key","purpose","reason","analysis","agent_run_id","bundle_id","analysis_intent"}:
        raise ValueError("研究请求包含未登记字段；身份和模型输出由系统提供")
    if body.get("purpose") not in ("day_ahead", "intraday"):
        raise ValueError("请选择量价方案用途")
    with opened(path,write=True) as c:
        check_context(c,body)
        payload={"kind":"report","body":body}
        prior=c.execute("SELECT * FROM energy_job WHERE request_key=?",(key,)).fetchone()
        if prior:
            if prior["actor"]!=actor or json.loads(prior["payload_json"])!=payload:
                raise ValueError("此任务标记已经绑定其他内容")
            result=json.loads(prior["result_json"]) if prior["result_json"] else {}
            return {"job_id":prior["id"],"state":prior["state"],**result}
        jid=ident("job");t=now()
        c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'pending',NULL,NULL,0,NULL)",(jid,t,t,actor,key,encoded(payload)))
        c.execute("INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)",(jid,t,"pending","研究分析任务已保存，可离开页面后继续查看"))
        action(c,actor,"report_enqueued",jid,{"day":body["day"],"source_id":body["source_id"]})
        return {"job_id":jid,"state":"pending"}


def task_access(actor,role='editor'):
    from .knowledge_core import Access,require_role
    if actor.startswith("local:"):
        from .auth import access
        result=access(actor)
    else:
        entries=json.loads(os.environ.get("CECEP_KNOWLEDGE_ACCESS_JSON","{}"))
        policy=next((p for p in entries.values() if p.get("principal")==actor),None)
        if not policy:
            raise ValueError("任务身份已不在当前授权策略中")
        result=Access(principal=actor,roles=tuple(policy.get("roles",["reader"])),visibilities=tuple(policy.get("visibilities",["public"])),scopes=tuple(policy.get("scopes",[])),environments=tuple(policy.get("environments",["research"])),verified=bool(policy.get("verified",False)))
    require_role(result,role)
    return result


def native_predict(model, root, matrix):
    if model['manifest'].get('original_multivariate_protocol') == 'original_timesfm3_multivariate_intraday_v1':
        from .energy_intraday_forecaster import predict
        return predict(model, root, matrix)
    if model['manifest'].get('original_sequence_protocol') == 'original_timesfm3_causal_history_v1':
        from .energy_original_forecaster import predict
        return predict(model, root, matrix)
    import numpy as np
    manifest = model["manifest"]
    artifact = manifest.get("native_artifact")
    if model["status"] != "callable_verified" or not artifact:
        raise ValueError("原工程未保存可加载权重；未执行新推理，历史保存结果仍可查看")
    file = checked_file(Path(root), artifact["path"], artifact["sha256"])
    values = np.asarray([[np.nan if x is None else x for x in row] for row in matrix], dtype=np.float32)
    if artifact["framework"] == "xgboost" and file.suffix in (".json", ".ubj"):
        import xgboost as xgb
        estimator = xgb.Booster(); estimator.load_model(file)
        result = estimator.predict(xgb.DMatrix(values, feature_names=manifest["feature_names"]))
    elif artifact["framework"] == "lightgbm" and file.suffix == ".txt":
        import lightgbm as lgb
        estimator = lgb.Booster(model_file=str(file))
        if estimator.feature_name() != manifest["feature_names"]:
            raise ValueError("权重的特征顺序与原合同不一致")
        result = estimator.predict(values)
    else:
        raise ValueError("仅接受经核验的原生模型格式，不加载不明序列化对象")
    if len(result) != len(matrix) or any(not math.isfinite(float(v)) for v in result):
        raise ValueError("模型返回长度或数值无效，不保存成功结果")
    return [float(v) for v in result]


def register_frozen_model(path, source_id, module, artifact, snapshot_ids, actor):
    """Server asset admission: hash, real ordered input and native prediction first.

    This command is not exposed as a browser upload. It cannot fit a model or
    upgrade historical publication evidence through a caller-supplied flag.
    """
    require_actor(actor)
    with opened(path) as c:
        ms=[m for m in models(c,source_id) if m["module"]==module]
        if not ms:
            raise ValueError("缺已核验的原模型输入合同")
        original=ms[-1];s=source(c,source_id)
        if original['manifest'].get('reference_model_id'):
            row=c.execute('SELECT * FROM energy_model WHERE id=?',(original['manifest']['reference_model_id'],)).fetchone()
            original={**dict(row),'manifest':json.loads(row['manifest'])}
        snapshots=[]
        for oid in snapshot_ids:
            r=c.execute("SELECT * FROM energy_feature_snapshot WHERE id=?",(oid,)).fetchone()
            if not r:raise ValueError("冻结权重验证所需的真实输入快照不存在")
            snapshots.append(dict(r))
        if not snapshots:raise ValueError("须提供真实输入快照以验证权重，不接受仅登记文件名")
        references={r['start_at']:dict(r) for r in c.execute("SELECT p.* FROM energy_prediction p JOIN energy_run r ON r.id=p.run_id WHERE r.model_id=? AND r.origin='recorded' ORDER BY p.start_at",(original['id'],))}
        expected=original['manifest']['reference_predictions']['rows']
        if len(references)!=expected or len(snapshots)!=expected or {r['start_at'] for r in snapshots}!=set(references):
            raise ValueError('须覆盖完整原保存样本才能核对原模型输出，不以单行可加载代替复算')
        manifest={**original["manifest"],"native_artifact":artifact,"strict_pit_supported":False,"callable":True,"artifact_status":"reference_outputs_verified","reference_model_id":original['id'],"native_admission_protocol":{"rows":expected,"absolute_tolerance":0.0001,"relative_tolerance":0.00001,"claim":"保存输出复算，不证明未知历史权重文件身份"}}
        temporary={**original,"manifest":manifest,"status":"callable_verified"}
        matrix=validate_features(temporary,snapshots,snapshots[0]["cutoff_at"],"reconstruction")
    outputs=native_predict(temporary,s["metadata"]["asset_root"],matrix)
    for snap,raw in zip(snapshots,outputs):
        ref=references[snap['start_at']]
        expected=ref['correction'] if module in ('pv_update','price_update') else ref['predicted']
        value=max(0,raw) if module=='pv_day' else raw
        if expected is None or not math.isclose(value,expected,rel_tol=0.00001,abs_tol=0.0001):
            raise ValueError('冻结权重未复现原保存输出，保留为待核验资产，不登记可调用原模型')
    with opened(path,write=True) as c:
        prior=c.execute("SELECT id FROM energy_model WHERE source_id=? AND module=? AND manifest=?",(source_id,module,encoded(manifest))).fetchone()
        if prior:return {"model_id":prior["id"],"status":"callable_verified"}
        mid=ident("model")
        c.execute("INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)",(mid,now(),module,source_id,MODULES[module]["name"]+" · 冻结权重保存输出已复核","callable_verified",encoded(manifest)))
        action(c,actor,"frozen_model_verified",mid,{"artifact_hash":artifact["sha256"],"snapshots":snapshot_ids,"rows":len(outputs),"weight_updates":False,"strict_publication_upgraded":False})
        return {"model_id":mid,"status":"callable_verified"}


def run_one(path, *, lane='all',job_id=None):
    if lane not in ('all','forecasts','analysis'):
        raise ValueError('未知的业务执行队列')
    t = now()
    lease = instant(datetime.now(timezone.utc)+timedelta(minutes=5))
    with opened(path, write=True) as c:
        forecast_kind="(json_extract(payload_json,'$.kind') IS NULL OR json_extract(payload_json,'$.kind') IN ('last_day_online_v1','bound_model_inference','source_driven_native_v1'))"
        selection='1' if lane=='all' else forecast_kind if lane=='forecasts' else 'NOT '+forecast_kind
        requested=' AND id=?' if job_id is not None else ''
        job = c.execute("SELECT * FROM energy_job WHERE (state='pending' OR (state='running' AND lease_until<?)) AND "+selection+requested+" ORDER BY rowid LIMIT 1", (t,job_id) if job_id is not None else (t,)).fetchone()
        if not job:
            return False
        job = dict(job)
        if json.loads(job['payload_json']).get('joint_protocol'):
            lease=instant(datetime.now(timezone.utc)+timedelta(minutes=12))
        c.execute("UPDATE energy_job SET state='running',updated_at=?,lease_until=?,attempt=attempt+1 WHERE id=?", (t, lease, job["id"]))
        c.execute("INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)", (job["id"], t, "running", "已取得独占执行租期，核对原权重和输入快照"))
    try:
        b = json.loads(job["payload_json"])
        if b.get('kind') == 'last_day_online_v1':
            from .energy_simulation import run_step
            return run_step(path, job, lease)
        if b.get('kind')=='source_driven_native_v1':
            from .energy_online import process_source
            task_access(job['actor'])
            answer=process_source(path,b['source_id'],job['actor'],day=b.get('day'),job_id=job['id'],lease=lease)
            complete=answer['state']=='completed'
            handoff=answer.get('protocol')=='source_driven_joint_handoff_v1'
            problems=list(dict.fromkeys(v['message'] for v in answer['modules'].values() if v.get('message')))
            problem='；'.join(problems)[:900] if problems else None
            with opened(path,write=True) as c:
                changed=c.execute("UPDATE energy_job SET state=?,updated_at=?,result_json=?,error=?,lease_until=NULL WHERE id=? AND state='running' AND lease_until=?",
                    ('succeeded' if complete or handoff else 'failed',now(),encoded(answer),problem,job['id'],lease)).rowcount
                if changed:c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',
                    (job['id'],now(),'succeeded' if complete or handoff else 'failed','来源批次已交给同一量价链，模型完成状态按独立任务核对' if handoff else '新推理、风险与方案任务已接续' if complete else '数据已接入，部分模型未完成；已保存真实结果与具体缺项'))
            return True
        if b.get('kind')=='plan_reassessment':
            from .energy_reassessment import reassess
            result=reassess(path,b['plan_id'],b['body'],job['actor'],'reassess-job:'+job['id'],task_access(job['actor']),job_id=job['id'],lease=lease)
            with opened(path,write=True) as c:
                owner=c.execute('SELECT state,lease_until FROM energy_job WHERE id=?',(job['id'],)).fetchone()
                if owner['state']=='running' and owner['lease_until']==lease:
                    c.execute("UPDATE energy_job SET state='succeeded',updated_at=?,result_json=?,lease_until=NULL WHERE id=?",(now(),encoded(result),job['id']))
                    c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(job['id'],now(),'succeeded','当前采用值的新分析版本已保存，旧版本保留'))
            return True
        if b.get('kind')=='bound_model_inference':
            from .energy_model_services import run_bound_job
            handled=run_bound_job(path,job,lease)
            if handled:
                from .energy_business_agent import after_model_job
                try:after_model_job(path,job['id'])
                except Exception as exc:
                    reason=str(exc)[:180] if isinstance(exc,(ValueError,PermissionError)) else '结果研判接续未完成，请核对固定范围与权限'
                    with opened(path,write=True) as c:action(c,job['actor'],'prediction_analysis_pending',job['id'],{'message':'模型结果已保留，结果研判未接续','reason':reason})
            return handled
        if b.get('kind')=='agent':
            from .energy_agent import execute
            with opened(path) as c: agent_skill=c.execute('SELECT skill FROM energy_agent_run WHERE id=?',(b['run_id'],)).fetchone()
            role='editor' if agent_skill and agent_skill['skill']=='prediction_execution' else 'reader'
            answer=execute(path,b['run_id'],task_access(job['actor'],role))
            with opened(path,write=True) as c:
                owner=c.execute('SELECT state,lease_until FROM energy_job WHERE id=?',(job['id'],)).fetchone()
                if owner['state']=='running' and owner['lease_until']==lease:
                    c.execute("UPDATE energy_job SET state=?,updated_at=?,result_json=?,error=?,lease_until=NULL WHERE id=?",('failed' if answer['status']=='failed' else 'succeeded',now(),encoded({'agent_run_id':b['run_id']}),answer['analysis']['summary'] if answer['status']=='failed' else None,job['id']))
                    c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(job['id'],now(),'failed' if answer['status']=='failed' else 'succeeded','智能体研判及实际调用记录已保存'))
            return True
        if b.get("kind")=="report":
            from .energy_workflow import create_plan
            if job['request_key'].startswith('simulation-advice:'):
                b['body'].setdefault('automatic_plan', {'revision': 0})
            result=create_plan(path,b["body"],job["actor"],"report:"+job["id"],llm=b["body"].get("analysis")!="tools_only",access=task_access(job["actor"]))
            with opened(path,write=True) as c:
                owner=c.execute("SELECT state,lease_until FROM energy_job WHERE id=?",(job["id"],)).fetchone()
                if owner["state"]=="running" and owner["lease_until"]==lease:
                    c.execute("UPDATE energy_job SET state='succeeded',updated_at=?,result_json=?,lease_until=NULL WHERE id=?",(now(),encoded(result),job["id"]))
                    c.execute("INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)",(job["id"],now(),"succeeded","量价方案与分析状态已保存"))
            return True
        with opened(path) as c:
            ms = [m for m in models(c, b["source_id"]) if m["module"] == b["module"]]
            if b.get('mode')=='strict':
                raise ValueError('旧任务未绑定完整模型执行合同，严格预测须重新按固定版本服务提交')
            if not ms or ms[-1]["status"] != "callable_verified":
                raise ValueError("原工程未保存可加载权重；未执行新推理，历史保存结果仍可查看")
            m = ms[-1]
            if b["mode"] == "strict" and not m["manifest"].get("strict_pit_supported"):
                raise ValueError("原模型输入的严格可得时点未证实，不能作事前推理")
            root = source(c, b["source_id"])["metadata"]["asset_root"]
            dependency = m["manifest"]["output"].get("addback_baseline")
            baseline = None
            if dependency:
                row = c.execute("SELECT * FROM energy_run WHERE source_id=? AND day=? AND module=? AND mode=? ORDER BY rowid DESC LIMIT 1", (b["source_id"], b["day"], dependency, b["mode"])).fetchone()
                if not row or row["origin"] != "inference":
                    raise ValueError("新修正推理必须绑定同源、同模式、真实推理的基线，不能混用未发出的历史结果")
                baseline = dict(row)
                base_points = {r["start_at"]: r["predicted"] for r in c.execute("SELECT * FROM energy_prediction WHERE run_id=?", (row["id"],))}
        task_access(job['actor'])
        if b['mode']=='reconstruction':
            from .energy_snapshots import prepare_inputs
            prepare_inputs(path,b['source_id'],b['module'],b['day'],b['cutoff'],job['actor'],model_id=m['id'],baseline_id=baseline['id'] if baseline else None,mode=b['mode'])
        with opened(path) as c:
            snapshots=[dict(r) for r in c.execute("SELECT * FROM energy_feature_snapshot WHERE source_id=? AND module=? AND start_at LIKE ? AND cutoff_at=? AND mode=? AND json_extract(provenance_json,'$.model_id')=? AND json_extract(provenance_json,'$.baseline_run_id') IS ? ORDER BY start_at",(b['source_id'],b['module'],b['day']+'%',instant(b['cutoff']),b['mode'],m['id'],baseline['id'] if baseline else None))]
            matrix=validate_features(m,snapshots,b['cutoff'],b['mode'])
        result = native_predict(m, root, matrix)
        with opened(path, write=True) as c:
            owner = c.execute("SELECT state,lease_until FROM energy_job WHERE id=?", (job["id"],)).fetchone()
            if owner["state"] != "running" or owner["lease_until"] != lease:
                return True
            prior = c.execute("SELECT id FROM energy_run WHERE request_key=?", (job["id"],)).fetchone()
            rid = prior["id"] if prior else ident("run")
            if not prior:
                inp = {"snapshots": [s["id"] for s in snapshots], "source_id": b["source_id"], "model_id": m["id"]}
                c.execute("INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (rid, now(), b["source_id"], m["id"], b["module"], b["day"], instant(b["cutoff"]), b["mode"], "inference", baseline["id"] if baseline else None, digest(inp), encoded(inp), encoded([]), job["id"]))
                for snap, raw in zip(snapshots, result):
                    base = base_points.get(snap["start_at"]) if baseline else None
                    if baseline and base is None:
                        raise ValueError("基线缺少对应小时，不能加回修正")
                    value = base+raw if baseline else raw
                    if b["module"].startswith("pv_"):
                        value = max(0, value)
                    c.execute("INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)", (rid, snap["start_at"], snap["end_at"], raw, base, raw if baseline else None, value, None, None))
            c.execute("UPDATE energy_job SET state='succeeded',updated_at=?,result_json=?,lease_until=NULL WHERE id=?", (now(), encoded({"run_id": rid}), job["id"]))
            c.execute("INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)", (job["id"], now(), "succeeded", "冻结权重推理已保存，未更新任何模型参数"))
    except Exception as exc:
        from .energy_auto_plan import AutoPlanStopped
        safe = str(exc) if isinstance(exc, ValueError) else "模型执行服务未完成，请核对原权重、依赖环境与输入；已有结果保留"
        with opened(path, write=True) as c:
            changed = c.execute("UPDATE energy_job SET state='failed',updated_at=?,error=?,lease_until=NULL WHERE id=? AND state='running' AND lease_until=?", (now(), safe, job["id"], lease)).rowcount
            if changed:
                if isinstance(exc, AutoPlanStopped):
                    c.execute('UPDATE energy_job SET result_json=? WHERE id=?', (encoded({'state':'cancelled','reason':safe,'plan_created':False}),job['id']))
                c.execute("INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)", (job["id"], now(), "cancelled" if isinstance(exc, AutoPlanStopped) else "failed", safe))
    return True


def worker(path, stop, *, lane='all'):
    while not stop.is_set():
        try:
            from .energy_scheduler import tick
            scheduled = tick(path, "cecep-storage-controller").get("claimed", False) if lane!='analysis' else False
        except Exception:
            scheduled = False
        try:
            from .energy_simulation import tick as simulation_tick
            if lane=='all':simulation_tick(path, bootstrap=True)
        except Exception:
            pass
        try:
            active = run_one(path,lane=lane)
        except Exception:
            active = False
        stop.wait(1 if active or scheduled else 15)
