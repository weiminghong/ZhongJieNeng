"""Authentication and no-write reads for the public-data live simulation."""
import os,time,unittest
from pathlib import Path
from unittest.mock import patch
from tests import test_scoped_api as fixtures
from cecep_console import live_prediction as live

class LivePredictionApiTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ScopedApiTests();self.f.setUp();self.addCleanup(self.f.tearDown)
  self.env=patch.dict(os.environ,CECEP_LIVE_PREDICTION_DB=str(Path(self.f.f.tmp.name)/'continuous/stream.sqlite3'),CECEP_JANUARY_LIVE='0')
  self.env.start();self.addCleanup(self.env.stop)
  live.initialize(self.f.f.db,'2025-11-29T12:00:00+08:00','2025-11-30')
  self.c=live.open_db();self.addCleanup(self.c.close)
  live.drive(self.c,time.time(),self.f.f.model,self.f.f.predict)
 def test_context_input_and_history_reads_do_not_write(self):
  names=['live_tick','live_event','live_control','live_result','forecast_run']
  before={n:self.c.execute('SELECT count(*) FROM '+n).fetchone()[0] for n in names}
  result=self.f.client.get('/api/v1/replay/live/context')
  self.assertEqual(result.status_code,200,result.text)
  obj=result.json();self.assertEqual(len(obj['tasks']),6)
  tid=obj['selected_tick']['id']
  result=self.f.client.get('/api/v1/replay/live/inputs',params=dict(tick_id=tid,task_id='pv_intraday_reference',slot=48))
  self.assertEqual(result.status_code,200,result.text);self.assertEqual(len(result.json()['features']),16)
  self.assertEqual(before,{n:self.c.execute('SELECT count(*) FROM '+n).fetchone()[0] for n in names})
  self.assertEqual(self.f.client.get('/api/v1/replay/live/context?tick_id=missing').status_code,400)
  self.f.client.cookies.clear()
  self.assertEqual(self.f.client.get('/api/v1/replay/live/context').status_code,401)
 def test_control_requires_login_origin_and_explicit_reason(self):
  bad=self.f.client.post('/api/v1/replay/live/control',json=dict(action='pause',reason=''),headers={'Origin':'http://other.invalid'})
  self.assertEqual(bad.status_code,422)
  bad=self.f.client.post('/api/v1/replay/live/control',json=dict(action='pause',reason='test'),headers={'Origin':'http://other.invalid'})
  self.assertEqual(bad.status_code,403)
  ok=self.f.client.post('/api/v1/replay/live/control',json=dict(action='pause',reason='本地模拟核对'))
  self.assertEqual(ok.status_code,200,ok.text);self.assertEqual(live.state(self.c)['state'],'paused')
