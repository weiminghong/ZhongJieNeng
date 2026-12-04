"""Pinned, offline adapter for the original one-model/four-task TimesFM caller.

This adapter accepts the existing prepared input pack, not arbitrary dates.
Registration is supplied by the trusted host, never by an HTTP request body.
It does not fit models, download checkpoints, register results, or approve a
licence. Historical result reading remains a separate model-service operation.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile

PROTOCOL = 'original_shared_offline_v1'
TASKS = {'pv_day': ('day_ahead_generation', 24),
         'pv_update': ('intraday_generation_correction', 1),
         'price_day': ('day_ahead_price', 24),
         'price_update': ('intraday_spread', 1)}


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def _checked(root, relative, expected):
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise ValueError('资产必须使用登记根目录内的相对路径')
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError('登记资产缺失或越过授权目录：' + relative)
    if not isinstance(expected, str) or len(expected) != 64 or file_hash(path) != expected:
        raise ValueError('登记资产校验不符：' + relative)
    return path


def _json_asset(root, record):
    path = _checked(root, record['path'], record['sha256'])
    return json.loads(path.read_text(encoding='utf-8')), path


def _contracts(registration):
    if registration.get('protocol') != PROTOCOL:
        raise ValueError('请登记原共享模型离线协议版本')
    root = Path(registration['asset_root']).resolve(strict=True)
    registry, _ = _json_asset(root, registration['registry'])
    meta, _ = _json_asset(root, registration['inputs'])
    sdk, _ = _json_asset(root, registration['sdk'])
    entry = _checked(root, registration['entry']['path'], registration['entry']['sha256'])
    if entry.parent != root:
        raise ValueError('原调用入口必须与固定输入包处于同一目录')
    if Path(registry['offline_inference_entry']).resolve() != entry:
        raise ValueError('调用入口与原任务登记不一致')
    if Path(registry['sdk_manifest']).resolve() != (root / registration['sdk']['path']).resolve():
        raise ValueError('SDK与原任务登记不一致')
    if (registry.get('model_family'), registry.get('shared_model_instances'),
        registry.get('checkpoint_reference')) != ('original_timesfm3', 1, 'google/timesfm-3.0-pytorch'):
        raise ValueError('不是已选定的单一原共享模型主体')
    if meta.get('canonical_model_id') != registry['checkpoint_reference'] or meta.get('source_sha256') != registry['source_sha256']:
        raise ValueError('输入来源或模型版本不一致')
    archive = _checked(root, 'four_task_inputs.npz', meta['input_archive_sha256'])
    if len(meta.get('tasks', [])) != 4 or len(registry.get('tasks', [])) != 4:
        raise ValueError('四任务登记不完整')
    by_name = {t['module']: t for t in meta['tasks']}
    by_id = {t['module_id']: t for t in registry['tasks']}
    if set(by_id) != set(TASKS) or set(by_name) != {v[0] for v in TASKS.values()}:
        raise ValueError('任务重复或不属于原四模块')
    for key, (name, horizon) in TASKS.items():
        task, declared = by_name[name], by_id[key]
        if declared['original_module'] != name or task['horizon'] != horizon or declared['native_horizon_hours'] != horizon:
            raise ValueError('原生小时窗口不匹配，不能复制成季度点')
        for field in ('feature_names', 'past_only_features', 'future_covariates'):
            if task[field] != declared[field]:
                raise ValueError('原字段顺序或历史/未来协变量分组不一致')
        if len(task['horizon_timestamps']) != horizon or len(set(task['horizon_timestamps'])) != horizon:
            raise ValueError('目标小时重复或缺失')
        if task['target'] != declared['output_target']:
            raise ValueError('原输出标签不一致')
        if key == 'pv_update' and task.get('correction_baseline_field') != 'solar_da_model_pred_mw':
            raise ValueError('日内功率必须绑定原K10基线')
        if key != 'pv_update' and task.get('correction_baseline_field') is not None:
            raise ValueError('价差不能偷偷加回实际日前价或其他基线')
    if not sdk.get('members'):
        raise ValueError('SDK没有逐文件登记')
    for member in sdk['members']:
        _checked(root, 'original_sdk/' + member['path'], member['sha256'])
    # Keep the virtualenv executable path: resolving its symlink for execution
    # would silently switch sys.prefix and discard the intended environment.
    interpreter = Path(registration['interpreter']['path']).absolute()
    if file_hash(interpreter) != registration['interpreter']['sha256']:
        raise ValueError('已登记解释器发生变化')
    return root, registry, meta, sdk, entry, interpreter, archive


# A process-local audit guard supplements local_files_only and HF offline flags.
# It also prevents the pinned caller from delegating network access to a child.
_RUNNER = """import sys,runpy,json,importlib.util
def guard(event,args):
 if event in ('socket.connect','socket.connect_ex','socket.getaddrinfo','socket.bind','subprocess.Popen','os.system','os.exec','os.posix_spawn'):
  raise PermissionError('offline model process forbids networking and child processes')
