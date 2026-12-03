"""Explicit source selections must agree with saved prediction and plan objects."""
import unittest
from tests import test_scoped_api as fixtures


class ScopedSourceBoundaryTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ScopedApiTests();self.f.setUp();self.addCleanup(self.f.tearDown);self.client=self.f.client;self.c=self.f.f.c
  self.f.ahead();self.plan=self.f.command('plan').json()
  # A second processing batch within the approved source family is still a
  # separate user-selected snapshot; it must not silently resolve to batch one.
  with self.c:
   self.c.execute("INSERT INTO processing_batch SELECT 'other-batch',source_version_id,'second_processing_snapshot',field_contract_json,created_at FROM processing_batch WHERE id='batch'")
   self.c.execute("INSERT INTO standard_interval SELECT 'other:'||id,'other-batch',raw_interval_id,trading_date,slot,start_at,end_at,holiday,weekend FROM standard_interval WHERE batch_id='batch' AND trading_date='2025-11-29'")
  self.args=dict(day='2025-11-29',cutoff_at='2025-11-28T09:00:00+08:00')
  context=self.client.get('/api/v1/simulation/context',params=dict(self.args,batch_id='batch')).json()
  self.task=next(t for t in context['tasks'] if t['id']=='pv_day_ahead_reference')
 def test_explicit_other_batch_cannot_read_prediction_under_wrong_source(self):
  args=dict(self.args,task_id=self.task['id'],run_id=self.task['run_id'],slot=48)
  current=self.client.get('/api/v1/simulation/point',params=dict(args,batch_id='batch'))
  self.assertEqual(current.status_code,200,current.text)
  wrong=self.client.get('/api/v1/simulation/point',params=dict(args,batch_id='other-batch'))
  self.assertEqual(wrong.status_code,400,wrong.text[:300])
 def test_saved_plan_does_not_override_explicit_other_batch(self):
  wrong=self.client.get('/api/v1/simulation/context',params=dict(self.args,batch_id='other-batch',plan_version_id=self.plan['version_id']))
  self.assertEqual(wrong.status_code,400,wrong.text[:300])
  restored=self.client.get('/api/v1/simulation/context',params=dict(self.args,plan_version_id=self.plan['version_id']))
  self.assertEqual(restored.status_code,200,restored.text)
  self.assertEqual(restored.json()['scope']['batch_id'],'batch')
 def test_plan_lists_and_home_counts_stay_in_selected_batch(self):
  current=self.client.get('/api/v1/simulation/context',params=dict(self.args,batch_id='batch'))
  self.assertEqual(current.status_code,200,current.text)
  self.assertEqual([p['id'] for p in current.json()['plans']],[self.plan['version_id']])
  other=self.client.get('/api/v1/simulation/context',params=dict(self.args,batch_id='other-batch'))
  self.assertEqual(other.status_code,200,other.text)
  self.assertEqual(other.json()['plans'],[])
  self.assertEqual(other.json()['summary']['pending_plans'],0)
  self.assertEqual(other.json()['summary']['pending_reviews'],0)
