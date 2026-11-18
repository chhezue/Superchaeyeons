#!/usr/bin/env bash
# setup의 설치 설정 작성 계약 — 임시 프로젝트만 대상으로 변경안과 적용 결과를 검증한다.
# 사용: scripts/test-harness-config.sh
# exit 0 = 전부 통과 · exit 1 = 실패 · exit 2 = 테스트 환경 오류
# 근거: 공동 지원 스펙 M8 초기화 계약. 실제 플러그인 설치·신뢰·전역 설정 변경은 하지 않는다.
set -u
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
command -v python3 >/dev/null 2>&1 || { echo 'FAIL: python3 없음' >&2; exit 2; }
python3 -I - "$repo_root" <<'PY'
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib

REPO = Path(sys.argv[1])
CONFIGURE = REPO / 'plugin/scripts/configure-harness.py'
ROLES = ('researcher', 'test-writer', 'doc-reviewer')
COMMON_FILES = ('.harness/harness.conf', 'scripts/dev.conf')
CODEX_FILES = ('.codex/config.toml', '.codex/rules/harness.rules',
               *('.codex/agents/' + role + '.toml' for role in ROLES))
passed = failed = 0


def require(value, reason):
    if not value:
        raise AssertionError(reason)


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes()
            for path in root.rglob('*') if path.is_file() and not path.is_symlink()}


def role_source(role):
    text = (REPO / 'plugin/agents' / (role + '.md')).read_text()
    require(text.startswith('---\n'), '공통 역할 frontmatter 없음: ' + role)
    frontmatter, delimiter, body = text[4:].partition('\n---\n')
    require(bool(delimiter), '공통 역할 본문 구분자 없음: ' + role)
    description = next(line[len('description:'):].strip() for line in frontmatter.splitlines()
                       if line.startswith('description:'))
    return description, body.strip()


class Fixture:
    def __init__(self, base):
        self.base = Path(base)
        self.root = self.base / 'project with spaces'
        self.root.mkdir()
        # 실행한 도구가 홈 설정을 만들더라도 임시 영역 밖에는 쓰지 못하도록 테스트 환경을 분리한다.
        self.env = dict(os.environ, CODEX_HOME=str(self.base / 'codex-home'),
                        CLAUDE_CONFIG_DIR=str(self.base / 'claude-home'))

    def write(self, rel, content):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return path

    def run(self, target='codex', apply=False, expected=0, project=None, parse=True, summary=False, extra=()):
        args = [sys.executable, '-I', str(CONFIGURE), '--project', str(project or self.root),
                '--target', target, *extra]
        if summary:
            args.append('--summary')
        if apply:
            if '--expect' not in args and '--role' not in args and expected != 2:
                preview = self.run(target=target, project=project, extra=extra, expected=expected)
                args.extend(['--expect', preview['plan_sha256']])
            args.append('--apply')
        run = subprocess.run(args, cwd=self.root, env=self.env, text=True, capture_output=True)
        require(run.returncode == expected,
                'exit ' + str(run.returncode) + ', 기대 ' + str(expected) + ': ' + run.stderr[:220])
        require(not (self.base / 'codex-home').exists() and not (self.base / 'claude-home').exists(),
                '프로젝트 작성 도구가 전역 설치·신뢰용 홈을 만듦')
        if not parse:
            return None
        try:
            result = json.loads(run.stdout)
        except Exception as error:
            raise AssertionError('JSON 변경안 하나가 아님: ' + run.stdout[:200]) from error
        require(isinstance(result, dict), '변경안이 객체가 아님')
        require(isinstance(result.get('files'), list), 'files 배열이 없음')
        require(isinstance(result.get('conflicts'), list), 'conflicts 배열이 없음')
        return result


def case(title, body):
    global passed, failed
    with tempfile.TemporaryDirectory(prefix='harness-config-') as tmp:
        fixture = Fixture(tmp)
        try:
            body(fixture)
            passed += 1
            print('  ok    ' + title)
        except Exception as error:
            failed += 1
            print('  FAIL  ' + title + ' — ' + str(error))


