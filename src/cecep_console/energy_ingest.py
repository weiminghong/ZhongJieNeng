"""Authorized local-asset preflight and append-only research data versions.

The browser selects opaque asset IDs. It never supplies a filesystem path, URL,
publication time or model result. New sources require their own future inputs.
"""
from __future__ import annotations

from bisect import bisect_left
from datetime import datetime, timedelta
import csv
import hashlib
import io
import json
import math
from pathlib import Path, PurePosixPath
import re

from .energy_contracts import MODULES, finite, instant, require_actor
from .energy_store import action, command_result, digest, encoded, ident, now, opened, remember, source


MAX_ASSET_BYTES = 512*1024*1024
ORIGINAL_PRICE_PIPELINE_SHA = "fcb445f4487b37d7142c922f7d72d63797cc6c589cd7828a727855fea50c3177"
NONNUMERIC = {"timestamp", "identity", "location"}
TASK_NAMES = {"rebuild_inputs": "按新版本重建输入", "review_plan": "核对原方案受影响范围", "review_actuals": "核对原实绩配对", "verify_dependencies": "核对模型输入依赖", "register_source_contract": "登记新版本的模型输入合同"}


def _text(value, label, maximum=1200):
    if not isinstance(value, str) or not 3 <= len(value.strip()) <= maximum:
        raise ValueError("请填写"+label+"并说明具体依据")
    return value.strip()


def _fields(body, allowed, required=()):
    if not isinstance(body, dict) or set(body)-set(allowed) or any(k not in body for k in required):
        raise ValueError("请按当前操作填写完整内容；不接收路径、网址、身份或隐藏字段")


def _id(value, label):
    if not isinstance(value, str) or not value or len(value) > 200:
        raise ValueError("请选择具体"+label)
    return value


def _lineage(c, sid):
    source(c, _id(sid, "资料版本"))
    row = c.execute("SELECT * FROM energy_data_lineage WHERE source_id=?", (sid,)).fetchone()
    root = row["root_source_id"] if row else sid
    latest = c.execute("SELECT source_id FROM energy_data_lineage WHERE root_source_id=? ORDER BY rowid DESC LIMIT 1", (root,)).fetchone()
    return root, latest["source_id"] if latest else root


def _version(c, sid):
    s = source(c, sid); root, head = _lineage(c, sid); m = s["metadata"]
    return {"source_id": sid, "root_source_id": root, "head_source_id": head, "name": m["name"], "kind": m.get("source_mode", "public_reference"),
            "kind_name": "人工研究派生" if m.get("source_mode") == "research_derived" else "原件资料", "known_at": m.get("known_at", s["created_at"]),
            "version_key": digest({"id": sid, "content": s["content_hash"], "meta": s["meta_hash"]})}


