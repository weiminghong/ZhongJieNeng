"""Explicit synthetic software fixtures for T05, never business execution proof."""
from concurrent.futures import ThreadPoolExecutor
import importlib
import json
import os
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests import test_energy_snapshots as fixtures
from cecep_console import energy_api, energy_business_clock as clock
from cecep_console.energy_business_clock_api import ClockState, AdjustmentResult, Receipt, attach
from cecep_console.energy_contracts import MODULES, instant
from cecep_console.energy_store import action, digest, encoded, ident, now, opened
from cecep_console.knowledge_core import Access


class ClockFixture:
    def setUp(self):
        self.f = fixtures.EnergySnapshots(); self.f.setUp()
        self.actor = "test:business-clock"; self.access = Access(principal=self.actor)
        self.cutoff = "2024-12-31T23:00:00+00:00"
        with opened(self.f.db, write=True) as c:
            bundle = ident("test_bundle"); plan = ident("test_plan"); family = ident("test_family")
            c.execute("INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)", (bundle, now(), self.actor, self.f.sid, self.f.day, self.cutoff, "reconstruction", "intraday", bundle))
            runs = {}
            for module in MODULES:
                runs[module] = c.execute("SELECT id FROM energy_run WHERE source_id=? AND module=?", (self.f.sid, module)).fetchone()[0]
                c.execute("INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)", (bundle, module, runs[module], "succeeded", "显式软件夹具"))
            points = [{"start": t, "end": "2025-01-01T%02d:00:00+00:00" % (i + 1), "pv": 18 + i, "price": 11 + i} for i, t in enumerate(self.f.times)]
            c.execute("INSERT INTO energy_plan VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (plan, family, 1, now(), self.actor, self.f.sid, bundle, self.f.day, self.cutoff, "reconstruction", "intraday", points[0]["start"], points[-1]["end"], encoded(runs), None, "显式软件时钟方案，非真实交易", encoded({"intent": "retrospective", "software_fixture_only": True}), encoded(points), "[]", None))
        self.scope = {"plan_id": plan, "source_id": self.f.sid, "family_id": family}

    def tearDown(self):
        self.f.tearDown()

    def body(self, target="2025-01-01T00:00:00Z", revision=0, **kwargs):
        return {**self.scope, "clock_mode": "simulation", "advance_to": target, "expected_revision": revision, "confirmed": True, "reason": "推进显式软件模拟时钟", **kwargs}

    def advance(self, body=None, key=None):
        return clock.advance(self.f.db, body or self.body(), self.actor, key or ident("test_advance"), self.access)

    def current(self, scope=None):
        return clock.get_state(self.f.db, scope or self.scope, self.access)

    def check(self, starts=None, intent="execution", scope=None):
        return clock.inspect_adjustment(self.f.db, {**(scope or self.scope), "target_hours": starts or self.f.times, "intent": intent}, self.access)

    def child(self, *, counterfactual=False, unrelated=False):
        with opened(self.f.db, write=True) as c:
            parent = dict(c.execute("SELECT * FROM energy_plan WHERE id=?", (self.scope["plan_id"],)).fetchone())
            parent.update(id=ident("test_child"), version=1 if unrelated else 2, parent_id=None if unrelated else parent["id"], family_id=ident("other_family") if unrelated else parent["family_id"], analysis_json=encoded({"software_fixture_only": True, "counterfactual": counterfactual}))
            c.execute("INSERT INTO energy_plan VALUES(" + ",".join("?" for _ in parent) + ")", list(parent.values()))
        return {"plan_id": parent["id"], "source_id": parent["source_id"], "family_id": parent["family_id"]}


class BusinessClockTests(ClockFixture, unittest.TestCase):
    def test_initial_state_denies_execution_without_guessing_time(self):
        state = self.current(); ClockState.model_validate(state)
        self.assertFalse(state["initialized"]); self.assertIsNone(state["business_time"])
        self.assertEqual(state["revision"], 0)
        self.assertEqual(state["original_decision_cutoff"], self.cutoff)
        self.assertFalse(self.check()["allowed"])
        self.assertTrue(all(r["model_executed_at"] is None for r in state["model_records"]))

    def test_forward_reopen_and_reload_read_persisted_state(self):
        first = self.advance(); Receipt.model_validate(first)
        second = self.advance(self.body("2025-01-01T01:15:00Z", 1))
        importlib.reload(clock)
        reloaded = self.current()
        self.assertEqual(reloaded["revision"], 2)
        self.assertEqual(reloaded["business_time"], "2025-01-01T01:15:00+00:00")
        self.assertEqual(reloaded["event_id"], second["receipt_id"])
        self.assertNotEqual(reloaded["system_time"], reloaded["business_time"])
        self.assertFalse(reloaded["publication_evidence_created"])
        self.assertFalse(reloaded["physical_execution_confirmed"])

    def test_exact_start_is_locked_future_is_separate_version_only(self):
        self.advance()
        result = self.check(); AdjustmentResult.model_validate(result)
        self.assertEqual([p["state"] for p in result["hours"]], ["locked", "future", "future"])
        self.assertFalse(result["allowed"])
        future = self.check([self.f.times[1]])
        self.assertTrue(future["allowed"]); self.assertTrue(future["execution_time_allowed"])
        self.assertTrue(future["requires_new_version"])
        self.assertTrue(future["requires_input_model_rule_checks"])
        self.assertEqual(future["adjustment_kind"], "simulated_future_revision")
        self.advance(self.body("2025-01-01T01:00:00.000001Z", 1))
        self.assertFalse(self.check([self.f.times[1]])["allowed"])

    def test_before_start_and_offset_boundary(self):
        self.advance(self.body("2025-01-01T07:59:59+08:00"))
        self.assertTrue(self.check([self.f.times[0]])["allowed"])
        self.advance(self.body("2025-01-01T08:00:00+08:00", 1))
        self.assertFalse(self.check(["2025-01-01T08:00:00+08:00"])["allowed"])

    def test_backward_equal_and_old_revision_rejected(self):
        with self.assertRaises(ValueError):
            self.advance(self.body("2024-12-31T22:00:00Z"))
        self.advance()
        for target, revision in (("2024-12-31T23:59:00Z", 1), ("2025-01-01T00:00:00Z", 1), ("2025-01-01T02:00:00Z", 0)):
            with self.assertRaises(ValueError):
                self.advance(self.body(target, revision))
        self.assertEqual(self.current()["revision"], 1)

    def test_idempotency_does_not_rewind_latest_state(self):
        initial = self.body(); first = self.advance(initial, "clock-idempotent-key")
        self.advance(self.body("2025-01-01T02:00:00Z", 1))
        self.assertEqual(self.advance(initial, "clock-idempotent-key"), first)
        self.assertEqual(self.current()["revision"], 2)
        with self.assertRaises(ValueError):
            self.advance(self.body("2025-01-01T03:00:00Z", 2), "clock-idempotent-key")
        with self.assertRaises(ValueError):
            clock.advance(self.f.db, initial, "test:other", "clock-idempotent-key", Access(principal="test:other"))
        with opened(self.f.db) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM energy_action WHERE kind=?", (clock.OPERATION,)).fetchone()[0], 2)

    def test_same_key_other_operation_is_not_a_clock_receipt(self):
        from cecep_console.energy_store import remember
        with opened(self.f.db, write=True) as c:
            remember(c, "another-operation-key", self.actor, {"operation": "different_action"}, {"unrelated": True})
        with self.assertRaises(ValueError):
            self.advance(key="another-operation-key")

    def test_new_version_inherits_family_clock_without_reset(self):
        self.advance()
        child = self.child()
        state = self.current(child)
        self.assertEqual(state["revision"], 1)
        self.assertEqual(state["binding"]["anchor_plan_id"], self.scope["plan_id"])
        self.assertFalse(self.check([self.f.times[0]], scope=child)["allowed"])
        self.advance({**self.body("2025-01-01T01:00:00Z", 1), **child})
        self.assertEqual(self.current()["revision"], 2)

    def test_cross_source_family_and_unrelated_plan_rebind_rejected(self):
        self.advance()
        other = self.child(unrelated=True)
        for scope in ({**self.scope, "source_id": "unrelated-source"}, {**self.scope, "family_id": other["family_id"]}, {**self.scope, "plan_id": other["plan_id"]}):
            with self.assertRaises(ValueError):
                self.current(scope)
            with self.assertRaises(ValueError):
                self.advance({**self.body("2025-01-01T01:00:00Z", 1), **scope})
        self.assertFalse(self.current(other)["initialized"])

    def test_counterfactual_does_not_advance_or_become_execution(self):
        self.advance()
        before = self.current()
        result = self.check([self.f.times[0]], "counterfactual")
        self.assertTrue(result["allowed"]); self.assertFalse(result["execution_time_allowed"])
        self.assertTrue(result["required_annotation"]["counterfactual"])
        self.assertEqual(result["adjustment_kind"], "counterfactual_research")
        self.assertEqual(self.current()["event_id"], before["event_id"])
        child = self.child(counterfactual=True)
        self.assertFalse(self.check([self.f.times[2]], scope=child)["allowed"])
        self.assertTrue(self.check([self.f.times[2]], "counterfactual", child)["allowed"])
        with self.assertRaises(ValueError):
            self.advance({**self.body("2025-01-01T02:00:00Z", 1), **child})
        with opened(self.f.db, write=True) as c:
            row = dict(c.execute("SELECT * FROM energy_plan WHERE id=?", (child["plan_id"],)).fetchone())
            row.update(id=ident("test_grandchild"), parent_id=child["plan_id"], version=3, analysis_json=encoded({"counterfactual": False, "software_fixture_only": True}))
            c.execute("INSERT INTO energy_plan VALUES(" + ",".join("?" for _ in row) + ")", list(row.values()))
        grandchild = {**child, "plan_id": row["id"]}
        self.assertTrue(self.current(grandchild)["counterfactual_lineage"])
        self.assertFalse(self.check([self.f.times[2]], scope=grandchild)["allowed"])
        self.assertEqual(self.current()["revision"], 1)

    def test_atomic_guard_requires_transaction_and_reads_latest_clock(self):
        self.advance()
        preview = self.check([self.f.times[1]])
        self.assertTrue(preview["allowed"])
        self.advance(self.body("2025-01-01T01:00:00Z", 1))
        with opened(self.f.db) as c:
            with self.assertRaisesRegex(ValueError, "事务"):
                clock.guard_adjustment(c, self.scope, [self.f.times[2]])
        with opened(self.f.db, write=True) as c:
            with self.assertRaises(ValueError):
                clock.guard_adjustment(c, self.scope, [self.f.times[1]])
            self.assertTrue(clock.guard_adjustment(c, self.scope, [self.f.times[2]])["allowed"])
            self.assertFalse(clock.guard_adjustment(c, self.scope, [self.f.times[1]], intent="counterfactual")["execution_time_allowed"])

    def test_concurrent_advances_have_one_winner(self):
        gate = threading.Barrier(2)
        def run(index):
            gate.wait()
            try:
                return self.advance(self.body("2025-01-01T0%d:00:00Z" % index), "concurrent-clock-%d" % index)["state"]
            except ValueError:
                return "rejected"
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, (1, 2)))
        self.assertCountEqual(results, ["advanced", "rejected"])
        self.assertEqual(self.current()["revision"], 1)

    def test_business_mode_uses_server_time_and_no_client_override(self):
        body = self.body(clock_mode="business"); body.pop("advance_to")
        with patch.object(clock, "now", return_value="2025-01-01T00:30:00Z"):
            self.advance(body)
        with patch.object(clock, "now", return_value="2025-01-01T01:00:00Z"):
            self.assertEqual(self.current()["business_time"], "2025-01-01T00:30:00+00:00")
            self.assertEqual(self.current()["adjustment_cutoff"], "2025-01-01T01:00:00+00:00")
            self.assertFalse(self.check([self.f.times[1]])["allowed"])
            with opened(self.f.db, write=True) as c:
                clock.guard_adjustment(c, self.scope, [self.f.times[2]])
        with patch.object(clock, "now", return_value="2024-12-31T23:00:00Z"):
            self.assertEqual(self.current()["business_time"], "2025-01-01T00:30:00+00:00")
            self.assertEqual(self.current()["adjustment_cutoff"], "2025-01-01T01:00:00+00:00")
            self.assertFalse(self.check([self.f.times[1]])["allowed"])
        with self.assertRaises(ValueError):
            self.advance({**body, "advance_to": "2025-01-01T01:00:00Z", "expected_revision": 1})
        with self.assertRaises(ValueError):
            self.advance(self.body("2025-01-01T01:00:00Z", 1))

    def test_review_observation_does_not_advance_clock_or_publish_inputs(self):
        self.advance()
        with opened(self.f.db, write=True) as c:
            c.execute("INSERT INTO energy_archive VALUES(?,?,?,?,?)", (self.scope["plan_id"], now(), self.actor, "软件归档夹具", "test-archive-hash"))
            c.execute("INSERT INTO energy_review VALUES(?,?,?,?,?,?,?,?,?)", (ident("test_review"), self.scope["plan_id"], now(), self.actor, "2025-01-02T00:00:00+00:00", "reconstruction", "[]", "{}", "test-review-hash"))
        state = self.current()
        self.assertEqual(state["business_time"], "2025-01-01T00:00:00+00:00")
        self.assertEqual(state["review_observed_until"], "2025-01-02T00:00:00+00:00")
        self.assertFalse(self.check([self.f.times[2]])["allowed"])
        self.assertTrue(self.check([self.f.times[2]], "counterfactual")["allowed"])

    def test_real_guard_watermark_rolls_back_with_the_protected_write(self):
        body = self.body(clock_mode="business"); body.pop("advance_to")
        with patch.object(clock, "now", return_value="2025-01-01T00:00:00Z"):
            self.advance(body)
        with patch.object(clock, "now", return_value="2025-01-01T01:00:00Z"):
            with self.assertRaisesRegex(RuntimeError, "explicit test rollback"):
                with opened(self.f.db, write=True) as c:
                    clock.guard_adjustment(c, self.scope, [self.f.times[2]])
                    raise RuntimeError("explicit test rollback")
            self.assertIsNone(self.current()["last_guard_cutoff"])
            with opened(self.f.db, write=True) as c:
                clock.guard_adjustment(c, self.scope, [self.f.times[0]], intent="counterfactual")
            self.assertIsNone(self.current()["last_guard_cutoff"])

    def test_clock_changes_only_clock_actions_and_requests(self):
        tables = ("energy_interval", "energy_feature_snapshot", "energy_plan", "energy_model", "energy_run", "energy_prediction", "energy_archive", "energy_review")
        with opened(self.f.db) as c:
            before = {t: [tuple(r) for r in c.execute("SELECT * FROM " + t)] for t in tables}
        self.advance(); self.advance(self.body("2025-01-02T00:00:00Z", 1))
        with opened(self.f.db) as c:
            after = {t: [tuple(r) for r in c.execute("SELECT * FROM " + t)] for t in tables}
        self.assertEqual(before, after)

    def test_auth_confirmation_and_spoofed_operation_time_rejected(self):
        for change in ({"confirmed": False}, {"confirmed": 1}, {"reason": "短"}, {"expected_revision": True}, {"operation_at": "2024-12-31T23:00:00Z"}, {"published_at": self.cutoff}, {"executed": True}, {"advance_to": "2025-01-01T00:00:00"}, {"clock_mode": {}}, {"plan_id": []}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.advance(self.body(**change))
        with self.assertRaises(ValueError):
            clock.inspect_adjustment(self.f.db, {**self.scope, "target_hours": self.f.times, "operation_at": self.cutoff}, self.access)
        for a in (Access(principal=self.actor, roles=("reader",)), Access(principal="forged"), Access(principal=self.actor, scopes=("other",)), Access(principal=self.actor, visibilities=("public",))):
            with self.assertRaises(PermissionError):
                clock.advance(self.f.db, self.body(), self.actor, ident("forbidden"), a)

    def test_invalid_target_hours_and_corrupted_ledger_fail_closed(self):
        for starts in ([], [self.f.times[0]] * 2, ["2025-01-02T00:00:00Z"], [{}]):
            with self.assertRaises(ValueError):
                clock.inspect_adjustment(self.f.db, {**self.scope, "target_hours": starts}, self.access)
        self.advance()
        with opened(self.f.db, write=True) as c:
            action(c, self.actor, clock.OPERATION, self.scope["family_id"], {"binding": "explicit-corrupt-test-fixture"})
        with self.assertRaisesRegex(ValueError, "推进顺序"):
            self.current()


class BusinessClockAPITests(ClockFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.env = patch.dict(os.environ, {"CECEP_DB_PATH": str(self.f.root / "auth.sqlite3"), "CECEP_AUTH_REQUIRED": "1", "CECEP_ENERGY_DB_PATH": str(self.f.db), "CECEP_ENERGY_KNOWLEDGE_DB_PATH": str(self.f.root / "knowledge.sqlite3"), "CECEP_KNOWLEDGE_ACCESS_JSON": ""}); self.env.start()
        self.app = energy_api.create_app(self.f.db, start_worker=False)
        attach(self.app, self.f.db, energy_api.report_access, energy_api.actor)
        attach(self.app, self.f.db, energy_api.report_access, energy_api.actor)
        self.client = TestClient(self.app); self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None); self.env.stop(); super().tearDown()

    def login(self):
        r = self.client.post("/api/v1/auth/register", json={"username": "business_clock_test", "display_name": "业务时钟隔离核验", "password": "test-only-clock-password", "confirm_password": "test-only-clock-password"})
        self.assertEqual(r.status_code, 200)

    def post(self, body=None, **kwargs):
        return self.client.post("/api/v1/energy/business-clock/advance", json={"key": "api-clock-key", "payload": body or self.body()}, **kwargs)

    def test_real_login_origin_dto_and_persisted_get(self):
        url = "/api/v1/energy/business-clock"
        self.assertEqual(self.client.get(url, params=self.scope).status_code, 401)
        self.login()
        self.assertEqual(self.post(headers={"Origin": "https://foreign.example"}).status_code, 403)
        for change in ({"operation_at": self.cutoff}, {"expected_revision": True}, {"confirmed": False}, {"confirmed": 1}):
            self.assertEqual(self.post(self.body(**change)).status_code, 422, change)
        saved = self.post(); self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["clock"]["revision"], 1)
        state = self.client.get(url, params=self.scope); self.assertEqual(state.status_code, 200, state.text)
        self.assertEqual(state.json()["event_id"], saved.json()["receipt_id"])
        self.assertEqual(self.post().json(), saved.json())
        report = self.client.post(url + "/can-adjust", json={**self.scope, "target_hours": self.f.times})
        self.assertEqual(report.status_code, 200, report.text)
        self.assertFalse(report.json()["hours"][0]["execution_time_allowed"])
        with opened(self.f.db) as c:
            self.assertTrue(c.execute("SELECT actor FROM energy_action WHERE kind=?", (clock.OPERATION,)).fetchone()[0].startswith("local:"))

    def test_reader_can_observe_but_cannot_advance(self):
        self.login()
        policy = {"explicit-test-reader": {"principal": "test:reader", "roles": ["reader"], "visibilities": ["internal"], "environments": ["research"], "scopes": ["energy_project"]}}
        with patch.dict(os.environ, {"CECEP_KNOWLEDGE_ACCESS_JSON": json.dumps(policy)}):
            headers = {"x-knowledge-token": "explicit-test-reader"}
            self.assertEqual(self.client.get("/api/v1/energy/business-clock", params=self.scope, headers=headers).status_code, 200)
            self.assertEqual(self.post(headers=headers).status_code, 403)


if __name__ == "__main__":
    unittest.main()
