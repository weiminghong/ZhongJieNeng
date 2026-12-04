"""Retained selections survive newer forecasts and remain bound across tools."""
import unittest

from cecep_console.energy_context import bundle_context, freeze
from cecep_console.energy_store import opened, ident
from cecep_console.energy_views import context
from cecep_console.energy_workflow import check_context, create_plan, plan_detail
from tests import test_energy_workflow as fixtures


class RetainedContextTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow(methodName="runTest");self.f.setUp()

    def tearDown(self):
        self.f.tearDown()

    def frozen(self):
        return freeze(self.f.db,self.f.body,self.f.actor,"freeze-current-results")["bundle_id"]

    def newer(self):
        with opened(self.f.db,write=True) as c:
            old=dict(c.execute("SELECT * FROM energy_run WHERE module='pv_day' AND day='2025-01-01'").fetchone())
            row={**old,"id":ident("run"),"request_key":"newer-global-context"}
            c.execute("INSERT INTO energy_run VALUES("+",".join("?" for _ in row)+")",list(row.values()))
            c.execute("INSERT INTO energy_prediction SELECT ?,start_at,end_at,raw_prediction,baseline_value,correction,999,lower_value,upper_value FROM energy_prediction WHERE run_id=?",(row["id"],old["id"]))

    def test_freeze_is_idempotent_and_does_not_create_a_plan(self):
        bid=self.frozen();self.assertEqual(self.frozen(),bid)
        with opened(self.f.db) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM energy_bundle").fetchone()[0],1)
            self.assertEqual(c.execute("SELECT count(*) FROM energy_plan").fetchone()[0],0)
            fixed=bundle_context(c,bid)
        self.assertEqual(fixed["context_key"],self.f.body["context_key"])
        self.assertEqual(fixed["binding"]["purpose"],"intraday")

    def test_latest_does_not_replace_fixed_curve_or_update_baseline(self):
        bid=self.frozen();self.newer()
        with opened(self.f.db) as c:
            latest=context(c,self.f.sid,self.f.body["day"],self.f.body["cutoff"],"reconstruction")
            fixed=bundle_context(c,bid)
        self.assertEqual(latest["points"][0]["predictions"]["pv_day"]["value"],999)
        self.assertIsNone(latest["points"][0]["predictions"]["pv_update"])
        self.assertEqual(fixed["points"][0]["predictions"]["pv_day"]["value"],18)
        self.assertEqual(fixed["points"][0]["predictions"]["pv_update"]["value"],18)
        self.assertEqual(fixed["context_key"],self.f.body["context_key"])

    def test_plan_consumes_retained_selection_after_new_result_arrives(self):
        bid=self.frozen();self.newer()
        result=create_plan(self.f.db,{**self.f.body,"bundle_id":bid},self.f.actor,"from-retained-selection",llm=False)
        with opened(self.f.db) as c:
            plan=plan_detail(c,result["plan_id"])
            original=bundle_context(c,plan["bundle_id"])
        self.assertEqual(plan["points"][0]["model_pv"],18)
        self.assertEqual(plan["analysis"]["input_selection"]["bundle_id"],bid)
        self.assertEqual(original["points"][0]["predictions"]["pv_day"]["value"],18)
        self.assertEqual(plan["analysis"]["risk_snapshot"]["modules"][0]["ranges"][0]["prediction"],18)

    def test_scope_change_and_empty_strict_freeze_are_rejected(self):
        bid=self.frozen()
        with opened(self.f.db) as c:
            with self.assertRaisesRegex(ValueError,"范围不同"):
                check_context(c,{**self.f.body,"bundle_id":bid,"day":"2025-01-02"})
        body=self.f.scope("2025-01-01","strict")
        with self.assertRaisesRegex(ValueError,"没有可固定"):
            freeze(self.f.db,body,self.f.actor,"freeze-strict-empty")
        with self.assertRaises(ValueError):
            freeze(self.f.db,{**self.f.body,"actor":"someone-else"},self.f.actor,"freeze-forged-actor")

    def test_agent_reads_the_retained_run_not_current_registry(self):
        from cecep_console.energy_agent import start
        from cecep_console.energy_agent_tools import Tools
        from cecep_console.energy_skills import spec
        from cecep_console.knowledge_core import Access
        bid=self.frozen();self.newer()
        body={**self.f.body,"bundle_id":bid,"skill":"day_ahead","question":"核对固定的日前量价结果"};body.pop("reason")
        access=Access(principal=self.f.actor)
        rid=start(self.f.db,body,self.f.actor,"fixed-agent-context",access)
        with opened(self.f.db) as c:
            import json
            scope=json.loads(c.execute("SELECT context_json FROM energy_agent_run WHERE id=?",(rid,)).fetchone()[0])
        tools=Tools(self.f.db,scope,access)
        result=tools.execute("read_forecasts",{"module":"pv_day","hours":[0]},spec("day_ahead"))
        self.assertTrue(any(f.get("value")==18 for f in result["facts"]))
        self.assertFalse(any(f.get("value")==999 for f in result["facts"]))


if __name__=="__main__":unittest.main()