def _relative(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value or "\0" in value:
        raise ValueError("授权原件登记内容不符合相对路径合同")
    p = PurePosixPath(value)
    if p.is_absolute() or any(x in (".", "..", "") for x in value.split("/")):
        raise ValueError("授权原件不能越出当前资产目录")
    return value


def _safe_file(root, relative, maximum=MAX_ASSET_BYTES):
    path = (root/_relative(relative)).resolve()
    if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size > maximum:
        raise ValueError("授权原件不存在、大小超限或越出登记目录；未读取其他文件")
    return path


def _root(c, sid):
    root_id, _ = _lineage(c, sid); original = source(c, root_id)
    value = original["metadata"].get("asset_root")
    if not isinstance(value, str) or not Path(value).is_dir():
        raise ValueError("当前来源没有可核对的授权原件目录")
    return original, Path(value).resolve()


def _schema(fields):
    if not isinstance(fields, list) or any(not isinstance(f, dict) for f in fields):
        raise ValueError("授权字段清单结构不完整")
    return [{k: f.get(k) for k in ("key", "unit", "group", "role")} for f in fields]


def _manifest_specs(c, sid):
    original, root = _root(c, sid)
    file = _safe_file(root, "handoff.json", 4*1024*1024)
    try:
        raw = file.read_bytes(); h = json.loads(raw)
    except (OSError, ValueError):
        raise ValueError("固定交接清单无法核验，不能临时选择其他文件") from None
    datasets = h.get("datasets")
    if h.get("profile") != "caiso_np15" or not isinstance(datasets, list) or not 1 <= len(datasets) <= 20:
        raise ValueError("授权清单不属于当前CAISO原型合同")
    canonical = original["metadata"]; result = []
    for item in datasets:
        if not isinstance(item, dict) or item.get("timezone") != "UTC" or item.get("currency") != "USD" or item.get("interval_minutes") != 60 or item.get("time_column") != canonical["time_column"] or _schema(item.get("fields", [])) != _schema(canonical["fields"]):
            raise ValueError("交接清单的字段、单位、UTC小时或币种与当前来源不一致")
        relative = _relative(item.get("relative_path"))
        if not relative.lower().endswith(".csv") or not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", ""))):
            raise ValueError("此清单未登记可核验的主资料CSV")
        contract = {"relative_path": relative, "sha256": item["sha256"], "time_column": canonical["time_column"], "timezone": "UTC", "currency": "USD", "interval_minutes": 60,
                    "fields": canonical["fields"], "provenance": h.get("source_name", canonical.get("provenance", "授权原件"))}
        mid = hashlib.sha256(raw).hexdigest()
        oid = "asset_"+digest([original["id"], relative, item["sha256"], mid])[:32]
        result.append({"id": oid, "root_source_id": original["id"], "name": "CAISO NP15 · 已授权主资料", "relative_path": relative, "content_hash": item["sha256"], "manifest_hash": mid, "contract": contract,
                       "original_binding": item["sha256"] == original["content_hash"] and relative == canonical["relative_path"]})
    return result


def _asset(c, sid, asset_id):
    root_id, _ = _lineage(c, sid)
    row = c.execute("SELECT * FROM energy_data_asset WHERE id=? AND root_source_id=?", (_id(asset_id, "授权原件"), root_id)).fetchone()
    if row:
        return {**dict(row), "contract": json.loads(row["contract_json"])}
    spec = next((x for x in _manifest_specs(c, sid) if x["id"] == asset_id and x["original_binding"]), None)
    if not spec:
        raise ValueError("此资产未登记到当前来源；页面不能提供路径或读取其他文件")
    return spec


def _store_asset(c, asset, actor):
    if not c.execute("SELECT 1 FROM energy_data_asset WHERE id=?", (asset["id"],)).fetchone():
        c.execute("INSERT INTO energy_data_asset VALUES(?,?,?,?,?,?,?,?,?)", (asset["id"], now(), actor, asset["root_source_id"], asset["name"], asset["relative_path"], asset["content_hash"], asset["manifest_hash"], encoded(asset["contract"])))


def register_manifest_assets(path, source_id, actor, key, *, confirmed=False, reason=""):
    """Server-operator entry only; intentionally not mounted as a browser API."""
    actor = require_actor(actor); reason = _text(reason, "服务器原件登记依据")
    if confirmed is not True:
        raise ValueError("服务器须明确确认本次授权清单，不能自动接入新资料")
    with opened(path, write=True) as c:
        specs = _manifest_specs(c, source_id)
        body = {"source_id": source_id, "assets": [a["id"] for a in specs], "reason": reason}
        prior = command_result(c, key, actor, body)
        if prior: return prior
        _, root = _root(c, source_id)
        for item in specs:
            file = _safe_file(root, item["relative_path"])
            if hashlib.sha256(file.read_bytes()).hexdigest() != item["content_hash"]:
                raise ValueError("清单与原件哈希不一致，未登记任何新资产")
        for item in specs: _store_asset(c, item, actor)
        action(c, actor, "data_assets_registered", source_id, {"asset_ids": body["assets"], "reason": reason})
        result = {"asset_ids": body["assets"], "message": "已登记固定交接清单中的原件，尚未导入新来源"}; remember(c, key, actor, body, result); return result


def assets(path, source_id):
    with opened(path) as c:
        root_id, _ = _lineage(c, source_id)
        registered = [{**dict(x), "contract": json.loads(x["contract_json"])} for x in c.execute("SELECT * FROM energy_data_asset WHERE root_source_id=? ORDER BY rowid", (root_id,))]
        try:
            specs = _manifest_specs(c, source_id); problem = None
        except ValueError as exc:
            specs, problem = [], str(exc)
        known = {x["id"]: x for x in registered}
        for a in specs:
            if a["original_binding"]: known.setdefault(a["id"], a)
        return {"assets": [{"id": a["id"], "name": a["name"], "field_count": len(a["contract"]["fields"]), "role_name": "已登记主资料原件", "status_name": "可执行预检"} for a in known.values()],
                "source_version": _version(c, source_id), "problem": problem, "unregistered_assets": sum(not x["original_binding"] and x["id"] not in known for x in specs),
                "upload": {"available": False, "status_name": "尚未接入网页上传", "required": ["由授权服务器固定清单登记CSV与校验值", "字段、单位、UTC小时、币种和原件范围一致"]}}


def _issue(field, row, start, kind, severity, message, original):
    return {"field_key": field, "source_row": row, "start_at": start, "kind": kind, "severity": severity, "message": message, "original": original if not isinstance(original, str) else original[:160]}


def _parse_asset(c, sid, asset):
    original, root = _root(c, sid); file = _safe_file(root, asset["relative_path"]); raw = file.read_bytes()
    if hashlib.sha256(raw).hexdigest() != asset["content_hash"]:
        raise ValueError("原件内容与登记校验值不一致；请由授权服务器核对新版本")
    contract = asset["contract"]; fields = contract["fields"]; keys = [f["key"] for f in fields]; clock = contract["time_column"]
    issues, rows = [], []
    try: reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    except UnicodeDecodeError:
        return [], [_issue("__file__", 0, None, "encoding", "error", "原件不是可核验的UTF-8 CSV，未改写原文件", "")], contract
    if reader.fieldnames != keys:
        return [], [_issue("__columns__", 1, None, "schema", "error", "表头顺序或字段与固定业务映射不一致", "")], contract
    identity = c.execute("SELECT values_json FROM energy_interval WHERE source_id=? ORDER BY start_at LIMIT 1", (original["id"],)).fetchone()
    fixed = json.loads(identity[0]) if identity else {}
    seen = set()
    try:
        for line, data in enumerate(reader, 2):
            if None in data or any(data.get(k) is None for k in keys):
                issues.append(_issue("__columns__", line, None, "row_width", "error", "此行字段数量与原件映射不一致", "")); continue
            start = None
            try:
                dt = datetime.fromisoformat(data[clock].replace("Z", "+00:00"))
                if dt.tzinfo is None or dt.utcoffset() != timedelta(0) or dt.minute or dt.second or dt.microsecond: raise ValueError()
                start = instant(dt)
            except (ValueError, TypeError):
                issues.append(_issue(clock, line, None, "time", "error", "此行须有完整UTC整小时时刻，不推算或补造时间", data.get(clock)))
            if start in seen:
                issues.append(_issue(clock, line, start, "duplicate", "error", "原件存在重复UTC区间，不能任选一行覆盖", data[clock]))
            if start: seen.add(start)
            values = {}
            for f in fields:
                key, value = f["key"], data[f["key"]]
                if f["role"] in NONNUMERIC or key in ("hub", "node"):
                    values[key] = value
                    if f["role"] in ("identity", "location") or key in ("hub", "node"):
                        if key in fixed and value != str(fixed[key]):
                            issues.append(_issue(key, line, start, "scope", "error", "此行空间或对象与当前授权来源不一致，不能换市场或测点", value))
                    continue
                if value.strip().lower() in ("", "nan", "null", "none"):
                    values[key] = None; issues.append(_issue(key, line, start, "missing", "warning", "原件数值缺失，保留为空，不以零或相邻值补齐", value)); continue
                try:
                    number = float(value)
                    if not math.isfinite(number): raise ValueError()
                    values[key] = number
                except (ValueError, TypeError):
                    values[key] = None; issues.append(_issue(key, line, start, "numeric", "error", "此行不是有限数值，不能作为已核验数据导入", value)); continue
                if number < 0 and ("solar" in key or "wind" in key) and key.endswith("_mw"):
                    issues.append(_issue(key, line, start, "negative_reference", "warning", "源功率为负，保留原值；计量边界需单独核对", value))
            if start:
                rows.append({"start": start, "end": instant(datetime.fromisoformat(start)+timedelta(hours=1)), "source_row": line, "original": data, "values": values, "available_at": None, "issued_at": None,
                             "availability": {f["key"]: {"available_at": None, "issued_at": None} for f in fields}})
    except csv.Error:
        issues.append(_issue("__file__", reader.line_num, None, "csv", "error", "CSV行结构无法解析，未导入任何区间", ""))
    rows.sort(key=lambda x: x["start"])
    if not rows: issues.append(_issue(clock, 0, None, "empty", "error", "原件没有可导入的有效区间", ""))
    for a, b in zip(rows, rows[1:]):
        if b["start"] > a["end"]:
            issues.append(_issue(clock, b["source_row"], b["start"], "interval_gap", "warning", "原件存在缺失小时，不补造区间，后续输入资格单独检查", ""))
    return rows, issues, contract


def _base_rows(c, sid):
    return [{"interval_id": r["id"], "start": r["start_at"], "end": r["end_at"], "source_row": r["source_row"], "original": json.loads(r["original_json"]), "values": json.loads(r["values_json"]),
             "available_at": r["available_at"], "issued_at": r["issued_at"], "availability": json.loads(r["availability_json"])} for r in c.execute("SELECT * FROM energy_interval WHERE source_id=? ORDER BY start_at", (sid,))]


def _ranges(times):
    result = []
    for t in sorted(set(times)):
        end = instant(datetime.fromisoformat(t)+timedelta(hours=1))
        if result and result[-1]["end"] == t:
            result[-1]["end"] = end; result[-1]["count"] += 1
        else: result.append({"start": t, "end": end, "count": 1})
    return result


def _changes(old, new, fields, clock):
    before, after = {r["start"]: r for r in old}, {r["start"]: r for r in new}
    changed = {}; count = 0
    for start in sorted(set(before)|set(after)):
        a, b = before.get(start), after.get(start)
        for f in fields:
            key = f["key"]
            if key == clock: continue
            if not a or not b or a["values"].get(key) != b["values"].get(key):
                changed.setdefault(key, []).append(start); count += 1
    dates = sorted({t[:10] for values in changed.values() for t in values})
    return {"count": count, "fields": [{"key": f["key"], "name": f["name"], "count": len(changed[f["key"]])} for f in fields if f["key"] in changed], "dates": dates,
            "ranges": {key: _ranges(values) for key, values in changed.items()}, "added_intervals": len(set(after)-set(before)), "removed_intervals": len(set(before)-set(after))}


def _quality(rows, fields):
    result = []
    for field in fields:
        if field["role"] in NONNUMERIC or field["key"] in ("hub", "node"): continue
        values = [r["values"].get(field["key"]) for r in rows]; valid = [x for x in values if isinstance(x, (int, float)) and not isinstance(x, bool)]
        result.append({"key": field["key"], "name": field["name"], "unit": field["unit"], "valid": len(valid), "missing": len(values)-len(valid), "invalid": 0, "negative": sum(x < 0 for x in valid), "min": min(valid) if valid else None, "max": max(valid) if valid else None})
    return result


def _correction(c, sid, changes):
    if not isinstance(changes, list) or not 1 <= len(changes) <= 1000:
        raise ValueError("请明确选择要修正的区间和字段，一次最多一千项")
    original, _ = _root(c, sid); contract = {k: original["metadata"][k] for k in ("fields", "time_column", "relative_path", "sha256", "timezone", "currency", "interval_minutes")}
    rows = _base_rows(c, sid); bytime = {r["start"]: r for r in rows}; fields = {f["key"]: f for f in contract["fields"]}; seen = set(); normalized = []
    for change in changes:
        _fields(change, {"start", "field", "value", "reason", "issue_id"}, ("start", "field", "value", "reason"))
        start = instant(change["start"]); key = change["field"]
        if not isinstance(key, str) or key not in fields or fields[key]["role"] in NONNUMERIC or key in ("hub", "node"):
            raise ValueError("只能明确修正已登记数值字段；时间、市场、对象和坐标不在人工修正范围")
        if start not in bytime or (start, key) in seen: raise ValueError("修正区间不存在或同一点重复，不任选一条覆盖")
        seen.add((start, key)); value = finite(change["value"]) if change["value"] is not None else None
        reason = _text(change["reason"], "该项人工研究修正依据")
        if change.get("issue_id"):
            issue = c.execute("SELECT * FROM energy_data_issue WHERE id=? AND source_id=?", (_id(change["issue_id"], "数据问题"), sid)).fetchone()
            if not issue or (issue["start_at"], issue["field_key"]) != (start, key): raise ValueError("人工修正与所引用问题不是同来源、同点和同字段")
        old = bytime[start]["values"].get(key)
        if value == old: raise ValueError("该项没有实际数值变化，不能创建空修正版本")
        bytime[start]["values"][key] = value
        normalized.append({"start": start, "field": key, "old_value": old, "value": value, "reason": reason, "issue_id": change.get("issue_id")})
    return rows, contract, normalized


def _summary(c, sid, rows, issues, contract, kind, changes):
    quality = _quality(rows, contract["fields"])
    invalid = {x["field_key"]: 0 for x in issues if x["severity"] == "error"}
    for item in issues:
        if item["severity"] == "error": invalid[item["field_key"]] += 1
    for q in quality:
        q["invalid"] = invalid.get(q["key"], 0); q["missing"] = max(0, q["missing"]-q["invalid"])
    errors = sum(i["severity"] == "error" for i in issues); warnings = len(issues)-errors
    result = {"kind": kind, "kind_name": "人工研究派生修正" if kind == "manual_correction" else "授权主资料预检", "row_count": len(rows), "field_count": len(contract["fields"]),
              "start": rows[0]["start"] if rows else None, "end": rows[-1]["end"] if rows else None,
              "mapping": [{"key": f["key"], "name": f["name"], "unit": f["unit"], "role_name": "时间与对象" if f["role"] in NONNUMERIC else "人工研究派生" if kind == "manual_correction" and f["key"] in changes["ranges"] else "沿用父版本" if kind == "manual_correction" else "原件数值"} for f in contract["fields"]], "quality": quality,
              "changes": changes, "blocking": errors, "warnings": warnings, "status": "blocked" if errors else "unchanged" if not changes["count"] else "ready", "can_confirm": not errors,
              "status_name": "存在逐行错误，未导入" if errors else "数值一致，不创建重复版本" if not changes["count"] else "可明确确认形成新版本",
              "notice": "原值和原件保留；人工修正只作研究派生，不伪装新发布实测。" if kind == "manual_correction" else "预检和确认导入分开；不会复制旧预测或把排队标作完成。"}
    result["impact_summary"] = _impact_summary(c, sid, changes)
    return result


def _persist_preview(c, sid, actor, kind, asset, payload, rows, issues, contract):
    base = source(c, sid); root_id, head = _lineage(c, sid)
    old = _base_rows(c, sid); change = _changes(old, rows, contract["fields"], contract["time_column"])
    summary = _summary(c, sid, rows, issues, contract, kind, change)
    if head != sid:
        summary.update(status="stale", status_name="所选资料已有更新版本，请先核对最新来源", can_confirm=False)
    payload = {**payload, "base_content_hash": base["content_hash"], "base_meta_hash": base["meta_hash"], "rows_hash": digest([{k: r[k] for k in ("start", "end", "source_row", "original", "values")} for r in rows]), "contract_hash": digest(contract)}
    fingerprint = digest({"source_id": sid, "base_head_id": head, "kind": kind, "payload": payload, "summary": summary})
    oid = ident("data_preview")
    if asset: _store_asset(c, asset, actor)
    c.execute("INSERT INTO energy_data_preview VALUES(?,?,?,?,?,?,?,?,?,?)", (oid, now(), actor, sid, head, asset["id"] if asset else None, kind, fingerprint, encoded(payload), encoded(summary)))
    intervals = {r["start"]: r["interval_id"] for r in old}
    for item in issues:
        c.execute("INSERT INTO energy_data_issue VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (ident("data_issue"), now(), actor, sid, oid, intervals.get(item["start_at"]), item["start_at"], item["source_row"], item["field_key"], item["kind"], item["severity"], item["message"], encoded(item["original"])))
    action(c, actor, "data_preflight_completed", oid, {"source_id": sid, "kind": kind, "blocking": summary["blocking"], "changes": change["count"], "source_unchanged": True})
    return oid


def preview_asset(path, body, actor, key):
    actor = require_actor(actor); _fields(body, {"source_id", "asset_id"}, ("source_id", "asset_id"))
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, body)
        if prior: return prior
        sid = _id(body["source_id"], "资料版本"); asset = _asset(c, sid, body["asset_id"]); rows, issues, contract = _parse_asset(c, sid, asset)
        oid = _persist_preview(c, sid, actor, "asset_import", asset, {"asset_id": asset["id"], "asset_hash": asset["content_hash"]}, rows, issues, contract)
        result = _get_preview(c, oid); remember(c, key, actor, body, result); return result


def preview_correction(path, body, actor, key):
    actor = require_actor(actor); _fields(body, {"source_id", "changes", "reason"}, ("source_id", "changes", "reason")); _text(body["reason"], "人工研究修正说明")
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, body)
        if prior: return prior
        sid = _id(body["source_id"], "资料版本"); rows, contract, normalized = _correction(c, sid, body["changes"])
        oid = _persist_preview(c, sid, actor, "manual_correction", None, {"changes": normalized, "reason": body["reason"]}, rows, [], contract)
        result = _get_preview(c, oid); remember(c, key, actor, body, result); return result


