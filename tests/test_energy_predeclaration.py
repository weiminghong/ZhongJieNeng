"""M06 software fixtures only: no trained weights or real declaration evidence.

Positive eligibility tests mock weight admission and dispatch availability. They never call a model,
and establish input/time/binding behavior, not CAISO accuracy or business gains.
"""
from datetime import datetime, timedelta
import csv
import json
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests import test_energy_snapshots as fixtures
from cecep_console import energy_api, energy_predeclaration as checks
from cecep_console.energy_context import bundle_context, freeze
from cecep_console.energy_contracts import MODULES, hours, instant
from cecep_console.energy_predeclaration_api import Report, attach
from cecep_console.energy_store import digest, encoded, ident, now, opened
from cecep_console.energy_views import context
from cecep_console.knowledge_core import Access


class PreDeclarationFixture:
    def setUp(self):
        self.f = fixtures.EnergySnapshots(); self.f.setUp()
        self.actor = "test:predeclaration"
        self.access = Access(principal=self.actor)
        with opened(self.f.db) as c:
            ctx = context(c, self.f.sid, self.f.day, self.f.cutoff, "reconstruction")
        scope = {k: ctx[k] for k in ("source_id", "day", "cutoff", "mode", "context_key")}
        frozen = freeze(self.f.db, {**scope, "purpose": "day_ahead", "reason": "显式软件夹具固定版本"}, self.actor, ident("freeze"))
        self.body = {**scope, **{"bundle_id": frozen["bundle_id"]}, "decision_cutoff": "2025-01-01T00:00:00Z"}

    def tearDown(self):
        self.f.tearDown()

    def inspect(self, body=None):
        return checks.inspect(self.f.db, body or self.body, self.access)

    def codes(self, result, hour=0):
        return {i["code"] for i in result["hours"][hour]["issues"]}

    def snapshot(self, c, model, start, cutoff, baseline=None, evidence=None, available=None, name="hour", source_id=None, wrong_hash=False):
        source = c.execute("SELECT * FROM energy_source WHERE id=?", (self.f.sid,)).fetchone()
        end = instant(datetime.fromisoformat(start) + timedelta(hours=1))
        provenance = {"source_hash": source["content_hash"], "model_id": model, "baseline_run_id": baseline, "publication_verified": True,
                      "software_fixture_only": True, "input_evidence": evidence or [{"feature": name, "kind": "calendar"}]}
        if name=='hour':
            provenance['time_evidence']=[{'feature':name,'role':'calendar','target_start':start,'target_end':end,'deterministic_calendar':True}]
        if name=='hour':
            provenance['time_evidence']=[{'feature':name,'role':'calendar','deterministic_calendar':True,
                'target_start':start,'target_end':end}]
        entry = {"source_id": source_id or self.f.sid, "module": "price_update" if baseline else "price_day", "start_at": start, "end_at": end, "cutoff_at": cutoff, "mode": "strict", "feature_names": [name], "values": [0.0], "availability": [available or cutoff], "provenance": provenance}
        oid = ident("test_snapshot")
        c.execute("INSERT INTO energy_feature_snapshot VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (oid, cutoff, entry["source_id"], entry["module"], start, end, cutoff, "strict", encoded([name]), encoded([0.0]), encoded(entry["availability"]), encoded(provenance), "wrong-" + oid if wrong_hash else digest(entry)))
        return oid

    def strict_fixture(self, *, horizon=1, feature="hour", evidence=None, available=None, wrong_hash=False, future_baseline=False, baseline_snapshots=True, duplicate=False):
        """A hypothetical admitted input contract, explicitly a software fixture."""
        cutoff = "2025-01-01T00:00:00+00:00"
        before = "2024-12-31T23:00:00+00:00"
        starts = [h["start"] for h in hours(self.f.day)[:2]]
        baseline = ident("test_baseline"); run = ident("test_run"); bundle = ident("test_bundle")
        with opened(self.f.db, write=True) as c:
            mids = {}
            for module in ("price_day", "price_update"):
                old = c.execute("SELECT * FROM energy_model WHERE source_id=? AND module=? LIMIT 1", (self.f.sid, module)).fetchone()
                manifest = json.loads(old["manifest"])
                manifest.update(feature_names=[feature if module == "price_update" else "hour"], feature_count=1, strict_pit_supported=True,
                    inference_contract={"max_horizon_hours": horizon, "interval_minutes": 60, "future_inputs_verified": True, "predeclaration_supported": True, "output_target": "rt_minus_da_lmp"}, software_fixture_only=True)
                mid = ident("test_model"); mids[module] = mid
                c.execute("INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)", (mid, before, module, self.f.sid, "显式软件资格夹具，非真实模型 · " + mid, "recorded_only", encoded(manifest)))
            bids = [self.snapshot(c, mids["price_day"], t, before) for t in starts] if baseline_snapshots else []
            bi = {"snapshots": bids, "software_fixture_only": True}
            c.execute("INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (baseline, "2025-01-01T01:00:00+00:00" if future_baseline else before, self.f.sid, mids["price_day"], "price_day", self.f.day, before, "strict", "inference", None, digest(bi), encoded(bi), "[]", baseline))
            ids = [self.snapshot(c, mids["price_update"], t, cutoff, baseline, evidence, available, feature, wrong_hash=wrong_hash) for t in starts]
            if duplicate:
                ids.append(ids[0])
            inp = {"snapshots": ids, "software_fixture_only": True}
            c.execute("INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (run, cutoff, self.f.sid, mids["price_update"], "price_update", self.f.day, cutoff, "strict", "inference", baseline, digest(inp), encoded(inp), "[]", run))
            for rid in (baseline, run):
                for t in starts:
                    c.execute("INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)", (rid, t, instant(datetime.fromisoformat(t) + timedelta(hours=1)), 0, 10 if rid == run else None, 0 if rid == run else None, 10, None, None))
            c.execute("INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)", (bundle, now(), self.actor, self.f.sid, self.f.day, cutoff, "strict", "day_ahead", bundle))
            for module in MODULES:
                rid = run if module == "price_update" else baseline if module == "price_day" else None
                c.execute("INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)", (bundle, module, rid, "succeeded" if rid else "missing", "显式软件夹具"))
            ctx = bundle_context(c, bundle)
        body = {k: ctx[k] for k in ("source_id", "day", "cutoff", "mode", "context_key", "bundle_id")}
        return {**body, "decision_cutoff": cutoff}, mids, baseline, run

    def admitted(self, body):
        with patch.object(checks.models, "_artifact", return_value={"ready": True, "checks": [], "reason": "测试替身，仅验证资格协议"}), patch.object(checks.models, "_dispatch_ready", return_value=True):
            return self.inspect(body)


class PreDeclarationTests(PreDeclarationFixture, unittest.TestCase):
    def test_historical_retained_but_never_a_new_predeclaration(self):
        result = self.inspect()
        Report.model_validate(result)
        self.assertEqual(result["summary"]["requested"], 24)
        self.assertEqual(len(result["historical_reference"]["points"]), 3)
        self.assertEqual(result["historical_reference"]["points"][0]["spread"], 2)
        self.assertFalse(result["historical_reference"]["eligible_for_predeclaration"])
        self.assertEqual(result["legal_output"]["points"], [])
        self.assertFalse(result["legal_output"]["new_inference"])
        self.assertIn("weights_unavailable", self.codes(result))
        self.assertIn("pit_unverified", self.codes(result))
        self.assertIn("horizon_unknown", self.codes(result))
        self.assertEqual(result["hours"][0]["inputs"]["state"], "missing")
        self.assertEqual(len(result["hours"][0]["inputs"]["items"]), 2)

    def test_independent_cutoff_and_timezones(self):
        result = self.inspect({**self.body, "decision_cutoff": "2025-01-01T08:00:00+08:00", "target_hours": ["2025-01-01T08:00:00+08:00"]})
        self.assertEqual(result["scope"]["cutoff"], instant(self.f.cutoff))
        self.assertEqual(result["scope"]["decision_cutoff"], "2025-01-01T00:00:00+00:00")
        self.assertEqual(result["hours"][0]["lead_hours"], 1)
        late = self.inspect({**self.body, "decision_cutoff": "2025-01-01T00:01:00Z"})
        self.assertIn("past_target", self.codes(late))

    def test_no_one_hour_to_day_expansion_and_partial_eligibility(self):
        body, _, _, _ = self.strict_fixture()
        result = self.admitted(body)
        Report.model_validate(result)
        self.assertEqual(result["state"], "partial")
        self.assertEqual(result["summary"]["eligible"], 1)
        self.assertEqual(result["summary"]["within_supported_horizon"], 1)
        self.assertEqual(result["hours"][0]["state"], "available")
        self.assertIn("outside_horizon", self.codes(result, 1))
        self.assertEqual(result["legal_output"]["state"], "not_executed")
        self.assertEqual(result["legal_output"]["points"], [])

    def test_one_late_target_cannot_reset_horizon_anchor(self):
        body, _, _, _ = self.strict_fixture()
        result = self.admitted({**body, "target_hours": [self.f.times[1]]})
        self.assertEqual(result["summary"]["within_supported_horizon"], 0)
        self.assertIn("outside_horizon", self.codes(result))

    def test_missing_weight_blocks_otherwise_eligible_input(self):
        body, _, _, _ = self.strict_fixture()
        result = self.inspect(body)
        self.assertEqual(result["hours"][0]["inputs"]["state"], "available")
        self.assertEqual(result["summary"]["eligible"], 0)
        self.assertIn("weights_unavailable", self.codes(result))

    def test_late_publication_blocks_real_input_evidence(self):
        body, _, _, _ = self.strict_fixture(available="2025-01-01T00:00:01Z")
        result = self.admitted(body)
        self.assertEqual(result["summary"]["eligible"], 0)
        self.assertIn("input_unverified", self.codes(result))
        self.assertEqual(result["hours"][0]["inputs"]["items"][0]["reason"], "特征在决策截止后才可得")

    def test_fake_verified_flag_does_not_make_future_actual_available(self):
        # New explicit source interval fixture claims early publication for a
        # future observation. The checker must also check observation end time.
        with opened(self.f.db, write=True) as c:
            row = dict(c.execute("SELECT * FROM energy_interval WHERE source_id=? LIMIT 1", (self.f.sid,)).fetchone())
            row.update(id=ident("test_future_actual"), start_at="2025-01-01T04:00:00+00:00", end_at="2025-01-01T05:00:00+00:00", availability_json=encoded({"temperature_2m": "2024-12-31T23:00:00Z"}))
            c.execute("INSERT INTO energy_interval VALUES(" + ",".join("?" for _ in row) + ")", list(row.values()))
        evidence = [{"feature": "temperature_2m", "kind": "source", "interval_ids": [row["id"]], "field": "temperature_2m"}]
        body, _, _, _ = self.strict_fixture(feature="temperature_2m", evidence=evidence)
        result = self.admitted(body)
        self.assertEqual(result["summary"]["eligible"], 0)
        self.assertIn("未来实际", result["hours"][0]["inputs"]["items"][0]["reason"])

    def test_source_hour_label_never_becomes_publication(self):
        with opened(self.f.db) as c:
            row = c.execute("SELECT id FROM energy_interval WHERE source_id=? LIMIT 1", (self.f.sid,)).fetchone()
        body, _, _, _ = self.strict_fixture(feature="temperature_2m", evidence=[{"feature": "temperature_2m", "kind": "source", "interval_ids": [row[0]], "field": "temperature_2m"}])
        result = self.admitted(body)
        self.assertEqual(result["summary"]["eligible"], 0)
        self.assertEqual(result["hours"][0]["inputs"]["items"][0]["state"], "blocked")

    def test_cross_source_feature_evidence_cannot_be_borrowed(self):
        with opened(self.f.db, write=True) as c:
            s = dict(c.execute("SELECT * FROM energy_source WHERE id=?", (self.f.sid,)).fetchone())
            s.update(id=ident("other_source"), content_hash="explicit-other-test-source")
            c.execute("INSERT INTO energy_source VALUES(?,?,?,?,?)", list(s.values()))
            r = dict(c.execute("SELECT * FROM energy_interval WHERE source_id=? LIMIT 1", (self.f.sid,)).fetchone())
            r.update(id=ident("other_interval"), source_id=s["id"], start_at="2024-12-31T20:00:00+00:00", end_at="2024-12-31T21:00:00+00:00", availability_json=encoded({"temperature_2m": "2024-12-31T23:00:00Z"}))
            c.execute("INSERT INTO energy_interval VALUES(" + ",".join("?" for _ in r) + ")", list(r.values()))
        body, _, _, _ = self.strict_fixture(feature="temperature_2m", evidence=[{"feature": "temperature_2m", "kind": "source", "interval_ids": [r["id"]], "field": "temperature_2m"}])
        result = self.admitted(body)
        self.assertEqual(result["summary"]["eligible"], 0)
        self.assertEqual(result["hours"][0]["inputs"]["items"][0]["state"], "blocked")

    def test_no_bound_run_does_not_select_latest_model(self):
        with opened(self.f.db, write=True) as c:
            bid = ident("empty_fixed_selection")
            c.execute("INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)", (bid, now(), self.actor, self.f.sid, self.f.day, instant(self.f.cutoff), "reconstruction", "day_ahead", bid))
            for module in MODULES:
                c.execute("INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)", (bid, module, None, "missing", "软件空范围夹具"))
            ctx = bundle_context(c, bid)
        result = self.inspect({**self.body, "bundle_id": bid, "context_key": ctx["context_key"]})
        self.assertIsNone(result["capability"]["model_id"])
        self.assertEqual(result["hours"][0]["state"], "missing")
        self.assertEqual(result["historical_reference"]["points"], [])

    def test_tampered_snapshot_hash_blocks(self):
        body, _, _, _ = self.strict_fixture(wrong_hash=True)
        result = self.admitted(body)
        self.assertIn("input_unverified", self.codes(result))
        self.assertEqual(result["summary"]["eligible"], 0)

    def test_duplicate_original_snapshot_references_block(self):
        body, _, _, _ = self.strict_fixture(duplicate=True)
        self.assertIn("run_inputs_invalid", self.codes(self.admitted(body)))

    def test_baseline_before_cutoff_and_its_own_inputs_required(self):
        body, _, _, _ = self.strict_fixture(future_baseline=True)
        self.assertIn("baseline_unavailable", self.codes(self.admitted(body)))
        body2, _, _, _ = self.strict_fixture(baseline_snapshots=False)
        self.assertIn("baseline_inputs_unverified", self.codes(self.admitted(body2)))

    def test_pinned_context_survives_newer_run_and_saved_receipt_is_immutable(self):
        first = checks.save(self.f.db, self.body, self.actor, "fixed-check-key", self.access)
        with opened(self.f.db, write=True) as c:
            old = dict(c.execute("SELECT * FROM energy_run WHERE source_id=? AND module='price_update' LIMIT 1", (self.f.sid,)).fetchone())
            old.update(id=ident("newer_run"), request_key=ident("newer_request"))
            c.execute("INSERT INTO energy_run VALUES(" + ",".join("?" for _ in old) + ")", list(old.values()))
        current = self.inspect()
        self.assertEqual(current["historical_reference"], first["result"]["historical_reference"])
        self.assertEqual(checks.save(self.f.db, self.body, self.actor, "fixed-check-key", self.access), first)
        self.assertEqual(checks.get_receipt(self.f.db, first["receipt_id"], self.actor, self.access), first)
        with opened(self.f.db) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM energy_action WHERE kind=?", (checks.OPERATION,)).fetchone()[0], 1)

    def test_idempotency_payload_actor_and_scope_guards(self):
        receipt = checks.save(self.f.db, self.body, self.actor, "idempotency-key", self.access)
        with self.assertRaises(ValueError):
            checks.save(self.f.db, {**self.body, "decision_cutoff": "2024-12-31T23:00:00Z"}, self.actor, "idempotency-key", self.access)
        other = Access(principal="test:other")
        with self.assertRaises(ValueError):
            checks.save(self.f.db, self.body, other.principal, "idempotency-key", other)
        with self.assertRaises(ValueError):
            checks.get_receipt(self.f.db, receipt["receipt_id"], other.principal, other)
        for access in (Access(principal=self.actor, roles=("reader",)), Access(principal="forged"), Access(principal=self.actor, scopes=("unrelated",)), Access(principal=self.actor, environments=("production",)), Access(principal=self.actor, visibilities=("public",))):
            with self.assertRaises(PermissionError):
                checks.save(self.f.db, self.body, self.actor, ident("forbidden"), access)

    def test_invalid_requests_and_client_attestations_rejected(self):
        for change in ({"verified": True}, {"path": "/tmp/weights"}, {"code": "fit()"}, {"actor": self.actor}, {"bundle_id": "unknown"}, {"context_key": "stale"}, {"source_id": "another-source"}, {"day": "2025-01-02"}, {"cutoff": "2025-01-01T23:00:00Z"}, {"target_hours": []}, {"target_hours": [self.f.times[0]] * 2}, {"target_hours": ["2025-01-02T00:00:00Z"]}, {"decision_cutoff": "2025-01-01T00:00:00"}, {"output_target": {}}, {"family": []}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.inspect({**self.body, **change})
        with self.assertRaises(ValueError):
            self.inspect({k: v for k, v in self.body.items() if k != "bundle_id"})
        with self.assertRaises(ValueError):
            self.inspect({**self.body, "family": "original_timesfm3"})

    def test_foreign_model_not_substituted(self):
        with opened(self.f.db) as c:
            wrong = c.execute("SELECT id FROM energy_model WHERE module='pv_day' LIMIT 1").fetchone()[0]
        with self.assertRaises(ValueError):
            self.inspect({**self.body, "model_id": wrong})

    def test_shared_original_keeps_one_hour_and_original_spread_reference(self):
        folder = self.f.root / "unified_model_recovery"; folder.mkdir()
        file = self.f.root / "explicit-shared-test.csv"
        columns = ["timestamp_utc", "module", "prediction", "raw_target_prediction", "correction_baseline", "q10_raw", "q50_raw", "q90_raw"]
        with file.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns); writer.writeheader()
            for t in self.f.times:
                writer.writerow({"timestamp_utc": t, "module": "test_spread", "prediction": 2, "raw_target_prediction": 2, "correction_baseline": "", "q10_raw": 1, "q50_raw": 2, "q90_raw": 3})
        tasks = [{"module_id": module, "label": "显式软件共享夹具", "original_module": "test_spread" if module == "price_update" else module, "feature_names": ["hour"], "native_horizon_hours": 1 if module.endswith("update") else 24, "recorded_coverage": {"rows": 3 if module == "price_update" else 0}, "strict_pit_verified": False} for module in MODULES]
        registry = {"source_sha256": self.f.sha("source.csv"), "model_family": "original_timesfm3", "checkpoint_reference": "google/timesfm-3.0-pytorch", "shared_model_instances": 1, "tasks": tasks, "recorded_predictions": {"path": str(file), "sha256": self.f.sha(file.name), "rows": 3}, "local_checkpoint_verified": False}
        registry_file = folder / "unified_task_registry.json"; registry_file.write_text(encoded(registry), encoding="utf-8")
        body = {**self.body, "family": "original_timesfm3", "asset_version": digest(registry), "target_hours": [self.f.times[0]]}
        result = self.inspect(body)
        Report.model_validate(result)
        self.assertEqual(result["capability"]["native_horizon_hours"], 1)
        self.assertEqual(len(result["hours"][0]["inputs"]["items"]), 1)
        self.assertEqual(result["historical_reference"]["recorded_points_in_scope"], 1)
        self.assertEqual(result["historical_reference"]["points"][0]["spread"], 2)
        self.assertIsNone(result["historical_reference"]["points"][0]["corrected_price"])
        self.assertEqual(result["legal_output"]["points"], [])
        registry["tasks"][0]["label"] = "新的显式软件资产版本"
        registry_file.write_text(encoded(registry), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.inspect(body)


class PreDeclarationAPITests(PreDeclarationFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.env = patch.dict(os.environ, {"CECEP_DB_PATH": str(self.f.root / "auth.sqlite3"), "CECEP_AUTH_REQUIRED": "1", "CECEP_ENERGY_DB_PATH": str(self.f.db), "CECEP_ENERGY_KNOWLEDGE_DB_PATH": str(self.f.root / "knowledge.sqlite3"), "CECEP_KNOWLEDGE_ACCESS_JSON": ""})
        self.env.start()
        app = energy_api.create_app(self.f.db, start_worker=False)
        attach(app, self.f.db, energy_api.report_access, energy_api.actor)
        attach(app, self.f.db, energy_api.report_access, energy_api.actor)
        self.client = TestClient(app); self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None); self.env.stop(); super().tearDown()

    def login(self):
        response = self.client.post("/api/v1/auth/register", json={"username": "precheck_test", "display_name": "申报前隔离核验", "password": "test-only-precheck-password", "confirm_password": "test-only-precheck-password"})
        self.assertEqual(response.status_code, 200)

    def post(self, endpoint, body=None, **kwargs):
        return self.client.post("/api/v1/energy/predeclaration/" + endpoint, json={"key": "api-precheck-key", "payload": body or self.body}, **kwargs)

    def test_api_login_origin_dto_and_saved_actual_actor(self):
        self.assertEqual(self.post("inspect").status_code, 401)
        self.login()
        self.assertEqual(self.post("checks", headers={"origin": "https://foreign.example"}).status_code, 403)
        self.assertEqual(self.post("inspect", {**self.body, "verified": True}).status_code, 422)
        self.assertEqual(self.post("inspect", {**self.body, "target_hours": [{}]}).status_code, 422)
        preview = self.post("inspect")
        self.assertEqual(preview.status_code, 200, preview.text)
        saved = self.post("checks")
        self.assertEqual(saved.status_code, 200, saved.text)
        rid = saved.json()["receipt_id"]
        with opened(self.f.db) as c:
            self.assertTrue(c.execute("SELECT actor FROM energy_action WHERE object_id=?", (rid,)).fetchone()[0].startswith("local:"))
        fetched = self.client.get("/api/v1/energy/predeclaration/receipts/" + rid)
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json(), saved.json())
        self.assertEqual(self.post("checks").json(), saved.json())
        self.assertFalse(saved.json()["result"]["legal_output"]["new_inference"])

    def test_reader_and_foreign_owner_cannot_save_or_read_another_receipt(self):
        self.login()
        saved = self.post("checks").json()
        policy = {"explicit-software-reader": {"principal": "test:reader", "roles": ["reader"], "visibilities": ["internal"], "environments": ["research"], "scopes": ["energy_project"]}}
        with patch.dict(os.environ, {"CECEP_KNOWLEDGE_ACCESS_JSON": json.dumps(policy)}):
            headers = {"x-knowledge-token": "explicit-software-reader"}
            self.assertEqual(self.post("inspect", headers=headers).status_code, 200)
            self.assertEqual(self.post("checks", headers=headers).status_code, 403)
            self.assertEqual(self.client.get("/api/v1/energy/predeclaration/receipts/" + saved["receipt_id"], headers=headers).status_code, 422)


if __name__ == "__main__":
    unittest.main()
