"""Read models for the original four modules, always scoped by source and UTC day."""
from __future__ import annotations

from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
import json
import math
import re

from .energy_contracts import MODULES, hours, instant
from .energy_store import source, encoded, digest
from .energy_observations import observation_values, role_name

ROLE_NAMES = {"actual": "实际值", "aggregated_actual": "实际统计", "external_forecast": "源预报", "reanalysis": "历史再分析", "historical_reanalysis": "历史再分析", "derived": "派生值", "research_correction": "人工研究修正", "timestamp": "时间", "identity": "范围标识", "location": "位置"}
GROUPS = {"power": "光伏与风电", "load": "系统负荷", "price": "市场价格", "weather": "气象背景", "spread": "价差", "identity": "来源与位置", "location": "来源与位置", "calendar": "时间"}


def rows_for_day(c, sid, day):
    bounds = hours(day)
    return [dict(r) for r in c.execute("SELECT * FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<? ORDER BY start_at", (sid, bounds[0]["start"], bounds[-1]["end"]))]


def models(c, sid):
    latest = {}
    for r in c.execute("SELECT * FROM energy_model WHERE source_id=? ORDER BY rowid", (sid,)):
        manifest=json.loads(r['manifest'])
        if manifest.get('joint_role')=='price_predeclaration':continue
        latest[r["module"]] = {**dict(r), "manifest": manifest}
    return [latest[k] for k in MODULES if k in latest]


def run_points(c, sid, day, mode="reconstruction", cutoff=None):
    result = {}
    for row in c.execute("SELECT * FROM energy_run WHERE source_id=? AND day=? AND mode=? ORDER BY rowid DESC", (sid, day, mode)):
        r = dict(row)
        if mode=='strict' and cutoff is not None:
            from .energy_prediction_qualification import qualified_run
            if not qualified_run(c,r,cutoff):continue
        if r["module"] in result:
            continue
        r["points"] = [dict(p) for p in c.execute("SELECT * FROM energy_prediction WHERE run_id=? ORDER BY start_at", (r["id"],))]
        r["warnings"] = json.loads(r.pop("warnings_json"))
        r["input"] = json.loads(r.pop("input_json"))
        result[r["module"]] = r
    for update, baseline in (("pv_update","pv_day"),("price_update","price_day")):
        if update in result and (baseline not in result or result[update]["baseline_id"]!=result[baseline]["id"]):
            del result[update]
    return result


def catalog(c):
    sources = []
    for r in c.execute("SELECT id FROM energy_source ORDER BY rowid DESC"):
        s = source(c, r["id"])
        m = s["metadata"]
        dates = c.execute("SELECT min(day),max(day),count(DISTINCT day) FROM energy_run WHERE source_id=?", (s["id"],)).fetchone()
        ms = models(c, s["id"])
        sources.append({"id": s["id"], "name": m["name"], "start": m["start"][:10], "end": (datetime.fromisoformat(m["end"])-timedelta(hours=1)).date().isoformat(),
                        "prediction_start": dates[0], "prediction_end": dates[1], "prediction_days": dates[2], "row_count": m["row_count"],
                        "field_count": len(m["fields"]), "market": "CAISO NP15", "timezone": "UTC", "currency": "USD",
                        "models": [{"module": x["module"], "name": x["name"], "status": x["status"], "feature_count": x["manifest"]["feature_count"], "dependencies": x["manifest"].get("model_dependencies", []), "rows": x["manifest"].get("reference_predictions",{}).get("rows",0)} for x in ms]})
    return {"sources": sources, "default_source": sources[0]["id"] if sources else None,
            "default_day": (sources[0]["prediction_end"] or sources[0]["end"]) if sources else None,
            "modules": [{"key": k, **v} for k, v in MODULES.items()]}


