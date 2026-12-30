#!/usr/bin/env -S python3 -IB
"""커밋한 main을 배포하고 신뢰한 프로젝트의 공통 생성물을 갱신한다."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import tomllib

ROOT = Path(__file__).resolve().parents[1]
MANAGED = {'.codex/agents/researcher.toml', '.codex/agents/test-writer.toml',
           '.codex/agents/doc-reviewer.toml', '.codex/rules/harness.rules'}


def projects(source, home):
    settings = tomllib.loads((home / 'config.toml').read_text())
    for raw, options in settings.get('projects', {}).items():
        root = Path(raw)
        if options.get('trust_level') != 'trusted' or not root.is_absolute():
            continue
        if root in (ROOT, source) or root.resolve() != root:
            continue
        conf = root / '.harness/harness.conf'
        if conf.is_file() and not conf.is_symlink() and not conf.parent.is_symlink():
            yield root


def check_settings(source, root):
    values = {}
    for line in (root / '.harness/harness.conf').read_text().splitlines():
        if not line or line.startswith('#'):
            continue
        key, sep, value = line.partition('=')
        if not sep or key in values:
            raise ValueError('.harness/harness.conf 형식이나 중복 키를 확인하세요')
        values[key] = value
    missing = []
    for row in (source / 'plugin/scripts/harness-keys.txt').read_text().splitlines():
        if not row or row.startswith('#'):
            continue
        key, kind, *_ = row.split('\t')
        if kind not in ('slot', 'flag'):
            continue
        if key in ('BUILD_CMD', 'FORMAT_CMD', 'DEPS_CMD') and values.get('TEST_CMD') == 'scripts/dev.sh verify':
            continue
        value = values.get(key, '').strip()
        if not value or re.fullmatch(r'\{[^{}]*\}', value) or (kind == 'flag' and value not in ('0', '1')):
            missing.append(key)
    if missing:
        raise ValueError('setup에서 확인할 설정: ' + ', '.join(missing))


def configure(source, root, expected=None):
    cmd = [sys.executable, '-I', str(source / 'plugin/scripts/configure-harness.py'),
           '--project', str(root)]
    cmd += ['--apply', '--expect', expected] if expected else ['--summary']
    env = os.environ.copy()
    env.pop('DEV_CONF', None)
    result = subprocess.run(cmd, text=True, capture_output=True, env=env)
    plan = json.loads(result.stdout)
    if plan['conflicts']:
        raise ValueError(', '.join(plan['conflicts']))
    if result.returncode or (expected and not plan['applied']):
        raise ValueError('설정 생성기 실패')
    return plan


def sync_projects(source, home, preview=False, plans=None):
    roots = list(projects(source, home))
    if plans is not None and not preview and set(roots) != set(plans):
        raise ValueError('검증 중 프로젝트 목록이 바뀌었습니다')
    ok = True
    for root in roots:
        try:
            check_settings(source, root)
            plan = configure(source, root)
            if plans is not None:
                if preview:
                    plans[root] = plan['plan_sha256']
                elif plans[root] != plan['plan_sha256']:
                    raise ValueError('미리보기 이후 설정이 바뀌었습니다')
            paths = {f['path'] for f in plan['files']}
            if paths - MANAGED:
                raise ValueError('setup 확인 필요: ' + ', '.join(sorted(paths - MANAGED)))
            if not paths:
                print(f'{root} — 변경 없음')
                continue
            print(f'{root} — {"예정" if preview else "동기화"}: {", ".join(sorted(paths))}')
            if not preview:
                configure(source, root, plan['plan_sha256'])
                if configure(source, root)['files']:
                    raise ValueError('동기화 후 변경이 남았습니다')
        except (OSError, ValueError, KeyError) as exc:
            print(f'{root} — 확인 필요: {exc}', file=sys.stderr)
            ok = False
    return ok


def publish_main(source, publisher):
    def candidate():
        git = publisher.git
        if git(source, 'branch', '--show-current') != 'main':
            raise ValueError('main 브랜치에서 실행하세요')
        if git(source, 'status', '--porcelain', '--untracked-files=all', '--ignore-submodules=none'):
            raise ValueError('커밋하지 않은 변경이 있습니다. git status를 확인하세요')
        for args in ([], ['--push']):
            if git(source, 'remote', 'get-url', *args, '--all', 'origin') != publisher.UPSTREAM:
                raise ValueError('origin이 공식 GitHub 저장소와 다릅니다')
        return git(source, 'rev-parse', 'HEAD')

    commit = candidate()
    print(f'전체 검증 — {commit}', flush=True)
    publisher.verify(source)
    if candidate() != commit:
        raise ValueError('검증 중 커밋이 변경됐습니다')
    subprocess.run(['git', 'push', '--no-follow-tags', 'origin', f'{commit}:refs/heads/main'],
                   check=True, cwd=source)
    print(f'GitHub main 반영 확인 — {commit}', flush=True)
    return commit


def check_hooks(roots, plugin_id, source=ROOT):
    # 별도 앱 서버에서 갱신된 설치본을 읽고 신뢰 설정은 바꾸지 않는다.
    with subprocess.Popen(['codex', 'app-server'], text=True, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as server:
        timer = threading.Timer(30, server.kill)
        timer.start()
        try:
            def request(index, method, params):
                message = dict(method=method, params=params)
                if index:
                    message['id'] = index
                print(json.dumps(message), file=server.stdin, flush=True)
                if index:
                    for line in server.stdout:
                        response = json.loads(line)
                        if response.get('id') == index:
                            return response['result']
                    raise ValueError('Codex 앱 서버 응답 없음')

            request(1, 'initialize', dict(clientInfo=dict(name='release', version='1'),
                                          capabilities=dict(experimentalApi=True)))
            request(None, 'initialized', {})
            data = request(2, 'hooks/list', dict(cwds=list(map(str, roots))))['data']
        finally:
            timer.cancel()
            server.terminate()

    expected = json.loads((source / 'plugin/hooks/codex.json').read_text())['hooks']
    count = sum(len(group['hooks']) for groups in expected.values() for group in groups)
    rows = {row['cwd']: row for row in data}
    ready = True
    for root in roots:
        hooks = [h for h in rows.get(str(root), {}).get('hooks', [])
                 if h['key'].startswith(plugin_id + ':hooks/codex.json:')]
        trusted = sum(h['enabled'] and h['trustStatus'] == 'trusted' for h in hooks)
        print(f'{root} — 활성·신뢰 훅 {trusted}/{count}')
        ready &= trusted == len(hooks) == count
    if not ready:
        raise ValueError('플러그인 활성 상태와 /hooks에서 변경된 훅을 검토한 뒤 다시 실행하세요')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preview', action='store_true', help='배포와 쓰기 없이 동기화 대상 확인')
    args = parser.parse_args()
    home = Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')).resolve()
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR',
                'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES'):
        os.environ.pop(key, None)
    plans = {}
    if not sync_projects(ROOT, home, preview=True, plans=plans):
        raise ValueError('프로젝트 설정을 확인한 뒤 다시 실행하세요. 푸시하지 않았습니다')
    if args.preview:
        return
    spec = importlib.util.spec_from_file_location('publisher', ROOT / 'plugin/scripts/publish-feedback.py')
    publisher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(publisher)
    publisher.codex_entry(ROOT)
    commit = publish_main(ROOT, publisher)
    try:
        # 푸시 이후 사용자가 다른 브랜치로 이동해도 배포한 커밋의 생성기만 사용한다.
        with tempfile.TemporaryDirectory(prefix='superchaeyeons-') as temp:
            snapshot = Path(temp) / 'source'
            subprocess.run(['git', 'clone', '-q', '--no-checkout', '--no-local', str(ROOT),
                            str(snapshot)], check=True)
            subprocess.run(['git', 'checkout', '-q', '--detach', commit], cwd=snapshot, check=True)
            expected = publisher.installed_files(snapshot / 'plugin')
            publisher.refresh(ROOT, 'codex', expected)
            if not sync_projects(snapshot, home, plans=plans):
                raise ValueError('일부 프로젝트의 동기화가 끝나지 않았습니다')
            check_hooks([ROOT, *plans], publisher.PLUGIN_ID, snapshot)
    except Exception:
        print(f'{commit} 푸시 완료. 문제를 해결한 뒤 같은 명령을 다시 실행하세요', file=sys.stderr)
        raise
    print('배포와 동기화 완료. 새 Codex 대화에서 사용하세요.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(f'배포 중단 — {error}')
