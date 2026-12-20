"""세션 시작 지시, 사용자 입력 및 회고 알림을 처리한다."""


def handle(mode, data, normalized, plugin, root, env, sid, common, own_directory, append_record):
    if mode == 'prompt':
        prompt = data.get('prompt')
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError('사용자 메시지를 읽지 못했습니다')
        append_record('harness_user_message', prompt)
        return {}
    if mode in ('rules', 'config'):
        script = 'auto-inject-rules.sh' if mode == 'rules' else 'auto-inject-config.sh'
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
        return common('auto-correction-notice.sh', dict(normalized,
                      transcript_path=str(corrections / 'sessions' / (sid + '.jsonl'))))
