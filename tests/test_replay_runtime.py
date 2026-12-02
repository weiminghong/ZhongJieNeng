"""Released events drive real feature construction; all business writes stay in a copy."""
from contextlib import closing
from datetime import datetime,timedelta
from pathlib import Path
import hashlib,json,tempfile,unittest
from unittest.mock import patch
from cecep_console import replay_runtime as r,foundation_engine as e,task_catalog as tc
from tests import test_scoped_workflow as fixtures

class ReplayRuntimeTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ScopedWorkflowTests();self.f.setUp();self.addCleanup(self.f.tearDown)
  self.env=patch.dict('os.environ',CECEP_REPLAY_ROOT=str(Path(self.f.tmp.name)/'replays'));self.env.start();self.addCleanup(self.env.stop)
  ids={t:self.f.models[t]['id'] for t in tc.TASKS}
  self.sid=r.create(self.f.c,'owner','batch','2025-11-29',7,ids)
  self.c=r.connect(self.sid,'owner');self.addCleanup(self.c.close)
 def run_models(self):return r.run(self.c,self.f.model,self.f.predict)
 def jump(self,clock):
  old=r.clock(self.c);self.c.execute('INSERT INTO replay_clock(clock_at,state,speed,wall_at) VALUES(?,?,?,?)',(clock,'paused',60,0));self.c.commit()
 def test_day_ahead_complete_without_target_actual_and_current_day_updates(self):
  self.assertTrue(all(x['pv_actual_mw'] is None for x in r.visible_days(self.c)['2025-11-29'].values()))
  self.run_models();d=r.view(self.c)
  for t in d['tasks']:
   self.assertEqual(len(t['points']),t['expected'])
   if t['intraday']:self.assertEqual(t['new_points'],0);self.assertEqual(t['state'],'waiting')
   self.assertTrue(all(p['actual'] is None for p in t['points']))
  baseline=self.c.execute("SELECT run_id FROM replay_result WHERE task='pv_day_ahead_reference'").fetchone()[0]
  self.jump('2025-11-29T12:00:00+08:00');self.run_models();d=r.view(self.c)
  pv=next(t for t in d['tasks'] if t['id']=='pv_intraday_reference');self.assertEqual(len(pv['points']),96);self.assertEqual(pv['new_points'],1)
  self.assertTrue(all(p['actual'] is None for p in pv['points'] if p['slot']>=44))
  self.assertEqual(self.c.execute('SELECT baseline_run_id FROM intraday_revision WHERE run_id=?',(pv['run_id'],)).fetchone()[0],baseline)
  self.assertEqual(self.f.c.execute('SELECT count(*) FROM forecast_run').fetchone()[0],0)
 def test_injection_arrival_changes_features_only_after_arrival_and_keeps_source(self):
  before=self.f.c.execute("SELECT pv_actual FROM plant_market WHERE interval_id=?",(str(28*96+40),)).fetchone()[0]
  r.inject(self.c,'2025-11-29',40,'pv_actual',9999,'2025-11-29T12:00:00+08:00','明确模拟覆盖','owner')
  self.jump('2025-11-29T11:45:00+08:00');a=r.visible_days(self.c)['2025-11-29'][40]['pv_actual_mw'];self.assertNotEqual(a,9999)
  self.jump('2025-11-29T12:00:00+08:00');self.assertEqual(r.visible_days(self.c)['2025-11-29'][40]['pv_actual_mw'],9999)
  self.assertEqual(self.f.c.execute('SELECT pv_actual FROM plant_market WHERE interval_id=?',(str(28*96+40),)).fetchone()[0],before)
  with self.assertRaises(ValueError):r.inject(self.c,'2025-11-29',50,'pv_actual',1,'2025-11-29T12:00:00+08:00','不能提前','owner')
 def test_missing_target_day_still_has_prediction_grid_without_raw_rows(self):
  # Remove only the future day's session-copy rows in this disposable fixture.
  self.c.execute('PRAGMA foreign_keys=OFF')
  self.c.execute("DELETE FROM supply_standard WHERE interval_id IN (SELECT id FROM standard_interval WHERE trading_date='2025-11-29')")
  self.c.execute("DELETE FROM plant_market WHERE interval_id IN (SELECT id FROM standard_interval WHERE trading_date='2025-11-29')")
  self.c.execute("DELETE FROM standard_interval WHERE trading_date='2025-11-29'");self.c.commit();self.c.execute('PRAGMA foreign_keys=ON')
  self.run_models();pv=next(t for t in r.view(self.c)['tasks'] if t['id']=='pv_day_ahead_reference')
  self.assertEqual(len(pv['points']),96)
  self.assertEqual(self.c.execute("SELECT count(*) FROM standard_interval WHERE trading_date='2025-11-29'").fetchone()[0],0)
 def test_same_seed_and_release_reproducible_owner_boundary_and_static_no_calls(self):
  with self.assertRaises(PermissionError):r.connect(self.sid,'another-owner')
  self.run_models();before=self.f.calls;self.run_models();self.assertEqual(self.f.calls,before)
  ids={t:self.f.models[t]['id'] for t in tc.TASKS};second=r.create(self.f.c,'owner','batch','2025-11-29',7,ids)
  with closing(r.connect(second,'owner')) as c:
   self.assertEqual(r.visible_days(c),r.visible_days(self.c))
 def test_plan_modify_archive_and_replay_observations(self):
  self.run_models();sid=r.make_scope(self.c)
  with patch.object(e,'llm_analysis',return_value=('deterministic_tools_only',{},dict(status='not_configured',summary='工具核对',advice=[]))):
   out=r.business(self.c,'plan','owner','明确研究依据',{})
  advice=self.c.execute('SELECT * FROM interval_advice WHERE candidate_id=?',(out['candidate_id'],)).fetchone()
  revised=r.business(self.c,'revise','owner','明确人工参考',dict(version_id=out['version_id'],changes=[dict(point_id=advice['point_id'],reference_value=0,reason='零值保留')]))
  archive=r.business(self.c,'archive','owner','明确归档',dict(version_id=revised['version_id'],candidate_id=revised['candidate_id']))
  with self.assertRaises(ValueError):r.business(self.c,'review','owner','尚未到实际',archive)
  r.inject(self.c,'2025-11-29',0,'pv_actual',321,'2025-11-29T01:15:00+08:00','模拟实绩','owner')
  self.jump('2025-11-30T01:00:00+08:00');review=r.business(self.c,'review','owner','明确复盘',archive)
  self.assertTrue(self.c.execute('SELECT 1 FROM review_record WHERE id=?',(review['review_id'],)).fetchone())
  self.assertEqual(self.f.c.execute('SELECT count(*) FROM plan_archive').fetchone()[0],0)
  with self.assertRaises(ValueError):r.require_object(self.c,'plan','foreign-version')
  confirmed=r.business(self.c,'confirm_review','owner','明确的复盘意见',dict(review_id=review['review_id'],case_kind='uncertain',text='本次样本不能推断普遍效果',conditions='仅同源同任务'))
  ids={t:self.f.models[t]['id'] for t in tc.TASKS}
  r.advance(self.c,0)
  with patch.object(r,'eligible_days',return_value=(['2025-11-30'],{'2025-11-30':ids})):
   child=r.next_day(self.c)
  with closing(r.connect(child,'owner')) as next_c:
   self.assertEqual(r.session(next_c)['target_day'],'2025-11-30')
   self.assertEqual(next_c.execute('SELECT count(*) FROM replay_result').fetchone()[0],0)
   self.assertTrue(next_c.execute('SELECT 1 FROM replay_object WHERE kind=\'experience\' AND object_id=?',(confirmed['case_id'],)).fetchone())
   self.assertEqual(next_c.execute("SELECT count(*) FROM replay_input WHERE kind='manual'").fetchone()[0],1)
   r.run(next_c,self.f.model,self.f.predict)
   with patch.object(e,'llm_analysis',return_value=('deterministic_tools_only',{},dict(status='not_configured',summary='工具核对',advice=[]))):
    strict=r.business(next_c,'plan','owner','严格当时模式',{})
    retrospective=r.business(next_c,'plan','owner','明确回顾研究',{'knowledge_mode':'retrospective_learning'})
   self.assertFalse(next_c.execute('SELECT 1 FROM plan_evidence WHERE version_id=? AND experience_id=?',(strict['version_id'],confirmed['case_id'])).fetchone())
   self.assertTrue(next_c.execute('SELECT 1 FROM plan_evidence WHERE version_id=? AND experience_id=?',(retrospective['version_id'],confirmed['case_id'])).fetchone())
 def test_actual_override_is_the_observation_used_in_fixed_review(self):
  self.run_models()
  with patch.object(e,'llm_analysis',return_value=('deterministic_tools_only',{},dict(status='not_configured',summary='工具核对',advice=[]))):
   out=r.business(self.c,'plan','owner','日前研究',{})
  a=r.business(self.c,'archive','owner','明确归档',dict(version_id=out['version_id'],candidate_id=out['candidate_id']))
  r.inject(self.c,'2025-11-29',0,'pv_actual',321,'2025-11-29T01:15:00+08:00','模拟实绩修改','owner')
  self.jump('2025-11-30T01:00:00+08:00');r.advance(self.c,0)
  result=r.business(self.c,'review','owner','使用回放实绩',a)
  point=self.c.execute("SELECT o.actual FROM observation_point o JOIN forecast_point p ON p.id=o.point_id JOIN forecast_run f ON f.id=p.run_id JOIN review_match m ON m.match_id=o.match_id WHERE m.review_id=? AND f.task_id='pv_day_ahead_reference' AND p.slot=0",(result['review_id'],)).fetchone()
  self.assertEqual(point[0],321)
  self.assertTrue(self.c.execute('SELECT 1 FROM replay_pairing').fetchone())
 def test_injected_model_dependency_rebuilds_saved_features(self):
  self.run_models();self.jump('2025-11-29T12:00:00+08:00');self.run_models()
  before=r.input_view(self.c,'pv_intraday_reference',48);calls=self.f.calls
  r.inject(self.c,'2025-11-29',43,'pv_actual',0,'2025-11-29T12:00:00+08:00','改变真实依赖的模拟输入','owner')
  self.run_models();after=r.input_view(self.c,'pv_intraday_reference',48)
  saved=self.c.execute("SELECT f.input_json FROM replay_result r JOIN forecast_run f ON f.id=r.run_id WHERE r.task='pv_intraday_reference' ORDER BY r.seq DESC LIMIT 1").fetchone()
  self.assertEqual(json.loads(saved[0])['source_mode'],'synthetic')
  self.assertNotEqual([f['value'] for f in before['features']],[f['value'] for f in after['features']])
  self.assertGreater(self.f.calls,calls)
  unmodified=r.input_view(self.c,'pv_intraday_reference',60)
  self.assertIn('日前基线',unmodified['origin'])

if __name__=='__main__':unittest.main()
