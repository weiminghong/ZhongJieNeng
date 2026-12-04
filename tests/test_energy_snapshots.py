"""Input materialization boundaries, with small explicit synthetic fixtures only."""
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from cecep_console.energy_imports import import_original
from cecep_console.energy_snapshots import prepare_inputs
from cecep_console.energy_store import opened, encoded


class EnergySnapshots(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "fixture.sqlite3"
        self.day = "2025-01-01"
        self.cutoff = "2025-01-02T00:00:00Z"
        self.times = [(datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(hours=i)).isoformat() for i in range(3)]
        with (self.root / "source.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["timestamp_utc", "solar_actual_mw", "dam_lmp", "rt_lmp", "temperature_2m"])
            for i, t in enumerate(self.times):
                w.writerow([t, 20+i, 10+i, 12+i, "" if i == 1 else 15+i])
        with (self.root / "pred.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["timestamp_utc", "pv", "updated", "residual", "da", "spread", "rt"])
            for i, t in enumerate(self.times):
                w.writerow([t, 18+i, 18+i, 0, 9+i, 2, 11+i])
        self.models = []
        for module, column, baseline, correction in [
            ("pv_day", "pv", None, None), ("pv_update", "updated", "pv", "residual"),
            ("price_day", "da", None, None), ("price_update", "rt", "da", "spread"),
        ]:
            names = ["solar_da_model_pred_mw" if module == "pv_update" else "dam_lmp_model_pred" if module == "price_update" else "temperature_2m", "temperature_2m" if baseline else "hour"]
            values = [[18+i if module == "pv_update" else 9+i if module == "price_update" else float("nan") if i == 1 else 15+i,
                       float("nan") if baseline and i == 1 else 15+i if baseline else i] for i in range(3)]
            relative = module + ".npz"
            np.savez(self.root / relative, feature_names=np.asarray(names), timestamp_utc=np.asarray(self.times), values=np.asarray(values, dtype=np.float32))
            self.models.append(dict(module_id=module, feature_count=2, feature_names=names,
                                    preprocessor={"script": "explicit_synthetic_fixture"},
                                    output={"addback_baseline": module.replace("update", "day") if baseline else None},
                                    feature_reconstruction={"features_path": relative, "features_sha256": self.sha(relative), "native_missing_allowed": module.startswith("price")},
                                    reference_predictions={"relative_path": "pred.csv", "sha256": self.sha("pred.csv"), "timestamp_column": "timestamp_utc", "rows": 3,
                                                           "output_column": column, "baseline_column": baseline, "correction_column": correction}))
        units={"timestamp_utc":"ISO8601","solar_actual_mw":"MW","dam_lmp":"USD/MWh","rt_lmp":"USD/MWh","temperature_2m":"°C"}
        fields = [dict(key=k, name=k, unit=units[k], role="timestamp" if k == "timestamp_utc" else "actual", group="power")
                  for k in ["timestamp_utc", "solar_actual_mw", "dam_lmp", "rt_lmp", "temperature_2m"]]
        self.handoff = dict(profile="caiso_np15", source_name="显式合成软件测试夹具，非业务资料", known_gaps=["未提供权重或原始发布时间"],
                            datasets=[dict(relative_path="source.csv", sha256=self.sha("source.csv"), time_column="timestamp_utc", fields=fields,
                                           timezone="UTC", interval_minutes=60, currency="USD", source_mode="synthetic")], models=self.models)
        self.hp = self.root / "handoff.json"
        self.hp.write_text(encoded(self.handoff), encoding="utf-8")
        self.sid = import_original(self.hp, self.db)["source_id"]

    def tearDown(self):
        self.temp.cleanup()

    def sha(self, relative):
        return hashlib.sha256((self.root / relative).read_bytes()).hexdigest()

    def prepare(self, module="pv_day", **kwargs):
        return prepare_inputs(self.db, self.sid, module, self.day, self.cutoff, "test:input-audit", **kwargs)

    def rows(self):
        with opened(self.db) as c:
            return [dict(r) for r in c.execute("SELECT * FROM energy_feature_snapshot ORDER BY start_at")]

    def test_append_idempotence_and_no_pit_upgrade_or_source_change(self):
        first = self.prepare()
        self.assertEqual((first["count"], first["created"], len(first["skipped"])), (2, 2, 1))
        second = self.prepare()
        self.assertEqual(first["snapshot_ids"], second["snapshot_ids"])
        self.assertEqual(second["created"], 0)
        for row in self.rows():
            self.assertEqual(row["mode"], "reconstruction")
            self.assertEqual(json.loads(row["availability_json"]), [None, None])
            self.assertFalse(json.loads(row["provenance_json"])["original_frozen_snapshot"])
        with opened(self.db) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM energy_run WHERE origin='inference'").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT count(*) FROM energy_model WHERE status='callable_verified'").fetchone()[0], 0)
            middle = c.execute("SELECT values_json FROM energy_interval WHERE start_at=?", (self.times[1],)).fetchone()
            self.assertIsNone(json.loads(middle[0])["temperature_2m"])

    def test_price_native_missing_is_null_not_zero(self):
        result = self.prepare("price_day")
        self.assertEqual(result["count"], 3)
        middle = self.rows()[1]
        self.assertIsNone(json.loads(middle["values_json"])[0])
        self.assertIn("temperature_2m", json.loads(middle["provenance_json"])["missing_features"])

    def test_update_binds_exact_upstream_and_leaves_matrix_unchanged(self):
        old_hash = self.sha("pv_update.npz")
        with opened(self.db, write=True) as c:
            base = dict(c.execute("SELECT * FROM energy_run WHERE module='pv_day'").fetchone())
            original = base["id"]
            base["id"] = "test-new-baseline"; base["request_key"] = "test-new-baseline"
            c.execute("INSERT INTO energy_run VALUES(" + ",".join("?" for _ in base) + ")", list(base.values()))
            for i, t in enumerate(self.times):
                c.execute("INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)", (base["id"], t, (datetime.fromisoformat(t)+timedelta(hours=1)).isoformat(), 100+i, None, None, 100+i, None, None))
        result = self.prepare("pv_update", baseline_id="test-new-baseline")
        self.assertEqual(result["baseline_id"], "test-new-baseline")
        for row in self.rows():
            index = self.times.index(row["start_at"])
            self.assertEqual(json.loads(row["values_json"])[0], 100+index)
            self.assertEqual(json.loads(row["provenance_json"])["baseline_run_id"], "test-new-baseline")
        self.assertEqual(self.sha("pv_update.npz"), old_hash)
        with opened(self.db) as c:
            self.assertEqual(c.execute("SELECT predicted FROM energy_prediction WHERE run_id=? ORDER BY start_at LIMIT 1", (original,)).fetchone()[0], 18)

    def test_strict_foreign_model_and_bad_baseline_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "严格事前"):
            self.prepare(mode="strict")
        with opened(self.db) as c:
            foreign = c.execute("SELECT id FROM energy_model WHERE module='price_day'").fetchone()[0]
        with self.assertRaisesRegex(ValueError, "指定模型"):
            self.prepare(model_id=foreign)
        with self.assertRaisesRegex(ValueError, "日前基线"):
            self.prepare("pv_update", baseline_id="absent")
        self.assertFalse(self.rows())

    def test_modified_cache_is_rejected_before_any_write(self):
        (self.root / "pv_day.npz").write_bytes(b"not the verified cache")
        with self.assertRaisesRegex(ValueError, "原件校验"):
            self.prepare()
        self.assertFalse(self.rows())

    def test_original_pure_functions_can_fill_uncached_inputs_without_fit(self):
        code = "def build_frame(raw):\n    out = raw.copy()\n    out['hour'] = out.index.hour\n    return out\n"
        project = self.root / "source_project/energy_poc"; project.mkdir(parents=True)
        (project / "generation_two_stage_gpu.py").write_text(code, encoding="utf-8")
        np.savez(self.root / "pv_day.npz", feature_names=np.asarray(self.models[0]["feature_names"]), timestamp_utc=np.asarray([], dtype="U40"), values=np.empty((0, 2), dtype=np.float32))
        self.models[0]["feature_reconstruction"]["features_sha256"] = self.sha("pv_day.npz")
        self.models[0]["preprocessor"] = {"script": "generation_two_stage_gpu.py", "pipeline_hash": self.sha("source_project/energy_poc/generation_two_stage_gpu.py")}
        self.hp.write_text(encoded(self.handoff), encoding="utf-8")
        import_original(self.hp, self.db)
        result = self.prepare()
        self.assertEqual((result["count"], len(result["skipped"])), (2, 1))
        for row in self.rows():
            p = json.loads(row["provenance_json"])
            self.assertEqual(p["reconstruction_method"], "original_pure_functions")
            self.assertIsNone(p["original_matrix"])

    def test_pure_pipeline_rejects_side_effects(self):
        project = self.root / "source_project/energy_poc"; project.mkdir(parents=True)
        (project / "generation_two_stage_gpu.py").write_text("def build_frame(raw):\n    open('forbidden-output', 'w')\n    return raw\n", encoding="utf-8")
        np.savez(self.root / "pv_day.npz", feature_names=np.asarray(self.models[0]["feature_names"]), timestamp_utc=np.asarray([], dtype="U40"), values=np.empty((0, 2), dtype=np.float32))
        self.models[0]["feature_reconstruction"]["features_sha256"] = self.sha("pv_day.npz")
        self.models[0]["preprocessor"] = {"script": "generation_two_stage_gpu.py", "pipeline_hash": self.sha("source_project/energy_poc/generation_two_stage_gpu.py")}
        self.hp.write_text(encoded(self.handoff), encoding="utf-8")
        import_original(self.hp, self.db)
        with self.assertRaisesRegex(ValueError, "未经核验"):
            self.prepare()
        self.assertFalse(self.rows())


if __name__ == "__main__":
    unittest.main()
