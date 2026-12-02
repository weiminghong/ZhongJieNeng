import unittest,copy
from unittest.mock import patch
from fastapi.testclient import TestClient
from cecep_console import learning as ml,research_workflow as wf,data_flow,workbench_context as wb
from cecep_console.api import create_app
from tests import test_multitask_learning as fixtures
class ResearchWorkflowTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.MultitaskLearningTests();self.f.setUp();self.s=self.f.s
  _,a=self.f.train('pv_day_ahead_reference');_,b=self.f.train('pv_intraday_reference');self.baseline=ml.prediction(self.s,a[0],'2024-02-26');self.model=b[0]
 def tearDown(self):self.f.tearDown()
 def test_hourly_alignment_does_not_modify_raw_and_respects_replay(self):
  c=wb.context(self.s,'market:shandong','2024-02-26',mid=self.baseline['payload']['model_id'],rid=self.baseline['id'],task_id='pv_day_ahead_reference')
  self.assertTrue(all(p['da_price']==c['points'][0]['da_price'] for p in c['points'][:4]))
  early=wb.context(self.s,'market:shandong','2024-02-26',mid=self.baseline['payload']['model_id'],rid=self.baseline['id'],task_id='pv_day_ahead_reference',mode='replay',until='00:30')
  self.assertIsNone(early['points'][0]['da_price'])
 def test_cutoff_projection_preserves_past_and_masks_future(self):
  b=wf.RevisionCommand(baseline_id=self.baseline['id'],model_id=self.model,date='2024-02-26',cutoff='12:00',actor='隔离测试',reason='核验截止后输入遮蔽和日前基线保留，不作为生产效果')
  jobs=self.s.db.execute('SELECT count(*) FROM ml_job').fetchone()[0];r=wf.project(self.s,b)
  self.assertEqual(r['updated_points'],1);self.assertEqual(r['unsupported_points'],47);self.assertTrue(all(p['revised']==p['baseline'] for p in r['points'][:48]));self.assertTrue(all(p['actual'] is None for p in r['points'][48:]))
  original=data_flow.source_version(self.s,self.baseline['source_hash']);changed=copy.deepcopy(original)
  for slot,row in changed[2][b.date].items():
   if slot>=44:
    for key in row:
     if isinstance(row[key],(int,float)) and key not in {'source_line','slot'}:row[key]=999999
  with patch('cecep_console.data_flow.source_version',return_value=changed):again=wf.project(self.s,b)
  self.assertEqual([p['revised'] for p in r['points']],[p['revised'] for p in again['points']]);self.assertEqual(self.s.db.execute('SELECT count(*) FROM ml_job').fetchone()[0],jobs)
  with self.assertRaises(ValueError):wf.project(self.s,b.model_copy(update={'date':'2024-02-27'}))
 def test_output_complete_does_not_mean_plan_ready(self):
  with TestClient(create_app()) as c:
   r=c.get('/api/v1/workspace/prediction-readiness',params=dict(record_id=self.baseline['id'],trading_date='2024-02-26'));self.assertEqual(r.status_code,200,r.text);d=r.json();self.assertTrue(d['output_complete']);self.assertFalse(d['research_plan_inputs_ready']);self.assertFalse(d['production_eligible'])
   replay=c.get('/api/v1/workspace/prediction-readiness',params=dict(record_id=self.baseline['id'],trading_date='2024-02-26',mode='replay',until='12:00')).json();self.assertLessEqual(replay['paired_points'],48)
