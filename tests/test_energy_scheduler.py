"""Scheduler protocol tests only, with explicit isolated software fixtures.

No trained weights or new model outputs are manufactured. Successful delegation
uses the actual model-service queue. Completion-boundary tests mock only the
receipt reader, never insert predictions or claim scientific inference success.

Read-only GB10 verification on 2026-12-04: production schema was at migration 5;
all four registered modules were recorded_only with no native_artifact or strict
future-input contract. Its 1,460 runs were recorded/reconstruction and none of
24,144 interval rows had available_at. Migration 8 ingest-event tables and this
new migration 9 were not deployed. These facts block a claim of live continuous
model inference; they do not assert that every other asset location is empty.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests import test_energy_model_services as model_fixtures
from cecep_console import energy_scheduler as scheduler, energy_model_services as models, energy_runtime
from cecep_console.energy_scheduler_api import attach
from cecep_console.energy_store import opened, ident, encoded, initialize
from cecep_console.knowledge_core import Access


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.fixture = model_fixtures.ModelServiceTests(); self.fixture.setUp()
        self.db = self.fixture.f.db; self.actor = self.fixture.actor; self.access = self.fixture.access
        self.clock = datetime.now(timezone.utc)+timedelta(seconds=5)
        self.environment = patch.object(models, '_environment', return_value=True); self.environment.start()
        self.dispatch = patch.object(energy_runtime, 'BOUND_MODEL_SERVICE_PROTOCOL', models.PROTOCOL, create=True); self.dispatch.start()

    def tearDown(self):
        self.dispatch.stop(); self.environment.stop(); self.fixture.tearDown()

    def body(self, callable_model=False, retry_limit=0):
        request = self.fixture.frozen()
        if callable_model:
            request['model_id'] = self.fixture.admitted_fixture()[0]
        else:
            with opened(self.db) as c:
                request['model_id'] = c.execute("SELECT id FROM energy_model WHERE source_id=? AND module='price_day' ORDER BY rowid LIMIT 1", (self.fixture.f.sid,)).fetchone()[0]
        request.update(operation='reconstruction', window_start='2025-01-01T00:00:00Z', window_end='2025-01-01T03:00:00Z')
        return {'name': '显式软件持续计划', 'request': request, 'check_seconds': 10, 'retry_limit': retry_limit, 'reason': '软件调度合同核验，不是实际模型能力证明'}

    def create(self, body=None, enable=True):
        body = body or self.body()
        sid = scheduler.create(self.db, body, self.actor, ident('create'), self.access)['schedule_id']
        if enable:
            scheduler.control(self.db, sid, {'command': 'enable', 'reason': '明确启用软件测试计划'}, self.actor, ident('enable'), self.access)
        return sid, body

    def tick(self, advance=11, **kwargs):
        self.clock += timedelta(seconds=advance)
        return scheduler.tick(self.db, 'software-test-controller', at=self.clock.isoformat(), **kwargs)

    def details(self, sid):
        return scheduler.detail(self.db, sid, self.actor, self.access)

    def queued(self, retry_limit=0):
        sid, body = self.create(self.body(True, retry_limit))
        self.fixture.prepare(body['request'])
        self.assertEqual(self.tick()['state'], 'submitted')
        receipt = models.get_receipt(self.db, self.details(sid)['receipt_id'], self.actor, self.access)
        return sid, body, receipt

    def fail_job(self, receipt):
        # A failed software job creates no model result or prediction rows.
        with opened(self.db, write=True) as c:
            c.execute("UPDATE energy_job SET state='failed',error='显式软件失败夹具' WHERE id=?", (receipt['job_id'],))

    def test_registration_is_paused_and_schedule_is_persistent(self):
        sid, body = self.create(enable=False)
        self.assertFalse(self.tick()['claimed'])
        self.assertFalse(self.details(sid)['enabled'])
        with opened(self.db) as c:
            row = c.execute('SELECT actor,request_json FROM energy_schedule WHERE id=?', (sid,)).fetchone()
            self.assertEqual(row['actor'], self.actor)
            request = json.loads(row['request_json'])
            self.assertEqual(request['model_id'], body['request']['model_id'])
            self.assertEqual(request['bundle_id'], body['request']['bundle_id'])
        self.assertEqual(self.details(sid)['output_interval_minutes'], 60)

    def test_blocked_weight_checks_do_not_count_as_calls(self):
        sid, _ = self.create()
        self.assertEqual(self.tick()['state'], 'blocked_assets')
        self.assertEqual(self.tick()['state'], 'blocked_assets')
        view = self.details(sid)
        self.assertEqual(view['check_count'], 2)
        self.assertEqual(view['delegation_count'], 0)
        self.assertEqual(view['completed_count'], 0)
        with opened(self.db) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM energy_job').fetchone()[0], 0)

    def test_missing_inputs_then_one_change_queues_exactly_once(self):
        sid, body = self.create(self.body(True))
        self.assertEqual(self.tick()['state'], 'blocked_inputs')
        self.fixture.prepare(body['request'])
        self.assertEqual(self.tick()['state'], 'submitted')
        self.assertEqual(self.tick()['state'], 'submitted')
        view = self.details(sid)
        self.assertEqual(view['delegation_count'], 1)
        self.assertEqual(view['completed_count'], 0)
        with opened(self.db) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM energy_job').fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT count(*) FROM energy_run WHERE origin='inference'").fetchone()[0], 0)
        receipt = models.get_receipt(self.db, view['receipt_id'], self.actor, self.access)
        self.assertFalse(receipt['executed'])
        self.assertEqual(receipt['delegation']['request']['bundle_id'], body['request']['bundle_id'])
        self.assertEqual(receipt['delegation']['selection']['model_id'], body['request']['model_id'])
        self.assertEqual(len(receipt['delegation']['snapshots']), 3)

    def test_duplicate_controllers_claim_only_once(self):
        sid, body = self.create(self.body(True)); self.fixture.prepare(body['request'])
        at = self.clock.isoformat()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda worker: scheduler.tick(self.db, worker, at=at), ('worker-one', 'worker-two')))
        self.assertEqual(sum(r['claimed'] for r in results), 1)
        self.assertEqual(self.details(sid)['delegation_count'], 1)

    def test_expired_lease_is_reclaimed_and_old_token_is_fenced(self):
        sid, _ = self.create()
        plan, token = scheduler._claim(self.db, 'old-worker', scheduler._clock(self.clock.isoformat()), 10)
        self.assertFalse(scheduler.tick(self.db, 'other-worker', at=self.clock.isoformat())['claimed'])
        self.assertEqual(self.tick(advance=11)['state'], 'blocked_assets')
        stale = scheduler._finish(self.db, plan, token, scheduler._clock(), 'submitted', '过期控制器')
        self.assertEqual(stale['state'], 'lease_lost')
        self.assertEqual(self.details(sid)['state'], 'blocked_assets')

    def test_crash_after_service_commit_recovers_same_receipt(self):
        sid, body = self.create(self.body(True)); self.fixture.prepare(body['request'])
        original = models.request_execution
        def lost_reply(*args, **kwargs):
            original(*args, **kwargs)
            raise OSError('explicit software transport failure')
        with patch.object(models, 'request_execution', side_effect=lost_reply):
            self.assertEqual(self.tick()['state'], 'submission_failed')
        self.assertIsNone(self.details(sid)['receipt_id'])
        self.assertEqual(self.tick()['state'], 'submitted')
        self.assertIsNotNone(self.details(sid)['receipt_id'])
        self.assertEqual(self.details(sid)['delegation_count'], 1)
        with opened(self.db) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM energy_job').fetchone()[0], 1)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_schedule_dispatch').fetchone()[0], 1)

    def test_permission_revocation_stops_trigger_and_recovery(self):
        sid, body = self.create(self.body(True)); self.fixture.prepare(body['request'])
        with patch.dict(os.environ, {'CECEP_KNOWLEDGE_ACCESS_JSON': '{}'}):
            self.assertEqual(self.tick()['state'], 'blocked_permission')
        self.assertEqual(self.details(sid)['delegation_count'], 0)
        self.assertEqual(self.tick()['state'], 'submitted')
        with patch.dict(os.environ, {'CECEP_KNOWLEDGE_ACCESS_JSON': '{}'}):
            self.assertEqual(self.tick()['state'], 'blocked_permission')
        with opened(self.db) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM energy_job').fetchone()[0], 1)

    def test_explicit_pause_stops_checks_but_preserves_submitted_receipt(self):
        sid, _, receipt = self.queued()
        scheduler.control(self.db, sid, {'command': 'pause', 'reason': '保留已提交任务，停止新检查'}, self.actor, ident('pause'), self.access)
        self.assertFalse(self.tick()['claimed'])
        self.assertEqual(self.details(sid)['receipt_id'], receipt['receipt_id'])

    def test_automatic_retry_is_bounded_and_preserves_bindings(self):
        sid, body, receipt = self.queued(retry_limit=1)
        self.fail_job(receipt)
        self.assertEqual(self.tick()['state'], 'submitted')
        next_receipt = models.get_receipt(self.db, self.details(sid)['receipt_id'], self.actor, self.access)
        self.assertNotEqual(next_receipt['receipt_id'], receipt['receipt_id'])
        self.assertEqual(next_receipt['delegation'], receipt['delegation'])
        self.fail_job(next_receipt)
        self.assertEqual(self.tick()['state'], 'execution_failed')
        self.assertEqual(self.tick()['state'], 'execution_failed')
        self.assertEqual(self.details(sid)['delegation_count'], 2)

    def test_explicit_retry_allows_one_more_attempt(self):
        sid, _, receipt = self.queued()
        self.fail_job(receipt)
        self.assertEqual(self.tick()['state'], 'execution_failed')
        scheduler.control(self.db, sid, {'command': 'retry', 'reason': '已核对失败，授权恢复一次'}, self.actor, ident('retry'), self.access)
        self.assertEqual(self.tick()['state'], 'submitted')
        self.assertEqual(self.details(sid)['delegation_count'], 2)

    def test_no_latest_model_selection_after_registration(self):
        sid, body = self.create(self.body(True)); self.fixture.prepare(body['request'])
        newer, _ = self.fixture.admitted_fixture()
        self.assertNotEqual(newer, body['request']['model_id'])
        self.assertEqual(self.tick()['state'], 'submitted')
        receipt = models.get_receipt(self.db, self.details(sid)['receipt_id'], self.actor, self.access)
        self.assertEqual(receipt['delegation']['selection']['model_id'], body['request']['model_id'])

    def test_receipt_success_without_exact_result_is_not_completion(self):
        sid, _, receipt = self.queued()
        with patch.object(models, 'get_receipt', return_value={**receipt, 'state': 'succeeded'}), patch.object(models, 'execution_results', return_value={'state': 'missing', 'points': []}) as reader:
            self.assertEqual(self.tick()['state'], 'execution_failed')
            self.assertEqual(reader.call_args.args[1], receipt['receipt_id'])
        self.assertEqual(self.details(sid)['completed_count'], 0)

    def test_completed_protocol_receipt_consumed_once_and_unchanged_input_waits(self):
        sid, _, receipt = self.queued()
        # The read boundary is mocked, with no numeric output or DB prediction.
        # This only exercises schedule consumption of the service's contract.
        contract = {'state': 'available', 'origin': 'inference', 'run_id': 'explicit-protocol-only', 'points': [{'protocol_fixture': True}]}
        with patch.object(models, 'get_receipt', return_value={**receipt, 'state': 'succeeded'}), patch.object(models, 'execution_results', return_value=contract):
            self.assertEqual(self.tick()['state'], 'completed')
            self.assertEqual(self.tick()['state'], 'waiting_input')
            self.assertEqual(self.tick()['state'], 'waiting_input')
            original = scheduler._manifest
            def raw_arrival_only(c, plan, request):
                return {**original(c, plan, request), 'day_rows_hash': 'explicit-new-raw-row-fixture', 'row_count': 4}
            with patch.object(scheduler, '_manifest', side_effect=raw_arrival_only):
                self.assertEqual(self.tick()['state'], 'waiting_input')
        self.assertEqual(self.details(sid)['completed_count'], 1)
        self.assertEqual(self.details(sid)['delegation_count'], 1)
        with opened(self.db) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM energy_run WHERE origin='inference'").fetchone()[0], 0)

    def test_version_impact_blocks_old_source_execution(self):
        sid, body = self.create(self.body(True)); self.fixture.prepare(body['request'])
        original = scheduler._manifest
        def impact(c, plan, request):
            return {**original(c, plan, request), 'ingest_impacts': [{'application_id': 'explicit-event-fixture', 'affected_source_id': 'explicit-child-fixture'}]}
        with patch.object(scheduler, '_manifest', side_effect=impact):
            self.assertEqual(self.tick()['state'], 'input_version_changed')
        self.assertEqual(self.details(sid)['delegation_count'], 0)

    def test_actual_ingest_event_requires_explicit_rebinding(self):
        from cecep_console import energy_ingest as ingest
        sid, body = self.create(self.body(True)); self.fixture.prepare(body['request'])
        preview = ingest.preview_correction(self.db, {
            'source_id': self.fixture.f.sid,
            'changes': [{'start': self.fixture.f.times[0], 'field': 'temperature_2m', 'value': 20,
                         'reason': '显式软件研究修正，不是新增真实气象'}],
            'reason': '核验已有导入事件与计划接续'}, self.actor, ident('preview'))
        applied = ingest.confirm(self.db, preview['preview_id'], {
            'confirmed': True, 'preview_hash': preview['preview_hash'],
            'base_source_id': preview['base_source_id'], 'reason': '确认隔离软件研究版本'}, self.actor, ident('apply'))
        self.assertIsNotNone(applied['new_source_id'])
        self.assertEqual(self.tick()['state'], 'input_version_changed')
        with opened(self.db) as c:
            plan = dict(c.execute('SELECT * FROM energy_schedule WHERE id=?', (sid,)).fetchone())
            manifest = scheduler._manifest(c, plan, json.loads(plan['request_json']))
            self.assertTrue(manifest['ingest_impacts'])
            self.assertIn(applied['new_source_id'], {i['affected_source_id'] for i in manifest['ingest_impacts']})
            self.assertEqual(c.execute('SELECT count(*) FROM energy_job').fetchone()[0], 0)

    def test_worker_losing_lease_during_inspection_cannot_delegate_again(self):
        sid, body = self.create(self.body(True)); self.fixture.prepare(body['request'])
        original = models.inspect; reclaimed = []
        def inspect(*args, **kwargs):
            if not reclaimed:
                reclaimed.append(True)
                future = (self.clock+timedelta(seconds=200)).isoformat()
                self.assertEqual(scheduler.tick(self.db, 'replacement-worker', at=future)['state'], 'submitted')
            return original(*args, **kwargs)
        with patch.object(models, 'inspect', side_effect=inspect):
            self.assertEqual(self.tick()['state'], 'lease_lost')
        self.assertEqual(self.details(sid)['delegation_count'], 1)

    def test_lease_expiry_without_replacement_still_fences_submission(self):
        sid, _ = self.create()
        past = scheduler._clock((datetime.now(timezone.utc)-timedelta(minutes=5)).isoformat())
        with opened(self.db, write=True) as c:
            c.execute('UPDATE serving_energy_schedule SET next_check_at=? WHERE schedule_id=?', (past, sid))
        plan, token = scheduler._claim(self.db, 'expired-worker', past, 10)
        result = scheduler._finish(self.db, plan, token, scheduler._clock(), 'submitted', '不能写入过期结果')
        self.assertEqual(result['state'], 'lease_lost')

    def test_unknown_and_unfixed_parameters_rejected(self):
        body = self.body()
        for key in ('verified', 'published_at', 'path'):
            with self.assertRaises(ValueError):
                self.create({**body, key: True})
            with self.assertRaises(ValueError):
                self.create({**body, 'request': {**body['request'], key: True}})
        for key in ('bundle_id', 'model_id', 'operation', 'window_start', 'window_end'):
            request = dict(body['request']); request.pop(key)
            with self.assertRaises(ValueError): self.create({**body, 'request': request})

    def test_append_only_and_idempotence(self):
        body = self.body(); key = ident('create')
        one = scheduler.create(self.db, body, self.actor, key, self.access)
        self.assertEqual(one, scheduler.create(self.db, body, self.actor, key, self.access))
        initialize(self.db)
        with opened(self.db, write=True) as c:
            with self.assertRaises(sqlite3.IntegrityError): c.execute("UPDATE energy_schedule SET name='不能改写'")
        with opened(self.db, write=True) as c:
            with self.assertRaises(sqlite3.IntegrityError): c.execute('DELETE FROM energy_schedule_event')

    def test_api_has_commands_but_no_frontend_tick_or_clock(self):
        app = FastAPI()
        attach(app, self.db, lambda r: self.access, lambda r: self.actor)
        attach(app, self.db, lambda r: self.access, lambda r: self.actor)
        client = TestClient(app)
        body = self.body()
        result = client.post('/api/v1/energy/schedules', json={'key': ident('api-key'), 'payload': body})
        self.assertEqual(result.status_code, 200, result.text)
        sid = result.json()['schedule_id']
        self.assertEqual(client.get('/api/v1/energy/schedules').json()['total'], 1)
        result = client.post('/api/v1/energy/schedules/'+sid+'/control', json={'key': ident('api-control'), 'payload': {'command': 'enable', 'reason': '明确启用软件验证'}})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(client.post('/api/v1/energy/schedules/tick', json={}).status_code, 405)
        self.assertLessEqual(len(client.get('/api/v1/energy/schedules/'+sid).json()['events']), 5)
        with self.assertRaises(PermissionError):
            scheduler.detail(self.db, sid, 'someone-else', Access(principal='someone-else'))


if __name__ == '__main__':
    unittest.main()
