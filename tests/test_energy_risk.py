"""Risk contracts: cutoff, matched truth, model provenance and missing intervals."""
import csv
import json
import os
import unittest
from unittest.mock import patch

from cecep_console.energy_contracts import encoded
from cecep_console.energy_risk import context_report, error_statistics, evidence_facts, model_interval, percentile
from cecep_console.energy_imports import import_original
from cecep_console.energy_store import opened, ident
from tests import test_energy_workflow as flow_fixture


class EnergyRiskTests(unittest.TestCase):
    def setUp(self):
        self.fixture = flow_fixture.EnergyFlow(methodName="runTest")
        self.fixture.setUp()

    def tearDown(self):
        self.fixture.tearDown()

    def report(self, day="2025-01-02", cutoff="2025-01-02T12:00:00Z", mode="reconstruction"):
        with opened(self.fixture.db) as c:
            result = context_report(c, self.fixture.sid, day, cutoff, mode)
            self.assertEqual(c.total_changes, 0, "Risk reads must not alter retained records")
            return result

    def test_real_zero_negative_missing_and_signed_error(self):
        self.assertEqual(percentile([None, float("nan"), True, -10, 0, 10], .5), 0)
        self.assertEqual(percentile([-10, 0, 10], .1), -8)
        stats = error_statistics([(0, 2), (-2, -5), (None, 1), (float("inf"), 1), (True, 0)])
        self.assertEqual(stats["count"], 2)
        self.assertEqual(stats["mae"], 2.5)
        self.assertEqual(stats["bias"], .5)
        self.assertEqual((stats["over_count"], stats["under_count"]), (1, 1))
        self.assertIsNone(error_statistics([])["mae"])

    def test_future_raw_values_do_not_enter_current_errors_or_prior_history(self):
        report = self.report(cutoff="2025-01-01T12:00:00Z")
        price = next(m for m in report["modules"] if m["module"] == "price_day")
        self.assertEqual(price["prediction_count"], 24)
        self.assertEqual(price["current"]["count"], 0)
        self.assertIsNone(price["current"]["mae"])
        self.assertEqual(price["history"]["count"], 12)
        self.assertEqual(price["history"]["end"][11:16], "11:00")
        self.assertTrue(all(p["lower"] is None and p["upper"] is None for p in price["ranges"]))
        self.assertFalse(price["model_interval"]["available"])

    def test_current_and_past_are_distinct_and_target_day_excluded(self):
        report = self.report()
        price = next(m for m in report["modules"] if m["module"] == "price_day")
        pv = next(m for m in report["modules"] if m["module"] == "pv_day")
        self.assertEqual(price["current"]["count"], 12)
        self.assertEqual(price["history"]["count"], 24)
        self.assertEqual(pv["history"]["count"], 23)
        self.assertLess(price["history"]["end"][:10], report["day"])
        self.assertFalse(report["history_is_forecast_interval"])
        self.assertEqual(price["ranges"][0]["sample_count"], 1)
        self.assertIsNone(price["ranges"][0]["confidence"])

    def test_update_comparison_uses_same_rt_truth_not_da_error(self):
        report = self.report()
        price = next(r for r in report["revisions"] if r["update_module"] == "price_update")
        day = next(m for m in report["modules"] if m["module"] == "price_day")
        update = next(m for m in report["modules"] if m["module"] == "price_update")
        self.assertEqual(day["current"]["mae"], 1)
        self.assertEqual(price["baseline_on_update_target"]["mae"], 3)
        self.assertEqual(price["update_on_same_target"]["mae"], 1)
        self.assertEqual(price["common_count"], 12)
        self.assertEqual(price["mae_change"], -2)
        self.assertEqual(price["improved_count"], 12)
        self.assertEqual(update["spread"]["mae"], 0)

    def test_strict_unknown_publication_does_not_fall_back_to_history(self):
        report = self.report(mode="strict")
        self.assertTrue(all(m["prediction_count"] == 0 and m["history"]["count"] == 0 for m in report["modules"]))
        self.assertTrue(all(r["common_count"] == 0 for r in report["revisions"]))
        self.assertEqual(evidence_facts(report), [])

    def test_missing_forecast_preserves_24_hour_grid_without_zero_substitution(self):
        fixture = self.fixture
        with (fixture.root / "pred.csv").open() as f:
            rows = list(csv.reader(f))
        rows = [rows[0]] + [row for row in rows[1:] if row[0] != "2025-01-02T06:00:00+00:00"]
        fixture.write_csv("pred.csv", rows[0], rows[1:])
        for model in fixture.handoff["models"]:
            model["reference_predictions"].update(sha256=fixture.sha("pred.csv"), rows=47)
        fixture.hp.write_text(encoded(fixture.handoff), encoding="utf-8")
        import_original(fixture.hp, fixture.db)
        module = self.report()["modules"][0]
        self.assertEqual(module["prediction_count"], 23)
        self.assertEqual(len(module["ranges"]), 24)
        self.assertEqual(module["ranges"][6]["start"][11:16], "06:00")
        self.assertIsNone(module["ranges"][6]["prediction"])
        self.assertIsNone(module["ranges"][6]["lower"])

    def test_empty_first_day_not_zero_risk(self):
        report = self.report(day="2025-01-01", cutoff="2024-12-31T12:00:00Z")
        for module in report["modules"]:
            self.assertEqual(module["history"]["count"], 0)
            self.assertIsNone(module["history"]["absolute_error_p95"])
            self.assertIsNone(module["current"]["bias"])
        self.assertFalse(report["money"]["available"])

    def test_revised_baseline_model_cannot_supply_old_update_risk(self):
        with opened(self.fixture.db, write=True) as c:
            model = dict(c.execute("SELECT * FROM energy_model WHERE module='pv_day' LIMIT 1").fetchone())
            model["id"] = ident("model")
            model["name"] += " · 隔离测试变更版"
            c.execute("INSERT INTO energy_model VALUES(" + ",".join("?" for _ in model) + ")", list(model.values()))
            base = dict(c.execute("SELECT * FROM energy_run WHERE module='pv_day' AND day='2025-01-01'").fetchone())
            new = {**base, "id": ident("run"), "model_id": model["id"], "request_key": "risk-wrong-baseline"}
            c.execute("INSERT INTO energy_run VALUES(" + ",".join("?" for _ in new) + ")", list(new.values()))
            old = dict(c.execute("SELECT * FROM energy_run WHERE module='pv_update' AND day='2025-01-01'").fetchone())
            changed = {**old, "id": ident("run"), "baseline_id": new["id"], "request_key": "risk-wrong-update"}
            c.execute("INSERT INTO energy_run VALUES(" + ",".join("?" for _ in changed) + ")", list(changed.values()))
            c.execute("INSERT INTO energy_prediction SELECT ?,start_at,end_at,raw_prediction,baseline_value,correction,predicted,lower_value,upper_value FROM energy_prediction WHERE run_id=?", (changed["id"], old["id"]))
        report = self.report()
        update = next(m for m in report["modules"] if m["module"] == "pv_update")
        self.assertEqual(update["history"]["count"], 0)

    def test_fixed_agent_runs_cannot_switch_to_new_global_prediction(self):
        with opened(self.fixture.db, write=True) as c:
            original = context_report(c, self.fixture.sid, "2025-01-02", "2025-01-02T12:00:00Z")
            refs = {m["module"]: m["run_id"] for m in original["modules"]}
            old = dict(c.execute("SELECT * FROM energy_run WHERE id=?", (refs["pv_day"],)).fetchone())
            newer = {**old, "id": ident("run"), "request_key": "risk-new-global"}
            c.execute("INSERT INTO energy_run VALUES(" + ",".join("?" for _ in newer) + ")", list(newer.values()))
            c.execute("INSERT INTO energy_prediction SELECT ?,start_at,end_at,raw_prediction,baseline_value,correction,999,lower_value,upper_value FROM energy_prediction WHERE run_id=?", (newer["id"], old["id"]))
        with opened(self.fixture.db) as c:
            fixed = context_report(c, self.fixture.sid, "2025-01-02", "2025-01-02T12:00:00Z", run_ids=refs)
            self.assertEqual(fixed["snapshot_key"], original["snapshot_key"])
            with self.assertRaisesRegex(ValueError, "日期或任务"):
                context_report(c, self.fixture.sid, "2025-01-01", "2025-01-01T12:00:00Z", run_ids=refs)

    def test_same_hour_empirical_range_and_negative_price_are_not_confidence_or_loss(self):
        fixture = self.fixture
        with (fixture.root / "source.csv").open() as f:
            raw = list(csv.reader(f))
        with (fixture.root / "pred.csv").open() as f:
            pred = list(csv.reader(f))
        for hour in range(24):
            stamp = f"2025-01-03T{hour:02d}:00:00+00:00"
            raw.append([stamp, "30", "-10", "-12", "-2", "15"])
            pred.append([stamp, "29", "29", "0", "-9", "-2", "-11"])
        fixture.write_csv("source.csv", raw[0], raw[1:])
        fixture.write_csv("pred.csv", pred[0], pred[1:])
        fixture.handoff["datasets"][0]["sha256"] = fixture.sha("source.csv")
        for m in fixture.handoff["models"]:
            m["reference_predictions"].update(sha256=fixture.sha("pred.csv"), rows=72)
        fixture.hp.write_text(encoded(fixture.handoff), encoding="utf-8")
        fixture.sid = import_original(fixture.hp, fixture.db)["source_id"]
        report = self.report(day="2025-01-03", cutoff="2025-01-03T12:00:00Z")
        price = next(m for m in report["modules"] if m["module"] == "price_day")
        self.assertEqual(price["history"]["count"], 48)
        self.assertEqual(price["ranges"][0]["sample_count"], 2)
        self.assertEqual(price["ranges"][0]["lower"], -8)
        self.assertEqual(price["ranges"][0]["upper"], -8)
        self.assertEqual(len(price["negative_predictions"]), 24)
        self.assertFalse(report["money"]["available"])
        self.assertIsNone(price["ranges"][0]["confidence"])

    def test_model_quantiles_preserve_raw_and_add_only_bound_baseline(self):
        q = model_interval(-10, -5, 2, baseline=6, clip_zero=True)
        self.assertEqual([q["q10"], q["q50"], q["q90"]], [0, 1, 8])
        self.assertEqual(q["raw"]["q10"], -10)
        self.assertFalse(q["baseline_uncertainty_included"])
        self.assertFalse(q["coverage_guaranteed"])
        self.assertFalse(model_interval(None, 2, 3)["available"])
        self.assertFalse(model_interval(4, 2, 3)["available"])
        self.assertFalse(model_interval(1, 2, 3, baseline=float("nan"))["available"])

    def test_saved_facts_retain_exact_scope_and_json_is_finite(self):
        report = self.report()
        facts = evidence_facts(report)
        self.assertEqual(len(facts), 4)
        self.assertTrue(all(f["risk_snapshot"] == report["snapshot_key"] for f in facts))
        self.assertTrue(all(f["run_refs"] for f in facts))
        encoded(report)
        self.assertEqual(report, self.report())

    def test_plan_saves_server_computed_risk_and_archive_does_not_follow_new_history(self):
        from cecep_console.energy_workflow import mutate
        fixture = self.fixture
        scope = fixture.scope("2025-01-02")
        pid = fixture.plan({**scope, "risk_snapshot": {"forged": "must not be trusted"}})
        original = fixture.details(pid)
        saved = original["analysis"]["risk_snapshot"]
        self.assertEqual(saved["day"], "2025-01-02")
        self.assertNotIn("forged", saved)
        self.assertEqual(sum(f["kind"] == "risk_statistic" for f in original["evidence"]), 4)
        mutate(fixture.db, "archive", pid, {**scope, "reason": "核对数值风险后固定归档", "confirmed": True}, fixture.actor, "risk-archive")
        with opened(fixture.db, write=True) as c:
            row = dict(c.execute("SELECT * FROM energy_run WHERE module='price_day' AND day='2025-01-01'").fetchone())
            replacement = {**row, "id": ident("run"), "request_key": "new-prior-price-result"}
            c.execute("INSERT INTO energy_run VALUES(" + ",".join("?" for _ in replacement) + ")", list(replacement.values()))
            c.execute("INSERT INTO energy_prediction SELECT ?,start_at,end_at,raw_prediction,baseline_value,correction,999,lower_value,upper_value FROM energy_prediction WHERE run_id=?", (replacement["id"], row["id"]))
        self.assertNotEqual(self.report(cutoff=scope["cutoff"])["snapshot_key"], saved["snapshot_key"])
        self.assertEqual(fixture.details(pid)["analysis"]["risk_snapshot"], saved)

    def test_experience_kind_survives_plan_detail_and_agent_reads(self):
        from cecep_console.energy_workflow import mutate
        from cecep_console.energy_agent_tools import Tools
        from cecep_console.energy_skills import spec
        from cecep_console.knowledge_core import Access
        fixture = self.fixture
        pid = fixture.plan()
        mutate(fixture.db, "archive", pid, {**fixture.body, "confirmed": True, "reason": "隔离测试固定方案"}, fixture.actor, "risk-kind-archive")
        rid = mutate(fixture.db, "review", pid, {**fixture.body, "observed_until": "2025-01-02T00:00:00Z"}, fixture.actor, "risk-kind-review")["review_id"]
        mutate(fixture.db, "confirm_review", rid, {**fixture.body, "confirmed": True, "reason": "核对后保留待观察案例", "text": "仅有当前共同样本，后续继续核验", "kind": "uncertain"}, fixture.actor, "risk-kind-confirm")
        next_scope = fixture.scope("2025-01-02")
        next_id = fixture.plan(next_scope, "risk-kind-next")
        self.assertEqual(fixture.details(next_id)["experience_uses"][0]["kind"], "uncertain")
        tool = Tools(fixture.db, {**next_scope, "plan_id": next_id}, Access(principal=fixture.actor))
        returned = tool.execute("read_experiences", {}, spec("review"))
        self.assertTrue(any("仍需观察" in f["name"] for f in returned["facts"]))

    def test_http_risk_uses_real_auth_and_scope_changes_without_writing_business(self):
        from fastapi.testclient import TestClient
        from cecep_console.energy_api import actor, create_app
        from cecep_console.energy_risk_api import attach
        fixture = self.fixture
        environment = {"CECEP_DB_PATH": str(fixture.root / "auth.sqlite3"),
                       "CECEP_AUTH_REQUIRED": "1", "CECEP_ENERGY_DB_PATH": str(fixture.db),
                       "CECEP_KNOWLEDGE_ACCESS_JSON": ""}
        with patch.dict(os.environ, environment):
            app = create_app(fixture.db, start_worker=False)
            attach(app, fixture.db, lambda request: actor(request, False))
            with TestClient(app) as client:
                params = {"source_id": fixture.sid, "day": "2025-01-02", "cutoff": "2025-01-02T12:00:00Z"}
                self.assertEqual(client.get("/api/v1/energy/risk", params=params).status_code, 401)
                login = client.post("/api/v1/auth/register", json={"username": "isolated_risk_qa", "display_name": "隔离风险核验", "password": "unit-only-risk-password", "confirm_password": "unit-only-risk-password"})
                self.assertEqual(login.status_code, 200)
                response = client.get("/api/v1/energy/risk", params=params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertEqual(response.json()["modules"][1]["current"]["count"], 12)
                before = client.get("/api/v1/energy/risk", params={**params, "cutoff": "2025-01-01T12:00:00Z"}).json()
                self.assertNotEqual(before["context_key"], response.json()["context_key"])
                self.assertEqual(before["modules"][1]["current"]["count"], 0)
                self.assertEqual(client.get("/api/v1/energy/risk", params={**params, "day": "bad-date"}).status_code, 409)
                self.assertEqual(client.get("/api/v1/energy/risk", params={**params, "source_id": "not-current-source"}).status_code, 409)
        with opened(fixture.db) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM energy_plan").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT count(*) FROM energy_prediction").fetchone()[0], 192)


if __name__ == "__main__":
    unittest.main()
