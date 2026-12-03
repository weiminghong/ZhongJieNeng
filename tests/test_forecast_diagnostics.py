import unittest
from cecep_console.forecast_diagnostics import revision_evaluation,price_comparison,context_diagnostics

class ForecastDiagnosticTests(unittest.TestCase):
 def prices(self):
  return [dict(task_id='rt_price_day_ahead_reference',slot=48+i,prediction=v,point_id='rt'+str(i),logical_cutoff='2025-11-28T09:00:00+08:00') for i,v in enumerate([60,64,66,70])]+[dict(task_id='da_price_reference',slot=51,prediction=25,point_id='da'),dict(task_id='prebid_spread_reference',slot=51,prediction=.2,point_id='spread')]
 def test_new_model_error_does_not_include_continued_baseline(self):
  rows=[dict(prediction=20,actual=10,baseline_prediction=20,revision_status='executed_baseline'),dict(prediction=14,actual=None,baseline_prediction=12,revision_status='revised')]
  e=revision_evaluation(rows);self.assertEqual(e['adopted']['mae'],10);self.assertEqual(e['fresh']['paired'],0);self.assertIsNone(e['fresh']['mae']);self.assertEqual(e['baseline']['paired'],1)
 def test_new_model_and_original_baseline_use_common_actual_samples(self):
  e=revision_evaluation([dict(prediction=12,reference_value=13,baseline_prediction=15,actual=10,revision_status='revised'),dict(prediction=0,actual=0,baseline_prediction=3,revision_status='revised'),dict(prediction=999,actual=None,baseline_prediction=0,revision_status='unsupported_baseline')])
  self.assertEqual(e['fresh']['paired'],2);self.assertEqual(e['fresh']['mae'],1);self.assertEqual(e['fresh']['baseline_mae'],4);self.assertEqual(e['fresh']['reference_mae'],1.5);self.assertIsNone(e['baseline']['mae'])
 def test_legacy_unclassified_points_do_not_become_fake_zero_revision_error(self):
  e=revision_evaluation([dict(prediction=20,actual=10)])
  self.assertEqual(e['unclassified'],1);self.assertEqual(e['adopted']['mae'],10);self.assertIsNone(e['fresh']['mae']);self.assertEqual(e['baseline']['points'],0)
 def test_comparison_is_complete_hour_mean_minus_da_not_single_quarter(self):
  c=price_comparison(self.prices());r=c['rows'][0];self.assertEqual(r['rt_mean'],65);self.assertEqual(r['derived'],40);self.assertAlmostEqual(r['gap'],39.8);self.assertEqual(c['disagreement_hours'],1)
 def test_missing_or_duplicate_quarter_cannot_be_replaced_by_zero(self):
  for points in [self.prices()[1:],self.prices()+[self.prices()[0]]]:
   c=price_comparison(points);self.assertEqual(c['complete_hours'],0);self.assertIsNone(c['rows'][0]['gap'])
 def test_future_forecasts_are_not_used_and_timezone_is_respected(self):
  p=self.prices();p[0]['logical_cutoff']='2025-11-28T01:00Z';self.assertEqual(price_comparison(p,'2025-11-28T09:00:00+08:00')['complete_hours'],1)
  p[0]['logical_cutoff']='2025-11-29T13:00:00+08:00';self.assertEqual(price_comparison(p,'2025-11-29T12:00:00+08:00')['complete_hours'],0)
 def test_manual_reference_has_separate_report_and_keeps_model_original(self):
  p=self.prices();p[-1]['reference_value']=40
  self.assertEqual(price_comparison(p)['disagreement_hours'],1);self.assertEqual(price_comparison(p,adopted=True)['disagreement_hours'],0);self.assertEqual(p[-1]['prediction'],.2)
 def test_rounding_warning_is_display_precision_not_a_business_threshold(self):
  p=self.prices()
  for x in p[:4]:x['prediction']=25.005
  p[4]['prediction']=0;p[-1]['prediction']=25.004
  c=price_comparison(p);self.assertTrue(c['rows'][0]['disagrees'])
 def test_saved_context_has_both_diagnostics_without_changing_forecast_values(self):
  p=self.prices();result=dict(cutoff_at='2025-11-29T12:00:00+08:00',tasks=[dict(id='rt_price_day_ahead_reference',points=p[:4]),dict(id='da_price_reference',points=[p[4]]),dict(id='prebid_spread_reference',points=[p[5]]),dict(id='pv_intraday_reference',revision={'revised_points':1},points=[dict(prediction=7,actual=None,baseline_prediction=5,revision_status='revised')])]);context_diagnostics(result)
  self.assertEqual(result['tasks'][-1]['points'][0]['prediction'],7);self.assertIsNone(result['tasks'][-1]['evaluation']['fresh']['mae']);self.assertEqual(result['price_comparison']['complete_hours'],1)
