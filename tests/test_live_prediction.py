"""Wall-clock cadence, real call boundaries and future masking in isolated copies."""
from pathlib import Path
from unittest.mock import patch
import json,time,unittest
from tests import test_scoped_workflow as fixtures
from cecep_console import live_prediction as live,foundation_prediction as prediction

class LivePredictionTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ScopedWorkflowTests();self.f.setUp();self.addCleanup(self.f.tearDown)
  self.path=Path(self.f.tmp.name)/'live/stream.sqlite3'
  self.env=patch.dict('os.environ',CECEP_LIVE_PREDICTION_DB=str(self.path));self.env.start();self.addCleanup(self.env.stop)
  live.initialize(self.f.db,'2025-11-29T12:00:00+08:00','2025-11-30')
  self.c=live.open_db();self.addCleanup(self.c.close);self.wall=time.time()
 def drive(self,wall):live.drive(self.c,wall,self.f.model,self.f.predict)
 def test_six_tasks_every_900_seconds_preserve_issued_history(self):
  self.drive(self.wall);self.assertEqual(self.f.calls,6)
  self.assertEqual(self.c.execute('SELECT count(*) FROM live_result').fetchone()[0],6)
  self.drive(self.wall+899);self.assertEqual(self.f.calls,6)
  before=[tuple(r) for r in self.c.execute('SELECT * FROM live_result')]
  issued=json.loads(self.c.execute("SELECT points_json FROM live_result WHERE task_id='intraday_spread_reference'").fetchone()[0])
  self.drive(self.wall+900)
  self.assertEqual(self.f.calls,11)
  self.assertEqual(before,[tuple(r) for r in self.c.execute('SELECT * FROM live_result LIMIT 6')])
  self.assertEqual(self.c.execute('SELECT simulated_at FROM live_tick ORDER BY ordinal DESC LIMIT 1').fetchone()[0],'2025-11-29T12:15:00+08:00')
  result=live.context();self.assertEqual(sum(t['called'] for t in result['tasks']),5)
  hourly=next(t for t in result['tasks'] if t['key']=='intraday_spread_reference')
  old=next(p for p in issued if p['slot']==51);kept=next(p for p in hourly['points'] if p['slot']==51)
  self.assertEqual(old['prediction'],kept['prediction']);self.assertEqual(kept['origin'],'issued_prediction')
  for task in result['tasks']:
   self.assertEqual(len(task['points']),24 if task['hourly'] else 96)
   self.assertTrue(all(p['actual'] is None for p in task['points'] if p['end']>result['observed_until']))
  self.assertEqual(self.c.execute('PRAGMA foreign_key_check').fetchall(),[])
 def test_restart_no_early_tick_historical_predictions_stable(self):
  self.drive(self.wall);old_id=self.c.execute('SELECT id FROM live_tick').fetchone()[0]
  old=live.context(selected_tick=old_id);self.drive(self.wall+900)
  newer=live.context(selected_tick=old_id)
  self.assertEqual([(p['slot'],p['prediction'],p['origin']) for p in old['tasks'][0]['points']],[(p['slot'],p['prediction'],p['origin']) for p in newer['tasks'][0]['points']])
  self.assertEqual(len(live.context()['history']),2)
  self.assertEqual(self.f.c.execute('SELECT count(*) FROM forecast_run').fetchone()[0],0)
 def test_future_values_cannot_enter_current_matrix(self):
  self.drive(self.wall)
  sid=live._scope(self.c,'batch','2025-11-29','2025-11-29T12:00:00+08:00')
  base=self.c.execute("SELECT run_id FROM live_baseline WHERE task_id='pv_day_ahead_reference'").fetchone()[0]
  before=prediction.prepare(self.c,sid,'pv_intraday_reference',self.f.models['pv_intraday_reference'],base)['snapshot']
  with self.c:self.c.execute("UPDATE plant_market SET pv_actual=999999,rt_price=999999 WHERE interval_id IN (SELECT id FROM standard_interval WHERE trading_date='2025-11-29' AND end_at>'2025-11-29T11:00:00+08:00')")
  after=prediction.prepare(self.c,sid,'pv_intraday_reference',self.f.models['pv_intraday_reference'],base)['snapshot']
  self.assertEqual(before,after)
  self.assertEqual(self.f.c.execute("SELECT max(pv_actual) FROM plant_market").fetchone()[0],2995)
 def test_outside_source_range_rejected(self):
  other=self.path.parent/'wrong.sqlite3'
  with patch.dict('os.environ',CECEP_LIVE_PREDICTION_DB=str(other)):
   with self.assertRaisesRegex(ValueError,'超出已有数据'):live.initialize(self.f.db,'2026-01-01T12:00:00+08:00','2026-01-14')
  self.assertFalse(other.exists())
 def test_day_rollover_has_own_baselines(self):
  self.drive(self.wall)
  with self.c:self.c.execute("INSERT INTO live_tick VALUES('end-day',2,'2025-11-29T23:45:00+08:00','2025-11-29',?,?)",(self.wall+900,live.e.now()))
  live.event(self.c,'end-day','succeeded','tick','isolated boundary')
  self.drive(self.wall+1800)
  latest=self.c.execute('SELECT * FROM live_tick ORDER BY ordinal DESC LIMIT 1').fetchone()
  self.assertEqual(latest['simulated_at'],'2025-11-30T00:00:00+08:00')
  self.assertEqual(self.c.execute('SELECT count(*) FROM live_baseline').fetchone()[0],8)
  self.assertEqual(self.c.execute('SELECT count(*) FROM live_result WHERE tick_id=?',(latest['id'],)).fetchone()[0],6)
 def test_pause_resume_is_idempotent(self):
  self.drive(self.wall);live.control('pause','暂停','isolated-user');self.drive(self.wall+1800)
  self.assertEqual(self.f.calls,6)
  live.control('resume','继续','isolated-user');n=self.c.execute('SELECT count(*) FROM live_control').fetchone()[0]
  live.control('resume','继续','isolated-user')
  self.assertEqual(n,self.c.execute('SELECT count(*) FROM live_control').fetchone()[0])
  self.assertEqual(live.state(self.c)['actor'],'isolated-user')
 def test_source_end_does_not_fabricate_new_day(self):
  self.drive(self.wall)
  with self.c:self.c.execute("INSERT INTO live_tick VALUES('end-period',2,'2025-11-30T23:45:00+08:00','2025-11-30',?,?)",(self.wall+900,live.e.now()))
  live.event(self.c,'end-period','succeeded','tick','isolated end')
  for i in range(2,8):self.drive(self.wall+i*900)
  self.assertEqual(live.state(self.c)['state'],'finished');self.assertEqual(self.f.calls,6)
  self.assertEqual(live.context()['observed_until'],'2025-12-01T00:00:00+08:00')
 def test_model_failure_is_visible_no_advance(self):
  def fail(*args):raise ValueError('isolated failure')
  live.drive(self.c,self.wall,self.f.model,fail)
  result=live.context();self.assertEqual(result['tick_state'],'failed');self.assertEqual(result['tasks'],[])
  self.assertEqual(self.c.execute('SELECT count(*) FROM live_tick').fetchone()[0],1)

 def test_point_input_follows_issued_run_or_adopted_baseline(self):
  self.drive(self.wall)
  first=live.context();tid=first['selected_tick']['id']
  issued=live.inputs(tid,'pv_intraday_reference',48)
  self.assertEqual(len(issued['features']),16)
  baseline=live.inputs(tid,'pv_intraday_reference',49)
  self.assertEqual(len(baseline['features']),13)
  self.assertIn('日前基线输入',baseline['notice'])
  self.drive(self.wall+900)
  second=live.context();later=live.inputs(second['selected_tick']['id'],'pv_intraday_reference',48)
  self.assertEqual(issued['features'],later['features'])
  self.assertEqual(issued['information_cutoff'],later['information_cutoff'])
  self.assertIn('此前已发预测',later['notice'])
 def test_incomplete_round_does_not_replace_complete_six_tasks(self):
  self.drive(self.wall);first=live.context()['selected_tick']['id']
  def fail_after_one(payload,data):
   if self.f.calls>6:raise ValueError('isolated partial failure')
   return self.f.predict(payload,data)
  with self.assertLogs('cecep_console.live_prediction',level='ERROR'):
   live.drive(self.c,self.wall+900,self.f.model,fail_after_one)
  result=live.context()
  self.assertEqual(result['tick_state'],'failed')
  self.assertEqual(result['selected_tick']['id'],first)
  self.assertEqual(len(result['history']),1)
 def test_waiting_state_has_complete_empty_shape(self):
  with patch.dict('os.environ',CECEP_LIVE_PREDICTION_DB=str(self.path.parent/'not-yet.sqlite3')):
   result=live.context();self.assertEqual(result['events'],[]);self.assertEqual(result['tasks'],[])