def _dependency_specs(c, sid, manifest):
    source_fields = {f["key"] for f in source(c, sid)["metadata"]["fields"]}; dictionary = {}; unknown = []
    verified_price_pipeline = False
    pipeline = manifest.get("preprocessor", {})
    if pipeline.get("script") == "price_spread_retrain_gpu.py" and pipeline.get("pipeline_hash") == ORIGINAL_PRICE_PIPELINE_SHA:
        try:
            _, root = _root(c, sid); script = _safe_file(root, "source_project/energy_poc/price_spread_retrain_gpu.py", 8*1024*1024)
            verified_price_pipeline = hashlib.sha256(script.read_bytes()).hexdigest() == ORIGINAL_PRICE_PIPELINE_SHA
        except (ValueError, OSError):
            pass
    reference = manifest.get("feature_dictionary")
    if reference:
        try:
            _, root = _root(c, sid); file = _safe_file(root, reference["path"], 8*1024*1024); raw = file.read_bytes()
            if hashlib.sha256(raw).hexdigest() != reference["sha256"]: raise ValueError()
            dictionary = json.loads(raw)["features"]
        except (KeyError, ValueError, OSError):
            unknown.append("派生特征字典未完成校验")
    calendar = {"hour", "dayofweek", "month", "dayofyear", "is_weekend", "hour_sin", "hour_cos", "doy_sin", "doy_cos", "solar_elevation_proxy"}
    def leaves(name, visited=()):
        if name in source_fields: return {name}
        if name in visited: return None
        if name in calendar: return {"timestamp_utc"}
        if name in MODULES or name in ("solar_da_model_pred_mw", "dam_lmp_model_pred"): return set()
        if name.endswith("_clean") and name[:-6] in source_fields: return {name[:-6]}
        # These intermediate nodes are omitted from the supplied dictionary.
        # Resolve them only for the exact, hash-verified original build_frame.
        m = re.fullmatch(r"net_load_(rtd|hasp|rtpd)_forecast_mw", name)
        if m and verified_price_pipeline:
            fields = {"load_actual_mw", "solar_"+m[1]+"_forecast_mw", "wind_"+m[1]+"_forecast_mw"}
            return fields if fields <= source_fields else None
        item = dictionary.get(name, {})
        deps = item.get("dependencies")
        if isinstance(deps, list) and all(isinstance(x, str) for x in deps):
            values = [leaves(x, visited+(name,)) for x in deps]
            return None if any(x is None for x in values) else set().union(*values)
        return None
    result = []
    for name in manifest.get("feature_names", []):
        if not isinstance(name, str): unknown.append("输入名称未登记"); continue
        item = dictionary.get(name, {}); base = item.get("base_key", name); start, end = 0, 1
        lag = re.fullmatch(r"(.+)_lag_(\d+)h", name)
        rolling = re.fullmatch(r"(.+)_roll_(\d+)h_(?:mean|std|min|max|median)", name)
        if lag: base, n = lag[1], int(lag[2]); start, end = -n, -n+1
        elif rolling: base = rolling[1]; start, end = -int(rolling[2]), 0
        if isinstance(item.get("source_start_offset_hours"), (int, float)) and isinstance(item.get("source_end_offset_hours"), (int, float)):
            start, end = item["source_start_offset_hours"], item["source_end_offset_hours"]
        deps = leaves(name) if name in dictionary or name in source_fields or name in calendar else leaves(base)
        if deps is None or not all(isinstance(x, (int, float)) and math.isfinite(x) and abs(x) <= 24*366*3 for x in (start, end)) or end <= start:
            unknown.append(name); continue
        result += [{"field": dep, "start": start, "end": end, "feature": name} for dep in deps]
    return result, unknown


