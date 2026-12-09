from tests.report_instance_helpers import approve_all
"""Forecast review is independent of plan creation and human adoption."""
import json
import unittest
from unittest.mock import Mock, patch

from tests.test_energy_workflow import EnergyFlow
from cecep_console import energy_period_report as reports
from cecep_console.energy_period_forecasts import capture
from cecep_console.energy_store import opened, ident, now
from cecep_console.knowledge_core import Access


class ForecastReportTests(unittest.TestCase):
    def setUp(self):
        class Boundaries(EnergyFlow):
            def write_csv(self, name, headers, rows):
                if name == 'source.csv':
                    rows[1][1] = '0'
                    rows[2][2:5] = ['-3', '-1', '2']
                if name == 'pred.csv':
                    rows[2][4], rows[2][6] = '-2', '0'
                return super().write_csv(name, headers, rows)
        self.f = Boundaries(methodName='runTest'); self.f.setUp()
        reports.initialize(self.f.db)
        self.access = Access(principal=self.f.actor)
        self.body = dict(source_id=self.f.sid, period='day', date='2025-01-01', observed_until='2025-01-02T00:00:00Z', mode='reconstruction')

    def tearDown(self):
        self.f.tearDown()

    def run_job(self, job):
        tools = dict(mode='deterministic_tools_only', status='not_configured', summary='软件数据汇总', recommendations=[], risks=[], counterview=[])
        with patch('cecep_console.energy_runtime.task_access', return_value=self.access), patch('cecep_console.energy_guidance.analyze', return_value=tools), patch('cecep_console.energy_workflow.create_plan', side_effect=AssertionError('Must not fabricate a plan')):
            self.assertTrue(reports.run_one(self.f.db))
        with opened(self.f.db) as c:
            state = c.execute('SELECT state,result_id,error FROM energy_period_report_job WHERE id=?', (job['job_id'],)).fetchone()
            self.assertEqual(state['state'], 'succeeded', state['error'])
            report = reports.detail(c, state['result_id'])
            report['evidence'] = reports.report_evidence(c, report)
            return report

    def generate(self, key='forecast-report-test'):
        return self.run_job(reports.enqueue(self.f.db, self.body, self.f.actor, key, self.access))

    def test_no_plan_archive_or_stage_review_is_required_or_created(self):
        report = self.generate()
        self.assertEqual(report['body']['scope_kind'], 'forecast_only')
        self.assertEqual(report['body']['covered_hours'], 24)
        self.assertEqual(report['body']['metrics']['power_day']['count'], 23)
        self.assertEqual(report['body']['metrics']['price_revision']['count'], 24)
        self.assertEqual(report['body']['metrics']['power_adoption']['count'], 0)
        self.assertEqual(report['evidence']['points'], [])
        self.assertEqual(len(report['evidence']['forecasts']), 24)
        with opened(self.f.db) as c:
            for table in ('energy_plan', 'energy_archive', 'energy_review', 'energy_period_report_input'):
                self.assertEqual(c.execute('SELECT count(*) FROM '+table).fetchone()[0], 0)

    def test_zero_negative_and_missing_observations_keep_their_roles(self):
        rows = self.generate()['evidence']['forecasts']
        self.assertIsNone(rows[0]['pv_actual'])
        self.assertEqual(rows[1]['pv_actual'], 0)
        self.assertEqual(rows[2]['baseline_price'], -2)
        self.assertEqual(rows[2]['updated_price'], 0)
        self.assertEqual(rows[2]['day_price_actual'], -3)
        self.assertEqual(rows[2]['rt_price_actual'], -1)
        self.assertTrue(all(r['pv'] is None and r['price'] is None and not r['manual'] for r in rows))

    def test_partial_observation_does_not_reveal_future_actuals(self):
        self.body['observed_until'] = '2025-01-01T12:00:00Z'
        report = self.generate()
        self.assertEqual(report['body']['covered_hours'], 12)
        for row in report['evidence']['forecasts']:
            if row['end'] > report['observed_until']:
                self.assertTrue(all(row[k] is None for k in ('pv_actual', 'day_price_actual', 'rt_price_actual', 'spread_actual')))

    def test_request_retry_and_processing_keep_original_forecast_selection(self):
        job = reports.enqueue(self.f.db, self.body, self.f.actor, 'frozen-forecast-request', self.access)
        with opened(self.f.db, write=True) as c:
            original = dict(c.execute("SELECT * FROM energy_run WHERE source_id=? AND module='pv_day' AND day='2025-01-01'", (self.f.sid,)).fetchone())
            saved = c.execute('SELECT * FROM energy_prediction WHERE run_id=?', (original['id'],)).fetchall()
            original.update(id=ident('run'), created_at=now(), request_key='newer-forecast-software-fixture')
            c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in original)+')', list(original.values()))
            for p in saved:
                c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)', (original['id'], p['start_at'], p['end_at'], 200, None, None, 200, None, None))
        self.assertEqual(reports.enqueue(self.f.db, self.body, self.f.actor, 'frozen-forecast-request', self.access), job)
        report = self.run_job(job)
        self.assertEqual(report['evidence']['forecasts'][0]['baseline_pv'], 18)

    def test_one_saved_module_is_sufficient(self):
        with opened(self.f.db) as c:
            proxy = Mock(wraps=c)
            def execute(sql, args=()):
                cursor = c.execute(sql, args)
                if sql.startswith('SELECT * FROM energy_run WHERE source_id=? AND day=? AND mode=?'):
                    return [r for r in cursor if r['module'] == 'pv_day']
                return cursor
            proxy.execute.side_effect = execute
            scope = reports.normalize(c, self.body)
            snapshot = capture(proxy, scope)
            result = reports.calculate(c, scope, [], [], {}, snapshot)
        self.assertEqual(len(snapshot['runs']), 1)
        self.assertEqual(result['metrics']['power_day']['count'], 23)
        self.assertEqual(result['covered_hours'], 23)

    def test_missing_strict_timing_produces_quality_review_not_a_plan_gate(self):
        self.body['mode'] = 'strict'
        report = self.generate()
        self.assertEqual(report['body']['scope_kind'], 'quality_only')
        self.assertEqual(report['body']['covered_hours'], 0)
        self.assertIsNone(report['body']['metrics']['power_day']['before_mae'])

    def test_current_round_never_borrows_historical_recorded_predictions(self):
        with opened(self.f.db) as c:
            scope = reports.normalize(c, self.body)
            scope['simulation_id'] = 'explicit-current-round'
            session = dict(id=scope['simulation_id'], day='2025-01-01', model_ids={}, policy={'policy_hash':'explicit-policy'})
            with patch('cecep_console.energy_simulation.get_session', return_value=session), patch('cecep_console.energy_simulation_time.disclose', side_effect=lambda row, at, policy: {'values':json.loads(row['values_json'])}):
                snapshot = capture(c, scope)
        self.assertEqual(snapshot['runs'], [])
        self.assertTrue(all(p['baseline_pv'] is None and p['updated_price'] is None for p in snapshot['points']))

    def test_missing_raw_hour_preserves_forecast_without_filling_an_actual(self):
        with opened(self.f.db) as c:
            scope = reports.normalize(c, self.body)
            proxy = Mock(wraps=c)
            def execute(sql, args=()):
                cursor = c.execute(sql, args)
                return [r for r in cursor if r['start_at'][11:16] != '02:00'] if sql.startswith('SELECT * FROM energy_interval WHERE source_id=? AND substr') else cursor
            proxy.execute.side_effect = execute
            snapshot = capture(proxy, scope)
        row = snapshot['points'][2]
        self.assertTrue(row['missing_source_record'])
        self.assertEqual(row['baseline_price'], -2)
        self.assertIsNone(row['day_price_actual'])
        self.assertIsNone(row['rt_price_actual'])

    def test_forecast_only_report_and_lesson_reopen_from_database(self):
        report = self.generate()
        reports.confirm(self.f.db, report['id'], {'confirmed':True, 'opinion':'隔离软件核验：预测复盘可独立归档', 'content_hash':report['content_hash'],'workspace_hash':approve_all(self.f.db,report,self.f.actor,self.access)}, self.f.actor, 'forecast-only-archive', self.access)
        reports.keep_lesson(self.f.db, report['id'], {'section_key':'prediction', 'conclusion':'uncertain', 'conditions':'仅本报告已配对的出力与电价时段', 'reason':'保存分时核对结论，其他日期继续观察', 'confirmed':True}, self.f.actor, 'forecast-only-lesson', self.access)
        with opened(self.f.db) as c:
            reread = reports.detail(c, report['id'])
            self.assertEqual(reread['archive']['opinion'], '隔离软件核验：预测复盘可独立归档')
            self.assertEqual(reread['lessons'][0]['conditions'], '仅本报告已配对的出力与电价时段')
            self.assertEqual(reports.report_evidence(c, reread)['status'], 'verified')
            self.assertEqual(c.execute('SELECT count(*) FROM energy_plan').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