def inspect_project(f):
    f.env.pop('DEV_CONF', None)
    f.write('billing api/build.gradle.kts', '')
    f.write('billing api/docs/API specs.md', '')
    f.write('dev.conf', 'TEST_CMD=touch ran\nTEST_REPORT=last-line\nLOG_DIR=.dev\n')
    args = ['--inspect', 'billing api']
    empty = f.run(extra=args)
    require(empty['settings_warning'] and not empty['settings'], '초기화 전 설정 오인')
    config = (REPO / 'scripts/hook-fixtures/conf/full.conf').read_text()
    f.write('.claude/harness.conf', config)
    before = snapshot(f.root)
    view = f.run(extra=args)
    plan = f.run(summary=True)
    require(all(view[key] == value for key, value in plan.items()), '미리보기와 계획 불일치')
    require('billing api/build.gradle.kts' in view['probe'] and 'billing api/docs/API specs.md' in view['probe'],
            '범위·공백 경로 누락')
    require('docs-root-xyz' in view['settings'] and 'touch ran' not in str(view), '슬롯 누락 또는 실행 설정 노출')
    require(snapshot(f.root) == before, '실측 중 파일 변경')
    f.write('.harness/harness.conf', config.replace('docs-root-xyz', 'preferred'))
    require('preferred' in f.run(extra=args)['settings'], '현재 설정 우선순위')
    f.run(extra=['--inspect', '..'], expected=2, parse=False)
    f.run(extra=args + ['--role', 'researcher'], expected=2, parse=False)
    f.run(extra=args, apply=True, expected=2, parse=False)

case('한 번의 읽기 전용 조사로 실측·슬롯·동일한 설정 계획을 제공한다', inspect_project)


def inspect_integrated(f):
    f.env.pop('DEV_CONF', None)
    data = (REPO / 'scripts/hook-fixtures/conf/full.conf').read_text()
    config = ''.join(line for line in data.splitlines(True)
                     if not line.startswith(('BUILD_CMD=', 'FORMAT_CMD=', 'DEPS_CMD=')))
    f.write('.harness/harness.conf', config.replace('make verify-all', 'scripts/dev.sh verify'))
    f.write('dev.conf', 'VERIFY_CMD=@test\nTEST_CMD=touch ran\nTEST_REPORT=last-line\n'
                        'BUILD_CMD=touch built\nLOG_DIR=.dev\n')
    before = snapshot(f.root)
    result = f.run(extra=['--inspect', '.'])
    require('dev.sh' in result['settings'] and ' build' in result['settings']
            and 'touch' not in result['settings'], '통합 명령 표시 오류')
    require(snapshot(f.root) == before and not (f.root / '.dev').exists(), '설정 명령 실행')
    f.write('.codex/agents/researcher.toml', 'name="mine"')
    blocked = f.run(extra=['--inspect', '.'], expected=1)
    require(blocked['conflicts'] and not blocked['applied'], '기존 사용자 충돌 무시')

case('통합 명령은 실행 없이 확인하고 사용자 파일 충돌을 유지한다', inspect_integrated)


def summary_preview(f):
    for rc in (0, 1):
        if rc:
            f.write('.codex/agents/researcher.toml', 'name = "custom"')
        before = snapshot(f.root)
        plan = f.run(expected=rc)
        brief = f.run(summary=True, expected=rc)
        require(len(json.dumps(brief)) < len(json.dumps(plan)), '요약이 원문보다 큼')
        for entry in plan['files']:
            data = entry.pop('content').encode()
            entry.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        require(brief == plan, '요약에서 변경 경로·충돌·내용 식별값이 다름')
        f.run(summary=True, apply=True, expected=2, parse=False)
        require(snapshot(f.root) == before, '요약 중 프로젝트 변경')


case('미리보기 요약은 원문과 같은 계획을 보여 주고 적용하지 않는다', summary_preview)


