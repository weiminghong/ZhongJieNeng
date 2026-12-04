"""Contracts for explicit time, immutable scopes and cutoff-bound existing-weight inference."""
from contextlib import closing
from datetime import datetime,timedelta,timezone
import hashlib,json,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from cecep_console import foundation_engine as e,foundation_scope as scopes,task_catalog as tc
from cecep_console import foundation_prediction as prediction,foundation_scheduler as scheduler

class ScopedWorkflowTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.db=Path(self.tmp.name)/'foundation.sqlite3';self.c=e.connect(self.db)
  self.c.executescript('CREATE TABLE source_version(source_version_id TEXT PRIMARY KEY,content_sha256 TEXT);CREATE TABLE simulation_site(site_id TEXT PRIMARY KEY,source_version_id TEXT);CREATE TABLE raw_interval(interval_id INTEGER PRIMARY KEY,source_line_no INTEGER,source_version_id TEXT DEFAULT \'source\',UNIQUE(interval_id,source_version_id));CREATE TABLE plant_output(site_id TEXT,interval_id INTEGER,source_version_id TEXT,pv_source_forecast TEXT,pv_actual TEXT);')
  self.c.executescript(e.schema());self.c.executescript((e.BASE/'002_layer_guards.sql').read_text())
  self.c.execute('INSERT INTO foundation_migration VALUES(?,?,?)',(1,hashlib.sha256(e.schema().encode()).hexdigest(),e.now()))
  self.c.execute('INSERT INTO foundation_migration VALUES(?,?,?)',(2,hashlib.sha256((e.BASE/'002_layer_guards.sql').read_text(encoding='utf-8').encode()).hexdigest(),e.now()))
  self.c.execute("INSERT INTO source_version VALUES('source','hash')");self.c.execute("INSERT INTO simulation_site VALUES('public-data-plant','source')");self.c.execute("INSERT INTO processing_batch VALUES('batch','source','native21_v1','{}','now')");self.c.commit();scopes.migrate(self.c)
  self.models={};base=datetime.fromisoformat('2025-11-01T00:00:00+08:00');i=0
  for d in range(30):
   day=base+timedelta(days=d)
   for slot in range(96):
    start=day+timedelta(minutes=slot*15);iid=str(i);self.c.execute('INSERT INTO raw_interval(interval_id,source_line_no) VALUES(?,?)',(i,i+2));i+=1
    self.c.execute('INSERT INTO standard_interval VALUES(?,?,?,?,?,?,?,?,?)',(iid,'batch',int(iid),day.date().isoformat(),slot,start.isoformat(),(start+timedelta(minutes=15)).isoformat(),0,1))
    self.c.execute('INSERT INTO plant_market VALUES(?,?,?,?,?,?)',(iid,'public-data-plant',10,100*d+slot,200,220));self.c.execute('INSERT INTO supply_standard VALUES('+','.join('?' for _ in range(14))+')',(iid,*[1]*13))
    self.c.execute('INSERT INTO plant_output VALUES(?,?,?,?,?)',('public-data-plant',int(iid),'source','10',str(100*d+slot)))
   for hour in range(24):
    first=str(d*96+hour*4);last=str(d*96+hour*4+3)
    self.c.execute('INSERT INTO hourly_market VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(day.date().isoformat()+':'+str(hour),'batch',day.date().isoformat(),hour,first,last,200,220,20,4,4,'four_quarters'))
  for task,spec in tc.TASKS.items():
   mid='model_'+task;features=tc.BASE_FEATURES+(tc.INTRADAY_FEATURES if spec['intraday'] else []);payload=dict(task=task,algorithm='ridge',policy=dict(features=features),weights={})
   self.models[task]=dict(id=mid,payload=payload)
   self.c.execute('INSERT INTO forecast_task VALUES(?,?,?,?,?,?,?)',(task,spec['name'],spec['unit'],spec['target'],int(spec['hourly']),int(spec['intraday']),len(tc.slots(task))))
   self.c.execute('INSERT INTO forecast_model VALUES(?,?,?,?,?,?,?,?,?)',(mid,task,mid,'测试已有模型','ridge','fixture',e.enc(payload),'fixture',e.now()))
  self.c.commit();self.calls=0
 def tearDown(self):self.c.close();self.tmp.cleanup()
 def model(self,c,task,day,**kwargs):return self.models[task]
 def predict(self,payload,data):self.calls+=1;return np.nan_to_num(data['x'][:,0],nan=1)+1
 def scope(self,cutoff='2025-11-29T12:00:00+08:00',mode='as_known',knowledge=None):
  sid=scopes.ensure(scopes.BusinessScope('2025-11-29',cutoff,mode,knowledge),self.c,'batch');self.c.commit();return sid
 def execute_task(self,task,sid=None):
  sid=sid or self.scope();p=prediction.prepare(self.c,sid,task,self.models[task]);self.c.commit();out=prediction.execute(self.c,p,self.predict)
  with self.c:self.c.execute('INSERT OR IGNORE INTO scoped_forecast VALUES(?,?,?,?)',(sid,task,out['run_id'],'intraday_revision' if tc.spec(task)['intraday'] else 'day_ahead'))
  return out
 def test_full_timestamp_and_timezone_are_required(self):
  with self.assertRaises(ValueError):scopes.BusinessScope('2025-11-29','2025-11-28T09:00')
  with self.assertRaises(ValueError):scopes.BusinessScope('2025-11-29','2025-11-28T09:01+08:00')
  scope=scopes.BusinessScope('2025-11-29','2025-11-28T01:00Z');self.assertEqual(scope.cutoff_at,'2025-11-28T09:00:00+08:00');self.assertEqual(scope.knowledge_cutoff,'2025-11-28T01:00:00.000000Z')
 def test_day_ahead_accepts_d_minus_one_and_reuses_same_input(self):
  sid=self.scope('2025-11-28T09:00+08:00');one=self.execute_task('pv_day_ahead_reference',sid);two=self.execute_task('pv_day_ahead_reference',sid)
  self.assertEqual(one['run_id'],two['run_id']);self.assertEqual(self.calls,1)
  self.assertEqual(self.c.execute('SELECT count(*) FROM forecast_point WHERE run_id=?',(one['run_id'],)).fetchone()[0],96)
  with self.assertRaises(ValueError):prediction.prepare(self.c,self.scope('2025-11-28T08:00+08:00'),'pv_day_ahead_reference',self.models['pv_day_ahead_reference'])
 def test_revision_updates_only_supported_future_window(self):
  baseline=self.execute_task('pv_day_ahead_reference');sid=self.scope();before=[tuple(r) for r in self.c.execute('SELECT * FROM forecast_point WHERE run_id=?',(baseline['run_id'],))]
  revised=self.execute_task('pv_intraday_reference',sid)
  states=self.c.execute('SELECT status,count(*) FROM revision_point WHERE revision_id=(SELECT id FROM intraday_revision WHERE run_id=?) GROUP BY status',(revised['run_id'],)).fetchall();counts=dict(states)
  self.assertEqual(counts['executed_baseline'],48);self.assertEqual(counts['revised'],1);self.assertEqual(counts['unsupported_baseline'],47)
  self.assertEqual([tuple(r) for r in self.c.execute('SELECT * FROM forecast_point WHERE run_id=?',(baseline['run_id'],))],before)
 def test_removing_future_records_does_not_change_revision_inputs(self):
  self.execute_task('pv_day_ahead_reference');sid=self.scope();first=prediction.prepare(self.c,sid,'pv_intraday_reference',self.models['pv_intraday_reference'])
  with self.c:self.c.execute("UPDATE plant_market SET pv_actual=999999 WHERE interval_id IN (SELECT id FROM standard_interval WHERE end_at>'2025-11-29T11:00:00+08:00')")
  second=prediction.prepare(self.c,sid,'pv_intraday_reference',self.models['pv_intraday_reference'])
  self.assertEqual(first['snapshot'],second['snapshot'])
 def test_hourly_revision_keeps_native_slots(self):
  self.execute_task('prebid_spread_reference');out=self.execute_task('intraday_spread_reference')
  self.assertEqual([r[0] for r in self.c.execute('SELECT slot FROM forecast_point WHERE run_id=? ORDER BY slot',(out['run_id'],))],list(range(3,96,4)))
 def test_persistent_jobs_do_not_repeat_inference(self):
  sid=self.scope()
  with self.c:scheduler.enqueue(self.c,sid,task_ids=['pv_day_ahead_reference'],model_lookup=self.model)
  self.assertEqual(scheduler.work_one(self.c,self.model,self.predict)['state'],'succeeded');calls=self.calls
  with self.c:scheduler.enqueue(self.c,sid,task_ids=['pv_day_ahead_reference'],model_lookup=self.model)
  self.assertIsNone(scheduler.work_one(self.c,self.model,self.predict));self.assertEqual(self.calls,calls)
 def test_viewed_date_fills_baselines_then_revisions_and_reuses_them(self):
  sid=self.scope()
  with self.c:first=scheduler.enqueue(self.c,sid,model_lookup=self.model)
  self.assertEqual(len(first['tasks']),4);self.assertEqual(len(first['blocked']),2)
  while scheduler.work_one(self.c,self.model,self.predict) is not None:pass
  with self.c:second=scheduler.enqueue(self.c,sid,task_ids=list(prediction.PAIRS),model_lookup=self.model)
  self.assertFalse(second['blocked'])
  while scheduler.work_one(self.c,self.model,self.predict) is not None:pass
  self.assertEqual(self.calls,6)
  self.assertEqual(self.c.execute('SELECT count(*) FROM scoped_forecast WHERE scope_id=?',(sid,)).fetchone()[0],6)
  with self.c:scheduler.enqueue(self.c,sid,model_lookup=self.model)
  self.assertIsNone(scheduler.work_one(self.c,self.model,self.predict));self.assertEqual(self.calls,6)
 def test_viewed_day_ahead_date_does_not_queue_intraday(self):
  sid=self.scope('2025-11-28T09:00+08:00')
  with self.c:result=scheduler.enqueue(self.c,sid,model_lookup=self.model)
  self.assertEqual(len(result['tasks']),4)
  self.assertTrue(all(item['category']=='outside_stage' for item in result['blocked']))
 def test_daily_history_persists_canonical_before_day_baselines_and_revisions(self):
  from cecep_console import daily_predictions as daily
  plan=dict(batch_id='batch',days=[dict(day='2025-11-29',models={task:m['id'] for task,m in self.models.items()},missing=[])])
  with self.c:first=daily.schedule(self.c,'batch',plan,self.model)
  self.assertEqual(first['admitted_targets'],1)
  while scheduler.work_one(self.c,self.model,self.predict) is not None:pass
  with self.c:second=daily.schedule(self.c,'batch',plan,self.model)
  self.assertEqual(second['admitted_targets'],1)
  while scheduler.work_one(self.c,self.model,self.predict) is not None:pass
  with self.c:done=daily.schedule(self.c,'batch',plan,self.model)
  self.assertEqual(done['completed_days'],1);self.assertEqual(done['admitted_targets'],0);self.assertEqual(self.calls,6)
  self.assertEqual({r[0] for r in self.c.execute('SELECT information_cutoff FROM workflow_scope')},{'2025-11-28T09:00:00+08:00','2025-11-29T12:00:00+08:00'})
 def test_daily_history_does_not_invent_models_for_unsupported_days(self):
  from cecep_console import daily_predictions as daily
  plan=dict(batch_id='batch',days=[dict(day='2025-11-29',models={},missing=list(tc.TASKS))])
  with self.c:result=daily.schedule(self.c,'batch',plan,self.model)
  self.assertEqual(result['unavailable_days'],1);self.assertEqual(result['admitted_targets'],0)
  self.assertEqual(self.c.execute('SELECT count(*) FROM runtime_task').fetchone()[0],0)
 def test_daily_history_does_not_reuse_revision_bound_to_another_baseline(self):
  from cecep_console import daily_predictions as daily
  sid=self.scope()
  with self.c:scheduler.enqueue(self.c,sid,task_ids=daily.DAY_AHEAD,model_lookup=self.model)
  while scheduler.work_one(self.c,self.model,self.predict) is not None:pass
  with self.c:scheduler.enqueue(self.c,sid,task_ids=daily.INTRADAY,model_lookup=self.model)
  while scheduler.work_one(self.c,self.model,self.predict) is not None:pass
  plan=dict(batch_id='batch',days=[dict(day='2025-11-29',models={task:m['id'] for task,m in self.models.items()},missing=[])])
  with self.c:daily.schedule(self.c,'batch',plan,self.model)
  while scheduler.work_one(self.c,self.model,self.predict) is not None:pass
  with self.c:result=daily.schedule(self.c,'batch',plan,self.model)
  self.assertEqual(result['completed_days'],0);self.assertEqual(result['admitted_targets'],1)
  while scheduler.work_one(self.c,self.model,self.predict) is not None:pass
  latest=self.c.execute("SELECT b.logical_cutoff FROM intraday_revision r JOIN forecast_point b ON b.run_id=r.baseline_run_id ORDER BY r.rowid DESC LIMIT 1").fetchone()[0]
  self.assertEqual(latest,'2025-11-28T09:00:00+08:00')
 def test_daily_history_admission_is_bounded(self):
  from cecep_console import daily_predictions as daily
  plan=dict(batch_id='batch',days=[dict(day='2025-11-'+str(n),models={task:m['id'] for task,m in self.models.items()},missing=[]) for n in [27,28,29]])
  with self.c:result=daily.schedule(self.c,'batch',plan,self.model,max_targets=2)
  self.assertEqual(result['admitted_targets'],2);self.assertEqual(self.c.execute('SELECT count(*) FROM runtime_task').fetchone()[0],8)
 def test_failure_is_recorded_and_does_not_erase_results(self):
  sid=self.scope()
  with self.c:scheduler.enqueue(self.c,sid,task_ids=['pv_day_ahead_reference'],model_lookup=self.model)
  out=scheduler.work_one(self.c,self.model,lambda *_:(_ for _ in ()).throw(ValueError('测试失败')))
  self.assertEqual(out['state'],'failed');self.assertEqual(self.c.execute('SELECT count(*) FROM forecast_point').fetchone()[0],0)
 def test_migrations_and_scopes_are_append_only(self):
  sid=self.scope();scopes.migrate(self.c)
  with self.assertRaises(sqlite3.IntegrityError):self.c.execute('DELETE FROM workflow_scope WHERE id=?',(sid,))
  self.c.rollback();self.assertFalse(self.c.execute('pragma foreign_key_check').fetchall())
 def test_saved_inference_is_recovered_without_calling_model_again(self):
  sid=self.scope()
  with self.c:queued=scheduler.enqueue(self.c,sid,task_ids=['pv_day_ahead_reference'],model_lookup=self.model)
  tid=queued['tasks'][0]['id']
  with self.c:scheduler.event(self.c,tid,'running')
  result=self.execute_task('pv_day_ahead_reference',sid);calls=self.calls
  scheduler.recover(self.c)
  resumed=scheduler.work_one(self.c,self.model,self.predict)
  self.assertEqual(resumed['run_id'],result['run_id']);self.assertTrue(resumed['reused']);self.assertEqual(self.calls,calls)
  self.assertEqual(scheduler.last(self.c,tid)['state'],'succeeded')
 def test_interrupted_jobs_stop_after_bounded_attempts(self):
  sid=self.scope()
  with self.c:queued=scheduler.enqueue(self.c,sid,task_ids=['pv_day_ahead_reference'],model_lookup=self.model)
  tid=queued['tasks'][0]['id']
  for attempt in range(scheduler.MAX_ATTEMPTS):
   with self.c:scheduler.event(self.c,tid,'running')
   scheduler.recover(self.c)
   self.assertEqual(scheduler.last(self.c,tid)['state'],'blocked' if attempt==scheduler.MAX_ATTEMPTS-1 else 'queued')
  self.assertIsNone(scheduler.work_one(self.c,self.model,self.predict));self.assertEqual(self.calls,0)
 def test_new_ahead_run_does_not_hide_fixed_revision_baseline(self):
  from cecep_console.foundation_scoped_views import context
  self.execute_task('pv_day_ahead_reference',self.scope('2025-11-28T09:00+08:00'))
  revision=self.execute_task('pv_intraday_reference')
  self.execute_task('pv_day_ahead_reference')
  view=context(self.c,'batch',scopes.BusinessScope('2025-11-29','2025-11-29T12:00+08:00'),'as_of')
  task=next(t for t in view['tasks'] if t['id']=='pv_intraday_reference')
  self.assertEqual(task['run_id'],revision['run_id']);self.assertTrue(task['points'])
  self.assertNotEqual(task['baseline']['selected']['id'],next(t for t in view['tasks'] if t['id']=='pv_day_ahead_reference')['run_id'])
