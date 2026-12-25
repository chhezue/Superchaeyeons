"""호출별 편집·테스트 상태와 편집 후 처리를 관리한다."""
import hashlib
import fcntl
import json
import os
from pathlib import Path
import runpy
import re
import secrets
import shlex
import stat
import subprocess
import tempfile


def merge(target, value):
    if value.get('systemMessage'):
        target['systemMessage'] = '\n'.join(filter(None, (target.get('systemMessage'), value['systemMessage'])))
    context = value.get('hookSpecificOutput', {}).get('additionalContext')
    if context:
        output = target.setdefault('hookSpecificOutput', {'hookEventName': 'PostToolUse'})
        output['additionalContext'] = '\n'.join(filter(None, (output.get('additionalContext'), context)))


def restore_edit(root, path, content, mode):
    if path.parent.resolve() != path.parent or not path.is_relative_to(root):
        raise ValueError('편집 파일의 디렉터리가 바뀌었습니다')
    if (not path.is_symlink() and path.is_file() and stat.S_IMODE(path.stat().st_mode) == mode
            and path.read_bytes() == content):
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        backup = Path(directory) / 'edit'
        backup.write_bytes(content)
        backup.chmod(mode)
        backup.replace(path)


def format_file(root, path, runner):
    """파일별 포맷을 선택한 프로젝트의 실행 파일에 경로 인자 하나를 전달한다."""
    rel = path.relative_to(root).as_posix()
    runner = Path(runner)
    try:
        if runner.is_absolute():
            raise ValueError('실행 파일은 프로젝트 기준 상대 경로여야 합니다')
        executable = (root / runner).resolve()
        if not executable.is_relative_to(root):
            raise ValueError('실행 파일이 프로젝트 밖입니다')
        mode = stat.S_IMODE(path.stat().st_mode)
        content = path.read_bytes()
        try:
            subprocess.run([str(executable), str(path)], cwd=root, check=True,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=600)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as failure:
            reason = (f'종료 코드 {failure.returncode}' if isinstance(failure, subprocess.CalledProcessError)
                      else '실행 시간 초과')
            try:
                restore_edit(root, path, content, mode)
            except (OSError, ValueError, RuntimeError) as error:
                reason += f', 편집 복구 실패: {error}'
            raise ValueError(reason) from failure
    except (OSError, ValueError, RuntimeError) as error:
        return {'systemMessage': f'파일 포맷 실패 — {rel} ({runner}): {error}'}
    return {}


def exit_status(response, tool):
    # 확인한 구조화 응답과 apply_patch의 native 응답 머리만 인정한다. 진행 중은 성공이 아니다.
    if isinstance(response, dict):
        if response.get('is_error') or response.get('session_id') or response.get('sessionId'):
            return None
        value = response.get('exit_code')
        if type(value) is int:
            return value
    if tool == 'apply_patch' and isinstance(response, str):
        envelope = re.match(r'\AExit code: ([0-9]{1,3})\nWall time: [0-9.]+ seconds?\nOutput:\n', response)
        if envelope:
            return int(envelope[1])
    return None


