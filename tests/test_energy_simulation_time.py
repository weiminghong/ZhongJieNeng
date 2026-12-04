"""Disclosure counterexamples; explicit software data, never model evidence."""
import copy
import json
import unittest

from cecep_console.energy_simulation_time import make_policy, disclose, disclosure_version


class SimulationTimeTests(unittest.TestCase):
    def setUp(self):
        self.policy = make_policy('2025-12-31')
        self.row = {'id': 'explicit-software-interval', 'start_at': '2025-12-31T06:00:00+00:00',
                    'end_at': '2025-12-31T07:00:00+00:00',
                    'values_json': json.dumps({'timestamp_utc': '2025-12-31T06:00:00Z',
                        'solar_da_forecast_mw': 10, 'solar_actual_mw': 12, 'load_actual_mw': 100,
                        'temperature_2m': 9, 'rt_lmp': -2, 'rt_lmp_last': 3,
                        'rt_lmp_std': 1, 'dam_lmp': 5, 'wind_rtd_forecast_mw': 8}),
                    'availability_json': '{}'}

    def test_day_ahead_never_sees_target_actual_weather_or_rt_statistics(self):
        result = disclose(self.row, '2025-12-30T12:00:00Z', self.policy)
        self.assertEqual(result['values']['solar_da_forecast_mw'], 10)
        for field in ('solar_actual_mw', 'load_actual_mw', 'temperature_2m', 'rt_lmp', 'rt_lmp_last', 'rt_lmp_std', 'dam_lmp'):
            self.assertIsNone(result['values'][field], field)
        self.assertEqual(result['evidence']['solar_da_forecast_mw']['basis'], 'declared_simulation_forecast_batch')
        self.assertIsNone(result['evidence']['solar_da_forecast_mw']['original_issued_at'])

    def test_current_hour_is_not_complete_at_its_start(self):
        before = disclose(self.row, '2025-12-31T06:00:00Z', self.policy)
        after = disclose(self.row, '2025-12-31T07:00:00Z', self.policy)
        for field in ('solar_actual_mw', 'temperature_2m', 'rt_lmp_last', 'wind_rtd_forecast_mw'):
            self.assertIsNone(before['values'][field])
            self.assertIsNotNone(after['values'][field])
        self.assertEqual(after['values']['rt_lmp'], -2)

    def test_clearing_is_a_separate_batch_from_target_hour_observation(self):
        at = disclose(self.row, '2025-12-30T18:00:00Z', self.policy)
        self.assertEqual(at['values']['dam_lmp'], 5)
        self.assertIsNone(at['values']['rt_lmp'])

    def test_prior_day_forecast_batch_is_known_but_prior_day_late_actual_is_not(self):
        row = {**self.row, 'start_at': '2025-12-30T20:00:00+00:00', 'end_at': '2025-12-30T21:00:00+00:00'}
        result = disclose(row, '2025-12-30T12:00:00Z', self.policy)
        self.assertEqual(result['values']['solar_da_forecast_mw'], 10)
        self.assertIsNone(result['values']['solar_actual_mw'])

    def test_unchanged_file_gets_a_new_visible_version_only_when_data_arrives(self):
        a = disclosure_version([self.row], '2025-12-31T06:00:00Z', self.policy)
        b = disclosure_version([self.row], '2025-12-31T06:30:00Z', self.policy)
        c = disclosure_version([self.row], '2025-12-31T07:00:00Z', self.policy)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_original_values_and_unknown_publication_remain_untouched(self):
        old = copy.deepcopy(self.row)
        disclose(self.row, '2025-12-31T07:00:00Z', self.policy)
        self.assertEqual(self.row, old)
        corrupt = {**self.policy, 'historical_publication_verified': True}
        with self.assertRaises(ValueError): disclose(self.row, '2025-12-31T07:00:00Z', corrupt)

    def test_simulated_batch_does_not_override_a_known_later_publication(self):
        row = {**self.row, 'availability_json': json.dumps({'solar_da_forecast_mw': {'issued_at': '2025-12-30T14:00:00Z'}})}
        self.assertIsNone(disclose(row, '2025-12-30T12:00:00Z', self.policy)['values']['solar_da_forecast_mw'])
        self.assertEqual(disclose(row, '2025-12-30T14:00:00Z', self.policy)['values']['solar_da_forecast_mw'], 10)


if __name__ == '__main__': unittest.main()