def dev_paths(f):
    f.env.pop('DEV_CONF', None)
    f.env['DEV_CONF'] = 'temporary.conf'
    require(f.run()['replan_without_override'], '영구 설정 누락 경고 필요')
    del f.env['DEV_CONF']
    permanent = f.run()
    require(permanent['dev_conf'] == 'scripts/dev.conf' and
            any(entry['path'] == 'scripts/dev.conf' for entry in permanent['files']), '기본 경로')
    f.write('dev.conf', 'root')
    plan = f.run()
    require(plan['dev_conf'] == 'dev.conf' and not any(
        item['path'] == 'scripts/dev.conf' for item in plan['files']), '가려질 설정 생성')
    f.write('scripts/dev.conf', 'existing')
    require(f.run()['shadowed'] == ['scripts/dev.conf'], '경로 충돌 누락')
    f.env['DEV_CONF'] = 'custom.conf'
    plan = f.run(apply=True)
    require(plan['dev_conf'] == 'custom.conf' and not (f.root / 'custom.conf').exists(),
            '임시 경로에 쓰기')
    require((f.root / 'dev.conf').read_text() == 'root' and
            (f.root / 'scripts/dev.conf').read_text() == 'existing', '기존 파일 손상')


case('실행기 설정 우선순위와 보존', dev_paths)


def dryrun(f):
    plan = f.run()
    require(plan['files'] and not plan['conflicts'], '새 프로젝트 변경안이 비었거나 충돌함')
    paths = set()
    for entry in plan['files']:
        require(isinstance(entry.get('content'), str), '생성할 내용이 문자열이 아님')
        value = Path(entry['path'])
        resolved = (f.root / value).resolve() if not value.is_absolute() else value.resolve()
        require(resolved.is_relative_to(f.root.resolve()), '프로젝트 밖 생성 경로: ' + str(value))
        paths.add(str(resolved.relative_to(f.root.resolve())))
    require(set(COMMON_FILES + CODEX_FILES).issubset(paths),
            'Codex 변경안에 필요한 파일이 빠짐')
    require(not list(f.root.iterdir()), 'dry-run이 프로젝트에 파일·폴더를 만듦')


case('기본 실행이면 프로젝트를 변경하지 않고 전체 변경안을 출력한다', dryrun)


def common_scaffold(f):
    f.run(target='codex', apply=True)
    harness = (f.root / '.harness/harness.conf').read_text()
    actual_keys = {line.split('=', 1)[0] for line in harness.splitlines()
                   if line and not line.startswith('#') and '=' in line}
    required_keys = {line.split('\t')[0] for line in (REPO / 'plugin/scripts/harness-keys.txt').read_text().splitlines()
                     if line and not line.startswith('#')}
    require(required_keys.issubset(actual_keys), '공통 설정 골격에 키 목록의 키가 빠짐')
    require('{' in harness and '}' in harness, '공통 설정을 실측 전 실제 값으로 임의 채움')
    dev = (f.root / 'scripts/dev.conf').read_text()
    require('TEST_CMD={' in dev, 'dev.conf에 테스트 명령 빈칸 골격이 없음')


case('공통 설정이 없는 프로젝트면 키 목록과 dev.conf의 빈칸 골격을 만든다', common_scaffold)


def codex_only(f):
    f.run(target='codex', apply=True)
    for rel in COMMON_FILES + CODEX_FILES:
        require((f.root / rel).is_file(), 'Codex 설정 파일 누락: ' + rel)
    require(not (f.root / '.claude/settings.json').exists(), 'Codex만 선택했는데 Claude 실행 설정을 만듦')
    config = (f.root / '.codex/config.toml').read_text()
    tomllib.loads(config)
    require('superchaeyeons' in config, 'Codex 프로젝트 플러그인 설정이 없음')


case('Codex만 선택하면 공통 값과 Codex 연결 파일만 생성한다', codex_only)


def preserve_common(f):
    harness = b'# user config\r\nSCOPE=sub\r\nHARNESS_SELF_EDIT=0\r\n'
    dev = b'# custom runner\r\nTEST_CMD=custom verify\r\n'
    f.write('.harness/harness.conf', harness)
    f.write('scripts/dev.conf', dev)
    f.run(apply=True)
    require((f.root / '.harness/harness.conf').read_bytes() == harness, '기존 공통 설정 바이트가 바뀜')
    require((f.root / 'scripts/dev.conf').read_bytes() == dev, '기존 dev.conf 바이트가 바뀜')


