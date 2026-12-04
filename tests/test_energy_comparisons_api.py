"""Authenticated API checks for decision comparisons, using explicit fixtures."""
import unittest

from cecep_console.energy_api import actor, report_access
from cecep_console.energy_comparisons_api import attach
from cecep_console.energy_store import opened
from tests import test_energy_api as api_fixture


class ComparisonsApiTests(unittest.TestCase):
    def setUp(self):
        self.base = api_fixture.EnergyAPITests(methodName="runTest")
        self.base.setUp()
        self.f = self.base.f
        self.client = self.base.client
        attach(self.client.app, self.f.db, report_access, actor)

    def tearDown(self):
        self.base.tearDown()

    def body(self):
        pid = self.f.plan()
        return {**self.f.body, "plan_id": pid, "bundle_id": self.f.details(pid)["bundle_id"]}

    def test_concrete_routes_work_after_retired_fallback_and_require_login(self):
        self.assertEqual(self.client.get("/api/v1/energy/strategies", params={"source_id":self.f.sid}).status_code, 401)
        self.base.login()
        r = self.client.get("/api/v1/energy/strategies", params={"source_id":self.f.sid})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/energy/strategies/programs").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/energy/strategies", params={"source_id":self.f.sid, "page":-1}).status_code, 422)

    def test_preview_is_read_only_and_missing_context_is_a_business_error(self):
        self.base.login()
        bad = self.client.post("/api/v1/energy/comparisons/preview", json={"key":"missing-comparison-context", "payload":{}})
        self.assertEqual(bad.status_code, 422)
        self.assertNotIn("KeyError", bad.text)
        body = self.body()
        with opened(self.f.db) as c:
            before = {t:c.execute("SELECT count(*) FROM " + t).fetchone()[0] for t in ("energy_comparison_snapshot", "energy_action", "energy_plan")}
        preview = self.client.post("/api/v1/energy/comparisons/preview", json={"key":"read-only-preview", "payload":body})
        self.assertEqual(preview.status_code, 200, preview.text)
        with opened(self.f.db) as c:
            after = {t:c.execute("SELECT count(*) FROM " + t).fetchone()[0] for t in before}
        self.assertEqual(before, after)

    def test_cross_origin_and_forged_actor_are_rejected(self):
        self.base.login()
        body = self.body()
        bad = self.client.post("/api/v1/energy/comparisons", headers={"Origin":"https://untrusted.invalid"}, json={"key":"wrong-origin-key", "payload":body})
        self.assertEqual(bad.status_code, 403)
        forged = self.client.post("/api/v1/energy/comparisons", json={"key":"forged-actor-key", "payload":{**body,"actor":"another-user"}})
        self.assertEqual(forged.status_code, 409)
        with opened(self.f.db) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM energy_comparison_snapshot").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
