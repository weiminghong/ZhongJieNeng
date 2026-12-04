"""Real workflow objects in explicit fixtures; no production acknowledgements."""
import sqlite3
import unittest

from cecep_console.energy_lifecycle import case_detail,case_event,case_state,create_improvement,improvement_detail,list_improvements,transition
from cecep_console.energy_store import opened
from cecep_console.energy_workflow import mutate
from tests import test_energy_workflow as fixtures


class ExperienceLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow(methodName="runTest");self.f.setUp()
        self.pid=self.f.plan()
        mutate(self.f.db,"archive",self.pid,{**self.f.body,"confirmed":True,"reason":"隔离验收固定原方案"},self.f.actor,"case-archive")
        self.rid=mutate(self.f.db,"review",self.pid,{**self.f.body,"observed_until":"2025-01-02T00:00:00Z"},self.f.actor,"case-review")["review_id"]
        mutate(self.f.db,"confirm_review",self.rid,{**self.f.body,"confirmed":True,"reason":"核对原始共同样本","text":"当前样本仅供核对，不证明策略有效","kind":"uncertain"},self.f.actor,"case-confirm")
        with opened(self.f.db) as c:self.case_id=c.execute("SELECT id FROM energy_experience").fetchone()[0]
        self.scope=self.f.scope("2025-01-02")

    def tearDown(self):self.f.tearDown()

    def event(self,action,**extra):
        return {"source_id":self.f.sid,"action":action,"reason":"人工核对后记录当前状态","confirmed":True,**extra}

    def test_withdraw_excludes_new_use_and_preserves_old_reference(self):
        before=self.f.plan(self.scope,"before-withdraw")
        original=self.f.details(before)
        self.assertEqual(original["experience_uses"][0]["decision"],"used")
        result=case_event(self.f.db,self.case_id,self.event("withdraw"),self.f.actor,"withdraw-case")
        self.assertEqual(result["affected_count"],1)
        self.assertEqual(case_event(self.f.db,self.case_id,self.event("withdraw"),self.f.actor,"withdraw-case"),result)
        after=self.f.plan(self.scope,"after-withdraw")
        self.assertEqual(self.f.details(after)["experience_uses"][0]["decision"],"excluded")
        old=self.f.details(before)
        self.assertEqual(old["experience_uses"][0]["decision"],"used")
        self.assertEqual(old["evidence"],original["evidence"])
        self.assertEqual(old["experience_uses"][0]["current_lifecycle"]["state"],"withdrawn")
        with opened(self.f.db) as c:
            self.assertEqual(list_improvements(c,self.f.sid)["total"],1)
            self.assertEqual(case_detail(c,self.case_id)["kind"],"uncertain")
            self.assertEqual(c.execute("SELECT text FROM energy_experience").fetchone()[0],"当前样本仅供核对，不证明策略有效")

    def test_reinstatement_is_explicit_and_does_not_promote_case_or_close_work(self):
        self.f.plan(self.scope,"used-before-restore")
        case_event(self.f.db,self.case_id,self.event("withdraw"),self.f.actor,"restore-first-withdraw")
        for action in ("verify","require_review"):
            with self.assertRaises(ValueError):case_event(self.f.db,self.case_id,self.event(action),self.f.actor,"bypass-"+action)
        case_event(self.f.db,self.case_id,self.event("reinstate"),self.f.actor,"restore-case-explicit")
        after=self.f.plan(self.scope,"after-restore")
        self.assertEqual(self.f.details(after)["experience_uses"][0]["decision"],"used")
        with opened(self.f.db) as c:
            self.assertEqual(case_detail(c,self.case_id)["kind"],"uncertain")
            self.assertEqual(list_improvements(c,self.f.sid)["items"][0]["state"],"proposed")

    def test_dates_and_required_modules_are_conditions_not_automatic_training(self):
        case_event(self.f.db,self.case_id,self.event("verify",conditions={"valid_from":"2025-01-03","required_modules":["pv_day"]}),self.f.actor,"set-case-conditions")
        candidate=self.f.plan(self.scope,"outside-case-window")
        use=self.f.details(candidate)["experience_uses"][0]
        self.assertEqual(use["decision"],"excluded");self.assertIn("适用期间",use["reason"])
        with self.assertRaises(ValueError):case_event(self.f.db,self.case_id,self.event("verify",conditions={"required_modules":[{}]}),self.f.actor,"invalid-module-object")
        with self.assertRaises(ValueError):case_event(self.f.db,self.case_id,self.event("verify",conditions={"fee":0}),self.f.actor,"invalid-free-form-parameter")
        with opened(self.f.db) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM energy_run WHERE origin='inference'").fetchone()[0],0)

    def test_case_events_require_identity_scope_and_confirmation(self):
        for body,actor in [(self.event("withdraw",source_id="other"),self.f.actor),(self.event("withdraw",confirmed=False),self.f.actor),(self.event("withdraw"),"")]:
            with self.assertRaises(ValueError):case_event(self.f.db,self.case_id,body,actor,"bad-case-event")
        with opened(self.f.db) as c:self.assertEqual(case_state(c,self.case_id)["state"],"active")

    def test_improvement_states_are_human_status_not_effectiveness_claim(self):
        body={"source_id":self.f.sid,"category":"feature","title":"核对已有输入窗口","description":"核对原运行绑定的特征，不自动训练","review_id":self.rid}
        item=create_improvement(self.f.db,body,self.f.actor,"create-improvement")
        self.assertEqual(create_improvement(self.f.db,body,self.f.actor,"create-improvement"),item)
        oid=item["improvement_id"]
        for state in ("active","closed"):
            transition(self.f.db,oid,{"source_id":self.f.sid,"state":state,"reason":"人工核对并记录处理意见","confirmed":True},self.f.actor,"item-"+state)
        with opened(self.f.db) as c:
            detail=improvement_detail(c,oid);self.assertEqual(detail["state_name"],"人工已关闭");self.assertFalse(detail["closure_is_effectiveness_claim"])
            self.assertEqual(len(detail["events"]),3)
            self.assertEqual(detail["plan_id"],self.pid)
        with self.assertRaises(ValueError):transition(self.f.db,oid,{"source_id":self.f.sid,"state":"closed","reason":"重复关闭不得假增加进度","confirmed":True},self.f.actor,"duplicate-close")
        transition(self.f.db,oid,{"source_id":self.f.sid,"state":"active","reason":"发现新情况重新人工核对","confirmed":True},self.f.actor,"reopen-item")
        with opened(self.f.db) as c:self.assertEqual(improvement_detail(c,oid)["state"],"active")

    def test_append_only_and_cross_source_review_link_validation(self):
        with self.assertRaises(ValueError):create_improvement(self.f.db,{"source_id":self.f.sid,"category":"rsi_train","title":"未授权自动训练","description":"不应执行"},self.f.actor,"no-training-item")
        with self.assertRaises(ValueError):create_improvement(self.f.db,{"source_id":self.f.sid,"category":"data","title":"无效复盘关联","description":"不应写入","review_id":"missing"},self.f.actor,"wrong-review-link")
        case_event(self.f.db,self.case_id,self.event("withdraw"),self.f.actor,"append-only-case")
        with opened(self.f.db,write=True) as c:
            with self.assertRaises(sqlite3.IntegrityError):c.execute("UPDATE energy_case_event SET reason='overwrite'")


if __name__=="__main__":unittest.main()