case('공통 설정이 이미 있으면 내용과 줄바꿈까지 보존한다', preserve_common)


def preserve_codex(f):
    original = '# 사용자 주석 유지\nmodel = "user-model"\n\n[features]\nweb_search_request = false\n'
    f.write('.codex/config.toml', original)
    f.run(target='codex', apply=True)
    text = (f.root / '.codex/config.toml').read_text()
    config = tomllib.loads(text)
    require(config['model'] == 'user-model' and config['features']['web_search_request'] is False,
            '관련 없는 Codex 설정을 바꿈')
    require('# 사용자 주석 유지' in text, '기존 TOML 주석을 없앰')


case('Codex 설정을 합칠 때 기존 값과 주석을 보존한다', preserve_codex)


def changed_plan(f):
    f.run(apply=True, expected=2, parse=False)
    plan = f.run(summary=True)
    f.write('.gitignore', 'keep\n')
    f.run(apply=True, extra=['--expect', plan['plan_sha256']], expected=1)
    require(not (f.root / '.codex').exists(), '계획 밖 적용')
    require((f.root / '.gitignore').read_text() == 'keep\n', '기존 파일 변경')

case('전체 설치도 미리보기 뒤 변경을 거부한다', changed_plan)


def roles(f):
    f.run(target='codex', apply=True)
    for role in ROLES:
        data = tomllib.loads((f.root / '.codex/agents' / (role + '.toml')).read_text())
        description, body = role_source(role)
        require(data.get('name') == role, '역할 이름이 다름: ' + role)
        require(data.get('description') == description, '공통 역할 설명을 사용하지 않음: ' + role)
        require(body in data.get('developer_instructions', ''), '공통 역할 본문이 빠짐: ' + role)
        require('model' not in data, '역할 모델을 부모에게서 상속하지 않음: ' + role)
        if role == 'test-writer':
            require('check-codex-approval.py' not in data['developer_instructions'], '셸 없는 역할에 승인 검사 위임')
            require(data.get('features', {}).get('shell_tool') is False, 'test-writer의 shell 도구가 열려 있음')


case('Codex 역할은 공통 본문을 사용하고 모델 상속과 test-writer 도구 제한을 선언한다', roles)


def command_rules(f):
    f.run(target='codex', apply=True)
    text = (f.root / '.codex/rules/harness.rules').read_text()
    patterns = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'prefix_rule':
            values = {item.arg: ast.literal_eval(item.value) for item in node.keywords
                      if item.arg in ('pattern', 'decision')}
            if values.get('decision') == 'prompt':
                patterns.add(tuple(values.get('pattern', ())))
    required = {('git', 'commit'), ('git', 'push'), ('gh', 'pr', 'create'), ('gh', 'pr', 'merge')}
    require(required.issubset(patterns), '커밋·원격 반영의 유효한 prompt 규칙이 빠짐')


case('Codex 명령 규칙이면 커밋과 원격 반영에 prompt를 선언한다', command_rules)


def conflict_atomic(f):
    f.write('.codex/agents/researcher.toml', 'name = "custom-researcher"\ndeveloper_instructions = "Keep me"\n')
    f.write('keep.txt', 'unchanged\n')
    before = snapshot(f.root)
    plan = f.run(apply=True, expected=1)
    require(plan['conflicts'], '다른 역할 내용을 충돌로 알리지 않음')
    require(snapshot(f.root) == before, '충돌인데 일부 파일을 적용함')


case('기존 다른 역할과 충돌하면 전체 적용을 거절하고 아무 파일도 바꾸지 않는다', conflict_atomic)


