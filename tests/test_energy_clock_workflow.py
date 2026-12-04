"""Atomic workflow integration; all plans and observations here are software fixtures."""
import unittest

from cecep_console.energy_business_clock import advance
from cecep_console.energy_store import opened, encoded
from cecep_console.energy_workflow import mutate
from cecep_console.knowledge_core import Access
from tests import test_energy_workflow as fixtures


class ClockWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow(methodName="runTest");self.f.setUp()
        from cecep_console.energy_views import context
        with opened(self.f.db) as c:
            ctx=context(c,self.f.sid,'2025-01-01','2025-01-01T12:00:00Z','reconstruction')
        self.f.body.update(cutoff=ctx['cutoff'],context_key=ctx['context_key'])
        self.pid=self.f.plan()
        self.p=self.f.details(self.pid)

    def tearDown(self):self.f.tearDown()

    def change(self,pid,start,**extra):
        return mutate(self.f.db,"revise",pid,{**self.f.body,"cutoff":self.p['cutoff_at'],"reason":"软件流程核验参考调整",
            "changes":[{"start":start,"pv":25}],**extra},self.f.actor,"clock-workflow-"+pid+start)

    def test_retrospective_adjustment_is_persistently_counterfactual(self):
        result=self.change(self.pid,self.p["points"][2]["start"])
        changed=self.f.details(result["plan_id"])
        self.assertTrue(changed["analysis"]["counterfactual"])
        self.assertFalse(changed["analysis"]["decision_eligible"])
        self.assertEqual(changed["analysis"]["anchor_plan_id"],self.pid)
        self.assertFalse(self.f.details(self.pid)["analysis"].get("counterfactual",False))
        with self.assertRaisesRegex(ValueError,"事后研究"):
            self.change(result["plan_id"],changed["points"][3]["start"],adjustment_intent="execution")

    def test_execution_write_rechecks_advanced_clock_in_transaction(self):
        # Explicit synthetic decision classification only tests the write guard;
        # it supplies no production forecast availability or model qualification.
        with opened(self.f.db,write=True) as c:
            bundle=dict(c.execute("SELECT * FROM energy_bundle WHERE id=?",(self.p['bundle_id'],)).fetchone())
            bundle.update(id="software-decision-bundle",cutoff_at="2024-12-31T23:00:00+00:00",request_hash="software-decision-bundle")
            c.execute("INSERT INTO energy_bundle VALUES("+",".join("?" for _ in bundle)+")",tuple(bundle.values()))
            row=dict(c.execute("SELECT * FROM energy_plan WHERE id=?",(self.pid,)).fetchone())
            row.update(id="software-decision-plan",family_id="software-decision-family",
                cutoff_at="2024-12-31T23:00:00+00:00",
                bundle_id="software-decision-bundle",
                analysis_json=encoded({**self.p["analysis"],"intent":"decision","software_fixture_only":True}))
            c.execute("INSERT INTO energy_plan VALUES("+",".join("?" for _ in row)+")",tuple(row.values()))
        self.pid="software-decision-plan";self.p=self.f.details(self.pid)
        start=self.p["points"][-1]["start"]
        with self.assertRaisesRegex(ValueError,"启用"):
            self.change(self.pid,start)
        advance(self.f.db,{"plan_id":self.pid,"source_id":self.p["source_id"],"family_id":self.p["family_id"],
            "clock_mode":"simulation","advance_to":start,"expected_revision":0,"confirmed":True,
            "reason":"软件场景推进到已开始时段"},self.f.actor,"clock-workflow-advance",Access(principal=self.f.actor))
        with self.assertRaisesRegex(ValueError,"已经开始"):
            self.change(self.pid,start)
        self.assertEqual(len(self.f.details(self.pid)["versions"]),1)

    def test_rolling_model_commit_rechecks_clock_and_rejects_retrospective_plan(self):
        from cecep_console.energy_model_services import _rolling_clock
        scope={'source_id':self.p['source_id'],'day':self.p['day'],'plan_id':self.pid}
        window={'operation':'rolling_revision','start':self.p['points'][20]['start'],'end':self.p['points'][20]['end']}
        with opened(self.f.db) as c:
            with self.assertRaisesRegex(ValueError,'事后研究'):_rolling_clock(c,scope,window)
        # This constructed row tests only time guards, never input/model eligibility.
        with opened(self.f.db,write=True) as c:
            row=dict(c.execute('SELECT * FROM energy_plan WHERE id=?',(self.pid,)).fetchone())
            bundle=dict(c.execute('SELECT * FROM energy_bundle WHERE id=?',(row['bundle_id'],)).fetchone())
            bundle.update(id='software-rolling-clock-bundle',mode='strict',request_hash='software-rolling-clock-bundle')
            c.execute('INSERT INTO energy_bundle VALUES('+','.join('?' for _ in bundle)+')',tuple(bundle.values()))
            row.update(id='software-rolling-clock-plan',family_id='software-rolling-clock-family',mode='strict',
                bundle_id=bundle['id'],
                analysis_json=encoded({**self.p['analysis'],'intent':'decision','software_fixture_only':True}))
            c.execute('INSERT INTO energy_plan VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
        p=self.f.details('software-rolling-clock-plan');scope['plan_id']=p['id']
        clock_scope={'plan_id':p['id'],'source_id':p['source_id'],'family_id':p['family_id']}
        advance(self.f.db,{**clock_scope,'clock_mode':'simulation','advance_to':p['points'][13]['start'],
            'expected_revision':0,'confirmed':True,'reason':'仅验证软件的模型提交时段保护'},self.f.actor,'rolling-clock-initial',Access(principal=self.f.actor))
        with opened(self.f.db) as c:self.assertIsNotNone(_rolling_clock(c,scope,window))
        advance(self.f.db,{**clock_scope,'clock_mode':'simulation','advance_to':window['start'],
            'expected_revision':1,'confirmed':True,'reason':'模拟推理期间业务时钟推进'},self.f.actor,'rolling-clock-later',Access(principal=self.f.actor))
        with opened(self.f.db,write=True) as c:
            with self.assertRaisesRegex(ValueError,'已经开始'):_rolling_clock(c,scope,window,commit=True)
            self.assertEqual(c.execute("SELECT count(*) FROM energy_run WHERE origin='inference'").fetchone()[0],0)


if __name__=="__main__":unittest.main()
