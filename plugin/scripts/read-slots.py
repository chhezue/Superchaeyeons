#!/usr/bin/env python3
"""프로젝트 루트에서 요청한 슬롯만 읽는다. 설정값을 명령으로 실행하지 않는다."""
import argparse
import json
import os
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('slots', nargs='+', help='키 또는 한국어 슬롯 이름')
    args = parser.parse_args()
    plugin = Path(__file__).resolve().parents[1]
    names = {}
    for line in (plugin / 'scripts/harness-keys.txt').read_text().splitlines():
        columns = line.split('\t')
        if len(columns) >= 3 and columns[1] == 'slot':
            key, _, label = columns[:3]
            for name in (key, label, label.strip('{}')):
                names[name] = label
    if any(name not in names for name in args.slots):
        parser.error('등록된 슬롯 키나 이름을 지정하세요.')
    git = subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True, text=True)
    root = Path(git.stdout.strip()) if not git.returncode else Path.cwd()
    result = subprocess.run(['/bin/bash', str(plugin / 'hooks/load-project-settings.sh'), '--all'],
                            input='{"hook_event_name":"SessionStart"}', cwd=root, check=True,
                            env=dict(os.environ, PLUGIN_ROOT=str(plugin), HARNESS_PROJECT_DIR=str(root)),
                            text=True, capture_output=True)
    data = json.loads(result.stdout)
    if data.get('systemMessage'):
        parser.error(data['systemMessage'])
    rows = data['hookSpecificOutput']['additionalContext'].splitlines()
    for label in dict.fromkeys(names[name] for name in args.slots):
        hits = [row for row in rows if row.startswith(f'| `{label}` |')]
        if len(hits) != 1:
            parser.error('슬롯 값을 확인할 수 없습니다.')
        print(hits[0])


if __name__ == '__main__':
    main()
