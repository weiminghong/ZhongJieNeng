from tests.business_fixtures import research_parameters,research_scope
"""Synthetic fixture integration tests; no forecast accuracy claims."""
import unittest
from types import SimpleNamespace
from fastapi.testclient import TestClient
from cecep_console import agent_tasks as at, knowledge_core as kc, rule_tools as rules, learning as ml, business_workflow as bw, data_flow
from cecep_console.api import create_app
from tests import test_business_workflow as bf

class AgentTaskTests(unittest.TestCase):
    def setUp(self):
        self.f=bf.BusinessWorkflowTests();self.f.setUp();self.s=self.f.s
        self.access=kc.Access()
        meta=dict(title="合成测试研究计算口径",issuer="自动化测试",document_number="TEST",source_url="",published_at="2024-01-01T00:00:00Z",effective_from="2024-01-01",effective_to=None,region="山东",market="现货",scope="market:shandong",authority="unverified",environment="research",visibility="public")
        doc=kc.upload(self.s,meta,"test.txt","明确合成测试计算口径：电力市场交易结算采用日前量价和实时偏差量价，费用每兆瓦时10元，偏差容许量1兆瓦时，超过部分每兆瓦时50元。".encode(),"测试人","合成测试","doc",self.access)
        for action in ['submit','approve','publish']:
            kc.publish(self.s,doc['version']['id'],action,'测试人','明确测试证据',action,self.access,True)
        self.doc=doc
        hour=dict(hour=0,bid_mwh=8,actual_mw=[10]*4,da_price=100,rt_prices=[120]*4)
        rule=rules.create_rule(self.s,dict(name="测试研究规则",clause_id=doc['clauses'][0]['id'],region="山东",market="现货",effective_from="2024-01-01",parameters=dict(fee_yuan_mwh=10,deviation_tolerance_mwh=1,penalty_yuan_mwh=50),examples=[dict(name="手算890元",input=dict(hours=[hour]),expected=dict(value=890,penalty=50))]),'测试人','合成测试')
        rules.test_rule(self.s,rule['id'],'测试人','核对独立手算')
        self.rule=rules.decide_rule(self.s,rule['id'],'approve','测试人','仅限测试研究')
        self.base=dict(**research_scope(),parameters=research_parameters(fee_yuan_mwh=10),energy_assumption_confirmed=True,source_key=bw.SOURCE,date='2024-02-26',actor='测试人',reason='验证实际工具关联',key='task-first',record_id=self.f.pred['pv']['id'],rule_bundle_id=self.rule['id'],task_type='research_workflow',question='电力市场交易结算')
    def tearDown(self):self.f.tearDown()
    def test_full_graph_rule_frozen_decomposition_and_idempotency(self):
        with TestClient(create_app()) as c:
            result=c.post('/api/v1/agent/task-commands',json=dict(self.base,action='create',parameters=research_parameters(fee_yuan_mwh=10,bid_ratio=1)))
            self.assertEqual(result.status_code,200,result.text);tid=result.json()['id']
            self.assertEqual(ml.get_object(self.s,tid)['payload']['request']['parameters'],research_parameters(fee_yuan_mwh=10,bid_ratio=1))
            self.assertEqual(c.post('/api/v1/agent/task-commands',json=dict(self.base,action='create',parameters=research_parameters(fee_yuan_mwh=10,bid_ratio=1))).json()['id'],tid)
            done=at.execute(self.s,tid)
            self.assertEqual(done['status'],'completed',done)
            self.assertEqual(len(done['steps']),6)
            output=done['outputs'];plan=ml.get_object(self.s,output['plan_id']);settlement=ml.get_object(self.s,output['settlement_id'])
            self.assertEqual(plan['payload']['rule_bundle_id'],self.rule['id'])
            self.assertEqual(settlement['payload']['actual']['settled_hours'],24)
            d=settlement['payload']['comparison']
            self.assertAlmostEqual(d['delta'],sum(d[k] for k in ['power_effect','price_effect','fee_effect','penalty_effect']))
            self.assertTrue(output['knowledge']['hits'])
            self.assertIn('第1段',output['report_text'])
            self.assertIn('合成测试研究计算口径',output['report_text'])
            self.assertIn('事后重构',output['report_text'])
            rules.decide_rule(self.s,self.rule['id'],'retire','测试人','验证旧快照不变')
            observation=data_flow.latest_observation(self.s,plan['payload']['record_id'])
            recalculated=bw.calculate_settlement(self.s,plan,observation,'测试人','核对固定快照')
            self.assertEqual(recalculated['actual'],settlement['payload']['actual'])
            with self.assertRaises(ValueError):bw.create_plan(self.s,bw.Command(**self.f.base,action='create_plan',rule_bundle_id=self.rule['id']))
            graph=kc.graph(self.s,self.access,object_id=settlement['id'])
            self.assertIn(ml.get_object(self.s,output['model_id'])['display_name'],[n['name'] for n in graph['nodes'] if n['type']=='model'])
            self.assertEqual(self.s.db.execute('PRAGMA foreign_key_check').fetchall(),[])
    def test_wait_cancel_retry_and_validation_do_not_fake_results(self):
        with TestClient(create_app()) as c:
            body=dict(self.base,action='create',key='missing-rule',rule_bundle_id=None)
            task=c.post('/api/v1/agent/task-commands',json=body).json()
            waiting=at.execute(self.s,task['id']);self.assertEqual(waiting['status'],'waiting_rule')
            self.assertNotIn('plan_id',waiting['outputs'])
            self.assertEqual(waiting['steps'][-1]['status_name'],'等待规则核验')
            self.assertFalse(any(step['status_name']=='执行中' for step in waiting['steps']))
            retry=c.post('/api/v1/agent/task-commands',json=dict(self.base,action='retry',task_ref=task['id'],key='retry')).json()
            self.assertNotEqual(retry['id'],task['id'])
            cancel=c.post('/api/v1/agent/task-commands',json=dict(self.base,action='cancel',task_ref=retry['id'],key='cancel'))
            self.assertEqual(cancel.json()['status'],'cancelled')
            invalid=c.post('/api/v1/agent/task-commands',json=dict(self.base,action='create',unknown='private body'))
            self.assertEqual(invalid.status_code,422);self.assertNotIn('private body',invalid.text)
