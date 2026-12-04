"""Pure risk contracts use declared fixtures, never claim real model execution."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from cecep_console.energy_contracts import digest
from cecep_console.energy_simulation_risk import report,facts


def fixture():
    points=[]
    for hour in (6,7,8):
        start=f'2025-12-31T{hour:02d}:00:00+00:00';end=f'2025-12-31T{hour+1:02d}:00:00+00:00'
        points.append({'start':start,'end':end,'actual_visible':True,
            'values':{'dam_lmp':30,'rt_lmp':99999,'solar_actual_mw':99999},
            'observation_values':{'dam_lmp':30,'rt_lmp':None,'solar_actual_mw':None},
            'field_availability':{'dam_lmp':{'available':True},'rt_lmp':{'available':False},'solar_actual_mw':{'available':False}},
            'predictions':{'pv_day':{'value':100,'raw':100,'baseline':None,'correction':None},'pv_update':{'value':90,'raw':-10,'baseline':100,'correction':-10},'price_day':{'value':20,'raw':20,'baseline':None,'correction':None},'price_update':{'value':25,'raw':5,'baseline':20,'correction':5}}})
    return {'source_id':'explicit-software-fixture','day':'2025-12-31','cutoff':'2025-12-31T06:00:00+00:00','context_key':'fixture-range',
            'simulation':{'id':'fixture-round','round':1,'revision':1,'business_time':'2025-12-31T06:00:00+00:00','phase':'intraday','historical_outputs_used':False,'model_results':{m:{'state':'succeeded','run_id':'fixture-'+m} for m in ('pv_day','pv_update','price_day','price_update')}},'points':points}


class SimulationRiskTests(unittest.TestCase):
    def test_no_original_curve_or_database_fallback_and_input_not_mutated(self):
        ctx=fixture();before=deepcopy(ctx)
        with patch('cecep_console.energy_views.context',side_effect=AssertionError('risk must not query archive')):
            result=report(ctx,'intraday')
        self.assertEqual(ctx,before);self.assertEqual(result['automatic_actions'],[])
        self.assertNotIn('99999',json.dumps(result));self.assertTrue(result['requires_review'])

    def test_unfinished_models_are_missing_not_low_risk(self):
        ctx=fixture()
        for p in ctx['points']:p['predictions']={m:None for m in p['predictions']}
        ctx['simulation']['model_results']={m:{'state':'blocked'} for m in ctx['simulation']['model_results']}
        r=report(ctx,'intraday')
        self.assertEqual(r['metrics']['numeric_state'],'incomplete');self.assertTrue(r['requires_review'])
        self.assertEqual(len([g for g in r['groups'] if g['rule'].startswith('missing_model_')]),4)
        self.assertEqual(len([w for w in r['warnings'] if w['rule'].startswith('missing_model_')]),12)
        self.assertIsNone(r['metrics']['probability']);self.assertFalse(r['metrics']['capacity_limit_applied'])

    def test_exact_clock_interval_is_a_future_prediction_target(self):
        r=report(fixture(),'intraday')
        self.assertEqual(r['evaluated_points'],3)
        self.assertTrue(any(w['start']=='2025-12-31T06:00:00+00:00' and w['rule']=='lower_power_higher_price' for w in r['warnings']))

    def test_known_clearing_anchor_and_original_model_reference_are_separate(self):
        r=report(fixture(),'intraday');p=r['metrics']['current_points'][0]
        self.assertEqual(p['original_model_rt'],25);self.assertEqual(p['business_rt'],35);self.assertEqual(p['price'],35)
        self.assertEqual(p['price_anchor']['qualification'],'simulation_disclosure')
        self.assertTrue(any(w['rule']=='price_reference_gap' for w in r['warnings']))

    def test_hidden_clearing_value_cannot_be_used_via_actual_visible(self):
        ctx=fixture()
        for p in ctx['points']:
            p['field_availability']['dam_lmp']['available']=False;p['values']['dam_lmp']=-99999;p['observation_values']['dam_lmp']=-99999
        r=report(ctx,'intraday');p=r['metrics']['current_points'][0]
        self.assertEqual(p['price_anchor']['kind'],'day_ahead_model');self.assertIsNone(p['business_rt']);self.assertEqual(p['price'],25)
        self.assertNotIn('-99999',json.dumps(r));self.assertTrue(any(w['rule']=='clearing_anchor_missing' for w in r['warnings']))

    def test_revealed_clearing_can_be_known_before_target_hour_ends(self):
        ctx=fixture()
        for p in ctx['points']:p['observation_values']['dam_lmp']=None
        r=report(ctx,'intraday')
        self.assertEqual(r['metrics']['current_points'][2]['price_anchor']['value'],30)

    def test_noncontiguous_same_conditions_are_grouped_without_filling_gaps(self):
        ctx=fixture();ctx['points'][1]['predictions']['price_day']['value']=10
        ctx['points'][0]['predictions']['price_day']['value']=-1;ctx['points'][2]['predictions']['price_day']['value']=-1
        r=report(ctx,'day_ahead');g=next(g for g in r['groups'] if g['rule']=='negative_price')
        self.assertEqual(g['affected_points'],2);self.assertEqual(len(g['ranges']),2);self.assertEqual(len(g['keys']),2)
        self.assertNotIn(ctx['points'][1]['start'],g['starts'])

    def test_zero_is_not_negative_and_missing_is_not_zero(self):
        ctx=fixture()
        ctx['points'][0]['predictions']['price_day']['value']=0
        ctx['points'][1]['predictions']['price_day']=None
        ctx['points'][2]['predictions']['price_day']['value']=-1
        r=report(ctx,'day_ahead')
        negative=[w['start'] for w in r['warnings'] if w['rule']=='negative_price']
        self.assertEqual(negative,[ctx['points'][2]['start']]);self.assertIsNone(r['metrics']['current_points'][1]['price'])

    def test_manual_values_recompute_without_changing_model_and_mark_analysis_stale(self):
        ctx=fixture();old=report(ctx,'intraday');adopted=deepcopy(old['metrics']['current_points'])
        adopted[0]['pv']=85;adopted[0]['manual']={'pv':{'value':85,'original':90,'delta':-5,'reason':'显式软件采用修改'}}
        r=report(ctx,'intraday',old,adopted)
        self.assertEqual(r['reference_digest'],digest(adopted));self.assertFalse(r['analysis_current'])
        self.assertEqual(r['metrics']['current_points'][0]['model_pv'],90);self.assertEqual(ctx['points'][0]['predictions']['pv_update']['value'],90)
        self.assertTrue(any(w['rule']=='adopted_value_changed' for w in r['warnings']))
        ctx['analysis_reference_digest']=digest(adopted)
        self.assertTrue(report(ctx,'intraday',r,adopted)['analysis_current'])

    def test_resolution_requires_changed_condition_in_same_round(self):
        ctx=fixture()
        for p in ctx['points']:p['predictions']['price_day']['value']=-1
        prior=report(ctx,'day_ahead')
        for p in ctx['points']:p['predictions']['price_day']['value']=1
        ctx['simulation']['revision']=2
        current=report(ctx,'day_ahead',prior)
        self.assertTrue(any(w['rule']=='negative_price' for w in current['resolved']))
        self.assertFalse(any(w['rule']=='negative_price' for w in current['warnings']))

    def test_missing_new_evidence_does_not_resolve_prior_warning(self):
        ctx=fixture()
        for p in ctx['points']:p['predictions']['price_day']['value']=-1
        prior=report(ctx,'day_ahead')
        for p in ctx['points']:p['predictions']['price_day']=None
        current=report(ctx,'day_ahead',prior)
        self.assertFalse(any(w['rule']=='negative_price' for w in current['resolved']))
        self.assertTrue(any(w['rule']=='negative_price' and w['evidence_current'] is False for w in current['warnings']))

    def test_clock_advance_does_not_resolve_past_condition(self):
        ctx=fixture();prior=report(ctx,'intraday')
        ctx['simulation']['business_time']='2025-12-31T07:00:00+00:00';ctx['cutoff']=ctx['simulation']['business_time']
        current=report(ctx,'intraday',prior)
        first=ctx['points'][0]['start']
        self.assertFalse(any(w['start']==first for w in current['resolved']))
        self.assertTrue(any(w['start']==first and w['temporal']=='past_unresolved' for w in current['warnings']))
        ctx['simulation']['business_time']='2025-12-31T08:00:00+00:00'
        later=report(ctx,'intraday',current)
        carried=next(w for w in later['warnings'] if w['start']==first and w['rule']=='price_reference_gap')
        self.assertEqual(carried['text'].count('不按时间推进自动解除'),1)
        self.assertEqual(carried['evaluated_at'],'2025-12-31T06:00:00+00:00')

    def test_different_round_or_historical_outputs_are_not_reused(self):
        ctx=fixture();prior=report(ctx,'intraday')
        ctx['simulation']['round']=2;r=report(ctx,'intraday',prior)
        self.assertFalse(r['metrics']['previous_comparable']);self.assertEqual(r['resolved'],[])
        ctx['simulation']['historical_outputs_used']=True
        r=report(ctx,'intraday')
        self.assertTrue(any(w['rule']=='round_not_qualified' for w in r['warnings']));self.assertTrue(all(p['model_pv'] is None for p in r['metrics']['current_points']))
        self.assertTrue(all(p['price_anchor']['value'] is None for p in r['metrics']['current_points']))

    def test_native_interval_is_not_a_history_band_or_probability(self):
        ctx=fixture()
        for p in ctx['points']:p['predictions']['price_update']['interval']={'target':'raw','lower':-2,'upper':3}
        r=report(ctx,'intraday');self.assertTrue(any(w['rule']=='native_spread_crosses_zero' for w in r['warnings']))
        self.assertTrue(all(i['confidence'] is None for i in r['metrics']['native_intervals']))
        self.assertIsNone(r['metrics']['history_reference'])
        for p in ctx['points']:p['predictions']['price_update']['interval']={'target':'raw','lower':4,'upper':3}
        now=report(ctx,'intraday',r)
        self.assertTrue(any(w['rule']=='native_interval_invalid' for w in now['warnings']))
        self.assertFalse(any(w['rule']=='native_spread_crosses_zero' for w in now['resolved']))

    def test_day_ahead_does_not_take_intraday_spread_as_pre_declaration_output(self):
        r=report(fixture(),'day_ahead')
        self.assertTrue(any(w['rule']=='pre_declaration_spread_missing' for w in r['warnings']))
        self.assertTrue(all(p['spread'] is None for p in r['metrics']['current_points']))
        self.assertEqual(r['metrics']['current_points'][0]['price'],20)

    def test_baseline_and_addback_inconsistency_is_a_specific_missing_check(self):
        ctx=fixture();ctx['points'][0]['predictions']['pv_update']['baseline']=80
        ctx['points'][1]['predictions']['price_update']['value']=999
        r=report(ctx,'intraday')
        self.assertTrue(any(w['rule']=='baseline_version_mismatch_pv_update' for w in r['warnings']))
        self.assertTrue(any(w['rule']=='addback_mismatch_price_update' for w in r['warnings']))

    def test_invalid_or_missing_optional_history_does_not_erase_current_checks(self):
        ctx=fixture();ctx['history_risk_reference']={'source_id':ctx['source_id'],'end':'bad-time','fixed_model_versions':True}
        r=report(ctx,'intraday');self.assertIsNone(r['metrics']['history_reference']);self.assertTrue(r['warnings'])
        ctx['history_risk_reference']={'source_id':ctx['source_id'],'end':'2026-01-01T00:00:00Z','fixed_model_versions':True}
        self.assertIsNone(report(ctx,'intraday')['metrics']['history_reference'])

    def test_all_raw_conditions_remain_in_evidence_and_no_external_action(self):
        r=report(fixture(),'intraday');proof=facts(r)
        self.assertEqual(len(proof),len(r['warnings']));self.assertTrue(all(x['simulation_scope']['round']==1 for x in proof))
        self.assertEqual(r['automatic_actions'],[]);self.assertTrue(all(w['requires_human'] for w in r['warnings']))
        self.assertTrue(all(w['key'] in {k for g in r['groups'] for k in g['keys']} for w in r['warnings']))

    def test_input_checks_are_separate_complete_and_not_exposed_as_code_names(self):
        ctx=fixture();module=ctx['simulation']['model_results']['pv_update']
        module.update(state='blocked',input_issue_count=3,input_issues=[{'name':'solar_actual_lag_1h','feature':'solar_actual_lag_1h','target_start':ctx['points'][0]['start'],'reason':'来源尚未揭示','blocking':True,'future_information_withheld':True},{'name':'气象输入','feature':'weather_fixture','target_start':ctx['points'][0]['start'],'reason':'历史窗口样本不足','blocking':True}])
        r=report(ctx,'intraday')
        details=[w for w in r['warnings'] if w['rule'].startswith('input_') and w.get('input_issue')]
        self.assertEqual(len(details),2);self.assertEqual(len({w['key'] for w in details}),2)
        self.assertTrue(any(w['rule']=='input_details_partial' for w in r['warnings']))
        self.assertTrue(all('solar_actual_lag_1h' not in w['text'] for w in details))
        self.assertEqual(sum('input_issue' in f for f in facts(r)),2)
        module.update(state='succeeded',input_issues=[]);next_report=report(ctx,'intraday',r)
        self.assertFalse(any(w['rule'].startswith('input_') for w in next_report['resolved']))
        module['input_issue_count']=0
        for m in ctx['simulation']['model_results'].values():m.setdefault('input_issue_count',0);m.setdefault('input_issues',[])
        fixed=report(ctx,'intraday',next_report)
        self.assertTrue(any(w['rule']=='input_unrevealed' for w in fixed['resolved']))


if __name__=='__main__':unittest.main()
