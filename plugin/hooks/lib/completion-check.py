"""잠금 안에서 마지막 편집 이후의 증거와 완료 문구를 대조한다."""
import runpy


def check(data, plugin, conf, state):
    if data.get('stop_hook_active'):
        return {}
    message = data.get('last_assistant_message')
    if not isinstance(message, str):
        raise ValueError('Stop 완료 문구를 읽지 못했습니다')
    policy = runpy.run_path(str(plugin / 'scripts/completion-policy.py'), init_globals={'plugin_root': plugin})
    configured = conf.get('TEST_CMD', '')
    skipped = state.get('skipped_test') == [state['generation'], configured.strip()]
    uncounted = state.get('evidence') == [state['generation'], configured.strip(), 'uncounted']
    passed = state.get('evidence') == [state['generation'], configured.strip(), 'passed']
    if (state['edited'] and not passed and configured
            and not configured.startswith(('(없음)', '{'))
            and policy['claims_completion'](message, skipped or uncounted)):
        if uncounted:
            return {'decision': 'block', 'reason': '실행 건수 미확인. 명령 반복 없이 이번 보고서와 미검증 범위를 구분하세요.'}
        if skipped:
            return {'decision': 'block', 'reason': '전체 검사는 미실행입니다. 같은 조건에서 반복하지 말고 개별 결과와 미검증 범위를 구분하세요.'}
        display = (policy['installed_test_command'](configured.split()[-1])
                   if configured in ('scripts/dev.sh test', 'scripts/dev.sh verify') else configured)
        return {'decision': 'block', 'reason': '마지막 코드 편집 뒤 전체 테스트 성공을 확인하지 못했습니다. ' + display + '를 실행하고 결과를 확인하세요.'}
    return {}
