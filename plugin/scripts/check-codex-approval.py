#!/usr/bin/env python3
"""Codex 실행 전 승인 사전 검사. 대상 작업을 실행하거나 승인 표식을 만들지 않는다."""
import json
import os
from pathlib import Path
import subprocess
import sys


def report(decision, reason, evidence=None):
    result = {'decision': decision, 'reason': reason}
    if evidence and decision == 'confirm':
        result['fullTest'] = evidence
    print(json.dumps(result, ensure_ascii=False))
    return {'allow': 0, 'confirm': 3, 'deny': 2}[decision]


def validate(data):
    if not isinstance(data, dict):
        raise ValueError('행동별 객체가 필요합니다')
    if data.get('tool_name') not in ('Bash', 'Write', 'Edit', 'MultiEdit', 'NotebookEdit'):
        raise ValueError('지원하는 공통 입력으로 제안 내용을 전달해야 합니다')
    tool, ti = data['tool_name'], data.get('tool_input')
    if not isinstance(ti, dict):
        raise ValueError('tool_input 객체가 필요합니다')
    if tool == 'Bash':
        if not isinstance(ti.get('command'), str) or not ti['command'].strip():
            raise ValueError('제안 명령이 필요합니다')
    else:
        path = ti.get('file_path') or ti.get('notebook_path')
        if not isinstance(path, str) or not path:
            raise ValueError('제안 파일 경로가 필요합니다')
        if tool == 'Write' and not isinstance(ti.get('content'), str):
            raise ValueError('변경 후 전체 파일 내용이 필요합니다')
        if tool == 'Edit' and not all(isinstance(ti.get(k), str) for k in ('old_string', 'new_string')):
            raise ValueError('변경 전후 문자열이 필요합니다')
        if tool == 'MultiEdit' and (not isinstance(ti.get('edits'), list) or not ti['edits']
                or not all(isinstance(e, dict) and all(isinstance(e.get(k), str)
                           for k in ('old_string', 'new_string')) for e in ti['edits'])):
            raise ValueError('모든 편집의 변경 전후 문자열이 필요합니다')
        if tool == 'NotebookEdit':
            raise ValueError('노트북 변경 내용은 명시적으로 확인해야 합니다')


def judge(data, plugin, project, env):
    result = subprocess.run(['/bin/bash', str(plugin / 'hooks/check-approval-required.sh')],
                            input=json.dumps(data), capture_output=True, text=True,
                            cwd=project, env=env, timeout=600)
    if result.returncode:
        raise ValueError('공통 승인 판정 실행 실패')
    if not result.stdout.strip():
        return 'allow', '', None
    value = json.loads(result.stdout)['hookSpecificOutput']
    decision = value['permissionDecision']
    if decision not in ('allow', 'ask', 'deny'):
        raise ValueError('알 수 없는 공통 승인 판정')
    return {'allow': 'allow', 'ask': 'confirm', 'deny': 'deny'}[decision], value.get('permissionDecisionReason', ''), value.get('fullTest')


def check(data):
    # [1단계: 전체 입력 확인] 불완전한 묶음은 공통 판정기를 호출하기 전에 중단한다.
    actions = data if isinstance(data, list) else [data]
    if not actions:
        raise ValueError('빈 검사 요청입니다')
    for action in actions:
        validate(action)

    # [2단계: 행동별 판정] 파일과 설정이 바뀔 수 있어 호출 사이에 결과를 저장하지 않는다.
    plugin = Path(os.environ.get('PLUGIN_ROOT')
                  or Path(__file__).resolve().parent.parent).resolve()
    project = Path(os.environ.get('HARNESS_PROJECT_DIR') or os.getcwd()).resolve()
    env = dict(os.environ, HARNESS_PROJECT_DIR=str(project), PLUGIN_ROOT=str(plugin))
    if not isinstance(data, list):
        return report(*judge(data, plugin, project, env))
    reasons = []
    for index, action in enumerate(actions, 1):
        decision, reason, evidence = judge(action, plugin, project, env)
        if decision == 'deny':
            return report('deny', f'{index}번 {reason}')
        if decision == 'confirm':
            reasons.append(f'{index}번 {reason}')
    return report('confirm', '\n'.join(reasons), evidence if len(actions) == 1 else None) if reasons else report('allow', '')


if __name__ == '__main__':
    payload = None
    try:
        payload = json.load(sys.stdin)
        sys.exit(check(payload))
    except Exception as error:
        # 불완전한 묶음의 뒷부분에 차단 대상이 있을 수 있다.
        decision = 'deny' if isinstance(payload, list) else 'confirm'
        sys.exit(report(decision, '판정 불가 — ' + str(error).replace('\n', ' ')))