def selected_roles(f):
    f.run(apply=True)
    f.write('.harness/harness.conf', 'SCOPE=server\n')
    f.write('.codex/config.toml', '# keep\n')
    f.write('.codex/agents/doc-reviewer.toml', 'name = "custom"\n')
    rel = '.codex/agents/researcher.toml'
    current = (f.root / rel).read_bytes()
    marker = current.splitlines()[0] + b'\n# content-sha256: '

    def previous(body):
        f.write(rel, marker + hashlib.sha256(body).hexdigest().encode() + b'\n' + body)

    previous(b'name = "older"\n')
    before = snapshot(f.root)
    args = ['--role', 'researcher']
    preview = f.run(extra=args, summary=True)
    require(snapshot(f.root) == before and len(preview['files']) == 1, '미리보기 범위')
    require(preview['files'][0]['before_sha256'] == hashlib.sha256(before[rel]).hexdigest(), '원본 식별')
    require('older' in f.run(extra=args)['files'][0]['diff'], '차이 누락')
    f.run(extra=args, apply=True, expected=2, parse=False)
    previous(b'name = "changed"\n')
    changed = snapshot(f.root)
    f.run(extra=args + ['--expect', preview['plan_sha256']], apply=True, expected=1)
    f.run(extra=['--role', 'doc-reviewer'], expected=1)
    require(snapshot(f.root) == changed, '계획 변경 또는 충돌 시 쓰기')
    token = f.run(extra=args)['plan_sha256']
    f.run(extra=args + ['--expect', token], apply=True)
    require(snapshot(f.root) == {**before, rel: current}, '선택 외 변경')
    require(not f.run(extra=args)['files'], '재계획에 변경이 남음')


case('승인한 역할만 갱신하고 슬롯과 직접 편집한 파일을 보존한다', selected_roles)


def interrupted(f):
    import runpy
    from unittest.mock import patch
    from contextlib import redirect_stdout
    import io
    f.run(apply=True)
    (f.root / '.codex/agents/test-writer.toml').unlink()
    rel = '.codex/agents/researcher.toml'
    original = (f.root / rel).read_bytes()
    body = b'name = "older"\n'
    header = original.splitlines()[0] + b'\n# content-sha256: '
    f.write(rel, (header + hashlib.sha256(body).hexdigest().encode() + b'\n' + body).replace(b'\n', b'\r\n'))
    before = snapshot(f.root)
    args = ['--role', 'researcher', '--role', 'test-writer']
    plan = f.run(extra=args)
    require(len(plan['files']) == 2, '두 역할 변경 누락')
    replace = os.replace

    def fail_second(src, dst):
        if Path(dst).name == 'test-writer.toml':
            raise OSError('simulated failure')
        replace(src, dst)

    argv = [str(CONFIGURE), '--project', str(f.root), *args, '--apply', '--expect', plan['plan_sha256']]
    main = runpy.run_path(str(CONFIGURE))['main']
    with patch.object(sys, 'argv', argv), patch.object(os, 'replace', fail_second), redirect_stdout(io.StringIO()):
        require(main() == 1, '교체 실패 누락')
    require(snapshot(f.root) == before, '원본 바이트 복원 또는 임시 파일 정리 실패')
    f.run(extra=args + ['--expect', plan['plan_sha256']], apply=True)


case('두 번째 교체 실패 시 이전 파일을 복원하고 재시도할 수 있다', interrupted)


def idempotent(f):
    f.run(apply=True)
    before = snapshot(f.root)
    f.run(apply=True)
    require(snapshot(f.root) == before, '같은 설정을 다시 적용하면 내용이 달라짐')


case('같은 도구 선택을 반복 적용해도 파일 내용이 달라지지 않는다', idempotent)


def symlink_escape(f):
    outside = f.base / 'outside'
    outside.mkdir()
    (outside / 'keep.txt').write_text('outside data\n')
    (f.root / '.codex').symlink_to(outside, target_is_directory=True)
    before_root, before_outside = snapshot(f.root), snapshot(outside)
    plan = f.run(target='codex', apply=True, expected=1)
    require(plan['conflicts'], '프로젝트 밖으로 이어지는 경로를 충돌로 알리지 않음')
    require(snapshot(f.root) == before_root and snapshot(outside) == before_outside,
            '심볼릭 링크를 따라 프로젝트 밖에 적용함')


case('설정 경로가 심볼릭 링크로 외부를 가리키면 외부에 쓰지 않고 전체 적용을 거절한다', symlink_escape)