sys.addaudithook(guard)
sys.dont_write_bytecode=True
entry,mode=sys.argv[1:3]
if mode=='probe':
 print(json.dumps({'python':sys.version.split()[0], 'dependencies':{m:bool(importlib.util.find_spec(m)) for m in ('numpy','torch','huggingface_hub','safetensors')}}))
elif mode=='sdk_probe':
 from pathlib import Path
 sys.path.insert(0,str(Path(entry).parent/'original_sdk'))
 import torch
 from timesfm3 import ModelConfig,TimesFM3Evaluator
 print(json.dumps({'sdk_imported':True,'torch_version':torch.__version__,'weight_loaded':False}))
else:
 sys.argv=[entry]+sys.argv[3:]
 runpy.run_path(entry,run_name='__main__')
"""


def _invoke(interpreter, entry, args, scratch, timeout):
    env = {k: v for k, v in os.environ.items() if not any(s in k.upper() for s in ('TOKEN', 'PASSWORD', 'SECRET', 'PROXY', 'API_KEY'))}
    env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_DATASETS_OFFLINE='1',
               PYTHONDONTWRITEBYTECODE='1', HF_HUB_DISABLE_TELEMETRY='1',
               HF_HOME=str(scratch), XDG_CACHE_HOME=str(scratch), TORCH_HOME=str(scratch),
               TMPDIR=str(scratch), TMP=str(scratch), TEMP=str(scratch),
               OMP_NUM_THREADS='4', OPENBLAS_NUM_THREADS='4', MKL_NUM_THREADS='4')
    try:
        process = subprocess.run([str(interpreter), '-I', '-B', '-c', _RUNNER, str(entry), *args],
                                 cwd=scratch, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ValueError('原模型离线调用超时，未确认成功输出') from None
    if process.returncode:
        # Never expose SDK stderr, environment or possible credential content.
        raise ValueError('原离线入口执行失败；请核对解释器依赖、输入包和本地权重')
    try:
        return json.loads(process.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise ValueError('原离线入口没有返回有效执行回执') from None


def _checkpoint(registration):
    checkpoint = registration.get('checkpoint')
    if not checkpoint:
        raise ValueError('尚未登记可读本地权重目录和逐文件校验值；没有发起下载')
    root = Path(checkpoint['path']).resolve(strict=True)
    files = checkpoint.get('files', [])
    names = [r['path'] for r in files]
    if len(set(names)) != len(names) or 'config.json' not in names or not any(n.endswith('.safetensors') for n in names):
        raise ValueError('权重登记缺config或safetensors，不能借用其他模型')
    # All direct weights consumed by the original glob must be pinned.
    consumed = {'config.json', *(p.name for p in root.glob('*.safetensors'))}
    if consumed != set(names):
        raise ValueError('本地权重文件集合与登记不一致')
    for row in files:
        _checked(root, row['path'], row['sha256'])
    return root


def inspect_runtime(registration, *, scratch_root, timeout=45):
    """Return independent input/runtime/checkpoint/licence diagnostics; no model load."""
    result = {'protocol': PROTOCOL, 'state': 'blocked', 'new_inference': False,
              'network_allowed': False, 'training_called': False, 'reasons': [],
              'input_pack_only': True, 'strict_pit_supported': False,
              'license_guard': '仅允许有明确许可声明的非商业、非生产研究；未代为批准许可'}
    try:
        root, registry, meta, sdk, entry, interpreter, _ = _contracts(registration)
        result['assets'] = {'ready': True, 'sdk_members': len(sdk['members']),
                            'tasks': [{'module': k, 'native_horizon_hours': h,
                                       'origin': next(t['origin_utc'] for t in meta['tasks'] if t['module'] == n)}
                                      for k, (n, h) in TASKS.items()], 'points': 50}
        with tempfile.TemporaryDirectory(prefix='shared-check-', dir=scratch_root) as scratch:
            runtime = _invoke(interpreter, entry, ['probe'], Path(scratch), timeout)
            result['runtime'] = runtime
            if not all(runtime['dependencies'].values()):
                result['reasons'].append('已登记解释器缺少原SDK依赖：' + ', '.join(k for k, v in runtime['dependencies'].items() if not v))
            try:
                checked = _invoke(interpreter, entry, ['validate', '--validate-inputs'], Path(scratch), timeout)
                if checked.get('status') != 'inputs_validated' or checked.get('weight_inference_performed') is not False:
                    raise ValueError('原输入校验入口未明确证明仅校验输入')
                result['inputs'] = checked
            except ValueError as exc:
                result['inputs'] = {'ready': False, 'reason': str(exc)}
                result['reasons'].append(str(exc))
            if all(runtime['dependencies'].values()):
                try:
                    imported = _invoke(interpreter, entry, ['sdk_probe'], Path(scratch), timeout)
                    if imported.get('sdk_imported') is not True or imported.get('weight_loaded') is not False:
                        raise ValueError('SDK无权重导入检查没有有效回执')
                    result['sdk_runtime'] = imported
                    if sdk.get('torch_version') and imported.get('torch_version', '').split('+')[0] != sdk['torch_version'].split('+')[0]:
                        result['reasons'].append('当前Torch与原SDK登记版本不一致，需要独立核验兼容性后再登记')
                except ValueError as exc:
                    result['sdk_runtime'] = {'ready': False, 'reason': str(exc)}
                    result['reasons'].append(str(exc))
        try:
            path = _checkpoint(registration)
            result['checkpoint'] = {'ready': True, 'path': str(path), 'files': registration['checkpoint']['files']}
        except (ValueError, OSError, KeyError) as exc:
            result['checkpoint'] = {'ready': False, 'reason': str(exc) if isinstance(exc, ValueError) else '登记权重目录或文件不可读'}
            result['reasons'].append(result['checkpoint']['reason'])
        result['state'] = 'ready_for_licensed_research' if not result['reasons'] else 'blocked'
    except (ValueError, OSError, KeyError, TypeError) as exc:
        result['reasons'].append(str(exc) if isinstance(exc, ValueError) else '资产登记不完整或路径不可读，请核对原版本登记')
    return result


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('模型返回非有限数值')
    return float(value)


def _validate_result(result, meta):
    if result.get('model_family') != 'TimesFM3':
        raise ValueError('执行结果不是原共享主体')
    if (result.get('status'), result.get('model_load_count'), result.get('tasks'),
        result.get('output_points'), result.get('offline'), result.get('training_called')) != ('succeeded', 1, 4, 50, True, False):
        raise ValueError('执行结果不符合单主体四任务离线合同')
    calls = result.get('task_calls', [])
    if len(calls) != 4 or {(c['module'], c['points']) for c in calls} != {(n, h) for n, h in TASKS.values()}:
        raise ValueError('原四任务调用回执缺失或窗口不一致')
    if result.get('input_archive_sha256') != meta['input_archive_sha256']:
        raise ValueError('输出没有绑定本次输入版本')
    rows = result.get('predictions', [])
    expected = {(t['module'], stamp): (t, i) for t in meta['tasks'] for i, stamp in enumerate(t['horizon_timestamps'])}
    if len(rows) != 50:
        raise ValueError('原生50小时点输出不完整')
    seen = set()
    for row in rows:
        key = (row['module'], row['timestamp_utc'])
        if key not in expected or key in seen:
            raise ValueError('输出时段重复或超出原输入窗口')
        seen.add(key)
        task, i = expected[key]
        raw, adopted = _finite(row['raw_target_prediction']), _finite(row['prediction'])
        if row.get('forecast_origin_utc') != task['origin_utc']:
            raise ValueError('输出发出时间与本次输入不一致')
        baseline = task['correction_baseline_values'][i] if task['correction_baseline_field'] else None
        if row.get('correction_baseline') != baseline or adopted != (max(0., baseline + raw) if baseline is not None else raw):
            raise ValueError('原K10基线加回或价差标签被改变')
        quantiles = [_finite(row[k]) for k in ('q10_raw', 'q50_raw', 'q90_raw')]
        if quantiles != sorted(quantiles):
            raise ValueError('原分位数顺序不合法')
    return rows


def execute_offline(registration, *, scratch_root, output, license_attestation, timeout=600):
    """Run the pinned original caller once; caller must persist returned run DTO.

    `output` is a new receipt path on the authorized server data disk. A positive
    attestation records a host-supplied research decision, never grants a licence.
    The existing pack covers 2025-10-01 only; do not use this for arbitrary days.
    """
    if not isinstance(license_attestation, dict) or license_attestation.get('purpose') != 'noncommercial_research' or license_attestation.get('nonproduction') is not True or license_attestation.get('authorized') is not True or not isinstance(license_attestation.get('evidence'), str) or not license_attestation['evidence'].strip():
        raise PermissionError('需要明确的非商业、非生产研究许可记录；系统不代为批准')
    output = Path(output)
    if output.exists():
        raise ValueError('输出已存在，不能覆盖旧运行收据')
    report = inspect_runtime(registration, scratch_root=scratch_root)
    if report['state'] != 'ready_for_licensed_research':
        raise ValueError('未执行新推理：' + '；'.join(report['reasons']))
    _, _, meta, _, entry, interpreter, _ = _contracts(registration)
    checkpoint = _checkpoint(registration)
    with tempfile.TemporaryDirectory(prefix='shared-infer-', dir=scratch_root) as scratch:
        temporary = Path(scratch) / 'original-result.json'
        _invoke(interpreter, entry, ['execute', '--checkpoint', str(checkpoint), '--output', str(temporary)], Path(scratch), timeout)
        result = json.loads(temporary.read_text(encoding='utf-8'))
        rows = _validate_result(result, meta)
        # Recheck assets after execution before claiming a fixed-version result.
        _contracts(registration)
        _checkpoint(registration)
        returned = {Path(f['path']).name: f['sha256'] for f in result.get('checkpoint_files', [])}
        if returned != {f['path']: f['sha256'] for f in registration['checkpoint']['files']}:
            raise ValueError('实际调用权重与固定登记不一致')
        answer = {**result, 'protocol': PROTOCOL, 'origin': 'new_offline_inference',
                  'new_inference': True, 'predictions': rows, 'registration': registration,
                  'license_attestation': license_attestation,
                  'strict_pit_supported': False, 'production_eligibility_not_established': True}
        # Exclusive creation is also checked at write time, after the long call.
        with output.open('x', encoding='utf-8') as handle:
            json.dump(answer, handle, ensure_ascii=False, allow_nan=False)
        return answer
