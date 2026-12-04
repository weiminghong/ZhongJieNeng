"""Software fixtures only: these tests never claim restored model inference."""
import json
from pathlib import Path
import sys
from cecep_console import energy_shared_runtime as shared

def build_registered(tmp_path):
    root = tmp_path / 'assets'
    root.mkdir()
    (root / 'original_sdk').mkdir()
    (root / 'original_sdk' / 'sdk.py').write_text('# explicit software fixture')
    (root / 'four_task_inputs.npz').write_bytes(b'explicit software fixture, not numpy or model data')
    (root / 'entry.py').write_text('# explicit software fixture; not the original model caller')
    tasks = []
    inputs = []
    for key, (name, horizon) in shared.TASKS.items():
        timestamps = [f'2025-10-01 {i:02}:00:00+00:00' for i in range(horizon)]
        task = {'module_id': key, 'original_module': name, 'native_horizon_hours': horizon, 'feature_names': ['a', 'b'], 'past_only_features': ['a'], 'future_covariates': ['b'], 'output_target': 'fixture_target'}
        tasks.append(task)
        inputs.append({'module': name, 'horizon': horizon, 'feature_names': ['a', 'b'], 'past_only_features': ['a'], 'future_covariates': ['b'], 'horizon_timestamps': timestamps, 'target': 'fixture_target', 'origin_utc': timestamps[0], 'correction_baseline_field': 'solar_da_model_pred_mw' if key == 'pv_update' else None, 'correction_baseline_values': [3] if key == 'pv_update' else []})
    registry = {'model_family': 'original_timesfm3', 'shared_model_instances': 1, 'checkpoint_reference': 'google/timesfm-3.0-pytorch', 'source_sha256': 'source', 'offline_inference_entry': str(root / 'entry.py'), 'sdk_manifest': str(root / 'sdk.json'), 'tasks': tasks}
    meta = {'canonical_model_id': registry['checkpoint_reference'], 'source_sha256': 'source', 'input_archive_sha256': shared.file_hash(root / 'four_task_inputs.npz'), 'tasks': inputs}
    sdk = {'members': [{'path': 'sdk.py', 'sha256': shared.file_hash(root / 'original_sdk' / 'sdk.py')}]}
    for name, obj in [('registry', registry), ('inputs', meta), ('sdk', sdk)]:
        (root / (name + '.json')).write_text(json.dumps(obj))
    registration = {'protocol': shared.PROTOCOL, 'asset_root': str(root), 'interpreter': {'path': sys.executable, 'sha256': shared.file_hash(Path(sys.executable).resolve())}}
    for name in ('registry', 'inputs', 'sdk'):
        registration[name] = {'path': name + '.json', 'sha256': shared.file_hash(root / (name + '.json'))}
    registration['entry'] = {'path': 'entry.py', 'sha256': shared.file_hash(root / 'entry.py')}
    return (registration, meta)

def change_json(reg, asset, change):
    path = Path(reg['asset_root']) / reg[asset]['path']
    value = json.loads(path.read_text())
    change(value)
    path.write_text(json.dumps(value))
    reg[asset]['sha256'] = shared.file_hash(path)

def fixture_invoke(*args):
    if args[2] == ['probe']:
        return {'python': 'software-fixture', 'dependencies': {'numpy': True, 'torch': True}}
    if args[2] == ['sdk_probe']:
        return {'sdk_imported': True, 'weight_loaded': False}
    return {'status': 'inputs_validated', 'weight_inference_performed': False}

def fixture_result(meta):
    rows = []
    for task in meta['tasks']:
        for stamp in task['horizon_timestamps']:
            baseline = 3 if task['correction_baseline_field'] else None
            rows.append({'module': task['module'], 'timestamp_utc': stamp, 'forecast_origin_utc': task['origin_utc'], 'raw_target_prediction': 2, 'prediction': 5 if baseline else 2, 'correction_baseline': baseline, 'q10_raw': 1, 'q50_raw': 2, 'q90_raw': 3})
    return {'status': 'succeeded', 'model_family': 'TimesFM3', 'model_load_count': 1, 'tasks': 4, 'output_points': 50, 'task_calls': [{'module': n, 'points': h} for n, h in shared.TASKS.values()], 'offline': True, 'training_called': False, 'input_archive_sha256': meta['input_archive_sha256'], 'predictions': rows}
import tempfile
import unittest
from unittest.mock import patch

class EnergySharedRuntimeTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp_path = Path(temporary.name)
        self.registered = build_registered(self.tmp_path)

    def patch(self, target, name, value):
        replacement = patch.object(target, name, value)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def test_missing_weights_blocks_new_inference_but_inputs_diagnosed(self):
        registered = self.registered
        tmp_path = self.tmp_path
        reg, _ = registered
        self.patch(shared, '_invoke', fixture_invoke)
        report = shared.inspect_runtime(reg, scratch_root=tmp_path)
        self.assertTrue(report['state'] == 'blocked')
        self.assertTrue(report['assets']['points'] == 50)
        self.assertTrue(report['inputs']['weight_inference_performed'] is False)
        self.assertTrue(report['checkpoint']['ready'] is False)
        self.assertTrue(report['new_inference'] is False)

    def test_tampered_asset_rejected_entry(self):
        registered = self.registered
        asset = 'entry'
        reg, _ = registered
        (Path(reg['asset_root']) / reg[asset]['path']).write_text('changed')
        with self.assertRaisesRegex(ValueError, '校验'):
            shared._contracts(reg)

    def test_tampered_asset_rejected_sdk(self):
        registered = self.registered
        asset = 'sdk'
        reg, _ = registered
        (Path(reg['asset_root']) / reg[asset]['path']).write_text('changed')
        with self.assertRaisesRegex(ValueError, '校验'):
            shared._contracts(reg)

    def test_tampered_asset_rejected_inputs(self):
        registered = self.registered
        asset = 'inputs'
        reg, _ = registered
        (Path(reg['asset_root']) / reg[asset]['path']).write_text('changed')
        with self.assertRaisesRegex(ValueError, '校验'):
            shared._contracts(reg)

    def test_tampered_asset_rejected_registry(self):
        registered = self.registered
        asset = 'registry'
        reg, _ = registered
        (Path(reg['asset_root']) / reg[asset]['path']).write_text('changed')
        with self.assertRaisesRegex(ValueError, '校验'):
            shared._contracts(reg)

    def test_feature_order_mismatch_rejected(self):
        registered = self.registered
        reg, _ = registered
        change_json(reg, 'inputs', lambda value: value['tasks'][0].update(feature_names=['b', 'a']))
        with self.assertRaisesRegex(ValueError, '顺序'):
            shared._contracts(reg)

    def test_native_horizon_not_96(self):
        registered = self.registered
        reg, _ = registered
        change_json(reg, 'inputs', lambda value: value['tasks'][0].update(horizon=96))
        with self.assertRaisesRegex(ValueError, '小时窗口'):
            shared._contracts(reg)

    def test_pv_original_k10_baseline_mandatory(self):
        registered = self.registered
        reg, _ = registered
        change_json(reg, 'inputs', lambda value: value['tasks'][1].update(correction_baseline_field='other'))
        with self.assertRaisesRegex(ValueError, 'K10'):
            shared._contracts(reg)

    def test_spread_cannot_add_actual_day_ahead(self):
        registered = self.registered
        reg, _ = registered
        change_json(reg, 'inputs', lambda value: value['tasks'][3].update(correction_baseline_field='dam_lmp'))
        with self.assertRaisesRegex(ValueError, '价差'):
            shared._contracts(reg)

    def test_path_escape_rejected(self):
        registered = self.registered
        reg, _ = registered
        reg['entry']['path'] = '../elsewhere.py'
        with self.assertRaisesRegex(ValueError, '授权目录'):
            shared._contracts(reg)

    def test_licence_guard_before_any_execution(self):
        registered = self.registered
        tmp_path = self.tmp_path
        reg, _ = registered
        self.patch(shared, 'inspect_runtime', lambda *a, **kw: self.fail('must not execute'))
        for attestation in ({}, {'purpose': 'production'}, {'purpose': 'noncommercial_research', 'nonproduction': True, 'authorized': True}):
            with self.subTest(attestation=attestation):
                with self.assertRaises(PermissionError):
                    shared.execute_offline(reg, scratch_root=tmp_path, output=tmp_path / 'result', license_attestation=attestation)

    def test_checkpoint_file_set_and_hash_pinned(self):
        registered = self.registered
        tmp_path = self.tmp_path
        reg, _ = registered
        checkpoint = tmp_path / 'checkpoint'
        checkpoint.mkdir()
        for name in ('config.json', 'model.safetensors'):
            (checkpoint / name).write_text('software fixture, not weights')
        reg['checkpoint'] = {'path': str(checkpoint), 'files': [{'path': n, 'sha256': shared.file_hash(checkpoint / n)} for n in ('config.json', 'model.safetensors')]}
        self.assertTrue(shared._checkpoint(reg) == checkpoint)
        (checkpoint / 'extra.safetensors').write_text('unregistered')
        with self.assertRaisesRegex(ValueError, '集合'):
            shared._checkpoint(reg)

    def test_result_exact_points_and_k10(self):
        registered = self.registered
        _, meta = registered
        result = fixture_result(meta)
        self.assertTrue(len(shared._validate_result(result, meta)) == 50)
        result['predictions'][24]['prediction'] = 2
        with self.assertRaisesRegex(ValueError, 'K10'):
            shared._validate_result(result, meta)

    def test_invalid_results_rejected_nonfinite(self):
        registered = self.registered
        change = lambda r: r['predictions'][0].update(raw_target_prediction=float('nan'))
        _, meta = registered
        result = fixture_result(meta)
        change(result)
        with self.assertRaises(ValueError):
            shared._validate_result(result, meta)

    def test_invalid_results_rejected_quantile_order(self):
        registered = self.registered
        change = lambda r: r['predictions'][0].update(q90_raw=0)
        _, meta = registered
        result = fixture_result(meta)
        change(result)
        with self.assertRaises(ValueError):
            shared._validate_result(result, meta)

    def test_invalid_results_rejected_duplicate_timestamp(self):
        registered = self.registered
        change = lambda r: r['predictions'].__setitem__(1, r['predictions'][0])
        _, meta = registered
        result = fixture_result(meta)
        change(result)
        with self.assertRaises(ValueError):
            shared._validate_result(result, meta)

    def test_invalid_results_rejected_multiple_models(self):
        registered = self.registered
        change = lambda r: r.update(model_load_count=4)
        _, meta = registered
        result = fixture_result(meta)
        change(result)
        with self.assertRaises(ValueError):
            shared._validate_result(result, meta)

    def test_network_is_denied_inside_real_subprocess(self):
        tmp_path = self.tmp_path
        entry = tmp_path / 'network.py'
        entry.write_text("import socket\nsocket.create_connection(('127.0.0.1',9))")
        with self.assertRaisesRegex(ValueError, '离线入口执行失败'):
            shared._invoke(Path(sys.executable), entry, ['execute'], tmp_path, 10)

    def test_child_process_is_denied(self):
        tmp_path = self.tmp_path
        entry = tmp_path / 'child.py'
        entry.write_text("import subprocess,sys\nsubprocess.run([sys.executable,'-V'])")
        with self.assertRaisesRegex(ValueError, '离线入口执行失败'):
            shared._invoke(Path(sys.executable), entry, ['execute'], tmp_path, 10)

    def test_interpreter_invocation_keeps_virtualenv_path(self):
        registered = self.registered
        reg, _ = registered
        actual = Path(reg['interpreter']['path']).absolute()
        self.assertTrue(shared._contracts(reg)[5] == actual)

    def test_input_failure_does_not_hide_checkpoint_diagnostic(self):
        registered = self.registered
        tmp_path = self.tmp_path
        reg, _ = registered

        def failing(*args):
            if args[2] == ['probe']:
                return {'dependencies': {'numpy': False}}
            raise ValueError('输入不能加载')
        self.patch(shared, '_invoke', failing)
        report = shared.inspect_runtime(reg, scratch_root=tmp_path)
        self.assertTrue(not report['checkpoint']['ready'])
        self.assertTrue(not report['inputs']['ready'])
        self.assertTrue(len(report['reasons']) == 3)

    def test_software_fixture_execution_orchestration_and_no_overwrite(self):
        registered = self.registered
        tmp_path = self.tmp_path
        'Protocol exercise with fake outputs; no inference or real weights involved.'
        reg, meta = registered
        checkpoint = tmp_path / 'fixture-checkpoint'
        checkpoint.mkdir()
        for name in ('config.json', 'model.safetensors'):
            (checkpoint / name).write_text('software fixture, never load this')
        reg['checkpoint'] = {'path': str(checkpoint), 'files': [{'path': n, 'sha256': shared.file_hash(checkpoint / n)} for n in ('config.json', 'model.safetensors')]}
        self.patch(shared, 'inspect_runtime', lambda *a, **k: {'state': 'ready_for_licensed_research'})

        def fake_call(interpreter, entry, args, scratch, timeout):
            result = fixture_result(meta)
            result['checkpoint_files'] = [{'path': str(checkpoint / f['path']), 'sha256': f['sha256']} for f in reg['checkpoint']['files']]
            Path(args[args.index('--output') + 1]).write_text(json.dumps(result))
            return {'status': 'fixture-only'}
        self.patch(shared, '_invoke', fake_call)
        output = tmp_path / 'software-fixture-receipt.json'
        kwargs = {'scratch_root': tmp_path, 'output': output, 'license_attestation': {'purpose': 'noncommercial_research', 'nonproduction': True, 'authorized': True, 'evidence': 'software fixture'}}
        result = shared.execute_offline(reg, **kwargs)
        self.assertTrue(len(result['predictions']) == 50)
        self.assertTrue(result['strict_pit_supported'] is False)
        with self.assertRaisesRegex(ValueError, '覆盖'):
            shared.execute_offline(reg, **kwargs)
if __name__ == '__main__':
    unittest.main()
