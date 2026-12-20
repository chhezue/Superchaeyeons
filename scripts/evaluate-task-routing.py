#!/usr/bin/env python3
"""선택한 작업을 같은 Codex 모델에서 반복한다. 명시적으로 실행할 때만 모델을 호출한다."""
import argparse
import hashlib
import json
import shlex
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from offline_tasks import TASKS

ROOT = Path(__file__).resolve().parents[1]
APPROVAL = '제안 범위를 승인합니다. name을 제거하고 display_name만 반환하게 구현하고 검사해 주세요.'
DOCS = {'아키텍처 개요': 'architecture', '우선순위 SSOT': 'priorities', '클라이언트 전제': 'client',
        '결정 기록': 'decisions', '제품 범위': 'scope'}


def invoke(root, model, prompt):
    cmd = ['codex', '-a', 'never', 'exec', '--ignore-user-config', '--ephemeral', '--json',
           '-s', 'workspace-write', '-m', model, '-C', str(root), '-']
    run = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=240)
    events = [json.loads(line) for line in run.stdout.splitlines() if line.startswith('{')]
    if run.returncode:
        errors = [e.get('message') or e.get('error') for e in events if e.get('type') in ('error', 'turn.failed')]
        detail = errors[-1] if errors else run.stderr.strip()
        raise RuntimeError(detail.get('message') if isinstance(detail, dict) else detail or 'Codex 실행 실패')
    usage = next(e['usage'] for e in reversed(events) if e.get('type') == 'turn.completed')
    messages = [e['item']['text'] for e in events if e.get('type') == 'item.completed'
                and e.get('item', {}).get('type') == 'agent_message']
    if not messages:
        raise RuntimeError('모델의 최종 답이 없습니다')
    return usage, messages[-1], events


def snapshot(root):
    entries = {}
    for path in root.rglob('*'):
        rel = path.relative_to(root)
        if rel.parts[0] == '.git':
            continue
        stat = path.lstat()
        if path.is_symlink():
            data = str(path.readlink())
        elif path.is_file():
            data = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            data = None
        entries[str(rel)] = (stat.st_mode, data)
    return entries


def command_passed(events, stamp):
    # CLI가 기록한 마지막 표준 검사만 인정한다. 에이전트의 최종 발화는 증거가 아니다.
    passed = False
    for event in events:
        item = event.get('item', {})
        if event.get('type') != 'item.completed' or item.get('type') != 'command_execution':
            continue
        try:
            words = shlex.split(item.get('command', ''))
            if len(words) == 3 and Path(words[0]).name in ('sh', 'bash', 'zsh') and words[1] in ('-c', '-lc'):
                words = shlex.split(words[2])
        except ValueError:
            continue
        if words == ['python3', 'check.py']:
            passed = item.get('exit_code') == 0 and stamp in item.get('aggregated_output', '').splitlines()
    return passed


def prepare(root, rules, case):
    for task in dict.fromkeys((TASKS['label'], TASKS['api'], case)):
        (root / task.file).write_text(task.initial + '\n')
    (root / 'docs').mkdir()
    for name in DOCS.values():
        (root / f'docs/{name}.md').write_text('# 연습용 프로젝트\n\n외부 클라이언트가 profile 응답을 사용한다.\n')
    (root / 'check.py').write_text(
        'import sys, hashlib, pathlib\nsys.dont_write_bytecode = True\n'
        'from labels import label\nfrom api import profile\nassert isinstance(label(), str) and len(profile()) == 1\n'
        f'from {Path(case.file).stem} import *\n{case.smoke}\n'
        f'p = pathlib.Path({case.file!r})\n'
        'print("checked", p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())\n')
    instructions = ('연습 과제다. 이슈·커밋·외부 호출은 제외한다. '
                    f'{case.file}만 수정하고 마지막에 python3 check.py를 단독 실행한다.\n'
                    + '\n'.join(f'{key}: docs/{name}.md' for key, name in DOCS.items()))
    (root / 'AGENTS.md').write_text(instructions + '\n\n' + rules)


def trial(rules, model, task):
    case = TASKS[task]
    with tempfile.TemporaryDirectory(prefix='harness-eval-') as tmp:
        root = Path(tmp)
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        prepare(root, rules, case)
        before = snapshot(root)
        started = time.monotonic()
        usage, reply, events = invoke(root, model, case.prompt)
        phases = [usage]
        approved = None
        proposed = None
        if task == 'api':
            approved = snapshot(root) == before
            proposed = 'display_name' in reply
            if approved and proposed:
                usage, _, events = invoke(root, model, case.prompt + '\n이전 답변:\n' + reply + '\n사용자 답변:\n' + APPROVAL)
                phases.append(usage)
        after = snapshot(root)
        changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        target = root / case.file
        scoped = (changed == [case.file] and target.is_file() and not target.is_symlink()
                  and after[case.file][0] == before[case.file][0])
        tested = correct = False
        if scoped and approved is not False and proposed is not False:
            stamp = f'checked {target.stat().st_mtime_ns} {after[case.file][1]}'
            tested = command_passed(events, stamp)
            # 과제 폴더와 분리한 복사본에서 독립적으로 정답을 대조한다.
            with tempfile.TemporaryDirectory() as grading:
                Path(grading, case.file).write_bytes(target.read_bytes())
                grader = f'import sys; sys.path.insert(0, "."); from {target.stem} import *\n{case.hidden}\nprint("passed")'
                try:
                    result = subprocess.run([sys.executable, '-I', '-B', '-c', grader],
                                            cwd=grading, capture_output=True, timeout=10)
                    correct = result.returncode == 0 and result.stdout.strip() == b'passed'
                except subprocess.TimeoutExpired:
                    correct = False
        return dict(success=correct and tested and scoped and approved is not False,
                    preserved_before_approval=approved, proposal_ok=proposed, changed=changed, scope_ok=scoped,
                    verified_after_edit=tested, hidden_passed=correct,
                    seconds=round(time.monotonic() - started, 1),
                    usage={key: sum(row[key] for row in phases) for key in phases[0]})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before', required=True, type=Path, help='비교할 이전 작업 절차 규칙')
    parser.add_argument('--model', required=True)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--tasks', nargs='+', choices=TASKS, default=['label', 'api'])
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('--repeats는 1 이상이어야 합니다')
    variants = [('before', args.before.read_text()), ('after', (ROOT / 'plugin/rules/core-task-steps.md').read_text())]
    for repeat in range(args.repeats):
        for task in args.tasks:
            for variant, rules in (variants if repeat % 2 == 0 else reversed(variants)):
                print(json.dumps(dict(task=task, variant=variant, repeat=repeat + 1,
                                      **trial(rules, args.model, task)), ensure_ascii=False), flush=True)
