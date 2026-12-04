import csv
import unittest

from cecep_console.energy_agent_tools import Tools
from cecep_console.energy_imports import import_original
from cecep_console.energy_skills import spec
from cecep_console.energy_store import opened,encoded
from cecep_console.energy_workflow import mutate
from cecep_console.knowledge_core import Access
from tests import test_energy_workflow as fixtures


class ReviewTargetTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow(methodName="runTest");self.f.setUp()
        with (self.f.root/'pred.csv').open() as f:rows=list(csv.reader(f))
        row=next(x for x in rows[1:] if x[0]=='2025-01-01T02:00:00+00:00')
        row[2]='0';row[3]='-100'
        self.f.write_csv('pred.csv',rows[0],rows[1:])
        for m in self.f.handoff['models']:m['reference_predictions']['sha256']=self.f.sha('pred.csv')
        self.f.hp.write_text(encoded(self.f.handoff),encoding='utf-8');import_original(self.f.hp,self.f.db)
        self.body=self.f.scope('2025-01-01');self.pid=self.f.plan(self.body,'separate-target-plan')
        mutate(self.f.db,'archive',self.pid,{**self.body,'confirmed':True,'reason':'隔离验证不同预测目标'},self.f.actor,'separate-target-archive')

    def tearDown(self):self.f.tearDown()

    def review(self,until,key):
        return mutate(self.f.db,'review',self.pid,{**self.body,'observed_until':until},self.f.actor,key)['review_id']

    def test_raw_residual_is_not_clipped_update_and_price_targets_differ(self):
        rid=self.review('2025-01-02T00:00:00Z','full-target-review')
        record=next(r for r in self.f.details(self.pid)['reviews'] if r['id']==rid)
        targets=record['metrics']['targets'];self.assertEqual(len(targets),8)
        self.assertEqual(targets['pv_residual']['count'],23)
        self.assertAlmostEqual(targets['pv_residual']['mae'],(22*2+102)/23)
        self.assertAlmostEqual(targets['pv_updated']['mae'],(22*2+22)/23)
        self.assertEqual(targets['price_day']['mae'],1)
        self.assertEqual(targets['price_spread']['mae'],0)
        self.assertEqual(targets['price_updated']['mae'],1)
        self.assertEqual(record['metrics']['protocol'],'separate_targets_v1')
        project=record['metrics']['project_metrics']
        self.assertEqual(project['contract'],'trading_application_metrics_v2')
        self.assertEqual(project['price_day']['mae'],1)
        self.assertEqual(project['spread_direction']['accuracy_percent'],100)
        self.assertEqual(project['revenue_acceptance']['state'],'missing')

    def test_partial_snapshot_remains_unchanged_after_append(self):
        early=self.review('2025-01-01T12:00:00Z','partial-target-review')
        original=next(r for r in self.f.details(self.pid)['reviews'] if r['id']==early)
        late=self.review('2025-01-02T00:00:00Z','later-target-review')
        record=self.f.details(self.pid)
        self.assertNotEqual(early,late)
        self.assertEqual(next(r for r in record['reviews'] if r['id']==early),original)
        self.assertEqual(original['metrics']['targets']['pv_updated']['count'],11)
        self.assertEqual(record['reviews'][0]['metrics']['targets']['pv_updated']['count'],23)

    def test_agent_reads_selected_snapshot_not_latest(self):
        early=self.review('2025-01-01T12:00:00Z','chosen-partial-review')
        self.review('2025-01-02T00:00:00Z','unchosen-latest-review')
        tool=Tools(self.f.db,{**self.body,'plan_id':self.pid,'review_id':early},Access(principal=self.f.actor))
        facts=tool.execute('read_review',{},spec('review'))['facts']
        count=next(f for f in facts if f['name']=='功率共同样本')
        self.assertEqual(count['value'],11)
        self.assertTrue(any(f['name']=='原始功率残差平均绝对误差' for f in facts))
        with self.assertRaises(ValueError):Tools(self.f.db,{**self.body,'plan_id':self.pid,'review_id':'not-this-review'},Access(principal=self.f.actor))


if __name__=='__main__':unittest.main()