def context(c, sid, day, cutoff, mode):
    if mode not in ("reconstruction", "strict"):
        raise ValueError("请选择历史研究或严格事前核验")
    cutoff = instant(cutoff)
    s = source(c, sid)
    raw = rows_for_day(c, sid, day)
    if not raw:
        raise ValueError("此日期不在当前来源的数据范围内")
    runs = run_points(c, sid, day, mode,cutoff=cutoff)
    by_module = {k: {p["start_at"]: p for p in r["points"]} for k, r in runs.items()}
    points = []
    for row in raw:
        values = json.loads(row["values_json"])
        ps = {}
        for key in MODULES:
            p = by_module.get(key, {}).get(row["start_at"])
            ps[key] = {"value": p["predicted"], "raw": p["raw_prediction"], "baseline": p["baseline_value"], "correction": p["correction"]} if p else None
        observations=observation_values(s['metadata'],values)
        pv = observations['values'].get('solar_actual_mw')
        field_qualification={}
        if mode=="strict":
            # This endpoint is the decision view. The raw endpoint retains the
            # complete archive; missing publication evidence never passes here.
            from .energy_time_policy import qualify_field
            definitions={f['key']:f for f in s['metadata']['fields']}
            timing=json.loads(row['availability_json'])
            field_qualification={key:qualify_field(value,definitions.get(key,{}),timing.get(key),target_start=row['start_at'],target_end=row['end_at'],cutoff=cutoff) for key,value in values.items()}
            original_values=values
            values={key:q['value'] for key,q in field_qualification.items()}
            pv=values.get('solar_actual_mw')
            identities={f['key']:original_values.get(f['key']) for f in s['metadata']['fields'] if f.get('role') in ('timestamp','identity','location') or f['key'] in ('node','hub')}
            observations=observation_values(s['metadata'],{**values,**identities})
        points.append({"start": row["start_at"], "end": row["end_at"], "hour": row["start_at"][11:16], "source_row": row["source_row"],
                       "values": values, "observation_values": observations["values"], "observation_qualifications": observations["qualifications"],"field_availability":field_qualification, "actual_visible": row["end_at"] <= cutoff if mode == "reconstruction" else any(v is not None for v in observations['values'].values()), "pv_comparison": max(0, pv) if pv is not None else None, "predictions": ps})
    readiness={}
    registered={m['module']:m for m in models(c,sid)}
    from .energy_model_services import _artifact,_dispatch_ready
    for key in MODULES:
        selected=c.execute('SELECT * FROM energy_model WHERE id=?',(runs[key]['model_id'],)).fetchone() if key in runs else None
        model={**dict(selected),'manifest':json.loads(selected['manifest'])} if selected else registered.get(key)
        if model:
            capability=_artifact(c,s,model)
            readiness[key]={'callable':bool(capability['ready'] and _dispatch_ready()),
                'reason':capability['reason'] if not capability['ready'] else '已登记冻结权重；仍须单独核验固定输入、预测窗口与执行回执'}
        else:readiness[key]={'callable':False,'reason':'当前来源未登记此任务模型，不借用其他来源或父版本'}
    coverage = [{"key": key, "name": spec["name"], "unit": spec["unit"], "count": sum(p["predictions"][key] is not None for p in points),
                 "expected": len(points), "run_id": runs.get(key, {}).get("id"), "status": "历史保存结果" if key in runs and mode == "reconstruction" else "截止前已核验推理结果" if key in runs else "严格时点未证实" if mode == "strict" else "原工程未保存此日结果",
                 **readiness[key]} for key, spec in MODULES.items()]
    plans = []
    for row in c.execute("SELECT p.*,a.created_at AS archived_at,(SELECT count(*) FROM energy_review r WHERE r.plan_id=p.id) AS reviews FROM energy_plan p LEFT JOIN energy_archive a ON a.plan_id=p.id WHERE p.source_id=? AND p.day=? ORDER BY p.rowid DESC", (sid, day)):
        plans.append({k: row[k] for k in ("id", "family_id", "version", "created_at", "purpose", "cutoff_at", "mode", "archived_at", "reviews", "coverage_start", "coverage_end")})
    return {"source_id": sid, "source_name": s["metadata"]["name"], "day": day, "cutoff": cutoff, "mode": mode,
            "context_key": digest({"source": sid, "day": day, "cutoff": cutoff, "mode": mode, "runs": {k: r["id"] for k, r in runs.items()}}),
            "points": points, "coverage": coverage, "plans": plans,
            "publication_status": "原发布时点未保留", "gaps": s["metadata"].get("known_gaps", []),
            "money": {"available": False, "missing": ["主体与可交易权益", "适用结算规则", "费用及合同依据"], "name": "量价研究，不计算正式收益"}}


