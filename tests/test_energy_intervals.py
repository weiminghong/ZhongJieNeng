"""Arithmetic and target checks only, never model coverage guarantees."""
import unittest
from cecep_console.energy_intervals import shared_interval,matched_interval_metrics


class IntervalTests(unittest.TestCase):
    def test_power_residual_and_adopted_power_are_not_same_interval(self):
        q={'q10':-20,'q50':-8,'q90':-1}
        residual=shared_interval('pv_update',q,baseline=10,measure='correction')
        updated=shared_interval('pv_update',q,baseline=10)
        self.assertEqual((residual['q10'],residual['q50'],residual['q90']),(-20,-8,-1))
        self.assertEqual((updated['q10'],updated['q50'],updated['q90']),(0,2,9))
        self.assertFalse(updated['baseline_uncertainty_included'])
        self.assertEqual(updated['raw'],q)

    def test_missing_price_baseline_does_not_invent_rt_interval(self):
        q={'q10':-3,'q50':-2,'q90':1}
        missing=shared_interval('price_update',q)
        self.assertFalse(missing['available'])
        raw=shared_interval('price_update',q,measure='correction')
        self.assertEqual(raw['target'],'实时减日前价差')
        derived=shared_interval('price_update',q,baseline=-10)
        self.assertEqual(derived['q10'],-13)
        self.assertEqual(derived['origin'],'derived_reference')
        self.assertFalse(derived['confidence_claim'])

    def test_missing_invalid_quantiles_remain_unavailable(self):
        for q in ({'q10':None,'q50':0,'q90':1},{'q10':2,'q50':1,'q90':3}):
            self.assertFalse(shared_interval('price_day',q)['available'])

    def test_coverage_uses_only_same_target_visible_actual_and_keeps_zero(self):
        interval=shared_interval('pv_day',{'q10':-1,'q50':0,'q90':2})
        points=[{'display_interval':interval,'actual_visible':True,'actual':0},
                {'display_interval':interval,'actual_visible':True,'actual':3},
                {'display_interval':interval,'actual_visible':False,'actual':1},
                {'display_interval':interval,'actual_visible':True,'actual':None}]
        result=matched_interval_metrics(points)
        self.assertEqual(result['count'],2)
        self.assertEqual(result['empirical_coverage_percent'],50)
        self.assertEqual(result['mean_width'],2)
        self.assertFalse(result['calibrated']);self.assertFalse(result['coverage_guaranteed'])
        self.assertIsNone(matched_interval_metrics([])['empirical_coverage_percent'])


if __name__=='__main__':unittest.main()
