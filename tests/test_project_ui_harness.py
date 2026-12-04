"""本地Git/文件夹具；不碰用户暂存区、正式库、外部模型或网络。"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


reviewer = load('ui_harness_reviewer', ROOT / 'scripts/review_project_harness.py')
installer = load('ui_harness_installer', ROOT / 'scripts/install_project_harness.py')


class ProjectHarnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='cecep-harness-')
        self.root = Path(self.temp.name).resolve()
        self.git('init', '-q')
        self.git('config', 'core.autocrlf', 'false')
        self.write('apps/web/src/EnergyTimeContext.tsx', '<input type="date"/>\n')
        self.write('scripts/test_energy_harness_fixture.mjs', "import fs from 'node:fs';const text=fs.readFileSync(new URL('../apps/web/src/EnergyTimeContext.tsx',import.meta.url),'utf8');if(text.includes('BAD_DUPLICATE'))process.exit(9);console.log('fixture-ok');\n")
        (self.root / 'apps/web/node_modules/esbuild').mkdir(parents=True)
        self.policy({'date': {'count': 1, 'role': '全局业务日'}})
        self.assertEqual(reviewer.review(self.root, worktree=True, sync=True)['status'], 'analysed')
        self.git('add', 'apps/web/src', 'scripts', 'harness')

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), *args], capture_output=True, check=True, env=os.environ.copy())

    def write(self, name, contents):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(contents, encoding='utf-8', newline='\n')

    def policy(self, fields):
        data = {'version': 1, 'checks': ['scripts/test_energy_harness_fixture.mjs'], 'time_controls': {'apps/web/src/EnergyTimeContext.tsx': fields}}
        file = self.root / reviewer.POLICY
        old = file.read_text(encoding='utf-8') if file.exists() else ''
        table = old.split(reviewer.BEGIN, 1)[1].split(reviewer.END, 1)[0] if old else '\n待同步\n'
        self.write(reviewer.POLICY, '# 人工规则保留\n\n```json\n' + json.dumps(data, ensure_ascii=False, indent=2) + '\n```\n\n' + reviewer.BEGIN + table + reviewer.END + '\n')

    def test_staged_snapshot_passes_and_ignores_unstaged_source(self):
        self.write('apps/web/src/EnergyTimeContext.tsx', '<input type="date"/>\nBAD_DUPLICATE\n')
        result = reviewer.review(self.root, check=True)
        self.assertEqual(result['status'], 'passed', result)
        self.assertEqual(result['basis'], 'staged_index')
        self.assertTrue(result['checks'][0]['passed'])

    def test_broken_staged_version_cannot_borrow_fixed_worktree(self):
        self.write('apps/web/src/EnergyTimeContext.tsx', '<input type="date"/>\nBAD_DUPLICATE\n')
        self.git('add', 'apps/web/src/EnergyTimeContext.tsx')
        self.write('apps/web/src/EnergyTimeContext.tsx', '<input type="date"/>\n')
        result = reviewer.review(self.root, check=True)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('暂存版本检查失败', result['problem'])
        self.assertFalse(result['checks'][0]['passed'])

    def test_new_time_control_requires_declared_business_role(self):
        self.write('apps/web/src/EnergyOtherView.tsx', '<input type="datetime-local"/>')
        self.git('add', 'apps/web/src/EnergyOtherView.tsx')
        result = reviewer.review(self.root, sync=True, check=True)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('EnergyOtherView.tsx', result['problem'])
        self.assertEqual(result['checks'], [])

    def test_active_imports_cannot_hide_a_control_under_another_filename(self):
        self.write('apps/web/src/App.tsx', "import './EnergyTimeContext';import './OtherDate';")
        self.write('apps/web/src/OtherDate.tsx', '<input type="date"/>')
        self.git('add', 'apps/web/src')
        result = reviewer.review(self.root, check=True)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('OtherDate.tsx', result['problem'])

    def test_index_change_during_check_requires_rechecking(self):
        script = "import fs from 'node:fs';import cp from 'node:child_process';const root=" + json.dumps(str(self.root)) + ";fs.writeFileSync(root+'/apps/web/src/EnergyTimeContext.tsx','<input type=\"date\"/>\\nchanged');cp.execFileSync('git',['-C',root,'add','apps/web/src/EnergyTimeContext.tsx']);"
        self.write('scripts/test_energy_harness_fixture.mjs', script)
        self.git('add', 'scripts')
        result = reviewer.review(self.root, check=True)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('检查期间变化', result['problem'])
        self.assertTrue(result['checks'][0]['passed'])

    def test_generated_harness_update_requires_staging_same_update(self):
        self.write('apps/web/src/EnergyTimeContext.tsx', '<input type="date"/><input type="datetime-local"/>')
        self.policy({'date': {'count': 1, 'role': '业务日'}, 'datetime-local': {'count': 1, 'role': '观察截止'}})
        self.git('add', 'apps/web/src', 'harness')
        staged_before = self.git('show', ':' + reviewer.POLICY).stdout
        result = reviewer.review(self.root, sync=True, check=True)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('未自动暂存', result['problem'])
        self.assertEqual(self.git('show', ':' + reviewer.POLICY).stdout, staged_before)
        self.assertIn('| datetime-local | 1 | 观察截止 |', (self.root / reviewer.POLICY).read_text(encoding='utf-8'))
        self.git('add', reviewer.POLICY)
        self.assertEqual(reviewer.review(self.root, check=True)['status'], 'passed')

    def test_sync_does_not_overwrite_unstaged_human_rules(self):
        self.write('apps/web/src/EnergyTimeContext.tsx', '<input type="date"/><input type="date"/>')
        self.policy({'date': {'count': 2, 'role': '明确的不同日期职责'}})
        self.git('add', 'apps/web/src', 'harness')
        file = self.root / reviewer.POLICY
        text = file.read_text(encoding='utf-8') + '\n人工尚未暂存的规则说明\n'
        file.write_text(text, encoding='utf-8')
        result = reviewer.review(self.root, sync=True, check=True)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('未暂存', result['problem'])
        self.assertEqual(file.read_text(encoding='utf-8'), text)

    def test_unstaged_policy_change_is_not_ignored_when_inventory_is_same(self):
        file = self.root / reviewer.POLICY
        text = file.read_text(encoding='utf-8') + '\n新增的历史只读规则尚未纳入提交\n'
        file.write_text(text, encoding='utf-8')
        result = reviewer.review(self.root, check=True)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('未暂存', result['problem'])
        self.assertEqual(file.read_text(encoding='utf-8'), text)

    def test_line_endings_do_not_cause_perpetual_harness_changes(self):
        file = self.root / reviewer.POLICY
        file.write_bytes(file.read_bytes().replace(b'\n', b'\r\n'))
        self.git('add', reviewer.POLICY)
        result = reviewer.review(self.root, sync=True, check=True)
        self.assertEqual(result['status'], 'passed', result)
        self.assertIn('无需重复扩写', result['harness_action'])

    def test_backend_only_changes_do_not_claim_ui_verified(self):
        self.git('reset', '-q')
        self.write('src/cecep_console/energy_time_policy.py', '# backend fixture')
        self.git('add', 'src')
        result = reviewer.review(self.root, check=True)
        self.assertEqual(result['status'], 'analysed')
        self.assertEqual(result['checks'], [])
        self.assertIn('不将界面检查冒称后端验证', result['harness_action'])

    def test_installer_preserves_existing_hook_and_is_idempotent(self):
        self.write('.githooks/pre-commit', '#!/bin/sh\nprintf harness > harness-marker\n')
        self.write('scripts/review_project_harness.py', '# installer presence fixture')
        hook = self.root / '.git/hooks/pre-commit'
        old = '#!/bin/sh\nprintf legacy > legacy-marker\nexit 7\n'
        hook.write_text(old, encoding='utf-8', newline='\n')
        hook.chmod(0o755)
        first = installer.install(self.root)
        self.assertTrue(first['preserved_previous'])
        self.assertFalse(installer.install(self.root)['changed'])
        result = subprocess.run(['git', '-C', str(self.root), 'hook', 'run', 'pre-commit'], capture_output=True,env=os.environ.copy())
        self.assertEqual(result.returncode, 7)
        self.assertTrue((self.root / 'legacy-marker').is_file())
        self.assertFalse((self.root / 'harness-marker').exists())
        self.assertEqual((hook.parent / 'pre-commit.cecep-previous').read_text(encoding='utf-8'), old)

    def test_custom_hook_configuration_is_not_replaced(self):
        self.git('config', 'core.hooksPath', 'existing-team-hooks')
        with self.assertRaisesRegex(ValueError, '未覆盖'):
            installer.install(self.root)
        self.assertEqual(self.git('config', '--get', 'core.hooksPath').stdout.decode().strip(), 'existing-team-hooks')


if __name__ == '__main__':
    unittest.main()
