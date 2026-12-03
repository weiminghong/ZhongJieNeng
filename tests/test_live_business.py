"""The real business API consumes the exact continuous records, including later reviews."""
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import time,json,unittest,os
from tests import test_scoped_api as fixtures
from cecep_console import live_prediction as live,live_business as business

class LiveBusinessTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ScopedApiTests();self.f.setUp();self.addCleanup(self.f.tearDown)
  self.env=patch.dict(os.environ,CECEP_JANUARY_LIVE='0',CECEP_LIVE_PREDICTION_DB=str(Path(self.f.f.tmp.name)/'live/stream.sqlite3'));self.env.start();self.addCleanup(self.env.stop)
  # Explicit minimal unit-test source rows; production always uses its existing originals.
  for field in ['source_date','source_time','holiday_flag','weekend_rest_flag']:self.f.f.c.execute('ALTER TABLE raw_interval ADD COLUMN '+field+' TEXT')
  self.f.f.c.execute("UPDATE raw_interval SET source_date=(SELECT trading_date FROM standard_interval WHERE raw_interval_id=interval_id),source_time='00:00',holiday_flag='0',weekend_rest_flag='1'")
  self.f.f.c.execute('CREATE TABLE market_price AS SELECT s.raw_interval_id AS interval_id,p.da_price,p.rt_price FROM standard_interval s JOIN plant_market p ON p.interval_id=s.id')
  self.f.f.c.execute('CREATE TABLE market_supply_background AS SELECT s.raw_interval_id AS interval_id,'+','.join('b.'+f for f in live.e.SUPPLY)+' FROM standard_interval s JOIN supply_standard b ON b.interval_id=s.id');self.f.f.c.commit()
  live.initialize(self.f.f.db,'2025-11-29T12:00:00+08:00','2025-11-30');self.c=live.open_db();self.addCleanup(self.c.close);self.wall=time.time();self.n=0;self.advance()
  self.client=self.f.client;self.root='/api/v1/replay/live/workbench'
 def advance(self):
  live.drive(self.c,self.wall+self.n*900,self.f.f.model,self.f.f.predict);business.sync(self.c);self.n+=1
 def get(self,path,**params):
  r=self.client.get(self.root+path,params=params);self.assertEqual(r.status_code,200,r.text);return r.json()
 def command(self,action,**extra):
  data=dict(action=action,day='2025-11-29',cutoff_at='2025-11-29T12:00:00+08:00',reason='在同一保存预测和模拟时间核对业务',key=uuid4().hex);data.update(extra);return self.client.post(self.root+'/commands',json=data)
 def plan(self):
  r=self.command('plan');self.assertEqual(r.status_code,200,r.text);return r.json()
 def context(self,**extra):return self.get('/context',day='2025-11-29',cutoff_at='2025-11-29T12:00:00+08:00',**extra)
 def test_six_tasks_are_exact_saved_results_without_another_inference(self):
  calls=self.f.f.calls;out=self.context();self.assertEqual(len(out['tasks']),6)
  tid=business.selected_tick(self.c)['id']
  for t in out['tasks']:
   original=json.loads(self.c.execute('SELECT points_json FROM live_result WHERE tick_id=? AND task_id=?',(tid,t['id'])).fetchone()[0])
   self.assertEqual([p['prediction'] for p in original],[p['prediction'] for p in t['points']])
  self.assertEqual(calls,self.f.f.calls);self.assertEqual(self.f.f.c.execute('SELECT count(*) FROM forecast_run').fetchone()[0],0)
  before=self.c.total_changes;self.context();self.get('/catalog');self.assertEqual(self.c.total_changes,before)
 def test_plan_edit_archive_partial_review_then_later_review(self):
  saved=self.plan();p=self.get('/plans/'+saved['version_id']);point=p['candidates'][0]['advice'][0]
  with self.c:pass
  edited=self.command('revise',version_id=saved['version_id'],changes=[dict(point_id=point['point_id'],reference_value=0,reason='人工参考另存零值')]);self.assertEqual(edited.status_code,200,edited.text)
  vid=edited.json()['version_id'];detail=self.get('/plans/'+vid);self.assertEqual(detail['version']['version'],2)
  selected=next(a for a in detail['candidates'][0]['advice'] if a['point_id']==point['point_id']);self.assertEqual(selected['reference_value'],0);self.assertEqual(selected['prediction'],point['prediction'])
  archived=self.command('archive',version_id=vid,candidate_id=detail['candidates'][0]['id']);self.assertEqual(archived.status_code,200,archived.text);aid=archived.json()['archive_id']
  early=self.command('review',archive_id=aid);self.assertEqual(early.status_code,400,early.text)
  for _ in range(5):self.advance()
  first=self.command('review',archive_id=aid);self.assertEqual(first.status_code,200,first.text);rid=first.json()['review_id']
  original=self.c.execute('SELECT result_json FROM review_record WHERE id=?',(rid,)).fetchone()[0];result=json.loads(original);self.assertTrue(any(g['n']>0 for g in result['tasks'].values()));self.assertTrue(any(g['missing_points']>0 for g in result['tasks'].values()))
  self.advance();later=self.command('review',archive_id=aid);self.assertEqual(later.status_code,200,later.text);self.assertNotEqual(later.json()['review_id'],rid)
  self.assertEqual(original,self.c.execute('SELECT result_json FROM review_record WHERE id=?',(rid,)).fetchone()[0]);self.assertEqual(self.c.execute('PRAGMA foreign_key_check').fetchall(),[])
 def test_old_plan_predictions_do_not_follow_new_tick(self):
  saved=self.plan();old=self.context(plan_version_id=saved['version_id']);self.advance()
  current=self.get('/context',day='2025-11-29',cutoff_at='2025-11-29T12:15:00+08:00')
  bound=self.context(plan_version_id=saved['version_id']);self.assertEqual([t['run_id'] for t in old['tasks']],[t['run_id'] for t in bound['tasks']]);self.assertNotEqual(current['tasks'][0]['run_id'],bound['tasks'][0]['run_id'])
  rejected=self.client.get(self.root+'/context',params=dict(day='2025-11-29',cutoff_at='2025-11-29T12:15:00+08:00',plan_version_id=saved['version_id']));self.assertEqual(rejected.status_code,400)
 def test_point_input_resolves_previous_issue_and_lineage(self):
  self.advance();out=self.get('/context',day='2025-11-29',cutoff_at='2025-11-29T12:15:00+08:00');task=next(t for t in out['tasks'] if t['id']=='pv_intraday_reference')
  p=self.get('/point',day=out['day'],cutoff_at=out['cutoff_at'],task_id=task['id'],run_id=task['run_id'],slot=48)
  self.assertEqual(len(p['inputs']['features']),16);self.assertEqual(p['inputs']['logical_cutoff'],'2025-11-29T12:00:00+08:00')
  data=self.get('/input-lineage',day=out['day'],cutoff_at=out['cutoff_at'],task_id=task['id'],run_id=task['run_id'],slot=48,position=14);self.assertTrue(data['verified'])
 def test_idempotency_and_foreign_or_future_scope_are_blocked(self):
  key=uuid4().hex;a=self.command('plan',key=key);b=self.command('plan',key=key);self.assertEqual(a.json(),b.json());bad=self.command('plan',key=key,reason='另一请求');self.assertEqual(bad.status_code,400)
  bad=self.command('plan',cutoff_at='2025-11-29T12:15:00+08:00');self.assertEqual(bad.status_code,400)
  self.assertEqual(self.client.get(self.root+'/plans/not-our-plan').status_code,400)
  self.assertEqual(self.command('predict').status_code,400)
 def test_source_never_reveals_future_values_or_borrows_normal_predictions(self):
  result=self.get('/source',day='2025-11-29',cutoff_at='2025-11-29T12:00:00+08:00');self.assertEqual(result['visible_rows'],44)
  self.assertTrue(all(all(v is None for v in r['values'].values()) for r in result['rows'] if not r['visible']))
  self.client.cookies.clear();self.assertEqual(self.client.get(self.root+'/catalog').status_code,401)

 def test_confirmed_simulation_experience_is_known_on_next_business_day(self):
  p=self.plan();detail=self.get('/plans/'+p['version_id']);archived=self.command('archive',version_id=p['version_id'],candidate_id=detail['candidates'][0]['id']).json()
  for _ in range(5):self.advance()
  review=self.command('review',archive_id=archived['archive_id']).json()
  confirmed=self.command('confirm_review',review_id=review['review_id'],case_kind='uncertain',text='同一模拟范围的部分实际对照',case_conditions='仅适用于已有配对时段');self.assertEqual(confirmed.status_code,200,confirmed.text)
  case=self.c.execute('SELECT * FROM experience_case WHERE id=?',(confirmed.json()['case_id'],)).fetchone();self.assertIn('2025-11-29',case['known_at'])
  last=self.c.execute('SELECT * FROM live_tick ORDER BY ordinal DESC LIMIT 1').fetchone()
  with self.c:self.c.execute("INSERT INTO live_tick VALUES('next-day-boundary',?,'2025-11-29T23:45:00+08:00','2025-11-29',?,?)",(last['ordinal']+1,self.wall+(self.n-1)*900,live.e.now()))
  live.event(self.c,'next-day-boundary','succeeded','tick','isolated date boundary');self.advance()
  day=self.c.execute('SELECT simulated_at FROM live_tick ORDER BY ordinal DESC LIMIT 1').fetchone()[0]
  newer=self.command('plan',day='2025-11-30',cutoff_at=day);self.assertEqual(newer.status_code,200,newer.text)
  out=self.get('/plans/'+newer.json()['version_id']);self.assertTrue(any(x['text']=='同一模拟范围的部分实际对照' for x in out['experience_retrievals']))
