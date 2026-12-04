import unittest
from cecep_console.energy_time_policy import qualify_value,qualify_field,validate_feature_times,analysis_intent,guard_edit
from cecep_console.energy_agent_tools import Tools
from cecep_console.energy_skills import spec
from cecep_console.energy_views import context,raw_detail
from cecep_console.energy_store import opened
from cecep_console.knowledge_core import Access
from tests import test_energy_workflow as fixtures

class TimePolicyTests(unittest.TestCase):
    def test_known_clearing_price_is_not_a_future_physical_observation(self):
        field={'key':'dam_lmp','provider':'CAISO','product':'PRC_LMP_DAM','role':'actual','unit':'USD/MWh'}
        timing={'issued_at':'2025-01-01T09:00:00Z','available_at':'2025-01-01T10:00:00Z'}
        scope=dict(target_start='2025-01-02T12:00:00Z',target_end='2025-01-02T13:00:00Z',cutoff='2025-01-01T12:00:00Z')
        self.assertTrue(qualify_field(-10,field,timing,**scope)['available'])
        self.assertFalse(qualify_field(10,{**field,'key':'rt_lmp','product':'PRC_INTVL_LMP_RTM'},timing,**scope)['available'])
        self.assertFalse(qualify_field(10,field,{'available_at':timing['available_at']},**scope)['available'])
        self.assertFalse(qualify_field(10,field,{**timing,'available_at':'2025-01-01T08:00:00Z'},**scope)['available'])

    def test_research_cannot_claim_decision_and_past_edits_are_counterfactual_only(self):
        self.assertEqual(analysis_intent({'mode':'reconstruction'}),'retrospective')
        with self.assertRaises(ValueError):analysis_intent({'mode':'reconstruction','analysis_intent':'decision'})
        with self.assertRaises(ValueError):guard_edit('2025-01-01T11:00:00Z','2025-01-01T12:00:00Z',intent='decision',purpose='intraday')
        guard_edit('2025-01-01T13:00:00Z','2025-01-01T12:00:00Z',intent='decision',purpose='intraday')
        guard_edit('2025-01-01T11:00:00Z','2025-01-01T12:00:00Z',intent='retrospective',purpose='intraday')
    def test_field_name_and_early_claim_do_not_legalize_future_statistics(self):
        evidence={'time_evidence':[{'feature':'rt_last','role':'aggregated_actual','target_start':'2025-01-02T12:00:00Z','target_end':'2025-01-02T13:00:00Z','published_at':'2025-01-01T09:00:00Z','arrived_at':'2025-01-01T10:00:00Z'}]}
        with self.assertRaisesRegex(ValueError,'区间尚未结束'):validate_feature_times(['rt_last'],[0],evidence,'2025-01-01T12:00:00Z')
        with self.assertRaisesRegex(ValueError,'逐项'):validate_feature_times(['rt_last'],[0],{},'2025-01-01T12:00:00Z')
        evidence['time_evidence'][0].update(role='external_forecast')
        validate_feature_times(['rt_last'],[0],evidence,'2025-01-01T12:00:00Z')

    def test_future_forecast_is_not_treated_like_future_actual(self):
        args=dict(target_start='2025-01-02T12:00:00Z',target_end='2025-01-02T13:00:00Z',cutoff='2025-01-01T12:00:00Z',published_at='2025-01-01T09:00:00Z',arrived_at='2025-01-01T10:00:00Z')
        self.assertTrue(qualify_value(0,role='forecast',**args)['available'])
        self.assertFalse(qualify_value(0,role='actual',**args)['available'])
        self.assertFalse(qualify_value(0,role='historical_reanalysis',**args)['available'])
        self.assertFalse(qualify_value(0,role='forecast',**{**args,'published_at':None})['available'])
        self.assertFalse(qualify_value(0,role='forecast',**{**args,'arrived_at':'2025-01-01T13:00:00Z'})['available'])

    def test_decision_view_excludes_values_but_archive_is_intact(self):
        f=fixtures.EnergyFlow(methodName='runTest');f.setUp()
        try:
            with opened(f.db) as c:
                view=context(c,f.sid,'2025-01-01','2024-12-31T12:00:00Z','strict')
                self.assertTrue(all(v is None for p in view['points'] for v in p['values'].values()))
                self.assertTrue(all(v is None for p in view['points'] for v in p['observation_values'].values()))
                raw=raw_detail(c,f.sid,'2025-01-01T02:00:00Z')
                self.assertEqual(next(x for x in raw['fields'] if x['key']=='solar_actual_mw')['value'],22)
        finally:f.tearDown()

    def test_day_ahead_tools_cannot_read_intraday_in_research_either(self):
        f=fixtures.EnergyFlow(methodName='runTest');f.setUp()
        try:
            scope={**f.body,'purpose':'day_ahead'}
            tool=Tools(f.db,scope,Access(principal=f.actor))
            with self.assertRaises(PermissionError):tool.execute('read_forecasts',{'module':'price_update','hours':[20]},spec('day_ahead'))
            with self.assertRaises(PermissionError):tool.execute('model_inputs',{'module':'pv_update','hour':20},spec('day_ahead'))
            self.assertTrue(all(p['predictions']['price_update'] is None for p in tool.ctx['points']))
        finally:f.tearDown()

if __name__=='__main__':unittest.main()
