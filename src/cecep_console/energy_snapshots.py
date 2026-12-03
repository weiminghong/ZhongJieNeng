"""Materialize audited original features without fitting or inventing availability.

The original matrices are replay inputs, not original point-in-time snapshots.
Missing matrix dates may use the original, hash-checked pure feature functions.
Only reconstruction mode is supported by these historical source assets.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
import warnings

from .energy_contracts import MODULES, hours, instant, require_actor
from .energy_imports import checked_file
from .energy_store import opened, source, now, encoded, digest, ident, action


PURE_FUNCTIONS = {
    "generation_two_stage_gpu.py": {
        "present", "add_time_features", "add_lag_and_roll_features", "build_frame",
        "day_ahead_features", "intraday_features",
    },
    "price_spread_retrain_gpu.py": {
        "unique_present", "add_time_features", "add_supply_features", "add_lag_roll_features",
        "build_frame", "lag_features", "day_ahead_price_features", "spread_features",
    },
}
PURE_CONSTANTS = {"TARGET", "DA_TARGET", "SPREAD_TARGET", "FORBIDDEN_DA_COLUMNS", "RANDOM_SEED"}
SAFE_CALLS = {
    "set", "list", "tuple", "len", "int", "str", "min", "max", "sorted", "range", "RuntimeError",
    "copy", "clip", "shift", "rolling", "mean", "std", "sin", "cos", "maximum", "append", "add",
    "intersection", "replace", "issubset", "astype",
} | set().union(*PURE_FUNCTIONS.values())
BASELINE_COLUMNS = {"pv_update": ("pv_day", "solar_da_model_pred_mw"),
                    "price_update": ("price_day", "dam_lmp_model_pred")}


def _load_pure_pipeline(root, model):
    import numpy as np
    import pandas as pd
    spec = model["manifest"].get("preprocessor", {})
    name = spec.get("script")
    if name not in PURE_FUNCTIONS or not spec.get("pipeline_hash"):
        raise ValueError("此版本没有经过核验的原始纯特征处理入口")
    file = checked_file(root, "source_project/energy_poc/" + name, spec["pipeline_hash"])
    tree = ast.parse(file.read_text(encoding="utf-8"))
    nodes = [ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)]
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in PURE_FUNCTIONS[name]:
            for part in ast.walk(node):
                if isinstance(part, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal)):
                    raise ValueError("原特征工序包含未经批准的外部操作")
                if isinstance(part, ast.Attribute) and part.attr.startswith("__"):
                    raise ValueError("原特征工序包含未经批准的外部操作")
                if isinstance(part, ast.Name) and part.id.startswith("__"):
                    raise ValueError("原特征工序包含未经批准的外部操作")
                if isinstance(part, ast.Call):
                    call = part.func.id if isinstance(part.func, ast.Name) else part.func.attr if isinstance(part.func, ast.Attribute) else None
                    if call not in SAFE_CALLS:
                        raise ValueError("原特征工序含未经核验的函数调用")
            nodes.append(node)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in PURE_CONSTANTS for t in node.targets):
            ast.literal_eval(node.value)
            nodes.append(node)
    namespace = {"np": np, "pd": pd}
    module = ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[]))
    exec(compile(module, str(file), "exec"), namespace)
    if "build_frame" not in namespace:
        raise ValueError("原特征工序缺少输入构造函数")
    return namespace


def _matrix_rows(root, model, target_starts):
    """Returns exact signed cache rows; unknown dates are not filled with neighbors."""
    import numpy as np
    spec = model["manifest"].get("feature_reconstruction", {})
    if not spec.get("features_path") or not spec.get("features_sha256"):
        return {}, None
    file = checked_file(root, spec["features_path"], spec["features_sha256"])
    with np.load(file, allow_pickle=False) as cache:
        names = [str(x) for x in cache["feature_names"]]
        values = cache["values"]
        stamps = [instant(str(x)) for x in cache["timestamp_utc"]]
        if names != model["manifest"]["feature_names"] or values.shape != (len(stamps), len(names)):
            raise ValueError("已保存重建输入的列序或矩阵形状与模型不一致")
        if values.dtype != np.dtype("float32") or len(set(stamps)) != len(stamps):
            raise ValueError("已保存重建输入的类型或时段存在问题")
        if np.isinf(values).any():
            raise ValueError("重建输入包含无穷值，不能作为执行快照")
        result = {t: values[i].copy() for i, t in enumerate(stamps) if t in target_starts}
    return result, {"path": spec["features_path"], "sha256": spec["features_sha256"]}


def _rebuild_rows(root, model, metadata, source_hash, starts, upstream):
    import numpy as np
    import pandas as pd
    file = checked_file(root, metadata["relative_path"], source_hash)
    raw = pd.read_csv(file)
    time_column = metadata["time_column"]
    raw[time_column] = pd.to_datetime(raw[time_column], utc=True)
    raw = raw.set_index(time_column).sort_index()
    if raw.index.has_duplicates:
        raise ValueError("原始资料有重复时段，不能重建模型输入")
    ns = _load_pure_pipeline(root, model)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", pd.errors.PerformanceWarning)
        frame = ns["build_frame"](raw)
    if model["module"] in BASELINE_COLUMNS:
        column = BASELINE_COLUMNS[model["module"]][1]
        linked = pd.Series(upstream, dtype=float)
        linked.index = pd.to_datetime(linked.index, utc=True)
        frame[column] = linked.reindex(frame.index)
    names = model["manifest"]["feature_names"]
    if any(name not in frame.columns for name in names):
        raise ValueError("原处理工序无法产生该模型所需全部输入")
    selected = frame.reindex(pd.to_datetime(sorted(starts), utc=True))[names]
    selected = selected.replace([np.inf, -np.inf], np.nan).astype(np.float32)
    return {instant(t): row.copy() for t, row in zip(selected.index, selected.to_numpy())}


def prepare_inputs(path, source_id, module, day, cutoff, actor, *, model_id=None,
                   baseline_id=None, mode="reconstruction"):
    """Append input snapshots; never changes weights, old snapshots or raw values.

    An explicit baseline replaces only the original pipeline's upstream-model
    input column, with its run/point provenance retained in the new snapshot.
    That is a new execution input, not a claim about an old frozen snapshot.
    """
    require_actor(actor)
    if module not in MODULES:
        raise ValueError("请选择原型四个模型模块之一")
    if mode != "reconstruction":
        raise ValueError("原历史资料缺真实发布时间，不能生成严格事前输入快照")
    try:
        cutoff = instant(cutoff)
        grid = hours(day)
    except (TypeError, ValueError):
        raise ValueError("业务日期或研究截止不正确，请使用包含时区的时间") from None
    with opened(path) as c:
        s = source(c, source_id)
        row = c.execute("SELECT * FROM energy_model WHERE source_id=? AND module=?" + (" AND id=?" if model_id else " ORDER BY rowid DESC LIMIT 1"),
                        (source_id, module, model_id) if model_id else (source_id, module)).fetchone()
        if not row:
            raise ValueError("当前来源没有指定模型的输入合同")
        model = dict(row); model["manifest"] = json.loads(model.pop("manifest"))
        intervals = [dict(r) for r in c.execute("SELECT id,start_at,end_at FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<? ORDER BY start_at",
                                              (source_id, grid[0]["start"], grid[-1]["end"]))]
        if not intervals:
            raise ValueError("此日期不在当前原始资料范围内")
        upstream = {}; baseline = None
        if module in BASELINE_COLUMNS:
            base_module, _ = BASELINE_COLUMNS[module]
            if model["manifest"].get("output", {}).get("addback_baseline") != base_module:
                raise ValueError("此修订的上游基线合同与模块不一致")
            if baseline_id:
                baseline = c.execute("SELECT * FROM energy_run WHERE id=?", (baseline_id,)).fetchone()
            else:
                ref_hash = model["manifest"].get("reference_predictions", {}).get("sha256")
                baseline = c.execute("SELECT * FROM energy_run WHERE source_id=? AND day=? AND module=? AND origin='recorded' AND json_extract(input_json,'$.prediction_file_hash')=? ORDER BY rowid DESC LIMIT 1",
                                     (source_id, day, base_module, ref_hash)).fetchone()
            if not baseline or baseline["source_id"] != source_id or baseline["day"] != day or baseline["module"] != base_module or baseline["mode"] != mode:
                raise ValueError("缺少同来源、同日期、同模式且绑定明确的日前基线")
            baseline = dict(baseline)
            upstream = {r["start_at"]: float(r["predicted"]) for r in c.execute("SELECT * FROM energy_prediction WHERE run_id=?", (baseline["id"],))}
    root = Path(s["metadata"]["asset_root"]).resolve()
    # Verify the source even when the corresponding original feature cache exists.
    checked_file(root, s["metadata"]["relative_path"], s["content_hash"])
    wanted = {r["start_at"] for r in intervals}
    matrix, cache = _matrix_rows(root, model, wanted)
    cached_starts = set(matrix)
    missing = wanted - set(matrix)
    pipeline = model["manifest"].get("preprocessor", {})
    if missing and pipeline.get("script") in PURE_FUNCTIONS and pipeline.get("pipeline_hash"):
        matrix.update(_rebuild_rows(root, model, s["metadata"], s["content_hash"], missing, upstream))
    names = model["manifest"]["feature_names"]
    allowed_missing = model["manifest"].get("native_missing_inputs_allowed",
                                           model["manifest"].get("feature_reconstruction", {}).get("native_missing_allowed", False))
    prepared = []; skipped = []
    for interval in intervals:
        start = interval["start_at"]
        values = matrix.get(start)
        if values is None:
            skipped.append({"start": start, "reason": "此时段没有经过核验的原模型输入"}); continue
        if baseline:
            if start not in upstream:
                skipped.append({"start": start, "reason": "绑定基线缺少对应小时"}); continue
            column = BASELINE_COLUMNS[module][1]
            if column not in names:
                raise ValueError("修订模型未声明原来的基线输入字段")
            import numpy as np
            values[names.index(column)] = np.float32(upstream[start])
        converted = []; missing_names = []
        for name, value in zip(names, values):
            number = float(value)
            if number != number:
                converted.append(None); missing_names.append(name)
            elif abs(number) == float("inf"):
                raise ValueError("模型输入包含非法无穷值")
            else:
                converted.append(number)
        if missing_names and not allowed_missing:
            skipped.append({"start": start, "reason": "原模型要求完整输入，已有资料不足", "missing_features": missing_names}); continue
        provenance = {"source_hash": s["content_hash"], "source_interval_id": interval["id"], "model_id": model["id"],
                      "preprocessor": model["manifest"].get("preprocessor"), "original_matrix": cache if start in cached_starts else None,
                      "reconstruction_method": "verified_matrix" if start in cached_starts else "original_pure_functions",
                      "baseline_run_id": baseline["id"] if baseline else None,
                      "origin": "reconstructed_execution_input", "original_frozen_snapshot": False,
                      "publication_verified": False, "missing_features": missing_names}
        entry = {"source_id": source_id, "module": module, "start_at": start, "end_at": interval["end_at"], "cutoff_at": cutoff,
                 "mode": mode, "feature_names": names, "values": converted, "availability": [None] * len(names), "provenance": provenance}
        prepared.append((entry, digest(entry)))
    if not prepared:
        raise ValueError("所选日没有满足原模型输入要求的时段；请查看原始缺项与基线范围")
    ids = []; created = 0
    with opened(path, write=True) as c:
        for entry, fingerprint in prepared:
            old = c.execute("SELECT id FROM energy_feature_snapshot WHERE content_hash=?", (fingerprint,)).fetchone()
            oid = old["id"] if old else ident("feature_snapshot")
            if not old:
                c.execute("INSERT INTO energy_feature_snapshot VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (oid, now(), source_id, module, entry["start_at"], entry["end_at"], cutoff, mode,
                           encoded(names), encoded(entry["values"]), encoded(entry["availability"]), encoded(entry["provenance"]), fingerprint))
                created += 1
            ids.append(oid)
        if created:
            action(c, actor, "execution_inputs_prepared", model["id"], {"day": day, "cutoff": cutoff, "mode": mode,
                                                                       "snapshots": ids, "created": created, "skipped": skipped,
                                                                       "weight_updates": False, "original_frozen_snapshot": False})
    return {"snapshot_ids": ids, "model_id": model["id"], "module": module, "count": len(ids), "created": created,
            "reused": len(ids)-created, "skipped": skipped, "mode": mode, "baseline_id": baseline["id"] if baseline else None,
            "original_frozen_snapshot": False, "publication_verified": False}
