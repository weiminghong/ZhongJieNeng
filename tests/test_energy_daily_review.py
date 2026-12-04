"""Synthetic software records only: no native model, production user or trade.

Run on the server after these files and the Beijing clock dependency have been
committed, pushed and synchronized. All records live in a temporary database.
"""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from cecep_console import energy_daily_review as review
from cecep_console.energy_daily_review_api import attach
from cecep_console.energy_simulation import SESSION, STATE
from cecep_console.energy_simulation_time import make_policy
from cecep_console.energy_store import action, digest, encoded, initialize, opened
from cecep_console.knowledge_core import Access


class DailyReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / 'synthetic.sqlite3'
        initialize(self.db)
        self.sid, self.session_id, self.actor = 'synthetic-source', 'synthetic-cycle', 'test:daily-review'
        self.access = Access(principal=self.actor)
        self.day, self.cycle = '2025-01-02', '2026-12-05'
        self.actual_at = '2026-12-04T16:00:00+00:00'
        self.policy = make_policy(self.day)
        self.clock_patch = patch('cecep_console.energy_daily_review.now', side_effect=lambda: self.actual_at)
        self.action_patch = patch('cecep_console.energy_store.now', side_effect=lambda: self.actual_at)
        self.clock_patch.start(); self.action_patch.start()
        self.addCleanup(self.clock_patch.stop); self.addCleanup(self.action_patch.stop)
        fields = [{'key': 'timestamp_utc', 'role': 'timestamp', 'unit': 'ISO8601'}, {'key': 'node', 'role': 'identity', 'unit': '标识'},
                  {'key': 'solar_actual_mw', 'role': 'actual', 'unit': 'MW'},
                  {'key': 'solar_da_forecast_mw', 'role': 'external_forecast', 'unit': 'MW'}]
        for key, product, role, aggregation in (
            ('dam_lmp', 'PRC_LMP_DAM', 'actual', 'value'),
            ('rt_lmp', 'PRC_INTVL_LMP_RTM', 'actual', 'mean'),
            ('rt_minus_da_lmp', 'original_rt_minus_da', 'derived_actual', 'value'),
        ):
            fields.append({'key': key, 'unit': 'USD/MWh', 'role': role, 'provider': 'CAISO', 'product': product,
                           'spatial_scope': 'TH_NP15_GEN-APND', 'aggregation': aggregation,
                           'native_time_semantics': 'hour_start_utc', 'transform': 'rt_lmp - dam_lmp' if role == 'derived_actual' else None})
        self.metadata = {'source_mode': 'synthetic', 'name': '独立软件夹具', 'fields': fields, 'currency': 'USD',
                         'timezone': 'UTC', 'interval_minutes': 60, 'time_column': 'timestamp_utc'}
        self.models = {m: 'synthetic-model-' + m for m in review.MODULES}
        self.rows = []
        with opened(self.db, write=True) as c:
            c.execute('INSERT INTO energy_source VALUES(?,?,?,?,?)', (self.sid, self.actual_at, 'synthetic-content', digest(self.metadata), encoded(self.metadata)))
            for hour in range(24):
                start, end = self.hour(hour), self.hour(hour + 1)
                values = {'timestamp_utc': start, 'node': 'TH_NP15_GEN-APND', 'solar_actual_mw': hour,
                          'solar_da_forecast_mw': 1000 + hour, 'dam_lmp': hour - 5, 'rt_lmp': hour - 3, 'rt_minus_da_lmp': 2}
                row = {'id': 'synthetic-hour-' + str(hour), 'source_id': self.sid, 'start_at': start, 'end_at': end,
                       'available_at': None, 'issued_at': None, 'source_row': hour + 2,
                       'original_json': encoded(values), 'values_json': encoded(values), 'availability_json': '{}'}
                c.execute('INSERT INTO energy_interval VALUES(' + ','.join('?' for _ in row) + ')', list(row.values()))
                self.rows.append(row)
            for module, mid in self.models.items():
                c.execute('INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)', (mid, self.actual_at, module, self.sid, '软件算例 ' + module, 'unverified', encoded({'source_mode': 'synthetic'})))
        self.make_session(self.session_id)
        self.p1 = self.make_plan('first', start_hour=0, purpose='day_ahead')

    def hour(self, hour):
        return (datetime.fromisoformat(self.day + 'T00:00:00+00:00') + timedelta(hours=hour)).isoformat()

    def advance(self, hour, minute=0):
        self.actual_at = (datetime.fromisoformat(self.cycle + 'T00:00:00+08:00') + timedelta(hours=hour, minutes=minute)).astimezone(datetime.fromisoformat(self.hour(0)).tzinfo).isoformat()

    def make_session(self, session_id, cycle=None):
        session = {'protocol': 'last_day_online_v1', 'id': session_id, 'source_id': self.sid, 'source_hash': 'synthetic-content',
                   'created_at': self.actual_at, 'actor': self.actor, 'day': self.day, 'cycle_day': cycle or self.cycle,
                   'clock_policy': review.WALL_POLICY, 'policy': self.policy, 'model_ids': self.models, 'round': 1}
        with opened(self.db, write=True) as c:
            action(c, self.actor, SESSION, session_id, session)
            action(c, self.actor, STATE, session_id, {'session_id': session_id, 'business_time': self.hour(0), 'revision': 1})

    def make_plan(self, label, start_hour=12, purpose='intraday', *, confirmation=True, missing=(), run_session=None):
        pid, bid = 'synthetic-plan-' + label, 'synthetic-bundle-' + label
        cutoff = self.policy['day_ahead_cutoff'] if purpose == 'day_ahead' else self.hour(start_hour)
        refs = {m: None for m in review.MODULES}
        points = []
        with opened(self.db, write=True) as c:
            for module in review.MODULES:
                if module in missing or purpose == 'day_ahead' and module.endswith('update'):
                    continue
                rid = label + '-' + module
                refs[module] = rid
                baseline = refs.get(module.replace('update', 'day')) if module.endswith('update') else None
                inputs = {'protocol': 'last_day_online_v1', 'source_mode': 'synthetic', 'session_id': run_session or self.session_id,
                          'model_id': self.models[module], 'simulated_available_at': cutoff, 'baseline_run_id': baseline,
                          'policy_hash': self.policy['policy_hash']}
                c.execute('INSERT INTO energy_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (rid, self.actual_at, self.sid, self.models[module], module, self.day, cutoff,
                          'reconstruction', 'inference', baseline, digest(inputs), encoded(inputs), '[]', 'run-key-' + rid))
                for h in range(start_hour, 24):
                    v = h + 1 if module == 'pv_day' else h - 1 if module == 'price_day' else h + 2
                    base = h + 1 if module == 'pv_update' else h - 1 if module == 'price_update' else None
                    correction = 1 if module == 'pv_update' else 3 if module == 'price_update' else None
                    c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)', (rid, self.hour(h), self.hour(h+1), correction if correction is not None else v, base, correction, v, None, None))
            for h in range(start_hour, 24):
                bp = h + 1 if refs['pv_day'] else None
                dp = h - 1 if refs['price_day'] else None
                up = h + 2 if refs['pv_update'] else None
                rp = h + 2 if refs['price_update'] else None
                spread = 3 if refs['price_update'] else None
                adopted = h + 3 if purpose == 'intraday' else bp
                points.append({'start': self.hour(h), 'end': self.hour(h+1), 'baseline_pv': bp, 'baseline_price': dp,
                               'updated_pv': up, 'updated_price': rp, 'model_pv': up if up is not None else bp,
                               'model_price': rp if rp is not None else dp, 'pv': adopted, 'price': h - 1 if purpose == 'intraday' else dp,
                               'spread': spread, 'manual': {'pv': {'reason': '显式合成采用差量'}, 'price': {'reason': '显式合成价格采用'}} if purpose == 'intraday' else {},
                               'price_anchor': {'kind': 'cleared_day_ahead', 'value': h - 5, 'business_value': h - 2} if spread is not None else {}})
            c.execute('INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)', (bid, self.actual_at, self.actor, self.sid, self.day, cutoff, 'reconstruction', purpose, 'bundle-key-' + label))
            for module, rid in refs.items():
                c.execute('INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)', (bid, module, rid, 'succeeded' if rid else 'missing', '合成软件记录'))
            action(c, self.actor, 'simulation_bundle_bound', bid, {'session_id': self.session_id, 'source_id': self.sid, 'day': self.day, 'cutoff': cutoff})
            analysis = {'source_mode': 'synthetic'}
            c.execute('INSERT INTO energy_plan VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (pid, pid, 1, self.actual_at, self.actor, self.sid, bid, self.day, cutoff, 'reconstruction', purpose,
                      self.hour(start_hour), self.hour(24), encoded(refs), None, '独立软件夹具', encoded(analysis), encoded(points), '[]', None))
            archive_hash = digest({'points': points, 'runs': refs, 'evidence': [], 'analysis': analysis})
            c.execute('INSERT INTO energy_archive VALUES(?,?,?,?,?)', (pid, self.actual_at, self.actor, '软件夹具确认，不是生产人审', archive_hash))
            if confirmation:
                action(c, self.actor, review.CONFIRMATION, pid, {'session_id': self.session_id, 'plan_id': pid,
                       'starts': [x['start'] for x in points], 'simulated_confirmed_at': cutoff,
                       'actual_confirmed_at': self.actual_at, 'reason': '显式合成采用说明', 'market_submission_confirmed': False})
        return pid

    def preview(self, hour=12, **kwargs):
        return review.preview(self.db, kwargs.get('source_id', self.sid), kwargs.get('session_id', self.session_id), self.hour(hour), kwargs.get('access', self.access))

    def save(self, hour, key='save-synthetic-review', **kwargs):
        body = {'source_id': self.sid, 'session_id': self.session_id, 'observed_until': self.hour(hour), 'reason': '显式合成复盘，不证明生产结果'}
        body.update(kwargs.pop('body', {}))
        return review.save(self.db, body, self.actor, key, kwargs.get('access', self.access))

    def test_two_confirmations_do_not_backfill_past_and_snapshots_are_immutable(self):
        self.advance(12)
        early = self.save(12)
        before = encoded(early)
        second = self.make_plan('second')
        self.advance(24)
        late = self.save(24, 'late-synthetic-review')
        self.assertEqual([p['adoption']['plan_id'] for p in late['points']], [self.p1]*12 + [second]*12)
        self.assertEqual(early['coverage']['paired'], 12)
        self.assertEqual(late['coverage']['paired'], 24)
        self.assertEqual(early['state'], 'partial'); self.assertEqual(late['state'], 'complete')
        self.assertEqual(before, encoded(review.detail(self.db, early['id'], self.sid, self.session_id, self.access)))
        self.assertNotEqual(early['id'], late['id'])
        self.assertEqual(late['source_mode'], 'synthetic')
        self.assertIsNone(late['net_revenue']); self.assertFalse(late['physical_execution_confirmed'])

    def test_targets_are_matched_and_rt_anchor_is_separate_from_model(self):
        self.advance(12); self.make_plan('second'); self.advance(24)
        report = self.preview(24)
        row = report['points'][12]
        self.assertEqual(row['values']['day_model'], 11)
        self.assertEqual(row['values']['rt_model'], 14)
        self.assertEqual(row['values']['rt_anchor'], 10)
        self.assertEqual(row['values']['rt_adopted'], 11)
        self.assertEqual(row['values']['rt_actual'], 9)
        rt = next(x for x in report['comparisons'] if x['name'] == '实时价格：日前与修订')
        self.assertEqual(rt['count'], 12)
        self.assertEqual(rt['left_metrics']['mae'], 2)
        self.assertEqual(rt['right_metrics']['mae'], 5)
        self.assertEqual(rt['mae_change'], 3)
        power = report['comparisons'][0]
        self.assertEqual(power['count'], 24)
        self.assertEqual(power['left_metrics']['mae'], 1)
        self.assertEqual(power['right_metrics']['mae'], 2)
        self.assertEqual(report['comparisons'][-1]['left_metrics']['mae'], 1)
        day = next(x for x in report['comparisons'] if x['name'] == '日前价格：模型与采用')
        self.assertEqual(day['count'], 12)
        self.assertEqual(day['left_metrics']['mae'], 4)
        self.assertEqual(day['right_metrics']['mae'], 4)
        self.assertEqual(day['actual'], 'day_actual')

    def test_future_cutoff_and_minute_late_confirmation_do_not_leak(self):
        self.advance(12, 20)
        with self.assertRaisesRegex(ValueError, '实际可得'):
            self.preview(13)
        second = self.make_plan('late-minute')
        report = self.preview(12)
        self.assertEqual(report['points'][12]['adoption']['plan_id'], self.p1)
        self.advance(24)
        report = self.preview(24)
        self.assertEqual(report['points'][12]['adoption']['plan_id'], self.p1)
        self.assertEqual(report['points'][13]['adoption']['plan_id'], second)

    def test_zero_negative_values_and_source_forecasts_are_not_interchanged(self):
        self.advance(12)
        row = self.preview()['points'][0]
        self.assertEqual(row['values']['power_actual'], 0)
        self.assertEqual(row['values']['day_actual'], -5)
        self.assertEqual(row['values']['rt_actual'], -3)
        self.assertEqual(row['source_forecast_power'], 1000)
        self.assertNotEqual(row['source_forecast_power'], row['values']['power_model'])
        self.assertIsNone(self.preview()['points'][12]['values']['power_actual'])

    def test_observation_roles_and_original_late_publication_are_enforced(self):
        self.advance(12)
        original = review.observation_values
        def reject_power(metadata, values):
            m = deepcopy(metadata)
            next(f for f in m['fields'] if f['key'] == 'solar_actual_mw')['role'] = 'research_correction'
            return original(m, values)
        with patch.object(review, 'observation_values', side_effect=reject_power):
            report = self.preview()
        self.assertTrue(all(p['values']['power_actual'] is None for p in report['points']))
        self.assertEqual(report['comparisons'][0]['count'], 0)
        self.assertGreater(report['comparisons'][3]['count'], 0)
        from cecep_console.energy_simulation_time import disclose as real_disclose
        def late(row, at, policy):
            row = dict(row)
            row['availability_json'] = encoded({'solar_actual_mw': {'basis': 'verified_source', 'available_at': self.hour(20)}})
            return real_disclose(row, at, policy)
        with patch.object(review, 'disclose', side_effect=late):
            report = self.preview()
        self.assertIsNone(report['points'][0]['values']['power_actual'])

    def test_missing_confirmation_or_all_actuals_cannot_save_fake_success(self):
        self.advance(12)
        self.make_session('synthetic-empty-cycle')
        report = self.preview(session_id='synthetic-empty-cycle')
        self.assertFalse(report['can_save']); self.assertEqual(report['state'], 'empty')
        with self.assertRaisesRegex(ValueError, '共同样本'):
            self.save(12, body={'session_id': 'synthetic-empty-cycle'})
        with self.assertRaisesRegex(ValueError, '共同样本'):
            self.save(0)

    def test_missing_model_does_not_borrow_a_later_or_other_run(self):
        self.advance(12); self.make_plan('missing-updates', missing=('pv_update', 'price_update')); self.advance(24)
        report = self.preview(24)
        self.assertIsNone(report['points'][12]['values']['power_updated'])
        self.assertIsNone(report['points'][12]['values']['rt_model'])
        self.assertEqual(report['comparisons'][2]['count'], 0)
        self.assertEqual(report['comparisons'][0]['count'], 24)
        self.assertEqual(report['state'], 'partial')
        self.assertTrue(any('缺本版同点输出' in gap for gap in report['points'][12]['gaps']))

    def test_source_round_permissions_and_idempotency_are_checked_before_replay(self):
        self.advance(12)
        saved = self.save(12)
        self.assertEqual(saved, self.save(12))
        self.assertEqual(review.listing(self.db, self.sid, self.session_id, 0, self.access)['total'], 1)
        with self.assertRaises(ValueError): self.save(11)
        with self.assertRaises(ValueError): self.preview(source_id='other-source')
        self.make_session('other-round')
        with self.assertRaises(ValueError): review.detail(self.db, saved['id'], self.sid, 'other-round', self.access)
        for access in (Access(principal=self.actor, scopes=('unrelated',)), Access(principal=self.actor, visibilities=('public',)), Access(principal=self.actor, environments=('production',))):
            with self.assertRaises(PermissionError): self.preview(access=access)
            with self.assertRaises(PermissionError): self.save(12, access=access)
        with self.assertRaises(PermissionError): self.save(12, access=Access(principal=self.actor, roles=('reader',)))
        with self.assertRaises(PermissionError): self.save(12, access=Access(principal='different-actor'))

    def test_run_from_another_cycle_is_rejected(self):
        self.advance(12); self.make_plan('foreign-run', run_session='other-cycle'); self.advance(24)
        with self.assertRaisesRegex(ValueError, '本轮来源'):
            self.preview(24)

    def test_exact_timestamps_normalize_and_future_cycle_is_rejected(self):
        self.advance(12)
        a = review.preview(self.db, self.sid, self.session_id, self.hour(12), self.access)
        b = review.preview(self.db, self.sid, self.session_id, self.day + 'T20:00:00+08:00', self.access)
        self.assertEqual(a, b)
        self.make_session('future-cycle', '2026-12-06')
        with self.assertRaisesRegex(ValueError, '未来北京时间'):
            self.preview(session_id='future-cycle')

    def test_history_is_five_per_page_and_api_checks_origin_scope_and_dto(self):
        self.advance(12)
        for i in range(6): self.save(12, 'history-key-' + str(i))
        self.assertEqual(len(review.listing(self.db, self.sid, self.session_id, 0, self.access)['items']), 5)
        self.assertEqual(len(review.listing(self.db, self.sid, self.session_id, 1, self.access)['items']), 1)
        app = FastAPI()
        @app.get('/{rest:path}')
        def fallback(rest: str): return {'fallback': True}
        attach(app, self.db, lambda request: self.access, lambda request: self.actor)
        attach(app, self.db, lambda request: self.access, lambda request: self.actor)
        with TestClient(app) as client:
            prefix = '/api/v1/energy/daily-reviews'
            params = {'source_id': self.sid, 'session_id': self.session_id, 'observed_until': self.hour(12)}
            response = client.get(prefix + '/preview', params=params)
            self.assertEqual(response.status_code, 200); self.assertTrue(response.json()['can_save'])
            body = {'key': 'api-snapshot-key', 'payload': {**params, 'reason': '合成接口观察快照'}}
            response = client.post(prefix, json=body)
            self.assertEqual(response.status_code, 200)
            snapshot = response.json()
            self.assertEqual(client.post(prefix, json=body).json(), snapshot)
            self.assertEqual(client.get(prefix + '/' + snapshot['id'], params=params).json(), snapshot)
            self.assertEqual(client.post(prefix, json=body, headers={'origin': 'https://foreign.invalid'}).status_code, 403)
            invalid = deepcopy(body); invalid['payload']['actuals'] = [123]
            self.assertEqual(client.post(prefix, json=invalid).status_code, 422)
            self.access = Access(principal=self.actor, roles=('reader',))
            self.assertEqual(client.post(prefix, json=body).status_code, 403)
            self.access = Access(principal=self.actor, scopes=('unrelated',))
            self.assertEqual(client.get(prefix + '/preview', params=params).status_code, 403)


if __name__ == '__main__':
    unittest.main()
