"""Additional authenticated initial-flow boundaries using explicit software fixtures.

No production accounts, business approvals, scientific results or model inference.
Shared authenticated setup is reused without re-running its existing test methods.
"""
import json
import os
import unittest
from unittest.mock import patch

from tests import test_energy_end_to_end_contract as authenticated
from tests import test_energy_analysis_workspace as analysis_fixtures
from cecep_console.energy_store import opened, digest
from cecep_console.energy_runtime import run_one
from cecep_console.model_settings import ModelSettings


class InitialFlowTests(unittest.TestCase):
    setUp = authenticated.AuthenticatedWorkflowTests.setUp
    tearDown = authenticated.AuthenticatedWorkflowTests.tearDown
    get = authenticated.AuthenticatedWorkflowTests.get
    post = authenticated.AuthenticatedWorkflowTests.post
    context = authenticated.AuthenticatedWorkflowTests.context
    create = authenticated.AuthenticatedWorkflowTests.create
    scope = staticmethod(authenticated.AuthenticatedWorkflowTests.scope)

    def selected(self):
        return self.context('2025-01-01', '2025-01-01T12:00:00Z')

    def request_scope(self, ctx):
        return {k: ctx[k] for k in ('source_id', 'day', 'cutoff', 'mode')}

    def policy(self, scope, roles=('reader',)):
        with opened(self.f.db) as c:
            principal = c.execute('SELECT actor FROM energy_job LIMIT 1').fetchone()[0]
        self.client.headers['x-knowledge-token'] = 'explicit-isolated-policy'
        return patch.dict(os.environ, {'CECEP_KNOWLEDGE_ACCESS_JSON': json.dumps({
            'explicit-isolated-policy': {'principal': principal, 'roles': roles,
                'scopes': [scope], 'visibilities': ['public', 'internal'],
                'environments': ['research', 'synthetic']}})})

    def test_authenticated_reader_reopens_but_cannot_save_or_confirm(self):
        ctx = self.selected(); plan = self.create(ctx); root = '/api/v1/energy/plans/' + plan['id']
        scope = self.request_scope(ctx)
        with self.policy(self.f.sid):
            self.assertEqual(self.get(root)['id'], plan['id'])
            reopened = self.post('/api/v1/energy/analysis-workspace', {**self.scope(ctx), 'module': 'pv_update'})
            self.assertEqual(reopened['plan_id'], plan['id'])
            missing = self.post('/api/v1/energy/analysis-workspace', {**self.scope(ctx), 'module': 'pv_day'})
            self.assertEqual(missing['state'], 'permission_required')
            for endpoint, payload in [
                (root + '/revise', {**scope, 'reason': '只读用户不能修改', 'changes': [{'start': plan['points'][2]['start'], 'pv': 0}]}),
                (root + '/archive', {**scope, 'confirmed': True, 'reason': '只读用户不能归档'}),
                (root + '/review', {**scope, 'observed_until': '2025-01-02T00:00:00Z'}),
                (root + '/research-values', {**scope, 'candidate': 'adopted', 'starts': [plan['points'][2]['start']],
                    'power_is_interval_average': True, 'include_gross': False, 'reason': '只读用户不能保存研究计算'}),
            ]:
                with self.subTest(endpoint=endpoint): self.post(endpoint, payload, expected=403)
        self.assertEqual(self.get(root)['points'], plan['points'])
        with opened(self.f.db) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM energy_archive').fetchone()[0], 0)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_review').fetchone()[0], 0)

    def test_authenticated_other_source_scope_cannot_read_saved_internal_plan(self):
        ctx = self.selected(); plan = self.create(ctx)
        with self.policy('unrelated-source-only'):
            endpoints = ['/api/v1/energy/plans/' + plan['id'] + suffix
                         for suffix in ('', '/graph', '/research-values', '/risk-actions', '/agent')]
            endpoints.append('/api/v1/energy/bundles/' + plan['bundle_id'])
            for endpoint in endpoints:
                with self.subTest(endpoint=endpoint):
                    result = self.client.get(endpoint)
                    self.assertEqual(result.status_code, 403, 'Unrelated source scope must not expose the saved internal plan')

    def test_analysis_retry_retains_bundle_after_later_result_and_date_switch(self):
        ctx = self.selected(); payload = {**self.scope(ctx), 'module': 'pv_day'}
        queued = self.post('/api/v1/energy/analysis-workspace', payload, key='initial-analysis-retry')
        fixed = self.get('/api/v1/energy/bundles/' + queued['bundle_id'])
        analysis_fixtures.AnalysisWorkspaceTests.new_run(self, 'pv_day', value=777)
        self.context('2025-01-02', '2025-01-02T12:00:00Z')
        retry = self.post('/api/v1/energy/analysis-workspace', payload, key='initial-analysis-retry')
        self.assertEqual(retry, queued)
        self.post('/api/v1/energy/analysis-workspace', {**payload, 'day': '2025-01-02'}, expected=409)
        with patch('cecep_console.energy_agent.load_settings', return_value=ModelSettings()):
            self.assertTrue(run_one(self.f.db))
        task = self.get('/api/v1/energy/tasks/' + queued['job_id'])
        self.assertEqual(task['state'], 'succeeded')
        plan = self.get('/api/v1/energy/plans/' + task['plan_id'])
        self.assertEqual(plan['points'][2]['pv'], fixed['points'][2]['predictions']['pv_day']['value'])
        self.assertNotEqual(plan['points'][2]['pv'], 777)
        reread = self.get('/api/v1/energy/bundles/' + queued['bundle_id'])
        for field in ('context_key', 'bundle_id', 'points', 'coverage'):
            self.assertEqual(reread[field], fixed[field])
        self.assertEqual(self.get('/api/v1/energy/tasks/' + queued['job_id']), task)

    def test_cancelled_agent_cannot_create_plan_archive_or_review_on_late_worker(self):
        ctx = self.selected()
        queued = self.post('/api/v1/energy/agent/tasks', {**self.scope(ctx), 'purpose': 'intraday',
            'skill': 'data_check', 'question': '只核对选中时段现有资料'})
        rid = queued['agent_run_id']
        cancelled = self.post('/api/v1/energy/agent/runs/' + rid + '/cancel', {}, key='initial-agent-cancel')
        self.assertEqual(self.post('/api/v1/energy/agent/runs/' + rid + '/cancel', {}, key='initial-agent-cancel'), cancelled)
        with patch('cecep_console.energy_agent.load_settings', return_value=ModelSettings()): run_one(self.f.db)
        result = self.get('/api/v1/energy/agent/runs/' + rid)
        self.assertEqual(result['status'], 'failed')
        task = self.get('/api/v1/energy/tasks/' + queued['job_id'])
        self.assertIn('停止', task['message'])
        with opened(self.f.db) as c:
            for table in ('energy_plan', 'energy_archive', 'energy_review'):
                self.assertEqual(c.execute('SELECT count(*) FROM ' + table).fetchone()[0], 0)

    def test_saved_plan_zero_negative_and_idempotency_are_not_default_money(self):
        ctx = self.selected(); plan = self.create(ctx); scope = self.request_scope(ctx); start = plan['points'][2]['start']
        revised = self.post('/api/v1/energy/plans/' + plan['id'] + '/revise', {**scope,
            'reason': '显式软件零功率和负价边界', 'changes': [{'start': start, 'pv': 0, 'price': -2}]})
        pid = revised['plan_id']; endpoint = '/api/v1/energy/plans/' + pid + '/research-values'
        body = {**scope, 'candidate': 'adopted', 'starts': [start], 'power_is_interval_average': True,
            'include_gross': True, 'gross_is_unsettled': True, 'reason': '明确平均功率假设与未扣费用毛额'}
        value = self.post(endpoint, body, key='initial-zero-money')
        self.assertEqual(value['estimated_energy_mwh'], 0)
        self.assertEqual(value['unsettled_gross_usd'], 0)
        self.assertEqual(value['points'][0]['price_usd_mwh'], -2)
        self.assertEqual(value['gross_count'], 1)
        self.assertEqual(value['missing'], [])
        self.assertIsNone(value['net_revenue']); self.assertFalse(value['formal_settlement'])
        self.assertEqual(self.post(endpoint, body, key='initial-zero-money'), value)
        self.post(endpoint, {**body, 'candidate': 'baseline'}, key='initial-zero-money', expected=422)
        for forbidden in ({'fee': 0}, {'price': 100}, {'power_is_interval_average': False}, {'gross_is_unsettled': False}):
            with self.subTest(forbidden=forbidden): self.post(endpoint, {**body, **forbidden}, expected=422)
        self.assertEqual(self.get(endpoint)['total'], 1)
        self.assertEqual(self.get('/api/v1/energy/plans/' + plan['id'])['points'], plan['points'])

    def test_corrected_source_does_not_reuse_old_predictions_or_replace_archive(self):
        ctx = self.selected(); plan = self.create(ctx); scope = self.request_scope(ctx)
        self.post('/api/v1/energy/plans/' + plan['id'] + '/archive', {**scope, 'confirmed': True, 'reason': '显式隔离固定原版本'})
        saved = self.get('/api/v1/energy/plans/' + plan['id'])
        preview = self.post('/api/v1/energy/data/corrections/preview', {'source_id': self.f.sid,
            'reason': '显式软件来源版本校验', 'changes': [{'start': '2025-01-01T10:00:00Z', 'field': 'solar_actual_mw',
                'value': 31, 'reason': '软件研究修正，非新增实测'}]})
        applied = self.post('/api/v1/energy/data/previews/' + preview['preview_id'] + '/confirm', {
            'confirmed': True, 'preview_hash': preview['preview_hash'], 'base_source_id': preview['base_source_id'],
            'reason': '隔离确认派生版本'})
        new = self.get('/api/v1/energy/context', {**scope, 'source_id': applied['new_source_id']})
        self.assertTrue(all(x['count'] == 0 for x in new['coverage']))
        result = self.post('/api/v1/energy/analysis-workspace', {**self.scope(new), 'module': 'pv_update'})
        self.assertEqual(result['state'], 'missing_predictions')
        self.assertNotIn('plan_id', result)
        self.assertEqual(digest(self.get('/api/v1/energy/plans/' + plan['id'])), digest(saved))


if __name__ == '__main__': unittest.main()
