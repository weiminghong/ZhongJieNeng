"""Deterministic risk behavior on explicit software examples, no business claims."""
import unittest

from cecep_console.energy_plan_risk import evaluate,price_anchor
from cecep_console.energy_workflow import mutate
from tests import test_energy_workflow as fixtures


class PlanRiskTests(unittest.TestCase):
    def point(self,**values):
        return {'start':'2025-01-01T13:00:00+00:00','end':'2025-01-01T14:00:00+00:00',
                'baseline_pv':20,'baseline_price':10,'pv':10,'price':12,'manual':{},**values}

    def evaluate(self,points,**extra):
        return evaluate(points,purpose='intraday',cutoff='2025-01-01T12:00:00Z',intent='decision',**extra)

    def test_warning_added_continues_and_resolves_by_new_values(self):
        first=self.evaluate([self.point()]);self.assertIn('lower_power_higher_price',[x['rule'] for x in first['warnings']])
        same=self.evaluate([self.point()],parent=first)
        self.assertTrue(all(w['transition']=='continuing' for w in same['warnings']))
        changed=self.evaluate([self.point(pv=20)],parent=same)
        self.assertIn('lower_power_higher_price',[x['rule'] for x in changed['resolved']])
        self.assertEqual(first['warnings'][0]['transition'],'new')
        self.assertEqual(changed['automatic_actions'],[])

    def test_started_intervals_do_not_become_new_execution_warnings(self):
        result=self.evaluate([self.point(start='2025-01-01T12:00:00Z')])
        self.assertEqual(result['evaluated_points'],0)

    def test_zero_negative_prices_and_missing_anchor_have_separate_semantics(self):
        result=self.evaluate([self.point(price=-2,price_anchor={'kind':'known_day_ahead_clearing','value':0},pv=22)])
        self.assertEqual([w['rule'] for w in result['warnings']],['higher_power_lower_price'])
        self.assertEqual(price_anchor({'actual_visible':False,'observation_values':{'dam_lmp':100},'predictions':{'price_day':{'value':2}}},purpose='intraday',mode='strict')['value'],2)

    def test_manual_revision_recomputes_and_keeps_original_snapshot(self):
        f=fixtures.EnergyFlow(methodName='runTest');f.setUp()
        try:
            pid=f.plan();before=f.details(pid);point=before['points'][2]
            result=mutate(f.db,'revise',pid,{**f.body,'reason':'软件验证自动风险变化',
                'changes':[{'start':point['start'],'pv':25}]},f.actor,'automatic-risk-revision')
            after=f.details(result['plan_id'])
            self.assertEqual(f.details(pid)['analysis'],before['analysis'])
            self.assertNotEqual(after['analysis']['adopted_risk']['reference_digest'],before['analysis']['adopted_risk']['reference_digest'])
            self.assertTrue(any(w['rule']=='adopted_value_changed' and w['start']==point['start'] for w in after['analysis']['adopted_risk']['warnings']))
            self.assertTrue(any(w['kind']=='adopted_risk' for w in after['evidence']))
            self.assertTrue(after['analysis']['counterfactual'])
        finally:f.tearDown()


if __name__=='__main__':unittest.main()