def raw_detail(c, sid, start):
    s = source(c, sid)
    row = c.execute("SELECT * FROM energy_interval WHERE source_id=? AND start_at=?", (sid, instant(start))).fetchone()
    if not row:
        raise ValueError("当前来源没有对应原始区间")
    vals, original = json.loads(row["values_json"]), json.loads(row["original_json"])
    fields = []
    for f in s["metadata"]["fields"]:
        if f["key"] == "timestamp_utc":
            continue
        fields.append({**f, "group_name": GROUPS.get(f["group"], "其他原始字段"), "role_name": role_name(f["role"]),
                       "value": vals.get(f["key"]), "original": original.get(f["key"]), "publication": "未保留发布时间",
                       "valid_start": instant(datetime.fromisoformat(row["start_at"])-timedelta(hours=1)) if f["key"] in ("shortwave_radiation", "direct_radiation", "diffuse_radiation") else row["start_at"],
                       "valid_end": row["start_at"] if f["key"] in ("shortwave_radiation", "direct_radiation", "diffuse_radiation") else row["end_at"]})
    return {"start": row["start_at"], "end": row["end_at"], "source_row": row["source_row"], "source_name": s["metadata"]["name"], "fields": fields,
            "quality_scope":{"rows":s["metadata"]["row_count"],"start":s["metadata"]["start"],"end":s["metadata"]["end"]},
            "quality": [{"name": f["name"], "unit": f["unit"], **f.get("quality", {})} for f in s["metadata"]["fields"] if isinstance(f.get("quality"), dict)]}


@lru_cache(maxsize=4)
def matrix(file, stamp):
    import numpy as np
    with np.load(file, allow_pickle=False) as v:
        return {k: v[k] for k in v.files}


def feature_name(name, fields):
    labels = {f["key"]: f["name"] for f in fields}
    labels.update({"solar_actual_mw_clean": "清洗后光伏实际", "wind_actual_mw_clean": "清洗后风电实际", "solar_da_model_pred_mw": "本模型日前功率", "dam_lmp_model_pred": "本模型日前价格", "net_load_actual_mw": "实际净负荷", "net_load_da_forecast_mw": "日前净负荷源参考", "hour": "UTC小时", "dayofweek": "星期", "month": "月份", "dayofyear": "年内天序", "is_weekend": "周末标记", "hour_sin": "小时周期正弦", "hour_cos": "小时周期余弦", "doy_sin": "年度周期正弦", "doy_cos": "年度周期余弦"})
    subjects={"solar":"光伏","wind":"风电","renewable":"风光合计","load":"系统负荷","net_load":"原脚本净负荷"}
    for prefix, label in subjects.items():
        labels.setdefault(prefix+"_actual_mw",label+"实际")
        labels.setdefault(prefix+"_forecast_error_mw",label+"实际与源预报差量")
        for run, display in (("da","日前"),("hasp","小时前调度"),("rtd","实时调度"),("rtpd","实时预调度")):
            labels.setdefault(prefix+"_"+run+"_forecast_mw",label+display+"源预报")
            labels.setdefault(prefix+"_"+run+"_forecast_error_mw",label+"实际减"+display+"源预报")
        labels[prefix+"_rtd_da_delta_mw"]=label+"实时调度减日前源参考"
        labels[prefix+"_da_forecast_error_mw"]=label+"实际减日前源参考"
    m = re.fullmatch(r"(.+)_lag_(\d+)h", name)
    if m:
        return labels.get(m[1], "运行派生量") + " · 前" + m[2] + "小时", m[1], {"kind": "lag", "hours": int(m[2])}
    m = re.fullmatch(r"(.+)_roll_(\d+)h_(mean|std)", name)
    if m:
        return labels.get(m[1], "运行派生量") + " · 前" + m[2] + "小时" + ("均值" if m[3] == "mean" else "标准差"), m[1], {"kind": "rolling", "hours": int(m[2]), "stat": m[3]}
    if name in labels:
        return labels[name], name, {"kind": "direct"}
    base = next((k for k in sorted(labels, key=len, reverse=True) if name.startswith(k)), None)
    return (labels[base] + "相关派生量" if base else "供需或周期派生量"), name, {"kind": "derived"}


