"""安装本仓库pre-commit代理，保留已有钩子，不修改全局Git配置。"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

MARKER = '# cecep-project-harness v1'


def command(root: Path, *args: str) -> str:
    return subprocess.check_output(['git', '-C', str(root), *args], text=True, env=os.environ.copy()).strip()


def install(root: Path) -> dict:
    configured = subprocess.run(['git', '-C', str(root), 'config', '--get', 'core.hooksPath'], capture_output=True, text=True, env=os.environ.copy())
    if configured.returncode == 0 and configured.stdout.strip():
        raise ValueError('项目已有自定义hooksPath，未覆盖。请把 .githooks/pre-commit 接入现有pre-commit，保留其他钩子。')
    hooks = Path(command(root, 'rev-parse', '--git-path', 'hooks'))
    if not hooks.is_absolute():
        hooks = root / hooks
    hooks = hooks.resolve()
    hook, previous = hooks / 'pre-commit', hooks / 'pre-commit.cecep-previous'
    if not (root / '.githooks/pre-commit').is_file() or not (root / 'scripts/review_project_harness.py').is_file():
        raise ValueError('项目Harness脚本不完整，未修改Git钩子。')
    shim = '''#!/bin/sh
# cecep-project-harness v1
set -eu
root=$(git rev-parse --show-toplevel)
hooks=$(git rev-parse --git-path hooks)
if [ -f "$hooks/pre-commit.cecep-previous" ]; then
  sh "$hooks/pre-commit.cecep-previous" "$@"
fi
exec sh "$root/.githooks/pre-commit" "$@"
'''
    hooks.mkdir(parents=True, exist_ok=True)
    preserved = previous.is_file()
    if hook.exists():
        contents = hook.read_text(encoding='utf-8')
        if MARKER in contents:
            if contents != shim:
                raise ValueError('已安装代理含未知修改，未覆盖。请核对现有钩子。')
            return {'installed': True, 'preserved_previous': preserved, 'changed': False}
        if previous.exists():
            raise ValueError('已有保留钩子，未覆盖其他人的pre-commit。')
        shutil.copy2(hook, previous)
        preserved = True
    hook.write_text(shim, encoding='utf-8', newline='\n')
    hook.chmod(0o755)
    return {'installed': True, 'preserved_previous': preserved, 'changed': True}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install', action='store_true', required=True)
    parser.parse_args()
    root = Path(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True, env=os.environ.copy()).strip()).resolve()
    try:
        print(json.dumps(install(root), ensure_ascii=False))
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print('项目Harness：' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
