"""Pure arithmetic and scope tests; explicit fixtures are not model execution."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
import unittest

from cecep_console.energy_simulation_plan import make_plan_input


def context():
    points=[]
    for hour in (5,6,7,8):
        start=datetime.fromisoformat('2025-12-31T00:00:00+00:00')+timedelta(hours=hour)
        points.append({'start':start.isoformat(),'end':(start+timedelta(hours=1)).isoformat(),
            'values':{'dam_lmp':55,'rt_lmp':987654321,'solar_actual_mw':987654321},'observation_values':{'dam_lmp':55,'rt_lmp':None,'solar_actual_mw':None},
            'field_availability':{'dam_lmp':{'available':True,'simulated_available_at':'2025-12-30T18:00:00+00:00','original_issued_at':None,'original_available_at':None}},
            'predictions':{'pv_day':{'value':100,'raw':100,'baseline':None,'correction':None},'pv_update':{'value':88,'raw':-12,'baseline':100,'correction':-12},
                           'price_day':{'value':60,'raw':60,'baseline':None,'correction':None},'price_update':{'value':40,'raw':-20,'baseline':60,'correction':-20}}})
    return {'source_id':'explicit-software-source','source_name':'显式软件算例，不是真实模型推理','day':'2025-12-31','cutoff':'2025-12-31T06:00:00+00:00','context_key':'explicit-software-context','mode':'reconstruction',
            'simulation':{'id':'explicit-software-session','round':1,'revision':2,'phase':'intraday','business_time':'2025-12-31T06:00:00+00:00','historical_outputs_used':False},
            'coverage':[{'key':m,'run_id':'explicit-software-run-'+m,'origin':'inference'} for m in ('pv_day','pv_update','price_day','price_update')],
            'points':points,'publication_status':'显式软件揭示协议，不代表真实发布时间'}


class SimulationPlanTests(unittest.TestCase):
    def test_automatic_update_and_cleared_anchor_do_not_create_human_changes(self):
        ctx=context();before=deepcopy(ctx);result=make_plan_input(ctx,'intraday');p=result['points'][0]
        self.assertEqual(p['start'][11:16],'07:00');self.assertTrue(all(row['start']>ctx['cutoff'] for row in result['points']));self.assertEqual(p['baseline_pv'],100);self.assertEqual(p['pv_correction'],-12);self.assertEqual(p['updated_pv'],88);self.assertEqual(p['pv'],88)
        self.assertEqual(p['baseline_price'],60);self.assertEqual(p['spread'],-20);self.assertEqual(p['updated_price'],40);self.assertEqual(p['model_price'],40)
        self.assertEqual(p['price'],35);self.assertEqual(p['price_anchor']['automatic_delta'],-5);self.assertEqual(p['manual'],{});self.assertFalse(p['price_anchor']['is_manual'])
        self.assertEqual(result['scope']['coverage_start'],'2025-12-31T07:00:00+00:00');self.assertEqual(result['adoption_state'],'draft');self.assertEqual(result['analysis_state'],'pending');self.assertTrue(result['risk_recalculation_required']);self.assertEqual(ctx,before)
        self.assertEqual(result['basis']['decision_variables'][0]['unit'],'MW');self.assertTrue(result['basis']['next_actions']);self.assertEqual(p['business_reference']['automatic_price_delta'],-5)

    def test_hidden_actuals_and_unreleased_clearing_never_enter_plan(self):
        ctx=context()
        for p in ctx['points']:p['field_availability']['dam_lmp']['available']=False
        result=make_plan_input(ctx,'intraday');self.assertNotIn('987654321',json.dumps(result));self.assertEqual(result['points'][0]['price'],40);self.assertEqual(result['business_price_count'],0)
        self.assertEqual(result['points'][0]['price_anchor']['kind'],'model_day_ahead_provisional');self.assertEqual(len([g for g in result['missing'] if g['key']=='clearing-anchor']),1)

    def test_released_flag_with_future_release_or_source_issue_is_not_known(self):
        for key in ('simulated_available_at','original_issued_at'):
            ctx=context()
            for p in ctx['points']:p['field_availability']['dam_lmp'][key]='2026-01-01T00:00:00+00:00'
            result=make_plan_input(ctx,'intraday');self.assertEqual(result['points'][0]['price'],40);self.assertEqual(result['business_price_count'],0)

    def test_zero_and_negative_prices_are_preserved_and_pv_clip_is_declared(self):
        ctx=context()
        for p in ctx['points']:
            p['predictions']['pv_day'].update(value=0,raw=0);p['predictions']['pv_update'].update(value=0,baseline=0,raw=-12,correction=-12)
            p['predictions']['price_day'].update(value=0,raw=0);p['predictions']['price_update'].update(value=0,baseline=0,raw=0,correction=0);p['observation_values']['dam_lmp']=-5
        p=make_plan_input(ctx,'intraday')['points'][0];self.assertEqual(p['pv'],0);self.assertEqual(p['spread'],0);self.assertEqual(p['model_price'],0);self.assertEqual(p['price'],-5)

    def test_partial_supported_window_retains_baseline_without_inventing_updates(self):
        ctx=context()
        for p in ctx['points'][3:]:p['predictions']['pv_update']=None;p['predictions']['price_update']=None
        result=make_plan_input(ctx,'intraday');self.assertEqual([p['pv'] for p in result['points']],[88,100]);self.assertEqual([p['price'] for p in result['points']],[35,60]);self.assertIsNone(result['points'][1]['spread'])
        coverage={c['key']:c for c in result['coverage']};self.assertEqual(coverage['pv_update']['count'],1);self.assertEqual(coverage['pv_update']['state'],'partial');self.assertEqual(result['points'][1]['price_anchor']['kind'],'retained_day_ahead')

    def test_day_ahead_does_not_borrow_intraday_spread_as_pre_declaration(self):
        ctx=context();ctx['cutoff']='2025-12-30T12:00:00+00:00';ctx['simulation'].update(phase='day_ahead',business_time=ctx['cutoff'])
        result=make_plan_input(ctx,'day_ahead');p=result['points'][0];self.assertEqual(p['pv'],100);self.assertEqual(p['price'],60);self.assertIsNone(p['spread']);self.assertIsNone(p['updated_price'])
        self.assertTrue(any(g['key']=='pre-declaration-spread' for g in result['missing']))

    def test_explicit_qualified_pre_declaration_is_separate_from_day_ahead_price(self):
        ctx=context();ctx['cutoff']='2025-12-30T12:00:00+00:00';ctx['simulation'].update(phase='day_ahead',business_time=ctx['cutoff'])
        ctx['coverage'][-1].update(stage='pre_declaration',pre_declaration_qualified=True,input_qualified=True)
        result=make_plan_input(ctx,'day_ahead');p=result['points'][0];self.assertEqual(p['spread'],-20);self.assertEqual(p['spread_stage'],'pre_declaration');self.assertEqual(p['pre_declaration_price_reference'],40);self.assertEqual(p['model_price'],60);self.assertEqual(p['price'],60)
        self.assertFalse(any(g['key']=='pre-declaration-spread' for g in result['missing']))

    def test_baseline_mismatch_and_bad_sum_are_not_silently_repaired(self):
        ctx=context()
        for p in ctx['points']:p['predictions']['pv_update']['value']=89;p['predictions']['price_update']['baseline']=61
        result=make_plan_input(ctx,'intraday');p=result['points'][0];self.assertEqual(p['pv'],100);self.assertIsNone(p['updated_pv']);self.assertEqual(p['price'],60);self.assertIsNone(p['spread'])
        self.assertEqual(len([g for g in result['missing'] if g['key'].startswith('coherence-')]),2)

    def test_partial_modules_remain_a_real_draft_with_explicit_price_gap(self):
        ctx=context();ctx['coverage'][2]['run_id']=None;ctx['coverage'][3]['run_id']=None
        for p in ctx['points']:p['predictions']['price_day']=None;p['predictions']['price_update']=None
        result=make_plan_input(ctx,'intraday');self.assertTrue(all(p['pv'] is not None and p['price'] is None for p in result['points']));self.assertGreater(result['valid_point_count'],0);self.assertTrue(any(g['module']=='price_day' for g in result['missing']))

    def test_historical_or_unbound_values_cannot_form_an_empty_new_plan(self):
        ctx=context();ctx['simulation']['historical_outputs_used']=True
        with self.assertRaisesRegex(ValueError,'原D日'):make_plan_input(ctx,'intraday')
        ctx=context()
        for c in ctx['coverage']:c['run_id']=None
        with self.assertRaisesRegex(ValueError,'尚无可采用'):make_plan_input(ctx,'intraday')
        ctx=context()
        for c in ctx['coverage']:c['origin']='recorded'
        with self.assertRaisesRegex(ValueError,'尚无可采用'):make_plan_input(ctx,'intraday')

    def test_nonfinite_module_is_missing_not_zero_and_other_module_survives(self):
        ctx=context()
        for p in ctx['points']:p['predictions']['pv_day']['value']=float('nan')
        result=make_plan_input(ctx,'intraday');self.assertTrue(all(p['pv'] is None and p['price'] is not None for p in result['points']));self.assertNotIn('NaN',json.dumps(result))

    def test_counterfactual_is_explicit_and_not_a_past_executable_adoption(self):
        ctx=context();ctx['cutoff']='2026-01-01T00:00:00+00:00';ctx['simulation']['business_time']=ctx['cutoff']
        with self.assertRaisesRegex(ValueError,'反事实'):make_plan_input(ctx,'intraday')
        result=make_plan_input(ctx,'counterfactual');self.assertEqual(len(result['points']),4);self.assertEqual(result['scope']['intent'],'retrospective');self.assertTrue(all(not p['editable'] for p in result['points']))

    def test_context_time_duplicate_target_and_foreign_run_are_checked(self):
        ctx=context();ctx['simulation']['business_time']='2025-12-31T07:00:00+00:00'
        with self.assertRaisesRegex(ValueError,'迟到'):make_plan_input(ctx,'intraday')
        ctx=context();ctx['points'].append(deepcopy(ctx['points'][0]))
        with self.assertRaisesRegex(ValueError,'不重复'):make_plan_input(ctx,'intraday')
        ctx=context()
        for p in ctx['points']:p['predictions']['pv_update']['run_id']='foreign-round'
        result=make_plan_input(ctx,'intraday');self.assertTrue(all(p['updated_pv'] is None for p in result['points']))


if __name__=='__main__':unittest.main()