def _hit(ranges, field, start, end):
    rows = ranges.get(field, [])
    if not rows: return False
    index = bisect_left([r["start"] for r in rows], end)-1
    return index >= 0 and rows[index]["end"] > start


def _feature_hit(specs, ranges, target, indexed=None):
    target = datetime.fromisoformat(target); found = set()
    if indexed is not None:
        stamp = target.timestamp()
        for rule in specs:
            interval = indexed.get(rule["field"])
            if interval is None: continue
            starts, ends = interval; i = bisect_left(starts, stamp+rule["end"]*3600)-1
            if i >= 0 and ends[i] > stamp+rule["start"]*3600: found.add(rule["field"])
        return found
    for rule in specs:
        start, end = instant(target+timedelta(hours=rule["start"])), instant(target+timedelta(hours=rule["end"]))
        if _hit(ranges, rule["field"], start, end): found.add(rule["field"])
    return found


def _collect_impacts(c, sid, changes):
    if not changes["count"]: return []
    ranges = changes["ranges"]; result = []; specs = {}; unknown = {}
    indexed = {key: ([datetime.fromisoformat(r["start"]).timestamp() for r in values], [datetime.fromisoformat(r["end"]).timestamp() for r in values]) for key, values in ranges.items()}
    models = {r["id"]: dict(r) for r in c.execute("SELECT * FROM energy_model WHERE source_id=?", (sid,))}
    for mid, model in models.items():
        specs[mid], unknown[mid] = _dependency_specs(c, sid, json.loads(model["manifest"]))
        if unknown[mid]:
            result.append({"kind": "model_dependency", "model_id": mid, "reason": "该模型部分输入依赖未完整登记，先核验范围；未把未证实的运行或方案列为已受影响", "scope": {"module": model["module"], "dates": changes["dates"], "fields": [x["key"] for x in changes["fields"]], "unknown_features": unknown[mid][:30], "certainty": "needs_dependency_check"}})
    affected_runs = {}; runs = [dict(r) for r in c.execute("SELECT * FROM energy_run WHERE source_id=? ORDER BY rowid", (sid,))]
    points_by_run = {}
    for p in c.execute("SELECT p.run_id,p.start_at,p.end_at FROM energy_prediction p JOIN energy_run r ON r.id=p.run_id WHERE r.source_id=?", (sid,)):
        points_by_run.setdefault(p["run_id"], []).append((p["start_at"], p["end_at"]))
    for run in runs:
        hits = {t: _feature_hit(specs.get(run["model_id"], []), ranges, t, indexed) for t, _ in points_by_run.get(run["id"], [])}
        hits = {t: f for t, f in hits.items() if f}
        if hits: affected_runs[run["id"]] = {"run": run, "starts": sorted(hits), "fields": sorted(set().union(*hits.values())), "reason": "原模型明确输入窗口覆盖本次字段变更；需按新版本复核，不宣称输出数值已改变"}
    while True:
        added = False
        for run in runs:
            if run["id"] not in affected_runs and run["baseline_id"] in affected_runs:
                parent = affected_runs[run["baseline_id"]]
                affected_runs[run["id"]] = {"run": run, "starts": [t for t, _ in points_by_run.get(run["id"], [])], "fields": parent["fields"], "reason": "本修订真实绑定的基线有输入依赖变更，需先复核基线再准备修订输入"}; added = True
        if not added: break
    for rid, value in affected_runs.items():
        result.append({"kind": "run", "model_id": value["run"]["model_id"], "run_id": rid, "reason": value["reason"], "scope": {"module": value["run"]["module"], "dates": sorted({t[:10] for t in value["starts"]}), "starts": value["starts"], "fields": value["fields"], "certainty": "dependency_window"}})
    for snap in c.execute("SELECT * FROM energy_feature_snapshot WHERE source_id=?", (sid,)):
        provenance = json.loads(snap["provenance_json"]); mid = provenance.get("model_id")
        rules = specs.get(mid)
        if rules is None:
            rules, _ = _dependency_specs(c, sid, {"feature_names": json.loads(snap["feature_names_json"])})
        fields = _feature_hit(rules, ranges, snap["start_at"], indexed)
        base = provenance.get("baseline_run_id")
        if fields or base in affected_runs:
            result.append({"kind": "input", "snapshot_id": snap["id"], "model_id": mid if mid in models else None, "reason": "已保存输入的真实窗口或绑定基线覆盖变更，旧输入保留，新版本待重建", "scope": {"module": snap["module"], "dates": [snap["start_at"][:10]], "starts": [snap["start_at"]], "fields": sorted(fields or affected_runs[base]["fields"]), "certainty": "dependency_window"}})
    for p in c.execute("SELECT * FROM energy_plan WHERE source_id=?", (sid,)):
        refs, points, evidence = json.loads(p["runs_json"]), json.loads(p["points_json"]), json.loads(p["evidence_json"])
        touched = set(refs.values()) & set(affected_runs)
        price = "dam_lmp" if p["purpose"] == "day_ahead" else "rt_lmp"
        actual_keys = ("solar_actual_mw", price, "rt_minus_da_lmp")
        actual = [r["start"] for r in points if any(_hit(ranges, field, r["start"], r["end"]) for field in actual_keys)]
        background = [f["source_field"] for f in evidence if f.get("source_field") and any(_hit(ranges, f["source_field"], row["start"], row["end"]) for row in points)]
        if touched or actual or background:
            result.append({"kind": "plan", "plan_id": p["id"], "reason": "原方案固定运行、实际配对或明确背景字段覆盖变更；如采用新资料须另存，旧归档不重写", "scope": {"dates": [p["day"]], "starts": actual, "fields": sorted(set(actual_keys)&set(ranges) | set(background)), "run_refs": sorted(touched), "certainty": "saved_reference"}})
        if actual:
            for review in c.execute("SELECT * FROM energy_review WHERE plan_id=?", (p["id"],)):
                matched = [r["start"] for r in json.loads(review["samples_json"]) if r["start"] in actual and (r.get("pv_actual") is not None or r.get("price_actual") is not None)]
                if matched:
                    result.append({"kind": "review", "plan_id": p["id"], "review_id": review["id"], "reason": "该实绩快照配对区间覆盖变更，需按新来源另存复盘；旧结果和人审意见不改", "scope": {"dates": [p["day"]], "starts": matched, "fields": sorted(set(actual_keys)&set(ranges)), "certainty": "saved_actual_pair"}})
    return result


