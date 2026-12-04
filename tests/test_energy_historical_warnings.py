"""API分支夹具：历史回看不能调用当前风险计算；不调用模型或写正式数据。"""
from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from cecep_console import energy_risk_api


class HistoricalWarningsTests(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.access = Mock()
        with patch('cecep_console.energy_online_api.attach'):
            energy_risk_api.attach(self.app, Path('fixture-only.sqlite3'), self.access)
        self.client = TestClient(self.app)
        self.ctx = dict(source_id='fixture', day='2025-12-30', cutoff='2025-12-31T00:00:00Z', mode='reconstruction', context_key='historical-fixture')

    def call(self):
        return self.client.get('/api/v1/energy/forecast-warnings', params={**{key: self.ctx[key] for key in ('source_id','day','cutoff','mode')}, 'purpose':'intraday'})

    def test_historical_forecast_has_no_current_risk_alerts(self):
        with patch.object(energy_risk_api, 'opened', return_value=nullcontext(object())), patch('cecep_console.energy_context.checked_context', return_value=self.ctx), patch('cecep_console.energy_forecast_risk.report', side_effect=AssertionError('不得把历史偏差作为当前风险')) as legacy:
            response = self.call()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['warnings'], [])
        self.assertFalse(response.json()['active'])
        self.assertEqual(response.json()['record_kind'], 'history')
        legacy.assert_not_called()
        self.access.assert_called_once()

    def test_simulation_uses_its_bound_risk_branch(self):
        current = {**self.ctx, 'simulation': {'id':'explicit-api-fixture'}}
        connection=Mock(); connection.execute.return_value.fetchone.return_value=None
        expected = {'warnings':[], 'purpose':'intraday', 'scope':{'simulation_id':'explicit-api-fixture'}}
        with patch.object(energy_risk_api, 'opened', return_value=nullcontext(connection)), patch('cecep_console.energy_context.checked_context', return_value=current), patch('cecep_console.energy_simulation_risk.report', return_value=expected) as simulation, patch('cecep_console.energy_forecast_risk.report', side_effect=AssertionError('不得回退历史结果')):
            response = self.call()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['scope']['simulation_id'], 'explicit-api-fixture')
        simulation.assert_called_once_with(current, 'intraday', None)

    def test_authentication_precedes_record_reading(self):
        self.access.side_effect = HTTPException(status_code=403, detail='无读取权限')
        with patch.object(energy_risk_api, 'opened') as opened:
            response = self.call()
        self.assertEqual(response.status_code, 403)
        opened.assert_not_called()


if __name__ == '__main__':
    unittest.main()
