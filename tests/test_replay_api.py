"""Authentication, durable request and strict session boundaries for replay."""
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from uuid import uuid4
import unittest
from cecep_console import replay_runtime as replay,foundation_engine as e,task_catalog as tc
from tests import test_scoped_api as fixtures

class ReplayApiTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ScopedApiTests();self.f.setUp();self.addCleanup(self.f.tearDown)
  self.client=self.f.client;self.c=self.f.f.c
  self.env=patch.dict('os.environ',CECEP_REPLAY_ROOT=str(Path(self.f.f.tmp.name)/'replay'));self.env.start();self.addCleanup(self.env.stop)
  ids={t:self.f.f.models[t]['id'] for t in tc.TASKS}
  self.days=patch.object(replay,'eligible_days',return_value=(['2025-11-29','2025-11-30'],{day:ids for day in ['2025-11-29','2025-11-30']}));self.days.start();self.addCleanup(self.days.stop)
  self.predict=patch('cecep_console.learning.predict_payload',side_effect=self.f.f.predict);self.predict.start();self.addCleanup(self.predict.stop)
 def create(self,key=None):
  result=self.client.post('/api/v1/replay/sessions',json=dict(day='2025-11-29',seed=9,key=key or uuid4().hex))
  self.assertEqual(result.status_code,200,result.text);return result.json()['id']
 def command(self,sid,action,**extra):return self.client.post('/api/v1/replay/sessions/'+sid+'/commands',json=dict(action=action,key=uuid4().hex,**extra))
 def test_repeat_creation_and_advance_are_idempotent_stale_clock_rejected(self):
  key=uuid4().hex;sid=self.create(key);self.assertEqual(sid,self.create(key))
  initial=self.client.get('/api/v1/replay/sessions/'+sid).json();old=initial['clock']['clock_at']
  request=dict(action='advance',minutes=15,key=uuid4().hex,expected_clock=old)
  a=self.client.post('/api/v1/replay/sessions/'+sid+'/commands',json=request);self.assertEqual(a.status_code,200,a.text)
  b=self.client.post('/api/v1/replay/sessions/'+sid+'/commands',json=request);self.assertEqual(b.json(),a.json())
  stale=self.command(sid,'advance',expected_clock=old);self.assertEqual(stale.status_code,400)
  now=self.client.get('/api/v1/replay/sessions/'+sid).json();self.assertEqual(now['clock']['clock_at'],'2025-11-28T09:15:00+08:00')
  self.assertEqual(self.c.execute('SELECT count(*) FROM forecast_run').fetchone()[0],0)
 def test_owner_boundary_and_no_unauthenticated_reads(self):
  sid=self.create();self.client.cookies.clear()
  self.assertEqual(self.client.get('/api/v1/replay/sessions/'+sid).status_code,401)
  self.client.post('/api/v1/auth/register',json=dict(username='another_user',display_name='其他身份',password='Test!Password12345',confirm_password='Test!Password12345'))
  self.assertEqual(self.client.get('/api/v1/replay/sessions/'+sid).status_code,403)
  self.assertFalse(self.client.get('/api/v1/replay/catalog').json()['sessions'])
 def test_play_pause_clock_and_input_validation(self):
  sid=self.create();self.assertEqual(self.command(sid,'play').status_code,200)
  self.assertEqual(self.command(sid,'advance').status_code,400)
  self.assertEqual(self.command(sid,'pause').status_code,200)
  invalid=self.command(sid,'inject',day='2025-11-29',slot=48,field='pv_actual',value=100,arrival='2025-11-29T12:00:00+08:00',reason='不能用未来实绩')
  self.assertEqual(invalid.status_code,400)
  unaligned=self.command(sid,'inject',day='2025-11-29',slot=0,field='pv_actual',value=0,arrival='2025-11-29T01:16:00+08:00',reason='到达时点须对齐')
  self.assertEqual(unaligned.status_code,400)
  self.assertEqual(self.command(sid,'next_day').status_code,400)
  self.assertEqual(self.command(sid,'advance',minutes=16).status_code,400)
 def test_future_changes_do_not_change_current_model_inputs(self):
  sid=self.create()
  with closing(replay.connect(sid)) as db:
   before=replay.visible_days(db)
   db.execute("DELETE FROM replay_input WHERE available_at>(SELECT clock_at FROM replay_clock ORDER BY seq DESC LIMIT 1)");db.commit()
   self.assertEqual(replay.visible_days(db),before)

if __name__=='__main__':unittest.main()