def _impact_summary(c, sid, changes):
    impacts = _collect_impacts(c, sid, changes)
    return {"inputs": sum(x["kind"] == "input" for x in impacts), "runs": sum(x["kind"] == "run" for x in impacts), "plans": sum(x["kind"] == "plan" for x in impacts), "reviews": sum(x["kind"] == "review" for x in impacts),
            "dependency_checks": sum(x["kind"] == "model_dependency" for x in impacts), "meaning": "按已登记窗口和真实引用定位待核对对象，不等于已重建输入、重算模型或改写旧结果"}


def _caps(c, sid):
    s = source(c, sid)
    records = c.execute("SELECT count(*) FROM energy_run WHERE source_id=? AND origin='recorded'", (sid,)).fetchone()[0]
    inputs = c.execute("SELECT count(*) FROM energy_feature_snapshot WHERE source_id=?", (sid,)).fetchone()[0]
    inferred = c.execute("SELECT count(*) FROM energy_run WHERE source_id=? AND origin='inference'", (sid,)).fetchone()[0]
    models = c.execute("SELECT count(*) FROM energy_model WHERE source_id=? AND status='callable_verified'", (sid,)).fetchone()[0]
    return {"recorded_replay": {"available": records > 0, "count": records, "status_name": "本版本有原保存结果" if records else "本版本无保存结果，不借用父源预测"},
            "prepared_inputs": {"available": inputs > 0, "count": inputs, "status_name": "已有本版本输入记录，覆盖需单独核对" if inputs else "本版本尚未实际准备输入"},
            "new_inference": {"available": inferred > 0, "count": inferred, "callable_models": models, "status_name": "已有本版本真实推理记录" if inferred else "尚未实际执行新推理"},
            "source_kind": s["metadata"].get("source_mode", "public_reference"), "strict_publication_verified": bool(s["metadata"].get("publication_verified", False)), "training_performed": False, "rsi_performed": False}


def capabilities(path, source_id):
    with opened(path) as c: return _caps(c, _id(source_id, "资料版本"))


