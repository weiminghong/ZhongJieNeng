"""Import the verified original package. No network download or model fitting."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta
from pathlib import Path
import hashlib
import json
import math

from .energy_contracts import MODULES, instant
from .energy_store import initialize, opened, now, encoded, digest, ident, action


def checked_file(root, relative, expected):
    p = (root / relative).resolve()
    if not p.is_relative_to(root.resolve()) or not p.is_file():
        raise ValueError("原件不存在或超出已授权资产目录")
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    if h.hexdigest() != expected:
        raise ValueError("原件校验未通过，不能导入不同版本的资料")
    return p


def number(value):
    if value is None or str(value).strip().lower() in ("", "nan", "null", "none"):
        return None
    v = float(value)
    if not math.isfinite(v):
        raise ValueError("原件包含非有限数字，请保留问题原件后核查")
    return v


def import_original(handoff_path, path=None):
    """Server-side command; stores raw cells plus typed values and exact provenance."""
    handoff_path = Path(handoff_path).resolve()
    h = json.loads(handoff_path.read_text(encoding="utf-8"))
    if h.get("profile") != "caiso_np15" or len(h.get("datasets", [])) != 1:
        raise ValueError("仅接收本轮核验的CAISO主版本")
    root = handoff_path.parent
    d = h["datasets"][0]
    if d.get("timezone") != "UTC" or d.get("currency") != "USD" or d.get("interval_minutes") != 60:
        raise ValueError("原型的UTC、美元及小时口径不匹配")
    file = checked_file(root, d["relative_path"], d["sha256"])
    fields = d["fields"]
    with file.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != [x["key"] for x in fields]:
            raise ValueError("字段顺序与核验清单不一致")
        rows = list(reader)
    if not rows:
        raise ValueError("原件没有可用区间")
    meta = {**d, "name": "CAISO NP15 · 原型主数据", "provenance": h["source_name"],
            "fields": fields, "known_gaps": h.get("known_gaps", []),
            "row_count": len(rows), "start": instant(rows[0][d["time_column"]]),
            "end": instant(datetime.fromisoformat(instant(rows[-1][d["time_column"]])) + timedelta(hours=1)),
            "weather_scope": "旧金山单点历史再分析代理", "publication_verified": False,
            "time_basis": "UTC原始计算日", "asset_root": str(root)}
    meta_hash = digest(meta)
    initialize(path)
    with opened(path, write=True) as c:
        old = c.execute("SELECT id FROM energy_source WHERE content_hash=? AND meta_hash=?", (d["sha256"], meta_hash)).fetchone()
        if old:
            sid = old["id"]
        else:
            sid = ident("source")
            c.execute("INSERT INTO energy_source VALUES(?,?,?,?,?)", (sid, now(), d["sha256"], meta_hash, encoded(meta)))
            seen = set()
            entries = []
            for line, row in enumerate(rows, 2):
                start = instant(row[d["time_column"]])
                if start in seen:
                    raise ValueError("原件存在重复UTC区间，不能任取一条覆盖")
                seen.add(start)
                end = instant(datetime.fromisoformat(start) + timedelta(hours=1))
                vals = {}
                for field in fields:
                    key = field["key"]
                    vals[key] = row[key] if field["role"] in ("timestamp", "identity", "location") or key in ("hub", "node") else number(row[key])
                availability = {x["key"]: {"available_at": x.get("available_at"), "issued_at": x.get("issued_at")} for x in fields}
                entries.append((ident("interval"), sid, start, end, None, None, line, encoded(row), encoded(vals), encoded(availability)))
            c.executemany("INSERT INTO energy_interval VALUES(?,?,?,?,?,?,?,?,?,?)", entries)
            action(c, "system:original-import", "source_imported", sid, {"rows": len(rows), "content_hash": d["sha256"]})
        counts = {}
        model_ids = {}
        run_ids = {}
        for model in h["models"]:
            module = model["module_id"]
            if module not in MODULES:
                raise ValueError("原模型模块不符合四模块合同")
            ref = model["reference_predictions"]
            predfile = checked_file(root, ref["relative_path"], ref["sha256"])
            manifest = {**model, "source_hash": d["sha256"], "recorded_input_snapshot": False}
            dictionary_ref={"path":"feature_dictionary.json","sha256":"e3103e984208aa17cdf316a3c45d5eb29314f4539c9f1b98cb6307197eaf59b2"}
            if (root/dictionary_ref["path"]).is_file():
                definition=json.loads(checked_file(root,dictionary_ref["path"],dictionary_ref["sha256"]).read_text(encoding="utf-8"))
                if definition["model_features"][module]!=model["feature_names"]:
                    raise ValueError("派生字典与该原模型的输入顺序不一致")
                manifest["feature_dictionary"]=dictionary_ref
            old = c.execute("SELECT id FROM energy_model WHERE source_id=? AND module=? AND manifest=?", (sid, module, encoded(manifest))).fetchone()
            mid = old["id"] if old else ident("model")
            if not old:
                c.execute("INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)", (mid, now(), module, sid, MODULES[module]["name"] + " · 原始XGBoost完整版本", "recorded_only", encoded(manifest)))
            model_ids[module] = mid
            by_day = {}
            with predfile.open(encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    start = instant(row[ref["timestamp_column"]])
                    by_day.setdefault(start[:10], []).append((start, row))
            if sum(map(len, by_day.values())) != ref["rows"]:
                raise ValueError("保存预测条数与校验清单不一致")
            counts[module] = sum(map(len, by_day.values()))
            for day, points in sorted(by_day.items()):
                key = digest({"source": sid, "module": module, "manifest": manifest, "day": day})
                old = c.execute("SELECT id FROM energy_run WHERE request_key=?", (key,)).fetchone()
                rid = old["id"] if old else ident("run")
                run_ids[(module, day)] = rid
                if old:
                    continue
                baseline_module = model["output"].get("addback_baseline")
                baseline_id = run_ids.get((baseline_module, day)) if baseline_module else None
                if baseline_module and not baseline_id:
                    raise ValueError("修正预测缺少对应的原始基线")
                inp = {"source_hash": d["sha256"], "prediction_file_hash": ref["sha256"], "features": model["feature_names"],
                       "feature_count": model["feature_count"], "preprocessor": model["preprocessor"],
                       "snapshot_status": "not_recorded", "publication_status": "unknown"}
                c.execute("INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (rid, now(), sid, mid, module, day, meta["end"], "reconstruction", "recorded", baseline_id, digest(inp), encoded(inp), encoded(h.get("known_gaps", [])), key))
                for start, row in points:
                    predicted = number(row[ref["output_column"]])
                    baseline = number(row[ref["baseline_column"]]) if ref.get("baseline_column") else None
                    correction = number(row[ref["correction_column"]]) if ref.get("correction_column") else None
                    if predicted is None:
                        raise ValueError("保存预测缺少有效输出")
                    if baseline is not None and correction is not None:
                        expected = max(0, baseline + correction) if module == "pv_update" else baseline + correction
                        if not math.isclose(predicted, expected, rel_tol=1e-5, abs_tol=1e-3):
                            raise ValueError("修正量加回原基线与保存值不一致")
                    c.execute("INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)", (rid, start, instant(datetime.fromisoformat(start)+timedelta(hours=1)), predicted if correction is None else correction, baseline, correction, predicted, None, None))
        action(c, "system:original-import", "original_predictions_imported", sid, counts)
    return {"source_id": sid, "rows": len(rows), "fields": len(fields), "predictions": counts, "mode": "reconstruction", "callable_models": 0}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("handoff")
    parser.add_argument("--db")
    args = parser.parse_args()
    print(encoded(import_original(args.handoff, args.db)))
