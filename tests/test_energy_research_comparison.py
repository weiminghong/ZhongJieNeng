"""Technical alternatives share a fixed plan and exactly matched observations."""
import unittest
from cecep_console.energy_research_comparison import compare
from cecep_console.energy_workflow import mutate
from tests import test_energy_workflow as fixtures


class ResearchComparisonTests(unittest.TestCase):
    def plan(self):
        return {'id':'fixture-plan','purpose':'intraday','points':[
            {'start':f'2025-01-01T0{i}:00:00Z','end':f'2025-01-01T0{i+1}:00:00Z',
             'baseline_pv':10,'updated_pv':12 if i==0 else None,'pv':11,
             'baseline_price':-2,'updated_price':0,'price':1} for i in range(2)]}

    def test_only_common_samples_compare_before_and_after(self):
        p=self.plan();r={'id':'review','plan_id':p['id'],'observed_until':'2025-01-01T02:00:00Z','samples':[
            {**x,'pv_actual':12 if i==0 else 100,'price_actual':0} for i,x in enumerate(p['points'])]}
        report=compare(p,r);paired=report['pairs'][0]
        self.assertEqual(paired['targets']['pv']['count'],1)
        self.assertEqual(paired['targets']['pv']['left_mae'],2)
        self.assertEqual(paired['targets']['pv']['right_mae'],0)
        self.assertEqual(paired['targets']['pv']['mae_change'],-2)
        self.assertEqual(paired['targets']['pv']['improved_count'],1)
        self.assertEqual(paired['targets']['pv']['estimated_energy_delta_mwh'],2)
        self.assertEqual(paired['targets']['price']['count'],2)
        self.assertEqual(paired['targets']['price']['target'],'实时实际小时价格')
        self.assertEqual(len(paired['targets']['pv']['excluded']),1)

    def test_without_review_only_adopted_differences_are_known(self):
        report=compare(self.plan());pv=report['pairs'][0]['targets']['pv']
        self.assertEqual(pv['covered_points'],1);self.assertEqual(pv['count'],0)
        self.assertIsNone(pv['mae_change']);self.assertFalse(report['formal_revenue'])
        self.assertEqual(report['pairs'][-1]['targets']['price']['delta_points'][0]['delta'],1)

    def test_day_ahead_does_not_include_intraday_or_use_rt_label(self):
        p=self.plan();p['purpose']='day_ahead';r=compare(p)
        self.assertEqual([c['key'] for c in r['candidates']],['baseline','adopted'])
        self.assertEqual(r['pairs'][0]['targets']['price']['target'],'日前实际小时价格')
        with self.assertRaises(ValueError):compare(p,{'id':'wrong','plan_id':'another','samples':[]})

    def test_appended_review_keeps_previous_comparison_and_exact_version(self):
        f=fixtures.EnergyFlow();f.setUp()
        try:
            pid=f.plan();p=f.details(pid)
            self.assertEqual(p['research_comparison']['plan_id'],pid)
            mutate(f.db,'archive',pid,{**f.body,'reason':'明确的软件固定版本','confirmed':True},f.actor,'technical-archive')
            early=mutate(f.db,'review',pid,{**f.body,'observed_until':'2025-01-01T12:00:00Z'},f.actor,'technical-review-early')['review_id']
            saved=next(r for r in f.details(pid)['reviews'] if r['id']==early)['research_comparison']
            mutate(f.db,'review',pid,{**f.body,'observed_until':'2025-01-02T00:00:00Z'},f.actor,'technical-review-late')
            result=f.details(pid)
            self.assertEqual(next(r for r in result['reviews'] if r['id']==early)['research_comparison'],saved)
            self.assertNotEqual(result['reviews'][0]['research_comparison']['samples_digest'],saved['samples_digest'])
        finally:f.tearDown()


if __name__=='__main__':unittest.main()
