"""신뢰하는 전환 전 저장소와 프로젝트 설정 복사본으로 이전·재실행·슬롯을 비교한다."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugin'
KEYS = [line.split('\t')[0] for line in (PLUGIN / 'scripts/harness-keys.txt').read_text().splitlines()
        if '\tslot\t' in line]


def compare(before, source):
    old_plugin = before / 'plugin'
    with tempfile.TemporaryDirectory() as d:
        root = Path(d).resolve()
        subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
        legacy = root / '.claude/harness.conf'
        legacy.parent.mkdir()
        original = (source / '.claude/harness.conf').read_bytes()
        legacy.write_bytes(original)
        dev = root / 'scripts/dev.conf'
        if (source / 'scripts/dev.conf').is_file():
            dev.parent.mkdir()
            dev.write_bytes((source / 'scripts/dev.conf').read_bytes())
        new = root / '.harness/harness.conf'

        def run(*cmd, **kwargs):
            return subprocess.check_output(cmd, cwd=root, text=True, timeout=30, **kwargs)

        def lookup():
            rows = run('python3', '-I', PLUGIN / 'scripts/read-slots.py', *KEYS)
            return rows.replace(str(PLUGIN), '/plugin').splitlines()

        config = json.loads(run('/bin/bash', old_plugin / 'hooks/auto-inject-config.sh',
                            input='{"hook_event_name":"SessionStart"}',
                            env=dict(os.environ, CLAUDE_PLUGIN_ROOT=str(old_plugin), CLAUDE_PROJECT_DIR=str(root))))
        table = config['hookSpecificOutput']['additionalContext'].replace(str(old_plugin), '/plugin')
        expected = [row for row in table.splitlines() if row.startswith('| `{{')]
        assert len(expected) == len(KEYS) and expected == lookup(), source.name
        cmd = ['python3', '-I', PLUGIN / 'scripts/configure-harness.py', '--project', root]
        plan = json.loads(run(*cmd))
        assert not new.exists() and not plan['conflicts']
        assert json.loads(run(*cmd, '--apply', '--expect', plan['plan_sha256']))['applied']
        assert new.read_bytes() == legacy.read_bytes() == original
        if (source / 'scripts/dev.conf').is_file():
            assert dev.read_bytes() == (source / 'scripts/dev.conf').read_bytes()
        assert expected == lookup()
        again = json.loads(run(*cmd))
        assert not again['files'] and not again['conflicts']
        print(source.name, len(expected), 'slots unchanged, repeat clean')


if __name__ == '__main__':
    baseline = Path(sys.argv[1]).resolve()
    for project in [baseline, *map(Path, sys.argv[2:])]:
        compare(baseline, project.resolve())