def _pages(total, page):
    if type(page) is not int or page < 0: raise ValueError("请选择有效页码")
    pages = max(1, (total+4)//5)
    return min(page, pages-1), pages


def _issues(c, sid, preview_id=None, page=0):
    where, args = "source_id=?", [sid]
    if preview_id: where += " AND preview_id=?"; args.append(preview_id)
    total = c.execute("SELECT count(*) FROM energy_data_issue WHERE "+where, args).fetchone()[0]; page, pages = _pages(total, page)
    fields = {f["key"]: f["name"] for f in _root(c, sid)[0]["metadata"]["fields"]}
    rows = c.execute("SELECT * FROM energy_data_issue WHERE "+where+" ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'question' THEN 1 ELSE 2 END,source_row,rowid LIMIT 5 OFFSET ?", args+[page*5]).fetchall(); items = []
    for row in rows:
        latest = c.execute("SELECT * FROM energy_data_issue_action WHERE issue_id=? ORDER BY rowid DESC LIMIT 1", (row["id"],)).fetchone()
        items.append({"id": row["id"], "created_at": row["created_at"], "start": row["start_at"], "source_row": row["source_row"], "field": row["field_key"], "field_name": fields.get(row["field_key"], "原件结构"), "severity": row["severity"], "severity_name": {"error": "阻断错误", "warning": "需核对", "question": "人工问题"}[row["severity"]], "message": row["message"], "original": json.loads(row["original_json"]),
                      "state": latest["decision"] if latest else "open", "state_name": {"noted": "已记录意见", "needs_review": "待复查", "rejected": "不作修正", "correction_recorded": "研究修正已保存，待复查", "reviewed": "研究修正已复查"}.get(latest["decision"] if latest else "", "待处理"), "last_opinion": latest["reason"] if latest else None})
    return {"items": items, "page": page, "pages": pages, "total": total}


def _get_preview(c, oid, page=0, change_page=0):
    row = c.execute("SELECT * FROM energy_data_preview WHERE id=?", (_id(oid, "预检记录"),)).fetchone()
    if not row: raise ValueError("此预检记录不存在")
    summary = json.loads(row["summary_json"]); issues = _issues(c, row["source_id"], row["id"], page)
    proposal = json.loads(row["payload_json"]); changes = proposal.get("changes", []); change_page, change_pages = _pages(len(changes), change_page)
    labels = {f["key"]: f["name"] for f in _root(c, row["source_id"])[0]["metadata"]["fields"]}
    corrections = {"items": [{**x, "field_name": labels.get(x["field"], "原始字段")} for x in changes[change_page*5:change_page*5+5]], "page": change_page, "pages": change_pages, "total": len(changes)}
    issues.update(blocking=summary["blocking"], warnings=summary["warnings"])
    applied = c.execute("SELECT id,new_source_id,state,created_at,result_json FROM energy_data_application WHERE preview_id=?", (oid,)).fetchone()
    if applied:
        summary.update(can_confirm=False, status="applied", status_name="已核验数值一致" if applied["state"] == "unchanged" else "已形成独立新版本")
    elif _lineage(c, row["source_id"])[1] != row["base_head_id"] or row["source_id"] != row["base_head_id"]:
        summary.update(can_confirm=False, status="stale", status_name="原资料已有新版本，请重新核对")
    application={**json.loads(applied['result_json']), 'id':applied['id'], 'created_at':applied['created_at']} if applied else None
    return {**summary, "preview_id": row["id"], "preview_hash": row["preview_hash"], "created_at": row["created_at"], "base_source_id": row["source_id"], "base_head_id": row["base_head_id"], "source_version": _version(c, row["source_id"]), "issues": issues, "corrections": corrections, "capabilities": _caps(c, row["source_id"]), "application": application}


def get_preview(path, preview_id, page=0, change_page=0):
    with opened(path) as c: return _get_preview(c, preview_id, page, change_page)


def list_issues(path, source_id, page=0, preview_id=None):
    with opened(path) as c:
        source(c, source_id); return _issues(c, source_id, preview_id, page)


def _persist_intervals(c, sid, rows):
    c.executemany("INSERT INTO energy_interval VALUES(?,?,?,?,?,?,?,?,?,?)", [(ident("interval"), sid, r["start"], r["end"], r.get("available_at"), r.get("issued_at"), r["source_row"], encoded(r["original"]), encoded(r["values"]), encoded(r["availability"])) for r in rows])


def confirm(path, preview_id, body, actor, key):
    actor = require_actor(actor); _fields(body, {"confirmed", "preview_hash", "base_source_id", "reason"}, ("confirmed", "preview_hash", "base_source_id", "reason")); reason = _text(body["reason"], "确认导入或研究派生的理由")
    if body["confirmed"] is not True: raise ValueError("请明确确认本次预检和资料版本，不自动导入")
    payload = {"preview_id": _id(preview_id, "预检记录"), **body}
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, payload)
        if prior: return prior
        record = c.execute("SELECT * FROM energy_data_preview WHERE id=?", (preview_id,)).fetchone()
        if not record or record["actor"] != actor: raise PermissionError("请由发起本次预检的已登录身份明确确认")
        if record["preview_hash"] != body["preview_hash"] or record["source_id"] != body["base_source_id"]: raise ValueError("预检内容或原版本已变化，请核对后重新预检")
        applied = c.execute("SELECT result_json FROM energy_data_application WHERE preview_id=?", (preview_id,)).fetchone()
        if applied:
            result = json.loads(applied[0]); remember(c, key, actor, payload, result); return result
        before = source(c, record["source_id"]); stored = json.loads(record["payload_json"]); summary = json.loads(record["summary_json"]); root_id, head = _lineage(c, record["source_id"])
        if (before["content_hash"], before["meta_hash"], head) != (stored["base_content_hash"], stored["base_meta_hash"], record["base_head_id"]) or head != before["id"]: raise ValueError("原资料已有更新版本，本次旧预检不能覆盖新版本")
        if not summary["can_confirm"] or summary["blocking"]: raise ValueError("预检有阻断错误，尚未导入；请先核对逐行问题与授权原件")
        if record["kind"] == "asset_import":
            asset = _asset(c, before["id"], record["asset_id"]); rows, issues, contract = _parse_asset(c, before["id"], asset)
            if any(i["severity"] == "error" for i in issues): raise ValueError("确认时原件未通过逐行校验，未写入任何新版本")
        else:
            proposal = [{k: x[k] for k in ("start", "field", "value", "reason", "issue_id")} for x in stored["changes"]]
            rows, contract, _ = _correction(c, before["id"], proposal)
        row_hash = digest([{k: r[k] for k in ("start", "end", "source_row", "original", "values")} for r in rows])
        if row_hash != stored["rows_hash"] or digest(contract) != stored["contract_hash"]: raise ValueError("原件、业务映射或修正内容已变化，未写入新版本")
        app, at = ident("data_application"), now(); child = None; impact_counts = {}; dependency_impacts = []
        if summary["changes"]["count"]:
            original, _ = _root(c, before["id"]); meta = dict(before["metadata"])
            quality = {q["key"]: q for q in summary["quality"]}; corrected = {x["field"] for x in stored.get("changes", [])}
            if record["kind"] == "manual_correction": corrected |= {f["key"] for f in before["metadata"]["fields"] if f.get("role") == "research_correction"}
            fields = []
            for f in contract["fields"]:
                item = dict(f)
                if f["key"] in quality: item["quality"] = {k: v for k, v in quality[f["key"]].items() if k not in ("key", "name", "unit")}
                if f["key"] in corrected: item.update(original_role=f["role"], role="research_correction")
                fields.append(item)
            logical_hash = digest([{k: r[k] for k in ("start", "end", "original", "values")} for r in rows])
            content_hash = logical_hash if record["kind"] == "manual_correction" else asset["content_hash"]
            meta.update(fields=fields, row_count=len(rows), start=rows[0]["start"], end=rows[-1]["end"], source_mode="research_derived" if record["kind"] == "manual_correction" else "public_reference",
                        name="CAISO NP15 · 人工研究派生" if record["kind"] == "manual_correction" else "CAISO NP15 · 新原件版本", parent_source_id=before["id"], root_source_id=root_id, parent_content_hash=before["content_hash"],
                        lineage_kind=record["kind"], known_at=at, application_id=app, original_asset_sha256=(before["metadata"].get("original_asset_sha256") or before["metadata"].get("sha256") or original["content_hash"]) if record["kind"] == "manual_correction" else asset["content_hash"], root_original_asset_sha256=original["content_hash"], values_content_hash=logical_hash, input_rebuild_required=True, feature_cache_reuse_allowed=False,
                        publication_verified=False, original_model_replay_allowed=False, data_version_state="unprepared", provenance="人工意见形成的研究派生，原始原件与原发布实测不改" if record["kind"] == "manual_correction" else contract.get("provenance", "已授权原件"))
            meta["known_gaps"] = list(dict.fromkeys(meta.get("known_gaps", [])+["本版本尚无自身已准备输入与模型输出，未复用旧来源矩阵或预测"]+(["人工研究派生值不是新发布实测，原始发布时间不补造"] if record["kind"] == "manual_correction" else [])))
            if record["kind"] == "asset_import": meta.update(relative_path=asset["relative_path"], sha256=asset["content_hash"])
            for row in rows:
                if row["start"] in {x["start"] for x in stored.get("changes", [])}:
                    row["available_at"] = None; row["issued_at"] = None
                    for x in stored.get("changes", []):
                        if x["start"] == row["start"]: row["availability"][x["field"]] = {"available_at": None, "issued_at": None, "research_known_at": at, "kind": "manual_research_correction"}
            child = ident("source"); c.execute("INSERT INTO energy_source VALUES(?,?,?,?,?)", (child, at, content_hash, digest(meta), encoded(meta))); _persist_intervals(c, child, rows)
            dependency_impacts = _collect_impacts(c, before["id"], summary["changes"])
            impact_counts = {"source": 1}
            for item in dependency_impacts: impact_counts[item["kind"]] = impact_counts.get(item["kind"], 0)+1
        state = "unchanged" if child is None else "derived" if record["kind"] == "manual_correction" else "imported"
        result = {"application_id": app, "preview_id": preview_id, "source_id": before["id"], "new_source_id": child, "state": state, "known_at": at, "state_name": {"unchanged": "已核验数值一致", "derived": "研究派生版本已保存", "imported": "新原件版本已导入"}[state],
                  "impact_counts": impact_counts, "task_count": sum(impact_counts.values()), "models_or_predictions_copied": False,
                  "message": "数值一致，核验记录已保存，未创建重复来源或待办" if child is None else "新版本已保存；旧数据不覆盖，输入、预测和复盘没有冒充重算完成"}
        c.execute("INSERT INTO energy_data_application VALUES(?,?,?,?,?,?,?,?,?,?)", (app, at, at, actor, preview_id, before["id"], child, state, reason, encoded(result)))
        if child:
            c.execute("INSERT INTO energy_data_lineage VALUES(?,?,?,?,?,?,?)", (child, before["id"], root_id, app, at, at, record["kind"]))
            persisted_counts = _store_impacts(c, before["id"], child, app, actor, summary["changes"], dependency_impacts)
            if persisted_counts != impact_counts: raise ValueError("变更影响登记未保持一致，整批回滚")
            for x in stored.get("changes", []):
                if x.get("issue_id"):
                    c.execute("INSERT INTO energy_data_issue_action VALUES(?,?,?,?,?,?,?,?)", (ident("data_issue_action"), at, actor, x["issue_id"], app, "correction_recorded", x["reason"], encoded({"new_source_id": child, "known_at": at, "formal_observation_changed": False})))
        action(c, actor, "data_version_confirmed", app, {"source_id": before["id"], "new_source_id": child, "state": state, "impact_counts": impact_counts, "models_or_predictions_copied": False, "reason": reason})
        # Keep the immutable application result deterministic across repeated keys.
        remember(c, key, actor, payload, result); return result


