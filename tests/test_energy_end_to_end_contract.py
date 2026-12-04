"""Authenticated software workflow; no fixture outcome is a market result."""
import os
from datetime import datetime,timedelta
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from cecep_console.energy_api import create_app
from cecep_console.energy_runtime import run_one
from cecep_console.energy_store import opened, digest
from cecep_console.model_settings import ModelSettings
from tests import test_energy_workflow as fixtures


class AuthenticatedWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.EnergyFlow(methodName="runTest")
        self.f.setUp()
        # This suite exercises archived research across two dates. Keep a later
        # explicit synthetic day so neither historical date becomes simulated
        # today; last-day native behavior has its own independent contract tests.
        from cecep_console.energy_store import ident,encoded
        import json
        with opened(self.f.db,write=True) as c:
            rows=list(c.execute("SELECT * FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)='2025-01-02'",(self.f.sid,)))
            for row in rows:
                item=dict(row);item['id']=ident('synthetic_interval')
                for key in ('start_at','end_at'):item[key]=(datetime.fromisoformat(item[key])+timedelta(days=1)).isoformat()
                item['source_row']+=24
                values=json.loads(item['values_json'])
                if 'timestamp_utc' in values:values['timestamp_utc']=item['start_at']
                item['values_json']=encoded(values)
                c.execute('INSERT INTO energy_interval VALUES('+','.join('?' for _ in item)+')',tuple(item.values()))
        self.environment = patch.dict(os.environ, {
            "CECEP_DB_PATH": str(self.f.root / "auth.sqlite3"),
            "CECEP_ENERGY_DB_PATH": str(self.f.db),
            "CECEP_ENERGY_KNOWLEDGE_DB_PATH": str(self.f.root / "knowledge.sqlite3"),
            "CECEP_AUTH_REQUIRED": "1", "CECEP_KNOWLEDGE_ACCESS_JSON": "",
            "CECEP_KNOWLEDGE_EMBED_BACKEND": "",
        })
        self.environment.start()
        self.client = TestClient(create_app(self.f.db, start_worker=False))
        self.client.__enter__()
        registration = self.client.post("/api/v1/auth/register", json={
            "username": "isolated_main_flow", "display_name": "隔离主流程验收",
            "password": "isolated-main-flow-password", "confirm_password": "isolated-main-flow-password",
        })
        self.assertEqual(registration.status_code, 200, registration.text)
        self.counter = 0
        with opened(self.f.db) as c:
            self.original_predictions = [tuple(r) for r in c.execute("SELECT * FROM energy_prediction ORDER BY run_id,start_at")]

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.environment.stop()
        self.f.tearDown()

    def get(self, path, params=None):
        response = self.client.get(path, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def post(self, path, payload, *, expected=200, key=None):
        self.counter += 1
        response = self.client.post(path, json={"key": key or "main-flow-http-" + str(self.counter), "payload": payload})
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def context(self, day, cutoff):
        return self.get("/api/v1/energy/context", {"source_id": self.f.sid, "day": day, "cutoff": cutoff, "mode": "reconstruction"})

    @staticmethod
    def scope(ctx):
        return {k: ctx[k] for k in ("source_id", "day", "cutoff", "mode", "context_key")} | ({"bundle_id": ctx["bundle_id"]} if ctx.get("bundle_id") else {})

    def create(self, ctx, *, purpose="intraday"):
        queued = self.post("/api/v1/energy/plans", {**self.scope(ctx), "purpose": purpose,
            "reason": "显式隔离验收，固定同一业务范围", "analysis": "tools_only"})
        # Earlier automatic review analyses may legitimately be ahead in the
        # queue. Drive the selected job to its terminal state without treating a
        # different completed job as this report's success.
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):
            for _ in range(20):
                task = self.get("/api/v1/energy/tasks/" + queued["job_id"])
                if task['state'] in ('succeeded','failed'):break
                self.assertTrue(run_one(self.f.db))
        task = self.get("/api/v1/energy/tasks/" + queued["job_id"])
        self.assertEqual(task["state"], "succeeded", task)
        self.assertEqual(task["scope"]["day"], ctx["day"])
        return self.get("/api/v1/energy/plans/" + task["plan_id"])

    def test_fixed_inputs_manual_reassessment_partial_review_and_experience_lifecycle(self):
        day = "2025-01-01"
        ctx = self.context(day, day + "T12:00:00Z")
        self.assertEqual(sum(p["actual_visible"] for p in ctx["points"]), 12)
        frozen = self.post("/api/v1/energy/bundles", {**self.scope(ctx), "purpose": "intraday", "reason": "固定显式验收预测基线"})
        ctx = self.get("/api/v1/energy/bundles/" + frozen["bundle_id"])
        plan = self.create(ctx)
        self.assertEqual(plan["analysis"]["mode"], "deterministic_tools_only")
        model_point = plan["points"][2]
        original = digest({k: plan[k] for k in ("points", "runs", "evidence", "analysis")})
        # A different browser context cannot mutate the original selection.
        changed_date = self.context("2025-01-02", "2025-01-02T12:00:00Z")
        self.post("/api/v1/energy/plans/" + plan["id"] + "/revise", {
            **self.scope(changed_date), "reason": "错误日期不得串入旧方案",
            "changes": [{"start": model_point["start"], "pv": 99}],
        }, expected=409)
        revised = self.post("/api/v1/energy/plans/" + plan["id"] + "/revise", {
            **self.scope(ctx), "reason": "显式研究修改，不能冒充模型或实测",
            "changes": [{"start": model_point["start"], "pv": model_point["pv"] + 1}],
        })
        manual = self.get("/api/v1/energy/plans/" + revised["plan_id"])
        self.assertTrue(manual["analysis"]["counterfactual"])
        self.assertTrue(manual["analysis"]["manual_revision"])
        self.assertEqual(manual["points"][2]["model_pv"], model_point["model_pv"])
        request_scope = {k: ctx[k] for k in ("source_id", "day", "cutoff", "mode")}
        queued = self.post("/api/v1/energy/plans/" + manual["id"] + "/reassess", {
            **request_scope, "reason": "核对当前人工值并另存分析，不重用旧结论",
        })
        # Explicitly test the supported tools-only branch, not a fake provider.
        with patch("cecep_console.energy_agent.load_settings", return_value=ModelSettings()):
            self.assertTrue(run_one(self.f.db))
        result = self.get("/api/v1/energy/tasks/" + queued["job_id"])
        self.assertEqual(result["state"], "succeeded", result)
        current = self.get("/api/v1/energy/plans/" + result["plan_id"])
        self.assertEqual(current["points"], manual["points"])
        self.assertFalse(current["analysis"]["manual_revision"])
        valuation=self.post('/api/v1/energy/plans/'+current['id']+'/research-values',{
            **request_scope,'candidate':'adopted','starts':[model_point['start']],
            'power_is_interval_average':True,'include_gross':False,'reason':'显式软件区间平均功率估算'})
        self.assertEqual(valuation['estimated_energy_mwh'],model_point['pv']+1)
        self.assertIsNone(valuation['net_revenue']);self.assertFalse(valuation['formal_settlement'])
        self.assertEqual(self.get('/api/v1/energy/plans/'+current['id']+'/research-values')['total'],1)
        self.assertTrue(current['research_comparison']['pairs'])
        self.assertTrue(all(pair['targets']['pv']['count']==0 for pair in current['research_comparison']['pairs']))
        self.post("/api/v1/energy/plans/" + current["id"] + "/archive", {
            **request_scope, "confirmed": True, "reason": "仅隔离软件验收归档，不是企业经营批准",
        })
        archived = self.get("/api/v1/energy/plans/" + current["id"])
        archive_hash = archived["archive"]["snapshot_hash"]
        self.post("/api/v1/energy/plans/" + current["id"] + "/reassess", {
            **request_scope, "reason": "已归档不可再次提交修改研判",
        }, expected=409)
        early = self.post("/api/v1/energy/plans/" + current["id"] + "/review", {
            **request_scope, "observed_until": day + "T12:00:00Z",
        })
        before = self.get("/api/v1/energy/plans/" + current["id"])["reviews"][0]
        self.assertEqual(before["metrics"]["pv"]["count"], 11)
        self.assertEqual(before['research_comparison']['review_id'],early['review_id'])
        technical=next(p for p in before['research_comparison']['pairs'] if p['key']=='updated_adopted')
        self.assertEqual(technical['targets']['pv']['count'],11)
        selected_pair=next(p for p in technical['targets']['pv']['points'] if p['start']==model_point['start'])
        self.assertEqual(selected_pair['right']-selected_pair['left'],1)
        late = self.post("/api/v1/energy/plans/" + current["id"] + "/review", {
            **request_scope, "observed_until": "2025-01-02T00:00:00Z",
        })
        self.assertNotEqual(early["review_id"], late["review_id"])
        full = self.get("/api/v1/energy/plans/" + current["id"])
        self.assertEqual(full["reviews"][0]["metrics"]["pv"]["count"], 23)
        self.assertEqual(next(r for r in full["reviews"] if r["id"] == early["review_id"]), before)
        self.assertEqual(full["archive"]["snapshot_hash"], archive_hash)
        experience = self.post("/api/v1/energy/reviews/" + late["review_id"] + "/confirm", {
            **request_scope, "confirmed": True, "kind": "uncertain", "reason": "有共同样本但不能据此认定策略有效",
            "text": "隔离研究参考：本次人工变更需继续核对适用时段。",
        })
        next_plan = self.create(changed_date)
        self.assertEqual(next_plan["experience_uses"][0]["decision"], "used")
        self.assertIn("仍需观察", next_plan["experience_uses"][0]["reason"])
        self.post("/api/v1/energy/experiences/" + experience["experience_id"] + "/events", {
            "source_id": self.f.sid, "action": "withdraw", "confirmed": True, "reason": "隔离验收撤回此研究案例",
        })
        subsequent = self.create(changed_date)
        self.assertEqual(subsequent["experience_uses"][0]["decision"], "excluded")
        unchanged = self.get("/api/v1/energy/plans/" + plan["id"])
        self.assertEqual(digest({k: unchanged[k] for k in ("points", "runs", "evidence", "analysis")}), original)
        with opened(self.f.db) as c:
            self.assertEqual([tuple(r) for r in c.execute("SELECT * FROM energy_prediction ORDER BY run_id,start_at")], self.original_predictions)
            self.assertFalse(c.execute("PRAGMA foreign_key_check").fetchall())

    def test_missing_weights_and_strict_times_do_not_break_existing_research(self):
        ctx = self.context("2025-01-01", "2025-01-01T12:00:00Z")
        strict = self.get("/api/v1/energy/decision-context", {
            "source_id": self.f.sid, "day": ctx["day"], "cutoff": "2024-12-31T12:00:00Z", "purpose": "day_ahead",
        })
        self.assertFalse(strict["qualification"]["eligible"])
        self.assertTrue(all(p["predictions"]["pv_update"] is None for p in strict["points"]))
        selected = ctx["points"][2]["start"]
        raw = self.get("/api/v1/energy/raw", {"source_id": self.f.sid, "start": selected})
        self.assertEqual(next(f["value"] for f in raw["fields"] if f["key"] == "solar_actual_mw"), 22)
        self.post("/api/v1/energy/execution", {**self.scope(ctx), "module": "pv_day"}, expected=409)
        frozen=self.post('/api/v1/energy/bundles',{**self.scope(ctx),'purpose':'day_ahead','reason':'隔离验证缺资产仍保留历史链'})
        fixed=self.get('/api/v1/energy/bundles/'+frozen['bundle_id'])
        request={**self.scope(fixed),'module':'pv_day','operation':'reconstruction'}
        failure=self.post('/api/v1/energy/model-services/execute',request)
        self.assertEqual(failure['state'],'blocked')
        self.assertFalse(failure['executed'])
        self.assertTrue(any('权重' in r for r in failure['checks']['reasons']))
        self.assertIsNone(failure['job_id'])
        self.assertTrue(self.create(ctx)["points"])


if __name__ == "__main__":
    unittest.main()
