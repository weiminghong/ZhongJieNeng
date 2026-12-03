"""Full real-asset checks. Set CECEP_CAISO_TEST_ASSET_ROOT on GB10 to run.

No asset is downloaded, modified, fitted or substituted. A local skip is not a
claim that the real-data verification passed.
"""
import csv
from datetime import datetime, timedelta
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import unittest


ASSET_ROOT = os.environ.get("CECEP_CAISO_TEST_ASSET_ROOT")


def checksum(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


@lru_cache(maxsize=8)
def records(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


@unittest.skipUnless(ASSET_ROOT, "GB10 real assets not selected; no real-data claim")
class EnergyAssetIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(ASSET_ROOT).resolve()
        if not cls.root.is_dir():
            raise ValueError("Explicitly selected real asset directory is absent")
        cls.handoff = json.loads((cls.root / "handoff.json").read_text(encoding="utf-8"))
        cls.dataset = cls.handoff["datasets"][0]
        cls.raw = records(str(cls.root / cls.dataset["relative_path"]))
        cls.by_time = {datetime.fromisoformat(r["timestamp_utc"]): r for r in cls.raw}

    def checked(self, relative):
        path = (self.root / relative).resolve()
        self.assertTrue(path.is_relative_to(self.root))
        self.assertTrue(path.is_file(), relative)
        return path

    def test_complete_package_and_original_project_bytes(self):
        receipt = json.loads((self.root / "upload_receipt.json").read_text())
        package = self.checked(receipt["source_name"])
        self.assertEqual(package.stat().st_size, receipt["bytes"])
        self.assertEqual(checksum(package), receipt["sha256"])
        package_files = json.loads((self.root / "package_manifest.json").read_text())
        original_files = json.loads((self.root / "source_project_manifest.json").read_text())["files"]
        for manifest, prefix in ((package_files, ""), (original_files, "source_project/")):
            for item in manifest:
                with self.subTest(file=item["path"]):
                    p = self.checked(prefix + item["path"])
                    self.assertEqual(p.stat().st_size, item["bytes"])
                    self.assertEqual(checksum(p), item["sha256"])

    def test_source_identity_time_grid_and_all_fields(self):
        self.assertEqual(self.handoff["profile"], "caiso_np15")
        self.assertEqual(self.dataset["currency"], "USD")
        self.assertEqual(self.dataset["timezone"], "UTC")
        self.assertEqual(self.dataset["interval_minutes"], 60)
        self.assertEqual(checksum(self.checked(self.dataset["relative_path"])), self.dataset["sha256"])
        self.assertEqual(list(self.raw[0]), [f["key"] for f in self.dataset["fields"]])
        self.assertEqual(len(self.raw[0]), 61)
        self.assertEqual(len(self.raw), 24144)
        times = list(self.by_time)
        self.assertEqual(len(times), len(self.raw))
        self.assertTrue(all(t.utcoffset() == timedelta(0) for t in times))
        self.assertTrue(all(b - a == timedelta(hours=1) for a, b in zip(times, times[1:])))
        self.assertEqual({r["hub"] for r in self.raw}, {"NP15"})
        self.assertEqual({r["node"] for r in self.raw}, {"TH_NP15_GEN-APND"})

    def test_field_missingness_is_not_replaced_with_zero(self):
        for field in self.dataset["fields"]:
            q = field.get("quality")
            if q is None:
                continue
            values = [r[field["key"]] for r in self.raw]
            missing = sum(not v.strip() for v in values)
            with self.subTest(field=field["key"]):
                self.assertEqual(missing, q["missing"])
                self.assertEqual(len(values) - missing, q["valid"])
                self.assertTrue(all(math.isfinite(float(v)) for v in values if v.strip()))
        self.assertTrue(all(r["rt_minus_da_lmp_ghg"] == "" for r in self.raw))
        for r in self.raw:
            self.assertAlmostEqual(float(r["rt_lmp"]) - float(r["dam_lmp"]), float(r["rt_minus_da_lmp"]), places=9)

    def test_saved_outputs_use_exact_source_rows_and_own_baselines(self):
        for model in self.handoff["models"]:
            ref = model["reference_predictions"]
            p = self.checked(ref["relative_path"])
            self.assertEqual(checksum(p), ref["sha256"])
            rows = records(str(p))
            self.assertEqual(len(rows), ref["rows"])
            times = [datetime.fromisoformat(r[ref["timestamp_column"]]) for r in rows]
            self.assertEqual(len(times), len(set(times)))
            for r, t in zip(rows, times):
                source = self.by_time[t]
                power = model["module_id"].startswith("pv")
                if power:
                    self.assertAlmostEqual(float(r["solar_actual_mw_clean"]), max(0, float(source["solar_actual_mw"])), places=9)
                else:
                    self.assertAlmostEqual(float(r["dam_lmp"]), float(source["dam_lmp"]), places=9)
                    self.assertAlmostEqual(float(r["rt_lmp"]), float(source["rt_lmp"]), places=9)
                self.assertTrue(math.isfinite(float(r[ref["output_column"]])))
                if ref.get("correction_column"):
                    expected = float(r[ref["baseline_column"]]) + float(r[ref["correction_column"]])
                    self.assertAlmostEqual(float(r[ref["output_column"]]), max(0, expected) if power else expected, places=8)
            if model["artifact_status"] == "missing_estimator_weights":
                self.assertFalse(model["callable"])

    def test_reconstructed_features_preserve_order_dtype_and_native_missingness(self):
        import numpy as np
        for model in self.handoff["models"]:
            spec = model["feature_reconstruction"]
            file = self.checked(spec["features_path"])
            self.assertEqual(checksum(file), spec["features_sha256"])
            self.assertFalse(spec["frozen_original_matrix"])
            self.assertFalse(spec["model_execution"])
            self.assertFalse(spec["weight_updates"])
            with np.load(file, allow_pickle=False) as data:
                values = data["values"]
                self.assertEqual(list(data["feature_names"]), model["feature_names"])
                self.assertEqual(values.shape, (spec["rows"], model["feature_count"]))
                self.assertEqual(values.dtype, np.dtype("float32"))
                self.assertFalse(np.isinf(values).any())
                self.assertEqual(int(np.isnan(values).sum()), spec["native_missing_cells"])
                if not spec["native_missing_allowed"]:
                    self.assertFalse(np.isnan(values).any())
                self.assertTrue(all(datetime.fromisoformat(str(t)) in self.by_time for t in data["timestamp_utc"]))
            script = self.checked("source_project/energy_poc/" + model["preprocessor"]["script"])
            self.assertEqual(checksum(script), model["preprocessor"]["pipeline_hash"])

    def test_project_originals_are_grounded_materials_not_official_market_rules(self):
        directory = self.root / "project_documents"
        docs = json.loads((directory / "retrieval_manifest.json").read_text())
        self.assertEqual(len(docs), 3)
        for doc in docs:
            original = self.checked("project_documents/" + Path(doc["path"]).name)
            text = self.checked("project_documents/" + Path(doc["text_file"]).name)
            self.assertEqual(checksum(original), doc["sha256"])
            self.assertEqual(checksum(text), doc["text_sha256"])
            self.assertFalse(doc["official_market_rule"])
            self.assertEqual(doc["role"], "project_requirement")
            segments = json.loads(Path(doc["segments_file"]).read_text())["segments"]
            self.assertEqual(len({s["anchor"] for s in segments}), doc["segments"])


if __name__ == "__main__":
    unittest.main()
