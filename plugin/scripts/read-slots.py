#!/usr/bin/env python3
"""프로젝트 루트에서 요청한 슬롯만 읽는다. 설정값을 명령으로 실행하지 않는다."""
import argparse
import json
import os
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list', action='store_true', help='값 없이 등록된 슬롯 이름만 표시')
    parser.add_argument('slots', nargs='*', help='키 또는 한국어 슬롯 이름')
    args = parser.parse_args()
    plugin = Path(__file__).resolve().parents[1]
    # [1단계: 이름 확인] 목록과 입력 오류는 프로젝트 설정을 읽지 않는다.
    names = {}
    for line in (plugin / 'scripts/harness-keys.txt').read_text().splitlines():
        columns = line.split('\t')
        if len(columns) >= 3 and columns[1] == 'slot':
            key, _, label = columns[:3]
            for name in (key, label, label.strip('{}')):
                names[name] = label
    labels = ', '.join(label.strip('{}') for label in dict.fromkeys(names.values()))
    if args.list and not args.slots:
        print(labels)
        return
    if args.list or not args.slots or any(name not in names for name in args.slots):
        parser.error('등록된 슬롯 키나 이름을 지정하세요. 사용 가능한 이름 — ' + labels)

    # [2단계: 값 조회] 기존 설정 훅의 경로 선택과 오류 처리를 그대로 따른다.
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
