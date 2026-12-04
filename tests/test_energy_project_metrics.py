"""Software examples of the supplied formulas, not measured project gains."""
import math
import unittest

from cecep_console.energy_project_metrics import (
    electricity_accuracy, forecast_error, matched_comparison, review_metrics, spread_direction,
)


class ProjectMetricTests(unittest.TestCase):
    def test_energy_uses_duration_not_average_of_percent_errors(self):
        result = electricity_accuracy([(8, 10, .25), (18, 20, 1)])
        self.assertEqual(result["actual_mwh"], 22.5)
        self.assertAlmostEqual(result["accuracy_percent"], 100*(1-2.5/22.5))
        self.assertIsNone(electricity_accuracy([(0, 0, 1)])["accuracy_percent"])
        self.assertEqual(electricity_accuracy([(100, 10, 1)])["accuracy_percent"], -800)

    def test_direction_zero_keeps_denominator_and_sign_reversal_is_invariant(self):
        pairs = [(2, 1), (-2, -1), (0, 0), (2, -1)]
        result = spread_direction(pairs)
        self.assertEqual(result["accuracy_percent"], 50)
        self.assertEqual(result["count"], 4)
        self.assertEqual(result["zero_count"], 1)
        self.assertEqual(result, spread_direction([(-p, -a) for p, a in pairs]))

    def test_price_negative_and_zero_are_valid_and_nonfinite_are_not(self):
        self.assertEqual(forecast_error([(-10, -12), (0, 2), (True, 1), (math.inf, 2)]),
                         {"count": 2, "mae": 2, "rmse": 2})

    def test_neutral_threshold_uses_actual_spread_and_retains_its_basis(self):
        result=spread_direction([(10,.1),(.1,10),(-1,-1),(0,0)],neutral_threshold=.5,basis='明确的软件口径示例')
        self.assertEqual(result['count'],2)
        self.assertEqual(result['neutral_count'],2)
        self.assertEqual(result['accuracy_percent'],100)
        self.assertEqual(result['paired_count'],4)
        with self.assertRaises(ValueError):spread_direction([(1,1)],neutral_threshold=.5)

    def test_improvement_uses_common_points_and_does_not_divide_zero(self):
        result = matched_comparison([(4, 3, 2), (100, None, 0)])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["mae_reduction_percent"], 50)
        self.assertEqual(result["rmse_reduction_percent"], 50)
        self.assertIsNone(matched_comparison([(0, 1, 0)])["mae_reduction_percent"])

    def test_review_keeps_raw_negative_power_out_of_electricity(self):
        result = review_metrics([
            {"start": "2025-01-01T00:00:00Z", "end": "2025-01-01T01:00:00Z",
             "baseline_pv": 10, "updated_pv": 9, "raw_pv_actual": 8,
             "baseline_price": 4, "updated_price": 2, "rt_price_actual": 2,
             "day_price_actual": 3, "spread": -2, "spread_actual": -1},
            {"start": "2025-01-01T01:00:00Z", "end": "2025-01-01T02:00:00Z",
             "baseline_pv": 0, "updated_pv": 0, "raw_pv_actual": -1},
        ])
        self.assertEqual(result["power_revision"]["baseline"]["count"], 1)
        self.assertEqual(result["power_revision"]["accuracy_change_percentage_points"], 12.5)
        self.assertEqual(result["price_revision"]["mae_reduction_percent"], 100)
        self.assertEqual(result["enterprise_acceptance"]["state"], "missing")
        self.assertEqual(result["revenue_acceptance"]["state"], "missing")


if __name__ == "__main__":
    unittest.main()