def _store_impacts(c, sid, child, app, actor, changes, dependency_impacts=None):
    items = [{"kind": "source", "reason": "新资料版本已形成；未复制旧模型、特征矩阵或预测，新版本能力须独立准备", "scope": {"dates": changes["dates"], "fields": [x["key"] for x in changes["fields"]], "certainty": "actual_source_change"}}]+(_collect_impacts(c, sid, changes) if dependency_impacts is None else dependency_impacts)
    counts = {}
    for item in items:
        oid = ident("data_impact"); at = now(); kind = item["kind"]; counts[kind] = counts.get(kind, 0)+1
        c.execute("INSERT INTO energy_data_impact VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (oid, at, app, sid, child, kind, item.get("model_id"), item.get("snapshot_id"), item.get("run_id"), item.get("plan_id"), item.get("review_id"), item["reason"], encoded(item["scope"])))
        task = {"source": "register_source_contract", "input": "rebuild_inputs", "run": "rebuild_inputs", "model_dependency": "verify_dependencies", "plan": "review_plan", "review": "review_actuals"}[kind]
        state = "missing_capability" if kind == "source" else "needs_rebuild" if task == "rebuild_inputs" else "needs_review"
        c.execute("INSERT INTO energy_data_task VALUES(?,?,?,?,?,?,?,?,?)", (ident("data_task"), at, actor, app, oid, child, task, state, TASK_NAMES[task]+"；此记录仅为待办，未执行输入准备、模型推理或人审确认"))
    return counts


def record_issue(path, body, actor, key):
    actor = require_actor(actor); _fields(body, {"source_id", "start", "field", "reason"}, ("source_id", "start", "field", "reason")); reason = _text(body["reason"], "数据问题说明")
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, body)
        if prior: return prior
        sid = _id(body["source_id"], "资料版本"); s = source(c, sid); start = instant(body["start"]); field = body["field"]
        if not isinstance(field, str) or field not in {f["key"] for f in s["metadata"]["fields"]}: raise ValueError("请选择当前来源实际存在的字段")
        row = c.execute("SELECT * FROM energy_interval WHERE source_id=? AND start_at=?", (sid, start)).fetchone()
        if not row: raise ValueError("当前来源没有对应原始区间")
        oid = ident("data_issue"); raw = json.loads(row["original_json"]).get(field)
        c.execute("INSERT INTO energy_data_issue VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (oid, now(), actor, sid, None, row["id"], start, row["source_row"], field, "manual_question", "question", reason, encoded(raw)))
        action(c, actor, "data_issue_recorded", oid, {"source_id": sid, "start": start, "field": field, "reason": reason})
        result = {"issue_id": oid, "message": "问题已定位到原时段和字段，原值未修改"}; remember(c, key, actor, body, result); return result


def record_opinion(path, issue_id, body, actor, key):
    actor = require_actor(actor); _fields(body, {"source_id", "decision", "reason", "application_id", "confirmed"}, ("source_id", "decision", "reason")); reason = _text(body["reason"], "问题处理或复查意见")
    if body["decision"] not in ("noted", "needs_review", "rejected", "reviewed"): raise ValueError("请选择记录意见、需复查、不作修正或已复查")
    payload = {"issue_id": _id(issue_id, "数据问题"), **body}
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, payload)
        if prior: return prior
        row = c.execute("SELECT * FROM energy_data_issue WHERE id=? AND source_id=?", (issue_id, _id(body["source_id"], "资料版本"))).fetchone()
        if not row: raise ValueError("数据问题不属于当前来源")
        app = None
        if body.get("application_id"):
            app = c.execute("SELECT * FROM energy_data_application WHERE id=? AND source_id=?", (_id(body["application_id"], "修正回执"), row["source_id"])).fetchone()
            if not app or not app["new_source_id"]: raise ValueError("此问题没有对应实际形成的新资料版本")
        if body["decision"] == "reviewed":
            if body.get("confirmed") is not True or app is None: raise ValueError("请明确选择实际修正回执并确认复查；意见本身不代表已修正")
            old = c.execute("SELECT values_json FROM energy_interval WHERE id=?", (row["interval_id"],)).fetchone() if row["interval_id"] else None
            new = c.execute("SELECT values_json FROM energy_interval WHERE source_id=? AND start_at=?", (app["new_source_id"], row["start_at"])).fetchone()
            if not old or not new or json.loads(old[0]).get(row["field_key"]) == json.loads(new[0]).get(row["field_key"]): raise ValueError("该回执没有改变此问题对应数值，不能标记为修正后已复查")
        oid = ident("data_issue_action"); detail = {"new_source_id": app["new_source_id"] if app else None, "formal_observation_changed": False, "raw_asset_modified": False, "review_scope": "研究派生核对，不改变原件预检的错误与缺失", "publication_status": "人工意见不补造原发布时点"}
        c.execute("INSERT INTO energy_data_issue_action VALUES(?,?,?,?,?,?,?,?)", (oid, now(), actor, issue_id, app["id"] if app else None, body["decision"], reason, encoded(detail)))
        action(c, actor, "data_issue_opinion_saved", issue_id, {"decision": body["decision"], "application_id": app["id"] if app else None, "reason": reason})
        result = {"issue_id": issue_id, "action_id": oid, "message": "研究意见已追加保存，原值、旧来源和原发布时点不改"}; remember(c, key, actor, payload, result); return result


