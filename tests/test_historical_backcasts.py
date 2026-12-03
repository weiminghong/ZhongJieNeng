import unittest
from unittest.mock import patch
from datetime import date,timedelta
import numpy as np
from cecep_console import historical_backcasts as h,task_catalog as tc

class HistoricalBackcastTests(unittest.TestCase):
 def payload(self,task):return dict(policy=dict(features=tc.BASE_FEATURES+(tc.INTRADAY_FEATURES if tc.spec(task)['intraday'] else [])),splits=dict(train=['2024-01-08','2025-08-30'],tune=['2025-09-01','2025-09-29']))
 def rows(self):
  return {(date(2024,1,1)+timedelta(days=d)).isoformat():{s:dict(pv_actual_mw=d*100+s,rt_price=220,da_price=200 if s%4==3 else None) for s in range(96)} for d in range(10)}
 def test_no_history_is_not_replaced_by_calendar_only_guess(self):
  called=[];p=self.payload('pv_day_ahead_reference')
  result=h.calculate(self.rows(),'2024-01-01','pv_day_ahead_reference',p,lambda *args:called.append(True))
  self.assertEqual(called,[]);self.assertEqual(result['status'],'missing_input');self.assertTrue(all(x['predicted'] is None for x in result['points']))
 def test_partial_history_uses_existing_imputer_and_records_missing(self):
  captured=[]
  def predict(p,data):captured.append(data['x']);return np.nan_to_num(data['x'][:,0],nan=33)
  r=h.calculate(self.rows(),'2024-01-03','pv_day_ahead_reference',self.payload('pv_day_ahead_reference'),predict)
  self.assertEqual(r['status'],'computed');self.assertEqual(len(r['points']),96);self.assertGreater(r['inputs']['missing_cells'],0);self.assertTrue(np.isnan(captured[0]).any());self.assertEqual(r['points'][4]['predicted'],4)
 def test_intraday_only_saves_supported_future_point_and_keeps_native_grid(self):
  for task,count,slot in [('pv_intraday_reference',96,48),('intraday_spread_reference',24,51)]:
   r=h.calculate(self.rows(),'2024-01-08',task,self.payload(task),lambda p,d:np.full(len(d['x']),123))
   self.assertEqual(len(r['points']),count);self.assertEqual([p['slot'] for p in r['points'] if p['predicted'] is not None],[slot]);self.assertEqual(r['status'],'partial')
 def test_future_actual_values_cannot_change_backcast_inputs(self):
  rows=self.rows();p=self.payload('pv_day_ahead_reference');a=h.calculate(rows,'2024-01-08','pv_day_ahead_reference',p,lambda p,d:np.nan_to_num(d['x'][:,0]))
  rows['2024-01-08']={s:dict(pv_actual_mw=99999,rt_price=99999,da_price=99999) for s in range(96)}
  b=h.calculate(rows,'2024-01-08','pv_day_ahead_reference',p,lambda p,d:np.nan_to_num(d['x'][:,0]))
  self.assertEqual(a['inputs'],b['inputs']);self.assertEqual([x['predicted'] for x in a['points']],[x['predicted'] for x in b['points']])
 def test_non_finite_output_is_not_archived_as_success(self):
  with self.assertRaises(ValueError):h.calculate(self.rows(),'2024-01-08','pv_day_ahead_reference',self.payload('pv_day_ahead_reference'),lambda p,d:np.full(len(d['x']),np.inf))
 def test_training_tuning_and_gap_are_not_called_independent_evaluation(self):
  p=self.payload('pv_day_ahead_reference')
  for day,name in [('2024-01-01','数据起始期回算'),('2024-03-01','训练样本回算'),('2025-09-10','调参样本回算'),('2025-09-30','时间隔离期回算')]:self.assertEqual(h.classification(day,p),name)