def ignores(f):
    original = '# 사용자 제외 목록\nlocal-data/\n'
    f.write('.gitignore', original)
    f.run(apply=True)
    text = (f.root / '.gitignore').read_text()
    require(text.startswith(original), '기존 gitignore 내용을 바꿈')
    paths = {line.strip().lstrip('/') for line in text.splitlines() if line and not line.startswith('#')}
    for rel in ('.codex/harness-state/',
                '.codex/corrections/',):
        require(rel in paths, '도구별 상태 제외가 빠짐: ' + rel)


case('기존 gitignore를 보존하며 도구별 기록을 제외한다', ignores)


def invalid_target(f):
    f.run(target='invalid', expected=2, parse=False)
    require(not list(f.root.iterdir()), '잘못된 target인데 프로젝트를 변경함')


case('지원하지 않는 도구 선택이면 사용법 오류로 끝낸다', invalid_target)


def missing_project(f):
    missing = f.base / 'does-not-exist'
    f.run(project=missing, apply=True, expected=2, parse=False)
    require(not missing.exists(), '없는 프로젝트를 임의로 만듦')


case('프로젝트가 없으면 사용법 오류로 끝내고 폴더를 만들지 않는다', missing_project)

def internal_settings_symlink(f):
    target = f.write('shared-settings.json', '{"unrelated": "keep"}\n')
    link = f.root / '.codex/config.toml'
    link.parent.mkdir(parents=True)
    link.symlink_to(target)
    before = snapshot(f.root)
    link_target = os.readlink(link)
    plan = f.run(target='codex', apply=True, expected=1)
    require(plan['conflicts'], '내부 파일로 이어지는 설정 링크를 충돌로 알리지 않음')
    require(link.is_symlink() and os.readlink(link) == link_target, '기존 설정 링크를 바꿈')
    require(snapshot(f.root) == before, '설정 링크 충돌인데 원본이나 다른 파일을 바꿈')


case('설정 파일이 내부 심볼릭 링크여도 링크와 원본을 보존하고 적용을 거절한다', internal_settings_symlink)

def non_boolean_enabled(f):
    for value in ('1', '1.0'):
        text = ('[marketplaces.superchaeyeons]\nsource_type = "git"\n'
                'source = "https://github.com/chhezue/Superchaeyeons.git"\nref = "main"\n\n'
                '[plugins."superchaeyeons@superchaeyeons"]\nenabled = ' + value + '\n')
        f.write('.codex/config.toml', text)
        before = snapshot(f.root)
        plan = f.run(target='codex', apply=True, expected=1)
        require(plan['conflicts'], 'enabled의 숫자 값을 bool로 간주함: ' + value)
        require(snapshot(f.root) == before, '잘못된 enabled 값인데 파일을 변경함: ' + value)


case('Codex enabled가 정수나 실수면 bool과 구분해 전체 적용을 거절한다', non_boolean_enabled)


def legacy(f):
    old = 'SCOPE=baro-ai\n# 기존 정책\nTEST_CMD=scripts/dev.sh test\n'
    f.write('.claude/harness.conf', old)
    f.run(apply=True)
    require((f.root / '.harness/harness.conf').read_text() == old, '기존 설정 누락')
    require((f.root / '.claude/harness.conf').read_text() == old, '원본 설정 변경')
    f.write('.harness/harness.conf', 'SCOPE=new\n')
    f.run(apply=True)
    require((f.root / '.harness/harness.conf').read_text() == 'SCOPE=new\n', '새 설정 덮어쓰기')


case('기존 설정 이전 후 새 설정 우선', legacy)
case('지원 종료한 대상 거부', lambda f: f.run(target='claude', expected=2, parse=False))


def migration_probe(f):
    result = subprocess.run([sys.executable, '-I', str(REPO / 'scripts/test-migration-rehearsal.py')],
                            cwd=f.root, env=f.env, capture_output=True, text=True)
    require(result.returncode == 0, result.stderr.strip() or result.stdout.strip())


case('복사본 이전을 조사하면 훅과 옛 경로 참조를 찾고 기존 작업 상태를 보존한다', migration_probe)

print('하네스 설정 케이스 ' + str(passed + failed) + ' · 통과 ' + str(passed) + ' · 실패 ' + str(failed))
sys.exit(1 if failed else 0)
PY
