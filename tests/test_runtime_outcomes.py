"""Automatic status describes saved results and failures, not just file changes."""
import unittest
from cecep_console import foundation_scheduler as scheduler,foundation_scope as scopes,task_catalog as tc
from tests import test_foundation_input_versions as fixtures


class RuntimeOutcomeTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.FoundationInputVersionsTests();self.f.setUp();self.addCleanup(self.f.tearDown)
 def test_failed_task_never_reports_unchanged_success(self):
  def partial(payload,data):
   if payload['task']==tc.PRICE_TASK:raise ValueError('现有价格模型执行失败')
   return self.f.predict(payload,data)
  one=scheduler.tick(self.f.model,partial)
  self.assertTrue(any(t['state']=='failed' for t in one['tasks']))
  self.assertEqual(one['input_state'],'partially_ready')
  calls=list(self.f.calls)
  two=scheduler.tick(self.f.model,partial)
  self.assertEqual(two['input_state'],'partially_ready')
  self.assertEqual(self.f.calls,calls,'未到重试时点，其他保存结果仍然复用')
 def test_queued_work_is_not_reported_as_saved_results(self):
  for day in ('2025-11-04','2025-11-05','2025-11-06','2025-11-07'):
   sid=scopes.ensure(scopes.BusinessScope(day,day+'T12:00+08:00'),self.f.c,self.f.batch)
   with self.f.c:scheduler.enqueue(self.f.c,sid,[t for t,s in tc.TASKS.items() if not s['intraday']],self.f.model)
  outcome=scheduler.tick(self.f.model,self.f.predict)
  self.assertTrue(outcome['tasks'])
  self.assertTrue(all(t['state']=='queued' for t in outcome['tasks']))
  self.assertEqual(outcome['input_state'],'queued')