def inputs(c, sid, module, start, index=None, run_id=None):
    if module not in MODULES:
        raise ValueError("预测模块不存在")
    execution=None
    if run_id:
        execution=c.execute('SELECT * FROM energy_run WHERE id=? AND source_id=? AND module=?',(run_id,sid,module)).fetchone()
        r=c.execute("SELECT m.* FROM energy_model m JOIN energy_run r ON r.model_id=m.id WHERE r.id=? AND r.source_id=? AND r.module=?",(run_id,sid,module)).fetchone()
        ms=[{**dict(r),"manifest":json.loads(r["manifest"])}] if r else []
    else:
        ms = [x for x in models(c, sid) if x["module"] == module]
    if not ms:
        raise ValueError("当前来源尚无对应模型合同")
    m = ms[-1]["manifest"]
    s = source(c, sid)
    root = Path(s["metadata"]["asset_root"]).resolve()
    from .energy_imports import checked_file
    reconstruction = m.get("feature_reconstruction", {})
    dictionary={}
    ref=m.get("feature_dictionary")
    if ref:
        dictionary=json.loads(checked_file(root,ref["path"],ref["sha256"]).read_text(encoding="utf-8"))["features"]
    relative = reconstruction.get("features_path")
    file = checked_file(root, relative, reconstruction["features_sha256"]) if relative and not (execution and execution['origin']=='inference') else root / "missing_feature_reconstruction"
    start = instant(start)
    vals = None
    exact_snapshot=None
    if execution and execution['origin']=='inference' and m.get('original_sequence_protocol')=='original_timesfm3_causal_history_v1':
        from .energy_original_forecaster import input_detail as original_detail
        bound=execution;seen=set()
        while bound and bound['id'] not in seen:
            seen.add(bound['id']);stored=json.loads(bound['input_json'])
            snap=next((x for x in stored.get('snapshots',[]) if isinstance(x,dict) and x.get('start')==start),None)
            if snap:return original_detail(c,{'name':ms[-1]['name'],'module':module,'manifest':m},snap,start,bound['cutoff_at'],index)
            previous=stored.get('retained_run_id')
            bound=c.execute('SELECT * FROM energy_run WHERE id=? AND model_id=?',(previous,execution['model_id'])).fetchone() if previous else None
        return {'name':ms[-1]['name'],'start':start,'feature_count':3,'items':[],'window':None,'groups':[],
                'dependencies':m.get('model_dependencies',[]),'status':'此时段尚未产生本轮支持窗口内的滚动预测，原日前基线仍保留'}
    if execution and execution['origin']=='inference':
        references=json.loads(execution['input_json']).get('snapshots',[])
        for oid in references:
            row=c.execute('SELECT * FROM energy_feature_snapshot WHERE id=? AND source_id=? AND module=? AND start_at=?',(oid,sid,module,start)).fetchone()
            if row:
                if exact_snapshot:raise ValueError('此执行绑定了重复输入，请核对原运行记录')
                exact_snapshot=row
        if not exact_snapshot:raise ValueError('此执行没有对应小时的固定输入快照，不能改用其他版本解释')
        if json.loads(exact_snapshot['feature_names_json'])!=m['feature_names']:raise ValueError('固定输入与该执行模型合同不一致')
        vals=json.loads(exact_snapshot['values_json'])
    elif file.is_file():
        data = matrix(str(file), file.stat().st_mtime_ns)
        names = [str(x) for x in data["feature_names"]]
        if names != m["feature_names"]:
            raise ValueError("重建输入的字段顺序与原模型不一致")
        matches = [i for i, x in enumerate(data["timestamp_utc"]) if instant(str(x)) == start]
        if len(matches) == 1:
            vals = data["values"][matches[0]]
    items = []
    units={f["key"]:f["unit"] for f in s["metadata"]["fields"]}
    for i, name in enumerate(m["feature_names"]):
        label, base, transform = feature_name(name, s["metadata"]["fields"])
        definition=dictionary.get(name,{})
        label=definition.get("name",label)
        if 'net_load' in name and '研究参考' not in label:
            label=label.replace('净负荷','净负荷研究参考')
        value = float(vals[i]) if vals is not None and vals[i] is not None else None
        if value is not None and not math.isfinite(value):
            value = None
        group = "历史窗口" if transform["kind"] in ("lag", "rolling") else "时间与周期" if base in ("hour", "dayofweek", "month", "dayofyear", "is_weekend", "hour_sin", "hour_cos", "doy_sin", "doy_cos") else "当前运行与气象"
        unit=definition.get("unit",units.get(base.removesuffix("_clean"),"MW" if base.endswith("_mw") else "美元/MWh" if base=="dam_lmp_model_pred" else "无量纲"))
        display=definition.get("display_values",{}).get(str(int(value))) if value is not None and value.is_integer() else None
        formula=definition.get('formula')
        if 'net_load' in name:
            formula=(formula or '')+'；原计算采用系统负荷减去NP15区域新能源，是跨空间范围的研究代理，不是官方全系统净负荷。'
        items.append({"index": i, "name": label, "group": group, "value": value, "unit":unit,"display_value":display,"formula":formula,"transform": transform})
    window = None
    if index is not None:
        if index < 0 or index >= len(items):
            raise ValueError("此输入项不存在")
        label, base, transform = feature_name(m["feature_names"][index], s["metadata"]["fields"])
        definition=dictionary.get(m["feature_names"][index],{})
        base=definition.get("base_key",base)
        duration = transform.get("hours", 1)
        end = datetime.fromisoformat(start)
        begin = end - timedelta(hours=duration)
        if transform["kind"] not in ("lag", "rolling"):
            begin, end = end, end + timedelta(hours=1)
        if transform["kind"] == "lag":
            end = begin + timedelta(hours=1)
        sample_rows = c.execute("SELECT start_at,values_json FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<? ORDER BY start_at", (sid, instant(begin), instant(end))).fetchall()
        points = []
        raw_key=base.removesuffix("_clean")
        for r in sample_rows:
            v = json.loads(r["values_json"]).get(raw_key)
            points.append({"start": r["start_at"], "value": (max(0, v) if base.endswith("_clean") else v) if isinstance(v, (float, int)) else None})
        source_kind="raw" if raw_key in units else "derived"
        baseline_run_id=None
        if base in ("solar_da_model_pred_mw","dam_lmp_model_pred") and run_id:
            linked=c.execute("SELECT baseline_id FROM energy_run WHERE id=?",(run_id,)).fetchone()
            baseline_run_id=linked["baseline_id"] if linked else None
            if baseline_run_id:
                points=[{"start":r["start_at"],"value":r["predicted"]} for r in c.execute("SELECT * FROM energy_prediction WHERE run_id=? AND start_at>=? AND start_at<? ORDER BY start_at",(baseline_run_id,instant(begin),instant(end)))]
                source_kind="baseline"
        window = {"item": items[index], "start": instant(begin), "end": instant(end), "points": points,
                  "note": "按原脚本重建的事后输入；非当时冻结输入快照", "source_available": any(p["value"] is not None for p in points),"source_field":raw_key,"source_kind":source_kind,"baseline_run_id":baseline_run_id,"sample_count":sum(p["value"] is not None for p in points)}
    return {"module": module, "name": MODULES[module]["name"], "start": start, "feature_count": m["feature_count"], "items": items, "window": window,
            "status": "本次执行固定输入（研究）" if exact_snapshot else "原脚本事后重建" if vals is not None else "此时段未重建输入", "original_snapshot": False, "callable": False,
            "dependencies": [MODULES[x]["name"] for x in m.get("model_dependencies", [])],
            "groups": list(dict.fromkeys(x["group"] for x in items))}