def versions(path, source_id, page=0):
    with opened(path) as c:
        root, head = _lineage(c, source_id); ids = [root]+[x["source_id"] for x in c.execute("SELECT source_id FROM energy_data_lineage WHERE root_source_id=? ORDER BY rowid", (root,))]
        total = len(ids); page, pages = _pages(total, page)
        ordered = list(reversed(list(enumerate(ids, 1))))[page*5:page*5+5]
        return {"items": [{**_version(c, sid), "version": n, "current_head": sid == head, "capabilities": _caps(c, sid)} for n, sid in ordered], "page": page, "pages": pages, "total": total, "head_source_id": head}


def _impact_dto(c, row):
    scope = json.loads(row["scope_json"]); module = scope.get("module"); name = {"source": "新资料版本", "input": "原输入快照", "model_dependency": "模型输入合同", "run": "原模型运行", "plan": "固定研究方案", "review": "已存实绩复盘"}[row["kind"]]
    if module in MODULES: name = MODULES[module]["name"]+" · "+name
    if row["plan_id"]:
        p = c.execute("SELECT day,version FROM energy_plan WHERE id=?", (row["plan_id"],)).fetchone()
        name += " · "+p["day"]+"第"+str(p["version"])+"版"
    labels = {f["key"]: f["name"] for f in _root(c, row["source_id"])[0]["metadata"]["fields"]}
    return {"id": row["id"], "application_id": row["application_id"], "source_id": row["source_id"], "affected_source_id": row["affected_source_id"], "kind": row["kind"], "name": name, "reason": row["reason"], "dates": scope.get("dates", []), "starts": scope.get("starts", []), "fields": [{"key": f, "name": labels.get(f, "已登记原始字段")} for f in scope.get("fields", [])], "scope": scope,
            **{k: row[k] for k in ("model_id", "snapshot_id", "run_id", "plan_id", "review_id")}}


def impacts(path, source_id, page=0, application_id=None):
    with opened(path) as c:
        source(c, source_id); where, args = "(source_id=? OR affected_source_id=?)", [source_id, source_id]
        if application_id: where += " AND application_id=?"; args.append(_id(application_id, "变更回执"))
        total = c.execute("SELECT count(*) FROM energy_data_impact WHERE "+where, args).fetchone()[0]; page, pages = _pages(total, page)
        rows = c.execute("SELECT * FROM energy_data_impact WHERE "+where+" ORDER BY rowid LIMIT 5 OFFSET ?", args+[page*5]).fetchall()
        return {"items": [_impact_dto(c, r) for r in rows], "page": page, "pages": pages, "total": total}


def tasks(path, source_id, page=0):
    with opened(path) as c:
        source(c, source_id); total = c.execute("SELECT count(*) FROM energy_data_task WHERE source_id=?", (source_id,)).fetchone()[0]; page, pages = _pages(total, page)
        rows = c.execute("SELECT t.*,i.scope_json FROM energy_data_task t JOIN energy_data_impact i ON i.id=t.impact_id WHERE t.source_id=? ORDER BY t.rowid LIMIT 5 OFFSET ?", (source_id, page*5)).fetchall()
        return {"items": [{"id": r["id"], "created_at": r["created_at"], "application_id": r["application_id"], "impact_id": r["impact_id"], "name": TASK_NAMES[r["kind"]], "kind": r["kind"], "state": r["state"], "status_name": {"needs_rebuild": "待重建，尚未执行", "needs_review": "待核对，尚未人审", "missing_capability": "新来源能力待登记"}[r["state"]], "description": r["description"], "scope": json.loads(r["scope_json"])} for r in rows], "page": page, "pages": pages, "total": total,
                "actual_capabilities": _caps(c, source_id), "execution_notice": "待办登记不等于输入已准备或模型已运行；实际能力只统计本来源自身记录"}


if __name__ == "__main__":
    import argparse
    import getpass
    parser = argparse.ArgumentParser(description="只登记当前来源固定交接清单的授权原件，不接收路径或网址，不导入或运行模型")
    parser.add_argument("--source-id", required=True); parser.add_argument("--key", required=True); parser.add_argument("--reason", required=True)
    parser.add_argument("--confirm-registration", action="store_true")
    args = parser.parse_args()
    print(encoded(register_manifest_assets(None, args.source_id, "server:"+getpass.getuser(), args.key, confirmed=args.confirm_registration, reason=args.reason)))
