from tests.business_fixtures import research_parameters,research_scope
"""Temporary generated fixture only; exports must never enqueue training."""

from types import SimpleNamespace
import unittest

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from tests import test_business_assistant as fixtures
from cecep_console import business_workflow as business, business_reviews as reviews, learning as ml
from cecep_console import integration_contracts as integrations
from cecep_console.knowledge_core import Access


class IntegrationContractTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.BusinessAssistantTests(); self.fixture.setUp()
        self.store = self.fixture.s
        self.request = SimpleNamespace(headers={})
        p = self.fixture.plan
        cmd = business.Command(**research_scope(),energy_assumption_confirmed=True,action="derive_plan", trading_date="2024-02-26", plan_id=p["id"], actor="测试处理人",
                               reason="建立实际核验对照", key="integration-plan", parameters=business.Parameters(**research_parameters(bid_ratio=.6)))
        payload, sha, parent = business.create_plan(self.store, cmd)
        oid = ml.add_object(self.store, "business_plan", payload, sha, parent)
        self.comparison_plan = ml.get_object(self.store, oid)
        sp = business.calculate_settlement(self.store, self.comparison_plan, self.fixture.obs, "测试处理人", "实际对照")
        self.comparison_id = ml.add_object(self.store, "business_settlement", sp, sha, oid)
        self.store.db.commit()
        self.body = dict(source_key="market:shandong", date="2024-02-26", plan_id=p["id"],
                         settlement_id=self.fixture.settlement["id"], category="strategy", actor="测试责任人", reason="核对申报差异")
        created = reviews.command(reviews.ReviewCommand(**self.body, action="create"), self.request, self.store)
        self.issue_id = created["id"]

    def tearDown(self):
        self.fixture.tearDown()

    def verify(self):
        for action, extra in [("start", {}), ("resolve", dict(evidence="已保存另一方案，按同一观测逐小时核对")),
                              ("verify", dict(verification=dict(kind="settlement_comparison", comparison_object_id=self.comparison_id)))]:
            reviews.command(reviews.ReviewCommand(**self.body, action=action, issue_id=self.issue_id, **extra), self.request, self.store)

    def export_command(self, key="integration-export"):
        return integrations.ExportCommand(source_key="market:shandong", date="2024-02-26", issue_id=self.issue_id,
                                           actor="测试导出人", reason="交付已核验业务引用", key=key)

    def client(self):
        app = FastAPI(); app.include_router(integrations.router)
        @app.exception_handler(ValueError)
        async def invalid(request, exc):
            return JSONResponse(status_code=400, content=dict(detail=str(exc)))
        return TestClient(app)

    def test_prediction_capability_loads_real_fixture_artifact_and_never_creates_jobs(self):
        before = self.store.db.execute("SELECT count(*) FROM ml_job").fetchone()[0]
        events = self.store.db.execute("SELECT count(*) FROM ml_event").fetchone()[0]
        data = integrations.capabilities(self.store)
        pv = next(t for t in data["prediction"]["tasks"] if t["task"] == "pv_day_ahead_reference")
        self.assertTrue(pv["available"])
        self.assertEqual(pv["trained_model_count"], 1)
        self.assertGreater(pv["ready_model_count"], 0)
        self.assertEqual(data["training"]["status"], "reserved_not_connected")
        self.assertFalse(data["training"]["executable"])
        self.assertFalse(data["rsi"]["executable"])
        self.assertEqual(before, self.store.db.execute("SELECT count(*) FROM ml_job").fetchone()[0])
        self.assertEqual(events, self.store.db.execute("SELECT count(*) FROM ml_event").fetchone()[0])

    def test_only_verified_issues_export_immutable_reference_package_without_training(self):
        with self.assertRaises(ValueError):
            integrations.export_feedback(self.store, self.export_command())
        self.verify()
        before = self.store.db.execute("SELECT count(*) FROM ml_job").fetchone()[0]
        pack = integrations.export_feedback(self.store, self.export_command())
        self.assertFalse(pack["training_eligible"])
        self.assertFalse(pack["automatic_label"])
        self.assertEqual(pack["adapter_status"], "reserved_not_connected")
        self.assertTrue({"model", "prediction", "plan", "settlement", "observation"}.issubset({r["kind"] for r in pack["references"]}))
        self.assertEqual(pack["snapshot"]["settlement"], self.fixture.settlement["payload"])
        self.assertEqual(integrations.export_feedback(self.store, self.export_command())["id"], pack["id"])
        reviews.command(reviews.ReviewCommand(**self.body, action="reopen", issue_id=self.issue_id), self.request, self.store)
        self.assertEqual(integrations.export_feedback(self.store, self.export_command())["issue"]["state_name"], "已验证")
        with self.assertRaises(ValueError):
            integrations.export_feedback(self.store, self.export_command("new-after-reopen"))
        self.assertEqual(before, self.store.db.execute("SELECT count(*) FROM ml_job").fetchone()[0])
        with self.assertRaises(Exception):
            self.store.db.execute("DELETE FROM ml_object WHERE object_id=?", (pack["id"],))
        self.store.db.rollback()

    def test_permission_scope_date_and_request_identity_cannot_be_bypassed(self):
        self.verify()
        with self.assertRaises(HTTPException):
            integrations.export_feedback(self.store, self.export_command(), Access(roles=("reader",)))
        with self.assertRaises(HTTPException):
            integrations.export_feedback(self.store, self.export_command(), Access(scopes=("station:foreign",)))
        pack = integrations.export_feedback(self.store, self.export_command())
        for source, day in [("station:lanneng:synthetic", "2024-02-26"), ("market:shandong", "2024-02-27")]:
            with self.assertRaises(ValueError):
                integrations.owned_export(self.store, pack["id"], source, day, Access())
        different = self.export_command().model_copy(update=dict(reason="尝试覆盖原导出"))
        with self.assertRaises(ValueError):
            integrations.export_feedback(self.store, different)

    def test_http_directory_and_human_readable_download_preserve_saved_snapshot(self):
        self.verify()
        with self.client() as client:
            result = client.post("/api/v1/integrations/feedback-exports", json=self.export_command().model_dump(mode="json"))
            self.assertEqual(result.status_code, 200, result.text)
            pack = result.json()
            query = dict(source_key="market:shandong", trading_date="2024-02-26")
            listing = client.get("/api/v1/integrations/feedback-exports", params=query)
            self.assertEqual(listing.status_code, 200, listing.text)
            self.assertEqual(listing.json()["records"][0]["id"], pack["id"])
            detail = client.get("/api/v1/integrations/feedback-exports/"+pack["id"], params=query)
            self.assertEqual(detail.json()["references"], pack["references"])
            download = client.get("/api/v1/integrations/feedback-exports/"+pack["id"]+"/download", params=query)
            self.assertEqual(download.status_code, 200, download.text)
            self.assertIn("不自动成为训练标签", download.text)
            self.assertNotIn(pack["id"], download.text)
            self.assertNotIn("model_id", download.text)


if __name__ == "__main__":
    unittest.main()
