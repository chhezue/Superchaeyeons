"""세션 시작 지시, 사용자 입력 및 회고 알림을 처리한다."""


def configured_root(cwd):
    """Git 작업 트리별로 설정을 확인하고 일반 폴더는 현재 위치를 사용한다."""
    import os
    from pathlib import Path
    import subprocess

    git = subprocess.run(['git', '-C', str(cwd), 'rev-parse', '--show-toplevel'],
                         capture_output=True, text=True, timeout=5, env=dict(os.environ, LC_ALL='C'))
    if git.returncode == 0:
        root = Path(git.stdout.rstrip('\n')).resolve(strict=True)
    elif git.returncode == 128 and git.stderr.startswith(
            'fatal: not a git repository (or any'):
        root = cwd.resolve(strict=True)
    else:
        raise ValueError('Git 작업 루트를 확인할 수 없습니다')
    folder = root / '.harness'
    conf = folder / 'harness.conf'
    if folder.is_symlink() or conf.is_symlink():
        raise ValueError('하네스 설정 경로가 심볼릭 링크입니다')
    try:
        conf.stat()
    except FileNotFoundError:
        return None
    if not conf.is_file():
        raise ValueError('하네스 설정이 일반 파일이 아닙니다')
    return root


def handle(mode, data, normalized, plugin, root, env, sid, common, own_directory, append_record):
    if mode == 'prompt':
        prompt = data.get('prompt')
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError('사용자 메시지를 읽지 못했습니다')
        append_record('harness_user_message', prompt)
        return {}
    if mode in ('rules', 'config'):
        script = 'load-policies.sh' if mode == 'rules' else 'load-project-settings.sh'
        return common(script, normalized)
    if mode == 'runtime':
        if normalized.get('hook_event_name') == 'SubagentStart' and normalized.get('agent_type') in (
                'superchaeyeons:researcher', 'superchaeyeons:test-writer', 'superchaeyeons:doc-reviewer'):
            return {}
        text = (plugin / 'codex/INSTRUCTIONS.md').read_text().replace('__PLUGIN_ROOT__', str(plugin))
        return {'hookSpecificOutput': {'hookEventName': data['hook_event_name'], 'additionalContext': text}}
    if mode == 'notice':
        corrections = own_directory(root / '.codex/corrections', scan=True)
        if not corrections.resolve().is_relative_to(root):
            raise ValueError('회고 상태가 프로젝트 밖입니다')
        env['HARNESS_RUNTIME'] = 'codex'
        return common('notify-retro-candidates.sh', dict(normalized,
                      transcript_path=str(corrections / 'sessions' / (sid + '.jsonl'))))
