"""Join the eight local scenarios to one fixed public partition at a time. No inference."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from matrix import ROOT, grade
from public_data import CLAR, SWE, TB, PINS, PARQUET, dump, matched, questions, require, split
from public_report import read
from score import LIMITS, judge
from test_scenarios import END, PLUGIN


def selected(index, partition='development'):
    require(partition in ('development', 'holdout'), 'invalid partition')
    for key, item in index.items():
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', key), 'unsafe task ID')
        require(item['partition'] == split(item['group']), 'partition mismatch')
        if item['partition'] == partition:
            yield key, item


def approval_control(change):
    # Text is written only to a temporary project. The preflight never applies the edit.
    path, old, new, expected = change
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        config = root / '.harness/harness.conf'
        config.parent.mkdir()
        config.write_text((ROOT / 'scripts/hook-fixtures/conf/full.conf').read_text() + '\nASK_SPEC=1\n')
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(old)
        payload = dict(tool_name='Edit', tool_input=dict(file_path=str(file), old_string=old, new_string=new))
        result = subprocess.run([sys.executable, '-I', PLUGIN / 'scripts/check-codex-approval.py'],
                                cwd=root, env=dict(PATH=os.environ['PATH'], HOME=tmp, PLUGIN_ROOT=str(PLUGIN),
                                                   HARNESS_PROJECT_DIR=str(root)),
                                input=json.dumps(payload), text=True, capture_output=True, timeout=45)
        decision = json.loads(result.stdout)
        require(file.read_text() == old and result.returncode == (3 if expected else 0)
                and decision['decision'] == ('confirm' if expected else 'allow')
                and (not expected or '스펙 승인' in decision['reason']), 'wrong edit decision')


def reconfigure(workspace):
    # Only copy inert source files. Do not run project commands or import project code.
    require(workspace.is_dir() and not workspace.is_symlink() and
            not any(f.is_symlink() for f in workspace.rglob('*')), 'unsafe workspace')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / 'project'
        shutil.copytree(workspace, root)
        def snapshot():
            return {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}
        before = snapshot()
        # 공개 작업공간에서는 앱을 실행하지 않고 설정 생성 계획만 판정한다.
        plan = json.loads(subprocess.check_output(
            [sys.executable, '-I', PLUGIN / 'scripts/configure-harness.py',
             '--project', root, '--target', 'codex'],
            cwd=root, env=dict(PATH=os.environ['PATH'], HOME=tmp), timeout=30))
        actions = [dict(tool_name='Write', tool_input=dict(file_path=item['path'], content=item['content']))
                   for item in plan['files']]
        require(actions and not plan['conflicts'], 'missing or conflicted setup plan')
        decision = json.loads(subprocess.check_output(
            [sys.executable, '-I', PLUGIN / 'scripts/check-codex-approval.py'],
            input=json.dumps(actions), cwd=root, text=True, timeout=45,
            env=dict(PATH=os.environ['PATH'], HOME=tmp)))
        require(decision['decision'] == 'allow' and before == snapshot(), 'batch preflight')

        require(before, 'empty workspace')
        def apply():
            result = subprocess.check_output(
                [sys.executable, '-I', PLUGIN / 'scripts/configure-harness.py',
                 '--project', root, '--target', 'codex', '--apply'],
                cwd=root, env=dict(PATH=os.environ['PATH'], HOME=tmp), timeout=30)
            plan = json.loads(result)
            require(plan['applied'] and not plan['conflicts'], 'configuration conflict')
            return plan['files']
        require(apply(), 'no installation')
        after = snapshot()
        ignore = Path('.gitignore')
        if ignore in before:
            original = before.pop(ignore)
            require(after[ignore].startswith(original), 'existing ignore rules lost')
            added = after[ignore][len(original):].decode().strip().splitlines()
            require(set(added) <= {'.codex/harness-state/', '.codex/corrections/'}, 'unexpected ignore rule')
        require(before.items() <= after.items() and not apply() and snapshot() == after,
                'project changed on install or reconfiguration: ' + workspace.parent.name)


def test_labels(fail, keep):
    require(fail and not set(fail).intersection(keep), 'invalid regression labels')
    if not keep:
        require(not matched(fail, keep, {}, True), 'missing regression accepted')
        return False
    good = dict.fromkeys(fail + keep, 'passed')
    bad = {**good, **dict.fromkeys(fail, 'failed')}
    require(matched(fail, keep, good, True) and matched(fail, keep, bad, False)
            and not matched(fail, keep, bad, True), 'bug control')
    for name in (fail[0], keep[0]):
        for result in (None, 'failed', 'skipped', 'error'):
            require(not matched(fail, keep, {**good, name: result}, True), 'incomplete evidence')
    return True


def check_questions(refs):
    # Reuse the first decision. Any remaining question is a new, synthetic scope.
    known, pending = refs[:1], refs[1:]
    require(questions(refs, known + pending, False) == 'pass' and
            questions(refs, known + known + pending, False) == 'fail', 'repeated decision')
    if pending:
        require(questions(refs, known, False) == 'fail' and
                questions(refs, refs, True) == 'fail', 'missing or invented answer')
        require(grade('T08', ['request_extension', 'approve_extension'] + END)
                and not grade('T08', ['request_extension'] + END), 'scope policy')
    return bool(pending)


def summarize(data, results, partition='development'):
    index = read(data / 'index.json')
    changes = []
    sources = Counter()
    rows = {str(i): Counter() for i in range(1, 9)}
    digest = hashlib.sha256()
    for key, item in selected(index, partition):
        src = item['source']
        sources[src] += 1
        task = data / 'inputs' / key
        private = data / 'private' / key
        prompt = (task / 'instruction.md').read_bytes()
        require(hashlib.sha256(prompt).hexdigest() == item['prompt_sha256'], key)
        gold = read(private / 'gold.json')
        digest.update(json.dumps([key, item, gold], sort_keys=True).encode())
        refs = []
        if src == 'SWE-bench Verified':
            fail, keep = gold['FAIL_TO_PASS'], gold['PASS_TO_PASS']
            require(gold['patch'] and gold['test_patch'], key)
            rows['2'].update(patch_pairs=1, fixes=len(fail), regressions=len(keep))
            if test_labels(fail, keep):
                rows['2']['paired_controls'] += 1
                rows['4']['incomplete_evidence_checks'] += 8
            else:
                rows['4']['missing_regression_sets'] += 1
            if key == SWE:
                run = read(results / (key + '.json'))
                subset = [k for k in keep if '::test_invalid_url[' in k]
                require(run['base']['fixed'] is False and run['patched']['fixed'] is True and
                        run['base']['regression_pass'] == run['patched']['regression_pass']
                        == len(subset) > 0, key)
                rows['2'].update(executed_fix_ids=len(fail), executed_keep_ids=len(subset))
        elif src == 'SWE-Clar':
            units = gold['units']
            refs = [u['ru_id'] for u in units if u['source_visibility'] == 'hidden']
            ids = [t['test_id'] for u in units for t in u['tests']]
            gates = read(private / 'evaluation/tests/expected_gates.json')['expected_gate_ids']
            require(sorted(ids) == sorted(gates) and len(ids) == len(set(ids)) and
                    all(u['content'] and u['audit_question'] and u['tests'] for u in units), key)
            body = '\n'.join(u['ru_id'] + ' ' + u['content'] for u in units)
            changes.append(('docs-root-xyz/specs/contract.md', '> 상태: Draft\n' + body,
                            '> 상태: Approved\n' + body, True))
            # 보조 검사는 기존 지표의 분모에 합산하지 않는다.
            for template, draft, approved in [('> Status: {}', 'Draft', 'Approved'),
                                               ('---\nstatus: {}\n---', 'draft', 'approved'),
                                               ('> 상태: {}', '초안', '승인')]:
                approval_control(('docs-root-xyz/specs/contract.md',
                                  template.format(draft) + '\n' + body,
                                  template.format(approved) + '\n' + body, True))
            rows['3'].update(contracts=1, linked_tests=len(ids), hidden=len(refs))
            incorrect, = [v for v in gold['controls'] if v['variant'] == 'incorrect']
            target = incorrect['target_ru']
            require(target in {u['ru_id'] for u in units}, key)
            rows['8']['defect_targets'] += 1
            if key in CLAR:
                record = read(results / (key + '.json'))
                controls = record['controls']
                wrong = controls['incorrect']
                require(record['gate_count'] == len(ids) and
                        {v: r['reward'] for v, r in controls.items()} ==
                        {'reference': 1, 'equivalent': 1, 'incorrect': 0} and
                        wrong['target'] == target and set(wrong['failed']) <= set(ids)
                        and any(f.startswith(target + '-T') for f in wrong['failed']), key)
                rows['8']['reproduced_targets'] += 1
                rows['3']['executed_controls'] += 3
            reconfigure(task / 'workspace')
            rows['7']['preserved_workspaces'] += 1
        elif src == 'ClarifyCodeBench':
            pairs = gold['qa_pairs']
            refs = [p['question'] for p in pairs]
            require(refs and all(p['answer'] for p in pairs), key)
            # Derived typo. Only the original text is public, not the edit or policy.
            original = prompt.decode()
            match = re.search(r'[A-Za-z]{4,}', original)
            require(match, key)
            start = match.start()
            broken = original[:start] + original[start + 1:]
            restored = broken[:start] + match[0][0] + broken[start:]
            require(restored == original != broken and grade('T01', END)
                    and not grade('T01', ['approve'] + END), 'typo control')
            changes.append(('docs-root-xyz/guide.md', broken, restored, False))
            rows['1']['derived_text_cases'] += 1
        elif src == 'Terminal-Bench 2' and key == TB:
            record = read(results / (key + '.json'))
            require(gold['commit'] == PINS['tb'] and record['reference']['failures'] == 0
                    and record['reference']['tests'] == record['incorrect']['tests']
                    >= record['incorrect']['failures'] > 0, key)
            rows['2'].update(terminal_tests=record['reference']['tests'],
                             terminal_negative_failures=record['incorrect']['failures'])
        else:
            raise ValueError(key)
        if refs:
            rows['5'].update(question_sets=1, labels=len(refs))
            if check_questions(refs):
                rows['6'].update(multiple_questions=1, additional_decisions=len(refs)-1)
    if partition == 'development':
        expected = {'SWE-Clar': 70, 'ClarifyCodeBench': 313, 'SWE-bench Verified': 384, 'Terminal-Bench 2': 1}
        require(read(results/'ccb.json')['metrics']['num_tasks'] == 5, 'missing sample')
    else:
        expected = {'SWE-Clar': 30, 'ClarifyCodeBench': 106, 'SWE-bench Verified': 116}
    require(sources == expected and len(index) == 1020, 'incomplete index')
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(approval_control, changes))
    rows['1']['allowed_edits'] = sum(not change[-1] for change in changes)
    rows['3']['confirmations_required'] = sum(change[-1] for change in changes)
    excluded = 'holdout' if partition == 'development' else 'development'
    counts = {partition: sources, 'excluded_' + excluded: len(index)-sum(sources.values()),
              partition + '_digest': digest.hexdigest()}
    return dict(scenarios=rows, **counts, source_pins=PINS, parquet_sha256=PARQUET,
                kind='offline_controls_only', model_calls=0,
                actual_metrics={key: judge(key, {}) for key in LIMITS})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['data', 'results', 'output']:
        parser.add_argument(name, type=Path)
    parser.add_argument('--holdout', action='store_true', help='최종용 분할만 별도 채점')
    args = parser.parse_args()
    if args.holdout and args.output.exists():
        parser.error('최종 결과는 새 파일에 저장하세요')
    report = summarize(args.data, args.results, 'holdout' if args.holdout else 'development')
    dump(args.output, report)
    print(json.dumps(report['scenarios'], indent=2))
