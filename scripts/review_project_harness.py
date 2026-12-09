"""按暂存版本分析项目UI/Harness影响；只同步指定的生成表，不自动暂存。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from functools import lru_cache

POLICY = 'harness/frontend-workflow.md'
BEGIN = '<!-- project-harness:time-controls:start -->'
END = '<!-- project-harness:time-controls:end -->'
CONTROL = re.compile(r'\btype\s*=\s*["\'](date|time|month|datetime-local)["\']')


class ReviewProblem(Exception):
    pass


def git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, check=check, env=os.environ.copy())


def repository() -> Path:
    return Path(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True, env=os.environ.copy()).strip()).resolve()


def index_entries(root: Path) -> dict[str, tuple[str, str]]:
    entries = {}
    for row in git(root, 'ls-files', '--stage', '-z').stdout.decode('utf-8').split('\0'):
        if not row:
            continue
        meta, path = row.split('\t', 1)
        mode, oid, stage = meta.split()
        if stage != '0':
            raise ReviewProblem('存在未解决的暂存合并冲突：' + path)
        entries[path] = (mode, oid)
    return entries


def head_entries(root: Path) -> tuple[str | None, dict[str, tuple[str, str]]]:
    current = git(root, 'rev-parse', '--verify', 'HEAD', check=False)
    if current.returncode:
        return None, {}
    oid = current.stdout.decode().strip()
    entries = {}
    for row in git(root, 'ls-tree', '-r', '-z', '--full-tree', oid).stdout.decode('utf-8').split('\0'):
        if row:
            meta, path = row.split('\t', 1)
            mode, _, blob = meta.split()
            entries[path] = (mode, blob)
    return oid, entries


def affected(path: str) -> bool:
    return (path.startswith('apps/web/src/') and path.endswith(('.ts', '.tsx', '.css'))
            or path in {'AGENTS.md', 'DESIGN.md', POLICY, 'harness/frontend-copy-contract.json', '.githooks/pre-commit', 'scripts/test_energy_frontend_copy.mjs'}
            or path.startswith('scripts/test_energy_') and path.endswith('.mjs')
            or path in {'scripts/review_project_harness.py', 'scripts/install_project_harness.py'}
            or path.startswith('src/cecep_console/energy_') and any(s in path for s in ('time', 'context', 'clock')))


def source_paths(root: Path, worktree: bool) -> list[str]:
    args = ['ls-files', '-z'] + (['--cached', '--others', '--exclude-standard'] if worktree else [])
    return sorted(set(p for p in git(root, *args).stdout.decode('utf-8').split('\0') if p))


@lru_cache(maxsize=4096)
def read_blob(root: Path, oid: str) -> bytes:
    return git(root, 'cat-file', 'blob', oid).stdout


def read_source(root: Path, path: str, worktree: bool, index: dict | None = None) -> bytes | None:
    if worktree:
        file = (root / path).resolve()
        if not file.is_relative_to(root):
            raise ReviewProblem('源码路径超出项目：' + path)
        return file.read_bytes() if file.is_file() else None
    if index is not None:
        entry = index.get(path)
        if not entry:
            return None
        return read_blob(root, entry[1])
    else:
        result = git(root, 'show', ':' + path, check=False)
    return result.stdout if result.returncode == 0 else None


def contract(text: str) -> dict:
    match = re.search(r'```json\s*\n(.*?)\n```', text, re.S)
    if not match:
        raise ReviewProblem('项目Harness缺少可执行职责合同。')
    try:
        data = json.loads(match.group(1))
    except (ValueError, TypeError) as error:
        raise ReviewProblem('Harness职责合同不是有效JSON。') from error
    if data.get('version') != 1 or not isinstance(data.get('time_controls'), dict):
        raise ReviewProblem('Harness职责合同版本或时间控件声明无效。')
    for script in data.get('checks', []):
        if not isinstance(script, str) or not re.fullmatch(r'scripts/test_energy_[\w-]+\.mjs', script):
            raise ReviewProblem('Harness检查脚本须为项目内 scripts/test_energy_*.mjs。')
    if not data.get('checks'):
        raise ReviewProblem('Harness没有声明可执行检查。')
    for path, fields in data['time_controls'].items():
        if not isinstance(path, str) or not path.startswith('apps/web/src/') or not path.endswith('.tsx') or posixpath.normpath(path) != path or not isinstance(fields, dict):
            raise ReviewProblem('时间控件职责路径无效：' + str(path))
        for kind, spec in fields.items():
            if kind not in {'date', 'time', 'month', 'datetime-local'} or not isinstance(spec, dict):
                raise ReviewProblem('时间控件类型无效：' + path)
            if type(spec.get('count')) is not int or spec['count'] < 1 or not str(spec.get('role', '')).strip():
                raise ReviewProblem('时间控件须有正数数量和明确业务职责：' + path)
    return data


def without_inventory(text: str) -> str:
    text = text.replace('\r\n', '\n')
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        raise ReviewProblem('Harness自动生成区缺失或重复，不覆盖人工文档。')
    a, rest = text.split(BEGIN, 1)
    _, b = rest.split(END, 1)
    return a + BEGIN + '\n' + END + b


def active_ui(root: Path, files: list[str], worktree: bool, index: dict | None) -> set[str]:
    available = set(files)
    entry = 'apps/web/src/App.tsx'
    if entry not in available:
        return {p for p in files if re.fullmatch(r'apps/web/src/Energy[\w-]+\.tsx', p)}
    pending, seen = [entry], set()
    imports = re.compile(r'(?:\bfrom\s*|\bimport\s*\(?\s*)["\'](\.[^"\']+)["\']')
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        source = read_source(root, path, worktree, index)
        if source is None:
            continue
        for relative in imports.findall(source.decode('utf-8-sig')):
            base = posixpath.normpath(posixpath.join(posixpath.dirname(path), relative))
            if not base.startswith('apps/web/src/'):
                continue
            for suffix in ('', '.tsx', '.ts', '/index.tsx', '/index.ts'):
                candidate = base + suffix
                if candidate in available and candidate.endswith(('.ts', '.tsx')):
                    pending.append(candidate)
                    break
    return seen


def inventory(root: Path, files: list[str], worktree: bool, rules: dict, index: dict | None = None) -> tuple[str, list[str]]:
    actual: dict[str, Counter] = {}
    active = active_ui(root, files, worktree, index)
    for path in active | set(rules):
        if path.endswith('.tsx'):
            source = read_source(root, path, worktree, index)
            if source:
                counts = Counter(CONTROL.findall(source.decode('utf-8-sig')))
                if counts:
                    actual[path] = counts
    rows = ['| 控件所属文件 | 类型 | 数量 | 业务职责 | 入口状态 |', '|---|---|---:|---|---|']
    issues = []
    for path in sorted(set(actual) | set(rules)):
        found = actual.get(path, Counter())
        declared = rules.get(path, {})
        for kind in sorted(set(found) | set(declared)):
            spec = declared.get(kind)
            count = found[kind]
            role = spec.get('role', '') if spec else '未声明职责'
            if not spec or spec['count'] != count:
                issues.append(f'{path}：{kind}实际{count}项；请在现有Harness中核对职责与数量。')
            role = str(role).replace('|', '／').replace('\n', ' ')
            state = '当前入口可达' if path in active else '保留分支，未接主入口'
            rows.append(f'| `{path}` | {kind} | {count} | {role} | {state} |')
    return '\n'.join(rows), issues


def sync_inventory(root: Path, policy: str, table: str, worktree: bool, sync: bool) -> bool:
    without_inventory(policy)
    a, rest = policy.split(BEGIN, 1)
    old, b = rest.split(END, 1)
    desired = '\n' + table + '\n'
    if old == desired:
        return False
    if sync:
        file = root / POLICY
        current = file.read_text(encoding='utf-8-sig')
        if not worktree and without_inventory(current) != without_inventory(policy):
            raise ReviewProblem('Harness存在未暂存的人工修改；未覆盖，请先核对本次提交范围。')
        ca, cr = current.split(BEGIN, 1)
        _, cb = cr.split(END, 1)
        file.write_text(ca + BEGIN + desired + END + cb, encoding='utf-8', newline='\n')
    if not worktree:
        raise ReviewProblem('已分析时间控件覆盖。请将更新后的 ' + POLICY + ' 纳入同一提交后重试；未自动暂存。')
    if not sync:
        raise ReviewProblem('Harness控件覆盖表待更新；运行 --worktree --sync --check。')
    return True


def run_checks(root: Path, files: list[str], worktree: bool, scripts: list[str], results: list | None = None, index: dict | None = None) -> list[dict]:
    node = shutil.which('node')
    if not node:
        raise ReviewProblem('界面提交检查需要现有Node环境，未自动安装依赖。')
    modules = root / 'apps/web/node_modules'
    if not (modules / 'esbuild').is_dir():
        raise ReviewProblem('前端检查依赖尚未安装；请使用项目既有前端环境后提交。')
    base = root / 'runtime/harness/staged'
    base.mkdir(parents=True, exist_ok=True)
    if results is None:
        results = []
    with tempfile.TemporaryDirectory(prefix='review-', dir=base) as directory:
        target = Path(directory).resolve()
        if not target.is_relative_to(base.resolve()):
            raise ReviewProblem('临时检查路径超出项目。')
        for path in files:
            if path.startswith('apps/web/src/') or path in scripts or path == 'harness/frontend-copy-contract.json':
                contents = read_source(root, path, worktree, index)
                if contents is None:
                    continue
                destination = (target / path).resolve()
                if not destination.is_relative_to(target):
                    raise ReviewProblem('暂存文件路径无效：' + path)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(contents)
        env = {**os.environ, 'CECEP_WEB_NODE_MODULES': str(modules)}
        for script in scripts:
            file = target / script
            if not file.is_file():
                raise ReviewProblem('提交缺少已声明检查脚本：' + script)
            result = subprocess.run([node, str(file)], cwd=target, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
            results.append({'script': script, 'passed': result.returncode == 0, 'output': (result.stdout + result.stderr)[-3000:]})
            if result.returncode:
                raise ReviewProblem(('工作区检查失败：' if worktree else '暂存版本检查失败：') + script + '\n' + results[-1]['output'])
    return results


def review(root: Path, worktree: bool = False, sync: bool = False, check: bool = False) -> dict:
    head, previous = head_entries(root)
    index = None if worktree else index_entries(root)
    names = source_paths(root, True) if worktree else sorted(index)
    changed = names if worktree else sorted(name for name in set(index) | set(previous) if index.get(name) != previous.get(name))
    relevant = [x for x in changed if affected(x)]
    digest = hashlib.sha256()
    for name in relevant:
        digest.update(name.encode('utf-8') + b'\0' + (read_source(root, name, worktree, index) or b'<deleted>'))
    report = {'version': 1, 'at': datetime.now(timezone.utc).isoformat(), 'basis': 'working_tree' if worktree else 'staged_index', 'head': head, 'fingerprint': digest.hexdigest(), 'files': relevant, 'rules': ['TIME01', 'TIME02', 'ACTION01', 'ACTION02', 'UI01', 'SCOPE01', 'EVIDENCE01', 'HISTORY01', 'COPY01', 'COPY02', 'COPY03'], 'checks': [], 'status': 'analysing'}
    def finish(result: dict) -> dict:
        if index is not None:
            try:
                if index_entries(root) != index or head_entries(root)[0] != head:
                    return {**result, 'status': 'failed', 'problem': '暂存内容或提交基线在检查期间变化，请按当前版本重新检查后提交。'}
            except ReviewProblem as error:
                return {**result, 'status': 'failed', 'problem': str(error)}
        return result
    if not relevant:
        return finish({**report, 'status': 'not_applicable', 'harness_action': '无相关界面或时间改动'})
    if not worktree and all(path.startswith('src/cecep_console/') for path in relevant):
        return finish({**report, 'status': 'analysed', 'rules': ['TIME01', 'SCOPE01'], 'harness_action': '已识别后端时序影响；本次无前端暂存，不将界面检查冒称后端验证'})
    try:
        raw = read_source(root, POLICY, worktree, index)
        if raw is None:
            raise ReviewProblem('首次启用需将 ' + POLICY + '、项目钩子及检查脚本纳入提交。')
        policy = raw.decode('utf-8-sig').replace('\r\n', '\n')
        if not worktree:
            current_policy = (root / POLICY).read_text(encoding='utf-8-sig')
            if without_inventory(current_policy) != without_inventory(policy):
                raise ReviewProblem('项目Harness人工规则存在未暂存调整；请把相关规则与界面改动纳入同一提交，不用旧规则绕过本次检查。')
        rules = contract(policy)
        table, issues = inventory(root, names, worktree, rules['time_controls'], index)
        report['coverage_issues'] = issues
        if issues:
            raise ReviewProblem('\n'.join(issues))
        updated = sync_inventory(root, policy, table, worktree, sync)
        report['harness_action'] = '已同步生成的控件覆盖表' if updated else '现有规则与控件职责已覆盖，无需重复扩写Harness'
        if check:
            run_checks(root, names, worktree, rules['checks'], report['checks'], index)
        report['status'] = 'passed' if check else 'analysed'
    except (ReviewProblem, OSError, ValueError, subprocess.SubprocessError) as error:
        report['status'] = 'failed'
        report['problem'] = str(error)
    return finish(report)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--staged', action='store_true')
    group.add_argument('--worktree', action='store_true')
    parser.add_argument('--sync', action='store_true')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    root = repository()
    result = review(root, args.worktree, args.sync, args.check)
    out = root / 'runtime/harness/reviews'
    out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    (out / (result['fingerprint'] + '.json')).write_text(text, encoding='utf-8')
    (out / 'latest.json').write_text(text, encoding='utf-8')
    if result['status'] == 'failed':
        print('项目Harness：' + result['problem'], file=sys.stderr)
        return 1
    print('项目Harness：' + result.get('harness_action', result['status']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
