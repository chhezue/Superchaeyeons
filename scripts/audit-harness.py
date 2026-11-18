"""프로젝트 명령을 실행하지 않고 설정, 참조, 훅 등록, 중복 문단을 조사한다."""
import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugin'
KEYS = {}
for line in (PLUGIN / 'scripts/harness-keys.txt').read_text().splitlines():
    if line and not line.startswith('#'):
        key, kind, label, _ = line.split('\t', 3)
        KEYS[key] = (kind, label)


def inventory():
    docs = {p.relative_to(PLUGIN).as_posix(): p.read_text()
            for group in ['policies', 'guidelines', 'agents', 'skills']
            for p in sorted((PLUGIN / group).rglob('*.md'))}
    code = {p.relative_to(PLUGIN).as_posix(): p.read_text()
            for group in ['hooks', 'scripts']
            for p in sorted((PLUGIN / group).rglob('*')) if p.suffix in ('.sh', '.py')}
    references = {}
    for key, (kind, label) in KEYS.items():
        pattern = re.compile(r'\b' + key + r'\b')
        refs = {p: s.count(label) for p, s in docs.items() if kind == 'slot' and label in s}
        references[key] = dict(kind=kind, label=label, documents=refs,
                               code=[p for p, s in code.items() if pattern.search(s)])
    blocks = defaultdict(list)
    for name, body in docs.items():
        for block in body.split('\n\n'):
            normalized = ' '.join(block.split())
            if len(normalized) >= 80:
                blocks[normalized].append(name)
    hooks = {}
    for host in ('codex',):
        registry = json.loads((PLUGIN / f'hooks/{host}.json').read_text())['hooks']
        hooks[host] = {event: [h['command'] for group in groups for h in group['hooks']]
                       for event, groups in registry.items()}
    expected = defaultdict(Counter)
    for line in (ROOT / 'scripts/hook-cases.txt').read_text().splitlines():
        if line.startswith(('block-', 'guard-')):
            name, _, verdict, *_ = line.split('\t')
            expected[name][verdict.split(';')[0]] += 1
    return dict(expected_exit_codes=expected, keys=references, kinds=Counter(k for k, _ in KEYS.values()),
                documents=list(docs), hooks=hooks,
                duplicates={s: paths for s, paths in blocks.items() if len(set(paths)) > 1})


