"""Explicit synthetic software fixtures, never measured CAISO results."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from cecep_console import energy_ingest as ingest
from cecep_console import energy_quality_navigation as quality
from cecep_console.energy_quality_navigation_api import attach
from cecep_console.energy_contracts import MODULES
from cecep_console.energy_context import freeze
from cecep_console.energy_store import encoded, initialize, opened
from cecep_console.energy_views import context
from cecep_console.knowledge_core import Access


class QualityNavigationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / 'synthetic.sqlite3'
        initialize(self.db)
        self.access = Access(principal='test:reader', roles=('reader',), environments=('research', 'synthetic'))
        self.sid = 'synthetic-source'
        self.at = '2025-01-04T00:00:00+00:00'
        self.fields = [
            dict(key='timestamp_utc', name='原始时间', unit='UTC', role='timestamp', group='identity'),
            dict(key='solar_actual_mw', name='光伏实际功率', unit='MW', role='actual', group='power'),
            dict(key='dam_lmp', name='日前价格', unit='USD/MWh', role='actual', group='price'),
            dict(key='rt_lmp', name='实时价格', unit='USD/MWh', role='actual', group='price'),
            dict(key='temperature_2m', name='温度', unit='°C', role='reanalysis', group='weather'),
            dict(key='unused', name='仅背景字段', unit='MW', role='actual', group='load'),
            dict(key='node', name='位置', unit='标识', role='attribute', group='identity'),
        ]
        meta = {'name': '显式合成质量夹具', 'source_mode': 'synthetic', 'fields': self.fields,
                'row_count': 48, 'start': '2025-01-01T00:00:00+00:00', 'end': '2025-01-03T00:00:00+00:00',
                'time_column': 'timestamp_utc', 'relative_path': 'synthetic.csv', 'sha256': 'synthetic-hash',
                'timezone': 'UTC', 'currency': 'USD', 'interval_minutes': 60,
                'asset_root': str(self.root), 'known_gaps': ['显式合成软件测试，非真实测量']}
        self.times = []
        with opened(self.db, write=True) as c:
            c.execute('INSERT INTO energy_source VALUES(?,?,?,?,?)', (self.sid, self.at, 'synthetic-hash', 'synthetic-meta', encoded(meta)))
            for i in range(48):
                start = datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(hours=i)
                stamp, end = start.isoformat(), (start + timedelta(hours=1)).isoformat()
                self.times.append(stamp)
                values = dict(timestamp_utc=stamp, solar_actual_mw=None if i == 0 else 0 if i == 1 else -2 if i == 2 else 25,
                              dam_lmp=-10 if i == 0 else 20, rt_lmp=21, temperature_2m=None if i == 4 else 12,
                              unused=None if i < 8 else 9, node='synthetic-node')
                original = {k: '' if v is None else str(v) for k, v in values.items()}
                c.execute('INSERT INTO energy_interval VALUES(?,?,?,?,?,?,?,?,?,?)',
                          ('cell-'+str(i), self.sid, stamp, end, None, None, i+2, encoded(original), encoded(values), '{}'))
            features = {'pv_day': ['solar_actual_mw_lag_2h', 'hour'], 'pv_update': ['temperature_2m', 'solar_da_model_pred_mw'],
                        'price_day': ['dam_lmp_lag_1h', 'hour'], 'price_update': ['temperature_2m_roll_2h_mean', 'dam_lmp_model_pred']}
            for module in MODULES:
                manifest = {'feature_names': features[module], 'feature_count': len(features[module]),
                            'reference_predictions': {'rows': 48}, 'model_dependencies': MODULES[module]['dependencies']}
                c.execute('INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)',
                          ('model-'+module, self.at, module, self.sid, '显式合成模型', 'recorded_only', encoded(manifest)))
                for day in ('2025-01-01', '2025-01-02'):
                    rid = module+'-'+day
                    parent = MODULES[module]['dependencies']
                    baseline = parent[0]+'-'+day if parent else None
                    c.execute('INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                              (rid, self.at, self.sid, 'model-'+module, module, day, self.at, 'reconstruction', 'recorded',
                               baseline, 'synthetic', '{}', '[]', rid))
                    for stamp in [t for t in self.times if t[:10] == day]:
                        if module == 'price_update' and stamp == self.times[6]:
                            continue
                        end = (datetime.fromisoformat(stamp) + timedelta(hours=1)).isoformat()
                        c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',
                                  (rid, stamp, end, 10, None, None, 10, None, None))

    def tearDown(self):
        self.temp.cleanup()

    def body(self, **extra):
        args = dict(source_id=self.sid, day='2025-01-01', cutoff=self.at, mode='reconstruction')
        args.update(extra)
        with opened(self.db) as c:
            ctx = context(c, args['source_id'], args['day'], args['cutoff'], args['mode'])
        args.setdefault('context_key', ctx['context_key'])
        return args

    def read(self, body=None, **kwargs):
        return quality.navigation(self.db, body or self.body(), access=self.access, **kwargs)

    def append_run(self, module, features):
        with opened(self.db, write=True) as c:
            model = list(c.execute('SELECT * FROM energy_model WHERE id=?', ('model-'+module,)).fetchone())
            model[0] += '-new'
            manifest = json.loads(model[-1])
            manifest['feature_names'] = features
            manifest['feature_count'] = len(features)
            model[-1] = encoded(manifest)
            c.execute('INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)', model)
            run = list(c.execute('SELECT * FROM energy_run WHERE id=?', (module+'-2025-01-01',)).fetchone())
            original = run[0]
            run[0] += '-new'
            run[3] = model[0]
            run[-1] += '-new'
            c.execute('INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)', run)
            for point in c.execute('SELECT * FROM energy_prediction WHERE run_id=?', (original,)).fetchall():
                values = list(point)
                values[0] = run[0]
                c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)', values)
        return run[0]

    def test_distribution_and_all_pages_reconcile_without_writes(self):
        before = hashlib.sha256(self.db.read_bytes()).hexdigest()
        r = self.read()
        self.assertEqual(r['source_mode'], 'synthetic')
        self.assertEqual(r['summary']['cell_count'], 24*7)
        self.assertEqual(next(x['count'] for x in r['summary']['distribution'] if x['key'] == 'invalid'), 0)
        self.assertEqual(sum(x['count'] for x in r['summary']['distribution']), 24*7)
        self.assertEqual(r['summary']['finding_cell_count'], 11)
        self.assertEqual(r['issues']['total'], 11)
        rows = [x for p in range(r['issues']['pages']) for x in self.read(page=p)['issues']['items']]
        self.assertEqual(len({(x['start'], x['field']) for x in rows}), 11)
        self.assertEqual(r['registered_issues']['total'], 0)
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).hexdigest(), before)

    def test_zero_negative_price_and_pv_clipping_are_distinct(self):
        r = self.read(self.body(selected_start=self.times[0], field='dam_lmp'))
        self.assertEqual(r['cells']['items'][0]['value'], -10)
        self.assertIn('不自动判错', r['cells']['items'][0]['note'])
        self.assertEqual(r['issues']['total'], 0)
        zero = self.read(self.body(selected_start=self.times[1], field='solar_actual_mw'))['cells']['items'][0]
        self.assertEqual(zero['state'], 'zero')
        self.assertEqual(zero['value'], 0)
        pv = self.read(self.body(selected_start=self.times[2], field='solar_actual_mw'))['cells']['items'][0]
        self.assertEqual((pv['value'], pv['original'], pv['pv_comparison']), (-2, '-2', 0))

    def test_real_dependencies_lag_and_bound_baseline_not_all_tasks(self):
        r = self.read(self.body(selected_start=self.times[0], field='solar_actual_mw'))
        self.assertEqual({t['module'] for t in r['issues']['items'][0]['affected_tasks']}, {'pv_day', 'pv_update'})
        self.assertEqual({e['target_start'] for e in r['evidence']['items']}, {self.times[2]})
        self.assertEqual({e['kind'] for e in r['evidence']['items']}, {'input_window', 'bound_baseline'})
        self.assertTrue(all(e['raw_jump']['selected_start'] == self.times[0] for e in r['evidence']['items']))
        self.assertTrue(all(e['prediction_jump']['selected_start'] == self.times[2] for e in r['evidence']['items']))
        self.assertFalse(next(t for t in r['tasks'] if t['module'] == 'price_day')['affected_cell_count'])

    def test_rolling_window_is_half_open_and_missing_prediction_separate(self):
        r = self.read(self.body(selected_start=self.times[4], field='temperature_2m'))
        direct = [e for e in r['evidence']['items'] if e['module'] == 'price_update']
        self.assertEqual({e['target_start'] for e in direct}, {self.times[5]})
        self.assertNotIn(self.times[4], {e['target_start'] for e in direct})
        whole = self.read()
        task = next(t for t in whole['tasks'] if t['module'] == 'price_update')
        self.assertEqual((task['prediction_count'], task['missing_prediction_count']), (23, 1))

    def test_background_missingness_has_no_causal_edges(self):
        r = self.read(self.body(field='unused'))
        self.assertEqual(r['issues']['total'], 8)
        self.assertEqual(r['evidence']['total'], 0)
        self.assertTrue(all(x['dependency_state'] == 'background' for x in r['issues']['items']))
        self.assertFalse(r['causal_attribution'])

    def test_cutoff_hides_value_sign_and_original_without_faking_missing(self):
        r = self.read(self.body(selected_start=self.times[2], cutoff=self.times[2], field='solar_actual_mw'))
        cell = r['cells']['items'][0]
        self.assertEqual(cell['state'], 'not_visible')
        self.assertIsNone(cell['value'])
        self.assertIsNone(cell['original'])
        self.assertIsNone(cell['pv_comparison'])
        self.assertEqual(r['issues']['total'], 0)
        strict = self.read(self.body(mode='strict', field='solar_actual_mw'))
        self.assertTrue(all(x['state'] == 'not_visible' for x in strict['cells']['items']))
        self.assertTrue(all(t['missing_prediction_count'] == 24 for t in strict['tasks']))

    def test_existing_opinion_reused_not_automatically_created(self):
        body = self.body(field='unused', selected_start=self.times[0])
        self.assertEqual(self.read(body)['registered_issues']['total'], 0)
        issue = ingest.record_issue(self.db, {'source_id': self.sid, 'start': self.times[0], 'field': 'unused', 'reason': '显式合成夹具问题'}, 'test:editor', 'synthetic-issue')['issue_id']
        ingest.record_opinion(self.db, issue, {'source_id': self.sid, 'decision': 'noted', 'reason': '显式合成夹具意见'}, 'test:editor', 'synthetic-opinion')
        r = self.read(body)
        self.assertEqual(r['issues']['total'], 1)
        self.assertEqual(r['registered_issues']['total'], 1)
        self.assertEqual(r['registered_issues']['items'][0]['state_name'], '已记录意见')
        self.assertEqual(r['registered_issues']['items'][0]['opinion_target']['issue_id'], issue)

    def test_pagination_search_and_field_group_selection_are_independent(self):
        r = self.read(page=1, field_page=1, cell_page=2, registered_page=8)
        for key in ('issues', 'fields', 'cells', 'registered_issues', 'evidence', 'plans'):
            self.assertLessEqual(len(r[key]['items']), 5)
        self.assertEqual(r['cells']['page'], 2)
        self.assertEqual(r['fields']['page'], 1)
        self.assertEqual(r['issues']['page'], 1)
        self.assertEqual(self.read(query='仅背景')['issues']['total'], 8)
        self.assertEqual(self.read(cell_state='zero')['cells']['total'], 1)
        self.assertEqual(self.read(self.body(group='weather'))['summary']['cell_count'], 24)
        with self.assertRaises(ValueError):
            self.read(self.body(group='weather', field='dam_lmp'))

    def test_different_day_and_source_cannot_reuse_context_or_parent_predictions(self):
        old = self.body()
        with self.assertRaises(ValueError):
            self.read({**old, 'day': '2025-01-02'})
        with opened(self.db, write=True) as c:
            row = c.execute('SELECT * FROM energy_source WHERE id=?', (self.sid,)).fetchone()
            meta = json.loads(row['meta'])
            meta.update(source_mode='research_derived', parent_source_id=self.sid, input_rebuild_required=True)
            c.execute('INSERT INTO energy_source VALUES(?,?,?,?,?)', ('child', self.at, 'synthetic-child', 'synthetic-child-meta', encoded(meta)))
            for r in c.execute('SELECT * FROM energy_interval WHERE source_id=?', (self.sid,)).fetchall():
                vals = list(r)
                vals[0], vals[1] = 'child-'+r['id'], 'child'
                c.execute('INSERT INTO energy_interval VALUES(?,?,?,?,?,?,?,?,?,?)', vals)
        r = self.read(self.body(source_id='child'))
        self.assertEqual(r['evidence']['total'], 0)
        self.assertTrue(all(t['run_id'] is None and t['prediction_count'] == 0 for t in r['tasks']))
        self.assertTrue(all(x['dependency_state'] == 'no_fixed_run' for x in r['issues']['items']))
        with self.assertRaises(ValueError):
            self.read({**old, 'source_id': 'child'})

    def test_fixed_bundle_keeps_original_run_and_rejects_foreign_selection(self):
        body = self.body()
        frozen = freeze(self.db, {**body, 'purpose': 'intraday', 'reason': '显式合成固定对象'}, 'test:editor', 'synthetic-freeze')
        fixed = {**body, **frozen}
        fixed.pop('message')
        r = self.read(fixed)
        self.assertEqual(r['scope']['bundle_id'], frozen['bundle_id'])
        self.append_run('pv_day', ['unused'])
        pinned = self.read({**fixed, 'field': 'solar_actual_mw', 'selected_start': self.times[0]})
        self.assertEqual(pinned['evidence']['total'], 2)
        self.assertEqual(pinned['evidence']['items'][0]['run_id'], 'pv_day-2025-01-01')
        with self.assertRaises(ValueError):
            self.read(body)
        for extra in ({'run_id': 'pv_day-2025-01-02'}, {'context_key': 'stale'}, {'selected_start': self.times[24]}):
            with self.assertRaises(ValueError):
                self.read({**fixed, **extra})

    def test_unknown_feature_dependencies_are_not_classed_as_background(self):
        self.append_run('pv_day', ['unregistered_transform'])
        r = self.read(self.body(field='unused'))
        self.assertEqual(r['evidence']['total'], 0)
        self.assertEqual(r['issues']['items'][0]['dependency_state'], 'unresolved')
        self.assertEqual(next(t for t in r['tasks'] if t['module'] == 'pv_day')['unresolved_feature_count'], 1)

    def test_plan_navigation_is_bound_to_saved_run_and_hour(self):
        from cecep_console.energy_workflow import create_plan
        body = self.body()
        saved = create_plan(self.db, {**body, 'purpose': 'intraday', 'reason': '显式合成方案测试'}, 'test:editor', 'quality-synthetic-plan', llm=False)
        r = self.read(self.body(field='solar_actual_mw', selected_start=self.times[0]))
        self.assertEqual(r['plans']['total'], 1)
        item = r['plans']['items'][0]
        self.assertEqual(item['plan_id'], saved['plan_id'])
        self.assertEqual(item['jump']['selected_start'], self.times[2])
        self.assertTrue(item['jump']['bundle_id'])

    def test_existing_correction_receipts_stay_with_original_source(self):
        issue = ingest.record_issue(self.db, {'source_id': self.sid, 'start': self.times[0], 'field': 'solar_actual_mw',
                                             'reason': '显式合成修正问题'}, 'test:editor', 'synthetic-correction-issue')['issue_id']
        preview = ingest.preview_correction(self.db, {'source_id': self.sid,
            'changes': [{'start': self.times[0], 'field': 'solar_actual_mw', 'value': 7,
                         'reason': '显式合成修正值', 'issue_id': issue}], 'reason': '显式合成版本测试'}, 'test:editor', 'synthetic-correction-preview')
        applied = ingest.confirm(self.db, preview['preview_id'], {'confirmed': True, 'preview_hash': preview['preview_hash'],
            'base_source_id': self.sid, 'reason': '显式合成隔离库确认'}, 'test:editor', 'synthetic-correction-confirm')
        old = self.read(self.body(field='solar_actual_mw'))
        self.assertGreater(old['saved_impacts']['total'], 0)
        self.assertTrue(all(x['new_source_id'] == applied['new_source_id'] for x in old['saved_impacts']['items']))
        self.assertEqual(old['registered_issues']['items'][0]['correction']['new_source_id'], applied['new_source_id'])
        child_body = self.body(source_id=applied['new_source_id'], cutoff='2030-01-01T00:00:00Z', field='solar_actual_mw', selected_start=self.times[0])
        child = self.read(child_body)
        self.assertEqual(child['cells']['items'][0]['value'], 7)
        self.assertEqual(child['cells']['items'][0]['original'], '')
        self.assertEqual(child['cells']['items'][0]['value_name'], '本版本研究修正值')
        self.assertEqual(child['saved_impacts']['total'], 0)
        self.assertEqual(child['evidence']['total'], 0)
        early = self.read(self.body(source_id=applied['new_source_id'], field='solar_actual_mw', selected_start=self.times[0]))
        self.assertEqual(early['cells']['items'][0]['state'], 'not_visible')

    def test_invalid_controls_paths_and_permissions(self):
        for extra in ({'path': '/etc/passwd'}, {'sql': 'select 1'}, {'verified': True}, {'field': 'not-a-field'}):
            with self.assertRaises(ValueError):
                self.read({**self.body(), **extra})
        for args in ({'page': -1}, {'page': True}, {'query': 'x'*121}, {'cell_state': 'pretend-valid'}):
            with self.assertRaises(ValueError):
                self.read(**args)
        for access in (None, Access(visibilities=('public',)), Access(roles=()), Access(scopes=()), Access(environments=('production',))):
            with self.assertRaises(PermissionError):
                quality.navigation(self.db, self.body(), access=access)

    def test_api_is_read_only_and_enforces_authentication_before_reading(self):
        app = FastAPI()
        calls = []
        def reader(request):
            calls.append('read')
            return self.access
        attach(app, self.db, reader, lambda request: self.fail('read endpoint asked for writer'))
        attach(app, self.db, reader, lambda request: None)
        route = '/api/v1/energy/data/quality-navigation'
        self.assertEqual(sum(getattr(x, 'path', '') == route for x in app.routes), 1)
        with TestClient(app) as client:
            response = client.post(route, json={'payload': self.body()})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(calls, ['read'])
            self.assertTrue(response.json()['read_only'])
            self.assertEqual(client.post(route, json={'payload': {**self.body(), 'verified': True}}).status_code, 422)
            self.assertEqual(client.post(route+'?page=-1', json={'payload': self.body()}).status_code, 422)
        denied = FastAPI()
        def deny(request):
            raise PermissionError('请先登录')
        attach(denied, self.db, deny, lambda request: None)
        with TestClient(denied) as client:
            self.assertEqual(client.post(route, json={'payload': self.body()}).status_code, 403)


if __name__ == '__main__':
    unittest.main()
