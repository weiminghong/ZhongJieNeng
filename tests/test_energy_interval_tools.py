"""Tool boundaries on explicit software fixtures; no new inference."""
import unittest
from unittest.mock import patch
from cecep_console.energy_agent_tools import Tools
from cecep_console.energy_skills import spec
from cecep_console.knowledge_core import Access
from tests import test_energy_workflow as fixtures


class IntervalToolTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();self.access=Access(principal=self.f.actor)
    def tearDown(self):self.f.tearDown()

    def test_current_model_without_quantiles_returns_gap_not_error_band(self):
        tools=Tools(self.f.db,self.f.body,self.access)
        result=tools.execute('model_intervals',{'module':'pv_day'},spec('intraday'))
        self.assertEqual(len(result['facts']),1)
        self.assertEqual(result['facts'][0]['kind'],'gap')
        self.assertIsNone(result['facts'][0]['value'])

    def test_saved_plan_cannot_take_a_different_model_interval(self):
        pid=self.f.plan();tools=Tools(self.f.db,{**self.f.body,'plan_id':pid},self.access)
        result=tools.execute('model_intervals',{'module':'pv_day','family':'original_timesfm3'},spec('plan_research'))
        self.assertEqual(result['facts'][0]['kind'],'gap')
        self.assertIn('不能把另一模型',result['facts'][0]['text'])

    def test_stage_isolation_and_distinct_hour_evidence_ids(self):
        tools=Tools(self.f.db,{**self.f.body,'purpose':'day_ahead'},self.access)
        with self.assertRaises(PermissionError):tools.execute('model_intervals',{'module':'pv_update'},spec('day_ahead'))
        def results(path,body,access):
            start=body['selected_start'];return {'points':[{'start':start,'display_interval':{'available':True,'q10':0,'q50':1,'q90':2,'target':'日前功率'}}]}
        with patch('cecep_console.energy_model_services.read_results',side_effect=results):
            first=tools.execute('model_intervals',{'module':'pv_day','hour':1},spec('day_ahead'))['facts']
            second=tools.execute('model_intervals',{'module':'pv_day','hour':2},spec('day_ahead'))['facts']
        self.assertTrue(set(f['id'] for f in first).isdisjoint(f['id'] for f in second))
        self.assertEqual(first[0]['value'],0)


if __name__=='__main__':unittest.main()