def history(c, sid, module, month, cutoff=None):
    if module not in MODULES:
        raise ValueError("预测模块不存在")
    try:
        datetime.strptime(month, "%Y-%m")
    except (ValueError,TypeError):
        raise ValueError("月份无效，请使用月份选择器") from None
    result = []
    meta=source(c,sid)['metadata']
    bound=instant(cutoff) if cutoff else None
    days=[r[0] for r in c.execute("SELECT DISTINCT day FROM energy_run WHERE source_id=? AND module=? AND mode='reconstruction' AND day LIKE ? ORDER BY day",(sid,module,month+'%'))]
    for day in days:
        run=run_points(c,sid,day,'reconstruction').get(module)
        if not run:
            result.append({'day':day,'count':0,'prediction_count':0,'mae':None})
            continue
        samples = []
        key = {"pv_day": "solar_actual_mw", "pv_update": "solar_actual_mw", "price_day": "dam_lmp", "price_update": "rt_lmp"}[module]
        for row in c.execute("SELECT p.predicted,i.values_json,i.end_at FROM energy_prediction p JOIN energy_interval i ON i.source_id=? AND i.start_at=p.start_at WHERE p.run_id=?", (sid, run["id"])):
            if bound and row["end_at"]>bound:
                continue
            a = observation_values(meta,json.loads(row["values_json"]))['values'].get(key)
            if a is not None:
                a = max(0, a) if module.startswith("pv_") else a
                samples.append(abs(a-row["predicted"]))
        saved=len(run['points'])
        result.append({"day":day, "count": len(samples),"prediction_count":saved, "mae": sum(samples)/len(samples) if samples else None})
    return {"days": result, "unit": MODULES[module]["unit"], "metric": "保存结果的同点平均绝对误差", "mode": "reconstruction"}