def audit(root):
    root = root.resolve()
    conf = root / '.harness/harness.conf'
    if not conf.exists() and not conf.is_symlink():
        conf = root / '.claude/harness.conf'
    errors, warnings, values = [], [], {}
    if not conf.is_file():
        return {'errors': ['missing harness.conf'], 'warnings': []}
    for number, line in enumerate(conf.read_text().splitlines(), 1):
        if not line.strip() or line.startswith('#'):
            continue
        key, sep, value = line.partition('=')
        if not sep or not re.fullmatch('[A-Z][A-Z0-9_]*', key):
            errors.append(f'invalid line {number}')
            continue
        if key in values:
            errors.append('duplicate ' + key)
        if key not in KEYS and key not in ('POLISH_ENABLED', 'AUTO_ANALYZE'):
            warnings.append('unknown ' + key)
        values[key] = value
    if values.get('TEST_CMD') == 'scripts/dev.sh verify':
        # slots는 승인된 명령의 존재만 확인하며 실행하거나 로그를 만들지 않는다.
        result = subprocess.run([PLUGIN / 'scripts/dev.sh', 'slots'], cwd=root,
                                capture_output=True, text=True, timeout=10)
        if result.returncode:
            errors.append('invalid verify dev.conf')
        else:
            for key in ('BUILD_CMD', 'FORMAT_CMD', 'DEPS_CMD'):
                values.setdefault(key, '(없음) — dev.conf에서 조회')
    for key, (kind, _) in KEYS.items():
        value = values.get(key, '').strip()
        if not value or re.fullmatch(r'\{[^{}]*\}', value):
            if kind in ('slot', 'flag') and key != 'FORMAT_CMD':
                errors.append('unset ' + key)
            elif key != 'ASK_PATHS' and key.startswith(('ASK_', 'BLOCK_')):
                warnings.append('implicit ' + key)
            continue
        if kind == 'flag' or key.startswith(('ASK_', 'BLOCK_')) and key != 'ASK_PATHS':
            if value not in ('0', '1'):
                errors.append('invalid switch ' + key)
        if value.startswith('(없음)'):
            if key == 'TEST_CMD':
                warnings.append('no test evidence')
            continue
        if key in ('TEST_CMD', 'BUILD_CMD', 'FORMAT_CMD', 'DEPS_CMD', 'COMMIT_CHECK', 'FORMAT_FILE_EXEC'):
            try:
                first = shlex.split(value)[0]
            except (ValueError, IndexError):
                errors.append('invalid command ' + key)
                continue
            if Path(first).is_absolute():
                warnings.append('absolute command ' + key)
            if '/' in first:
                candidates = [root / first]
                if first == 'scripts/dev.sh':
                    candidates.append(PLUGIN / first)
                if not any(p.is_file() and os.access(p, os.X_OK) for p in candidates):
                    errors.append('missing executable ' + key)
        if key in ('SCOPE', 'DOC_ROOT', 'SPEC_DIR', 'DECISIONS_DIR', 'AUDIT_DIR', 'GIT_CONVENTION',
                   'CURRENT_BEHAVIOR', 'ARCH_OVERVIEW', 'SCHEMA_SSOT', 'PRODUCT_SCOPE', 'GLOSSARY',
                   'PRIORITY_SSOT', 'DEPLOY_SSOT', 'CLIENT_ASSUMPTIONS', 'API_DOCS', 'API_RESPONSE'):
            path = value.split(' — ')[0].split(' · ')[0].strip()
            if key == 'SCOPE':
                if not (root / path).is_dir() or not (root / path).resolve().is_relative_to(root):
                    errors.append('invalid SCOPE')
            elif not path.startswith('/') and '://' not in path and (
                    path.endswith(('.md', '.yml', '.json')) or key.endswith('_DIR') or key == 'DOC_ROOT'):
                if not (root / path).exists():
                    warnings.append('check path ' + key)
    if values.get('TEST_CMD', '').endswith('scripts/dev.sh test'):
        dev = root / 'dev.conf'
        if not dev.is_file():
            dev = root / 'scripts/dev.conf'
        if not dev.is_file():
            errors.append('missing dev.conf')
        else:
            commands = [line.partition('=')[2].strip() for line in dev.read_text().splitlines()
                        if line.startswith('TEST_CMD=')]
            if not commands or not commands[-1] or commands[-1].startswith(('(없음)', '{')):
                errors.append('no test in dev.conf')
    if not values.get('COMMIT_CHECK', '').strip():
        warnings.append('no COMMIT_CHECK')
    if root != ROOT and values.get('HARNESS_SELF_EDIT') == '1':
        warnings.append('consumer self-edit')
    slots = [key for key, (kind, _) in KEYS.items() if kind == 'slot' and key in values]
    return dict(errors=errors, warnings=warnings, slots=len(slots),
                absent=[k for k in slots if values[k].startswith('(없음)')])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('projects', nargs='*', type=Path, default=[ROOT])
    parser.add_argument('--summary', action='store_true')
    parser.add_argument('--inventory', action='store_true')
    args = parser.parse_args()
    checks = {str(p): audit(p) for p in args.projects}
    output = {'projects': checks}
    if args.inventory:
        output.update(inventory())
    if args.summary:
        for project, check in checks.items():
            print(project, '오류', check['errors'], '주의', check['warnings'])
    else:
        print(json.dumps(output, ensure_ascii=False, indent=2))
    raise SystemExit(int(any(c['errors'] for c in checks.values())))
