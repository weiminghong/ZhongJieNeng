"""Counterexamples for legal simulation inputs, using software-only rows."""
import json
import unittest

from tests import test_energy_workflow as fixtures
from cecep_console.energy_simulation_time import make_policy
from cecep_console.energy_simulation_inputs import build_matrix
from cecep_console.energy_store import opened


class SimulationInputTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.EnergyFlow(methodName='runTest'); self.f.setUp()
        self.policy = make_policy('2025-01-02')
    def tearDown(self): self.f.tearDown()
    def build(self, rules, missing=False, hour=0):
        model = {'manifest': {'feature_names': list(rules), 'feature_sources': rules, 'online_missing_allowed': missing, 'feature_dtype': 'float64'}}
        with opened(self.f.db) as c:
            target = dict(c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at=?', (self.f.sid, f'2025-01-02T{hour:02d}:00:00+00:00')).fetchone())
            return build_matrix(c, self.f.sid, model, [target], '2025-01-01T12:00:00Z', self.policy)
    def test_future_actual_and_weather_do_not_enter_a_complete_vector(self):
        for field in ('solar_actual_mw', 'load_actual_mw', 'temperature_2m', 'rt_lmp'):
            result = self.build({'current': {'operation': 'direct', 'field': field}})
            self.assertFalse(result['ready']); self.assertIsNone(result['matrix'][0][0])
    def test_native_missing_support_does_not_excuse_an_unknown_transform(self):
        result = self.build({'current': {'operation': 'direct', 'field': 'solar_actual_mw'}}, missing=True)
        self.assertFalse(result['ready']); self.assertIsNone(result['matrix'][0][0])
        self.assertTrue(result['issues'][0]['future_information_withheld'])
        result = self.build({'mystery': {'operation': 'guess'}}, missing=True)
        self.assertFalse(result['ready'])
    def test_exact_lag_does_not_substitute_a_nearby_valid_hour(self):
        result = self.build({'previous': {'operation': 'lag', 'field': 'solar_actual_mw', 'hours': 24}}, missing=True)
        self.assertIsNone(result['matrix'][0][0])
        self.assertTrue(result['ready'])
        self.assertEqual(result['snapshots'][0]['evidence'][0]['source_rows'], [])
    def test_calendar_is_known_but_does_not_unlock_other_inputs(self):
        result = self.build({'hour': {'operation': 'calendar', 'component': 'hour'}}, hour=20)
        self.assertTrue(result['ready']); self.assertEqual(result['matrix'], [[20]])
        result = self.build({'hour': {'operation': 'calendar', 'component': 'hour'}, 'target_load': {'operation': 'direct', 'field': 'load_actual_mw'}}, hour=20)
        self.assertFalse(result['ready'])
    def test_rolling_definition_requires_original_minimum_and_ddof(self):
        result = self.build({'mean': {'operation': 'rolling', 'field': 'solar_actual_mw', 'hours': 24, 'stat': 'mean'}}, missing=True)
        self.assertFalse(result['ready']); self.assertTrue(result['issues'][0]['blocking'])


if __name__ == '__main__': unittest.main()