def read_guides(command, text, directory, plugin):
    """cat의 인자와 실제 출력에 모두 있는 지침만 반환한다. 셸 확장은 추측하지 않는다."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=';&|()\n')
    lexer.whitespace = ' \t\r'
    lexer.whitespace_split = True
    paths = []
    head = True
    for arg in lexer:
        if arg and set(arg) <= set(';&|()\n'):
            head = True
        elif head:
            reading = arg in ('cat', '/bin/cat', '/usr/bin/cat')
            head = False
        elif reading:
            paths.append(arg)
    seen = []
    for arg in dict.fromkeys(paths):
        if 'guidelines/' not in arg:
            continue
        guide = (directory / arg).resolve()
        if guide.parent != plugin / 'guidelines' or guide.suffix != '.md' or not guide.is_file():
            continue
        body = guide.read_text().rstrip('\n')
        if body and body in text:
            seen.append(str(guide))
    return seen


def approval_call(command, plugin):
    # 설치본 검사기의 단일 리터럴 입력만 연결한다. 셸 조합이나 여러 행동은 제외한다.
    checker = str(plugin / 'scripts/check-codex-approval.py')
    first, _, body = command.strip().partition('\n')
    match = re.fullmatch(r"python3 -I (.+?) <<'([A-Za-z_]+)'", first)
    if not match or match[1] not in (shlex.quote(checker), '"' + checker + '"', "'" + checker + "'"):
        return False
    payload, _, end = body.rpartition('\n')
    if end != match[2] or end in payload.splitlines():
        return False
    try:
        action = json.loads(payload)
        if isinstance(action, list) and len(action) == 1:
            action = action[0]
        return action['tool_name'] == 'Bash' and action['tool_input']['command'].startswith('git commit ')
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def track(mode, data, normalized, plugin, root, cwd, env, store, sid, common, own_directory, append_record, component):
    conf = {}
    conf_path = root / '.harness/harness.conf'
    if not conf_path.exists() and not conf_path.is_symlink():
        conf_path = root / '.claude/harness.conf'
    if conf_path.is_file():
        for line in conf_path.read_text().splitlines():
            if line and not line.startswith('#'):
                key, sep, value = line.partition('=')
                if not sep:
                    raise ValueError('공통 설정 형식 오류')
                conf[key] = value
    state_path = store / (sid + '.json')
    lock_path = store / (sid + '.lock')
    if any(p.is_symlink() for p in (state_path, lock_path)):
        raise ValueError('세션 상태가 심볼릭 링크입니다')
    def save():
        # 저장 중 중단돼도 다음 호출에서 반쪽 JSON을 읽지 않게 같은 폴더에서 교체한다.
        temp = state_path.with_suffix('.tmp')
        if temp.is_symlink():
            raise ValueError('임시 상태가 심볼릭 링크입니다')
        temp.write_text(json.dumps(state))
        os.replace(temp, state_path)

    def invalidate():
        for key in ('evidence', 'skipped_test', 'commit_tree'):
            state.pop(key, None)
        state['tested'] = False

    def mark_edited():
        invalidate()
        state['edited'] = True
        state['generation'] += 1

    def start(tool_id, pending):
        invalidate()
        state['pending'] = {tool_id: pending}
        return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'allow',
                'updatedInput': dict(data['tool_input'], command=pending['wrapped'])}}

    configured = conf.get('TEST_CMD', '').strip()
    out = {}
    with lock_path.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(state_path.read_text()) if state_path.exists() else {'edited': False, 'tested': False}
        state.setdefault('generation', 0)
        state.setdefault('pending', {})
        # 설정 변경 시 같은 명령 문자열의 과거 결과도 무효화한다.
        verify = configured == 'scripts/dev.sh verify'
        stamp = None
        if verify or configured.endswith('dev.sh test'):
            override = os.environ.get('DEV_CONF')
            path = root / (override or ('dev.conf' if (root / 'dev.conf').is_file() else 'scripts/dev.conf'))
            stamp = (hashlib.sha256(os.fsencode(path.resolve()) + b'\0' + path.read_bytes()).hexdigest()
                     if path.is_file() else None)
            if (verify and not stamp) or state.get('verify_config') != stamp or (
                    'verify_config' not in state and 'evidence' in state):
                invalidate()
                state['pending'].clear()
            state['verify_config'] = stamp
        policy = runpy.run_path(str(plugin / 'scripts/completion-policy.py'), init_globals={
            'test_words': configured.split(), 'test_cmd': configured,
            'plugin_root': plugin, 'settings': conf, 'project_root': root})
        if mode == 'stop' and 'commit_tree' in state and policy['commit_snapshot'](root) != (state['commit_tree'], True):
            invalidate()
            save()
        if mode == 'stop':
            return component('completion-check')['check'](data, policy, configured, state)
        tool = data.get('tool_name')
        command = data.get('tool_input', {}).get('command')
        if not isinstance(command, str):
            raise ValueError('도구 명령을 읽지 못했습니다')
        workdir = data['tool_input'].get('workdir') or '.'
        at_root = cwd.resolve() == root and (cwd / workdir).resolve() == root
        status = exit_status(data.get('tool_response'), tool)
        if mode == 'pre':
            if tool == 'Bash':
                stripped = policy['strip_heredocs'](command)
                mask = policy['data_mask'](stripped)
                tool_id = data.get('tool_use_id')
                approval = (at_root and configured and configured == conf.get('COMMIT_CHECK')
                            and tool_id and approval_call(command, plugin))
                if approval or policy['last_test_run'](stripped, mask) >= 0:
                    if not isinstance(tool_id, str) or not tool_id:
                        raise ValueError('전체 테스트 시작 ID를 읽지 못했습니다')
                    pending = {'generation': state['generation'], 'command': command}
                    if approval:
                        token = secrets.token_hex(16)
                        pending.update(approval=token, wrapped='SC_CHECK_ID=' + token + ' ' + command)
                        out = start(tool_id, pending)
                    elif at_root and configured and (command.strip() == configured or policy['is_installed_test'](command)):
                        # native Bash는 stdout만 전달한다. 단독 전체 테스트의 실제 종료 코드를
                        # 별도 셸에서 받은 뒤 호출별 표식으로 돌려받는다. 출력의 OK를 추측하지 않는다.
                        nonce = secrets.token_hex(16)
                        reporter = ('import json,os,sys; print("\\n__HARNESS_TEST_' + nonce
                            + '__:" + json.dumps({"exit_code": int(sys.argv[1]), "cwd": os.getcwd()}))')
                        executable = command
                        if verify:
                            executable = policy['installed_test_command']('verify')
                        elif command.strip() == configured == 'scripts/dev.sh test' and not (cwd / 'scripts/dev.sh').exists():
                            executable = policy['installed_test_command']()
                        wrapped = ('/bin/bash -c ' + shlex.quote(executable)
                            + '; harness_test_status=$?; python3 -I -c ' + shlex.quote(reporter)
                            + ' "$harness_test_status"; exit "$harness_test_status"')
                        pending.update(nonce=nonce, wrapped=wrapped)
                        out = start(tool_id, pending)
                    else:
                        state['pending'][tool_id] = pending
            save()
            return out
        if tool == 'apply_patch':
            entries = runpy.run_path(str(plugin / 'hooks/guard-tool-call.py'))['patch_entries'](command)
            is_doc = policy['is_doc']
            targets = {}
            code_edited = False
            for raw, remains in entries:
                path = (cwd / raw).resolve()
                if not is_doc(str(path)) or not is_doc(str(cwd / raw)):
                    code_edited = True
                if not path.is_relative_to(root):
                    merge(out, {'systemMessage': f'후처리 대상이 프로젝트 밖입니다 — {raw}'})
                    continue
                targets[path] = remains
            if status != 1 and code_edited:
                mark_edited()
                save()  # 후처리가 실패해도 편집 이전 성공 기록을 남기지 않는다.
            if status == 0:
                # 경로는 argv로 전달하고, 긴 패치 본문은 도우미마다 복사하지 않는다.
                event = {key: normalized[key] for key in ('session_id', 'agent_id', 'tool_name') if key in normalized}
                files = [path for path, remains in targets.items() if remains and path.is_file()]
                if targets:
                    merge(out, common('load-file-guidelines.sh', event, '--paths', *targets))
                if files and conf.get('FORMAT_PATHS'):
                    runner = conf.get('FORMAT_FILE_EXEC')
                    if runner:
                        selected = common('format-edited-files.sh', event, '--matches-files', *files)
                        for index in selected.get('indices', []):
                            merge(out, format_file(root, files[index], runner))
                    else:
                        merge(out, common('format-edited-files.sh', event, '--format-files', *files))
                feedback = root / '.codex/corrections/feedback'
                for path in files:
                    if path.suffix == '.md' and path.is_relative_to(feedback):
                        text = path.read_text()
                        front, sep, body = text[4:].partition('\n---\n') if text.startswith('---\n') else ('', '', '')
                        kind = next((line.split(':', 1)[1].strip() for line in front.splitlines()
                                     if line.strip().startswith('type:')), '')
                        if sep and kind == 'feedback':
                            corrections = own_directory(root / '.codex/corrections', scan=True)
                            if not corrections.resolve().is_relative_to(root):
                                raise ValueError('회고 상태가 프로젝트 밖입니다')
                            env['HARNESS_RUNTIME'] = 'codex'
                            merge(out, common('queue-retro-candidates.sh', dict(normalized, tool_input={'file_path': str(path)})))
                            description = next((line.split(':', 1)[1].strip() for line in front.splitlines()
                                                if line.startswith('description:')), '')
                            append_record('harness_feedback', description + '\n' + body)
            elif status is None:
                merge(out, {'systemMessage': 'Codex 편집 결과 형식을 확인하지 못했습니다. 후처리와 검증은 직접 확인하세요.'})
        elif tool == 'Bash':
            tool_id = data.get('tool_use_id')
            pending = state['pending'].get(tool_id) if isinstance(tool_id, str) else None
            response = data.get('tool_response')
            text = response if isinstance(response, str) else response.get('output', '') if isinstance(response, dict) else ''
            # 묶음 조회에서도 실제 출력에 전문이 있는 지침만 같은 세션에 표시한다.
            if ('cat' in command and 'guidelines/' in command and isinstance(text, str)
                    and (status == 0 or (isinstance(response, str) and not re.match(r'Exit code: [1-9]', text)))):
                try:
                    seen = read_guides(command, text, cwd / workdir, plugin)
                    if seen:
                        common('load-file-guidelines.sh', normalized, '--read', *seen)
                except (OSError, ValueError, RuntimeError):
                    pass
            # 단독 전체 명령일 때만 pre가 호출 표식을 발급한다. 묶음 명령의 종료 코드는 검사 증거가 아니다.
            started = None
            if isinstance(pending, dict) and command in (pending.get('command'), pending.get('wrapped')):
                command = pending['command']
                if 'approval' in pending:
                    state['pending'].pop(tool_id)
                    try:
                        result = json.loads(text)
                        proof = result['fullTest']
                        if (at_root and (status == 3 or isinstance(response, str))
                                and result['decision'] == 'confirm' and proof['id'] == pending['approval']
                                and proof['cwd'] == str(root) and proof['command'] == configured
                                and conf.get('COMMIT_CHECK') == configured and pending['generation'] == state['generation']
                                and re.fullmatch(r'실행 [1-9]\d*개 · 건너뜀 \d+개', proof['summary'])
                                and proof['tree'] and policy['commit_snapshot'](root) == (proof['tree'], True)):
                            state['evidence'] = [state['generation'], configured, 'passed']
                            state['commit_tree'] = proof['tree']
                            state['tested'] = True
                            out = {'hookSpecificOutput': {'additionalContext': '전체 검사 증거 확인. 커밋은 명시적 승인 필요.'}}
                    except (ValueError, KeyError, TypeError):
                        pass
                    save()
                    return out
                nonce = pending.get('nonce')
                if at_root and nonce:
                    started = pending['generation']
                if nonce and isinstance(text, str):
                    proof = re.search(r'\n__HARNESS_TEST_' + re.escape(nonce) + r'__:(\{[^\n]+\})\n?\Z', text)
                    if proof:
                        try:
                            receipt = json.loads(proof[1])
                            if (type(receipt.get('exit_code')) is int
                                    and isinstance(receipt.get('cwd'), str)
                                    and Path(receipt['cwd']).is_absolute()
                                    and Path(receipt['cwd']).resolve() == root):
                                if isinstance(response, str):
                                    status = receipt['exit_code']
                                elif status != receipt['exit_code']:
                                    started = None
                                text = text[:proof.start()]
                            else:
                                started = None
                        except (ValueError, OSError):
                            started = None
            stripped = policy['strip_heredocs'](command)
            mask = policy['data_mask'](stripped)
            edit_at = policy['last_code_edit'](stripped, mask)
            test_at = policy['last_test_run'](stripped, mask)
            before_generation = state['generation']
            if edit_at >= 0:
                mark_edited()
            if test_at >= 0 and test_at > edit_at:
                state.pop('commit_tree', None)
                summary = policy['full_test_summary'](text, verify)
                failed = summary == 'failed'
                # dev.sh는 실행할 명령이 없어도 정상 종료한다. 이전 실행기 출력도 구분한다.
                skipped = isinstance(text, str) and re.search(r'^dev test: 없음', text, re.M)
                empty = summary == 'empty' or (status == 2 and isinstance(text, str)
                                               and text.startswith('dev test: 미실행'))
                if verify:
                    skipped = isinstance(text, str) and text.startswith('dev verify: 미실행 —')
                    failed = failed or (not skipped and (not stamp or summary in ('normal', 'empty', 'unverified')))
                if empty or skipped or (status == 2 and configured == 'scripts/dev.sh test'):
                    outcome = 'skipped'
                elif status is None or started != before_generation:
                    outcome = 'unknown'
                elif status != 0 or failed:
                    outcome = 'failed'
                elif summary == 'normal':
                    outcome = 'uncounted'
                    merge(out, {'systemMessage': '명령 종료. 실행 건수 미확인 — 같은 실행의 보고서를 확인하세요.'})
                else:
                    outcome = 'passed'
                state['tested'] = outcome == 'passed'
                state['evidence'] = [before_generation, configured, outcome]
                # 실제 미실행은 보고할 수 있지만 성공 증거가 되지는 않는다.
                state.pop('skipped_test', None)
                if (skipped or empty) and status in (0, 2) and started == before_generation and not failed:
                    state['skipped_test'] = [before_generation, configured]
                if outcome == 'passed' and state['edited']:
                    merge(out, {'hookSpecificOutput': {'additionalContext': (
                        '전체 검사 성공. 편집·설정·환경이 같으면 결과를 재사용하고 상세 수치는 기존 로그에서 확인한다.')}})
                if outcome == 'skipped':
                    merge(out, {'systemMessage': '전체 테스트 미실행 — 설정과 실행 환경을 확인하세요.'})
                    if 'skipped_test' in state:
                        merge(out, {'hookSpecificOutput': {'additionalContext': (
                            '전체 테스트 미실행. 조건이 같으면 재시도하지 않는다. '
                            '변경 동작을 확인하는 안전한 개별 검사 하나를 실행하거나 마지막 편집 뒤의 동일한 결과를 쓴다. '
                            '불가능하면 이유를 밝힌다. 전체 미실행과 개별 결과를 구분해 보고한다.')}})
                if status is not None:
                    state['pending'].pop(tool_id, None)
                if status is None or started is None:
                    merge(out, {'systemMessage': '전체 테스트가 실행 중이거나 시작·결과 증거를 확인하지 못했습니다. 성공으로 기록하지 않습니다.'})
        if tool != 'apply_patch':
            save()
    return out
