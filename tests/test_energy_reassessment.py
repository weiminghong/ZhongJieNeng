import unittest
from unittest.mock import patch
from cecep_console.energy_reassessment import reassess,enqueue
from cecep_console.energy_workflow import mutate
from cecep_console.knowledge_core import Access
from cecep_console.model_settings import ModelSettings
from tests import test_energy_workflow as fixtures

class ReassessmentTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow(methodName='runTest');self.f.setUp()
    def tearDown(self):self.f.tearDown()
    def test_new_analysis_reads_manual_values_and_preserves_original(self):
        first=self.f.plan();point=self.f.details(first)['points'][2]
        modified=mutate(self.f.db,'revise',first,{**self.f.body,'reason':'核对后人工改变参考','changes':[{'start':point['start'],'pv':25}]},self.f.actor,'reassessment-manual')['plan_id']
        original=self.f.details(modified)
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):
            result=reassess(self.f.db,modified,{**self.f.body,'reason':'按当前人工采用值重新核查'},self.f.actor,'reassess-current',Access(principal=self.f.actor))
        updated=self.f.details(result['plan_id'])
        self.assertEqual(updated['points'],original['points'])
        self.assertEqual(self.f.details(modified)['analysis'],original['analysis'])
        self.assertEqual(updated['analysis']['analysis_parent_plan_id'],modified)
        self.assertFalse(updated['analysis']['manual_revision'])
        self.assertFalse(any(w['rule']=='adopted_value_changed' for w in updated['analysis']['adopted_risk']['warnings']))
        self.assertTrue(any(w['rule']=='adopted_value_changed' for w in updated['analysis']['adopted_risk']['resolved']))
        self.assertTrue(updated['analysis']['counterfactual'])
        self.assertEqual(updated['analysis']['status'],'not_configured')
        self.assertTrue(any(f['kind']=='manual' and f['value']==25 for f in updated['evidence']))
        self.assertTrue(any(f['kind']=='adopted_risk' for f in updated['evidence']))
        self.assertIsNone(updated['archive'])
    def test_task_binding_rejects_new_scope_and_duplicate_key_rebind(self):
        pid=self.f.plan();body={k:self.f.body[k] for k in ('source_id','day','cutoff','mode','reason')}
        queued=enqueue(self.f.db,pid,body,self.f.actor,'reassess-enqueue')
        self.assertEqual(queued,enqueue(self.f.db,pid,body,self.f.actor,'reassess-enqueue'))
        with self.assertRaises(ValueError):enqueue(self.f.db,pid,{**body,'day':'2025-01-02'},self.f.actor,'bad-reassess-scope')

if __name__=='__main__':unittest.main()
