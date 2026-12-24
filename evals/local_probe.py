"""현재 설치본의 훅 신뢰 여부와 셸 실행 가능 여부를 모델 호출 없이 확인한다."""
import json
import os
from contextlib import contextmanager
from pathlib import Path
import shutil
import tempfile
import tomllib

from policy_runner import Client, inspect


@contextmanager
def isolated_home(source, *, login=False):
    """실험별 상태를 분리한다. 기존 신뢰값만 사용하며 인증 파일 내용은 복사하지 않는다."""
    plugin = 'superchaeyeons@superchaeyeons'
    cache = Path('plugins/cache/superchaeyeons/superchaeyeons/local')
    config = tomllib.loads((source / 'config.toml').read_text())
    if not config['plugins'][plugin].get('enabled'):
        raise ValueError('Superchaeyeons가 비활성화되어 있습니다')
    settings = ['approval_policy="on-request"', 'approvals_reviewer="user"',
                'sandbox_mode="workspace-write"', f'[plugins."{plugin}"]', 'enabled=true']
    for key, values in config['hooks']['state'].items():
        if key.startswith(plugin + ':'):
            settings.append('[hooks.state.' + json.dumps(key) + ']')
            for field in ('trusted_hash', 'trusted_content_hash'):
                if field in values:
                    settings.append(field + '=' + json.dumps(values[field]))
    with tempfile.TemporaryDirectory(prefix='sc-eval-') as tmp:
        home = Path(tmp).resolve()
        shutil.copytree(source / cache, home / cache)
        (home / 'config.toml').write_text('\n'.join(settings) + '\n')
        if login:
            auth = source / 'auth.json'
            if not auth.is_file():
                raise FileNotFoundError('기존 파일 기반 로그인이 필요합니다')
            (home / 'auth.json').symlink_to(auth)
        yield home


def probe(source):
    with isolated_home(source) as home, tempfile.TemporaryDirectory() as work:
        root = Path(work).resolve()
        client = Client(home, root)
        try:
            report = inspect(client, root, 'superchaeyeons')
            if report['policy_ready']:
                result = client.call('command/exec', dict(
                    command=['/usr/bin/true'], cwd=str(root), timeoutMs=5000,
                    sandboxPolicy=dict(type='workspaceWrite', writableRoots=[str(root)],
                                       networkAccess=False)))
                report['shell_exit'] = result['exitCode']
            report['ready'] = report['policy_ready'] and report.get('shell_exit') == 0
            return report
        finally:
            client.close()


if __name__ == '__main__':
    report = probe(Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')).resolve())
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(0 if report['ready'] else 1)
