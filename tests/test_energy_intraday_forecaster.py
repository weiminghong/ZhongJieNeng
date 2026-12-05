"""Software checks; actual frozen-weight validation is a separate server run."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from tests.test_energy_workflow import EnergyFlow
from cecep_console import energy_intraday_forecaster as rolling
from cecep_console import energy_simulation as simulation
from cecep_console.energy_store import opened,ident,now,encoded
from cecep_console.knowledge_core import Access


def manifest(module,refs):
    return {'original_multivariate_protocol':rolling.PROTOCOL,'feature_names':rolling.FEATURES[module],
            'output_target':rolling.TARGETS[module],'checkpoint_revision':rolling.REVISION,
            'native_artifact':{'sha256':rolling.WEIGHT_SHA},'baseline_asset':{'sha256':rolling.BASELINE_SHA},
            'future_input_policy':'known_only_otherwise_historical','fixed_day_ahead_runs':refs}


class IntradayContractTests(unittest.TestCase):
    def setUp(self):self.f=EnergyFlow(methodName='runTest');self.f.setUp()
    def tearDown(self):self.f.tearDown()

    def add_models(self):
        with opened(self.f.db,write=True) as c:
            refs={module:c.execute('SELECT id FROM energy_run WHERE source_id=? AND day=? AND module=? ORDER BY rowid LIMIT 1',(self.f.sid,'2025-01-02',module)).fetchone()[0] for module in ('pv_day','price_day')}
            models={}
            for module in rolling.FEATURES:
                mid=ident('model');m=manifest(module,refs)
                c.execute('INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)',(mid,now(),module,self.f.sid,'显式单元测试多变量模型','callable_verified',encoded(m)));models[module]=mid
        return refs,models

    def test_selected_covariates_and_targets_are_independently_checked(self):
        from cecep_console.energy_core_call_contract import route_issue,HISTORY_VARIANT
        for module,n in (('pv_update',10),('price_update',18)):
            m=manifest(module,{})
            self.assertEqual(len(m['feature_names']),n)
            self.assertIsNone(route_issue({'module':module,'manifest':m}))
            altered=deepcopy(m);altered['feature_names']=altered['feature_names'][:-1]
            self.assertIsNotNone(route_issue({'module':module,'manifest':altered}))
            self.assertIsNotNone(route_issue({'module':module,'manifest':{'original_sequence_protocol':HISTORY_VARIANT}}))

    def test_unknown_horizon_data_stays_historical(self):
        for name in ('shortwave_radiation','solar_rtd_forecast_mw','solar_hasp_forecast_mw','renewable_intraday_delta_mw','net_load_rtd_forecast_mw_diff_1h'):
            self.assertFalse(rolling._future_eligible(name))
        for name in ('solar_actual_mw_clean_lag_1h','rt_minus_da_lmp_roll_3h_mean','dam_lmp','dam_lmp_diff_3h','hour_cos','solar_da_model_pred_mw'):
            self.assertTrue(rolling._future_eligible(name))

    def test_session_freezes_explicit_da_references(self):
        refs,models=self.add_models();result=simulation.start(self.f.db,{'source_id':self.f.sid,'step_seconds':1},self.f.actor,'fixed-da-test')
        with opened(self.f.db) as c:
            session=simulation.get_session(c,result['session_id']);self.assertEqual(session['fixed_day_ahead_runs'],refs)
            for module,rid in refs.items():
                run=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone();self.assertTrue(rolling.fixed_reference(session,run))
                self.assertEqual(session['model_ids'][module],run['model_id'])
                baseline=rolling.baseline_data(c,session,rid);self.assertTrue(baseline['fixed_saved_reference'])
                other=dict(run);other['day']='2025-01-01';self.assertFalse(rolling.fixed_reference(session,other))
        metadata=rolling.reference_metadata(session)
        self.assertTrue(metadata['historical_outputs_used']);self.assertFalse(metadata['historical_intraday_outputs_used'])

    def test_fixed_da_stage_does_not_call_model_or_claim_new_da_inference(self):
        refs,_=self.add_models();result=simulation.start(self.f.db,{'source_id':self.f.sid,'step_seconds':1},self.f.actor,'fixed-da-stage')
        lease='2099-01-01T00:00:00+00:00'
        with opened(self.f.db,write=True) as c:
            c.execute("UPDATE energy_job SET state='running',lease_until=? WHERE id=?",(lease,result['job_id']));job=dict(c.execute('SELECT * FROM energy_job WHERE id=?',(result['job_id'],)).fetchone())
        with patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=self.f.actor)),patch('cecep_console.energy_runtime.native_predict',side_effect=AssertionError('DA is fixed read only')):
            simulation.run_step(self.f.db,job,lease)
        with opened(self.f.db) as c:
            state=simulation.get_state(c,result['session_id']);self.assertEqual(state['runs'],refs);self.assertEqual(state['successful_model_calls'],0)
            ctx=simulation.current_context(c,result['session_id']);self.assertTrue(ctx['simulation']['historical_outputs_used'])
            self.assertTrue(all(x['count']==24 for x in ctx['coverage'] if x['key'].endswith('day')))

    def test_input_detail_retains_all_features_and_exact_fixed_window(self):
        m={'name':'显式软件输入','module':'price_update','manifest':{'model_dependencies':['price_day']}}
        names=rolling.FEATURES['price_update'];native={'past_names':names[:1],'future_names':names[1:],'past_only':[[1,2,3]],'past_future':[[10+i,11+i,12+i,13+i] for i in range(17)]}
        snapshot={'feature_names':names,'native_input':native,'values':[None]+[13+i for i in range(17)],'history_start':'2025-01-01T00:00:00+00:00','end':'2025-01-01T04:00:00+00:00','baseline_run_id':'explicit-fixed-reference'}
        out=rolling.input_detail(m,snapshot,'2025-01-01T03:00:00+00:00','2025-01-01T03:00:00+00:00',0)
        self.assertEqual(len(out['items']),18);self.assertEqual(out['window']['sample_count'],3)
        self.assertEqual(out['window']['points'][-1]['start'],'2025-01-01T02:00:00+00:00')
        self.assertEqual(out['items'][0]['display_value'],'历史序列')
        self.assertEqual(out['items'][-1]['unit'],'无量纲')
        pv_names=rolling.FEATURES['pv_update']
        pv_snapshot={**snapshot,'feature_names':pv_names,'values':[None]*10,'native_input':{'past_names':pv_names,'future_names':[],'past_only':[[1,2,3] for _ in pv_names],'past_future':[]}}
        pv=rolling.input_detail({'name':'软件输入','module':'pv_update','manifest':{'model_dependencies':['pv_day']}},pv_snapshot,snapshot['start'] if 'start' in snapshot else '2025-01-01T03:00:00+00:00','2025-01-01T03:00:00+00:00')
        self.assertEqual(pv['items'][5]['unit'],'W/m²');self.assertEqual(pv['items'][0]['unit'],'MW')


if __name__=='__main__':unittest.main()
