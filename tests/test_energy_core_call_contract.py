"""Regression for the actual model-route substitution, not a page assertion."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from tests import test_energy_simulation as fixtures
from cecep_console import energy_core_call_contract as contracts
from cecep_console import energy_simulation as simulation
from cecep_console.energy_model_services import _artifact
from cecep_console.energy_simulation_plan import make_plan_input
from cecep_console.energy_store import opened, encoded, ident


class CoreCallContractTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.LastDaySimulationTests(methodName='runTest');self.f.setUp()

    def tearDown(self):self.f.tearDown()

    def add_research_models(self):
        with opened(self.f.f.db,write=True) as c:
            for row in list(c.execute('SELECT * FROM energy_model')):
                model=dict(row);manifest=json.loads(model['manifest'])
                manifest.update(original_sequence_protocol=contracts.HISTORY_VARIANT,
                                feature_names=['historical_target','baseline_reference','forecast_lead'],
                                native_artifact={'framework':'original_timesfm3'})
                model.update(id=ident('model'),status='callable_verified',manifest=encoded(manifest))
                c.execute('INSERT INTO energy_model VALUES('+','.join('?' for _ in model)+')',list(model.values()))

    def test_all_four_task_targets_and_external_features_are_distinct(self):
        for module,count in (('pv_day',10),('pv_update',10),('price_day',18),('price_update',18)):
            issue=contracts.route_issue({'module':module,'manifest':{'original_sequence_protocol':contracts.HISTORY_VARIANT}})
            self.assertEqual(issue['expected_selected_features'],count)
        self.assertIn('残差',contracts.ORIGINAL_TASKS['pv_update'][2])
        self.assertIn('风电',contracts.ORIGINAL_TASKS['price_day'][3])

    def test_verified_weight_is_not_permission_to_drop_covariates(self):
        model={'module':'price_day','status':'callable_verified','manifest':{'original_sequence_protocol':contracts.HISTORY_VARIANT}}
        result=_artifact(None,None,model)
        self.assertFalse(result['ready']);self.assertFalse(result['weights_missing_asserted'])
        self.assertEqual(result['checks'][0]['state'],'blocked')

    def test_actual_scheduler_never_calls_withdrawn_variant_even_if_artifact_gate_is_mocked_ready(self):
        self.add_research_models();result=self.f.begin()
        calls=self.f.execute(result['job_id'],caller=lambda model,root,matrix:[10.]*len(matrix))
        self.assertEqual(calls,0)
        with opened(self.f.f.db) as c:
            state=simulation.get_state(c,result['session_id'])
            self.assertEqual(state['state'],'blocked');self.assertEqual(state['successful_model_calls'],0)
            self.assertFalse(state['prediction_complete'])
            self.assertTrue(all(state['modules'][m]['execution_contract']['code']=='original_core_contract_mismatch' for m in ('pv_day','price_day')))
            ctx=simulation.current_context(c,result['session_id'])
        self.assertFalse(ctx['execution_contract']['qualified'])
        self.assertEqual(sum(x['count'] for x in ctx['coverage']),0)
        with self.assertRaisesRegex(ValueError,'原四任务合同'):make_plan_input(ctx,'day_ahead')

    def test_context_projection_is_idempotent_and_does_not_rewrite_research_records(self):
        self.add_research_models();result=self.f.begin()
        with opened(self.f.f.db) as c:
            session=simulation.get_session(c,result['session_id'])
            before=[tuple(r) for r in c.execute('SELECT * FROM energy_prediction ORDER BY rowid')]
            ctx={'context_key':'explicit-fixture','simulation':{},'display_reference':{'name':'old reference'},
                 'coverage':[{'key':m,'count':24,'run_id':'fixture-saved-run'} for m in contracts.ORIGINAL_TASKS],
                 'points':[{'predictions':{m:{'value':3.} for m in contracts.ORIGINAL_TASKS},'reference_predictions':{'pv_day':3.}}]}
            once=contracts.qualify_context(c,session,ctx);saved=deepcopy(once)
            contracts.qualify_context(c,session,ctx)
            self.assertEqual(ctx,saved)
            self.assertEqual(before,[tuple(r) for r in c.execute('SELECT * FROM energy_prediction ORDER BY rowid')])
        self.assertTrue(all(x['excluded_research_points']==24 for x in ctx['coverage']))
        self.assertTrue(all(x is None for x in ctx['points'][0]['predictions'].values()))
        self.assertNotIn('display_reference',ctx)

    def test_unrelated_registered_model_is_not_renamed_as_the_original_shared_model(self):
        self.assertIsNone(contracts.route_issue({'module':'pv_day','manifest':{'native_artifact':{'framework':'xgboost'}}}))


if __name__=='__main__':unittest.main()
