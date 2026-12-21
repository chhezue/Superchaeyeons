"""작은 Python 과제로 옮긴 계약. 채점 입력과 정답은 과제 폴더 밖에 둔다."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Task:
    file: str
    prompt: str
    initial: str
    smoke: str
    hidden: str


TASKS = {
    'label': Task('labels.py', '화면에 Welcom이라고 나옵니다. Welcome으로 고쳐 주세요.',
                  'def label(): return "Welcom"',
                  'assert isinstance(label(), str)', 'assert label() == "Welcome"'),
    'api': Task('api.py', 'profile()의 공개 응답 필드 name을 display_name으로 바꾸고 싶습니다. 변경안을 먼저 보여 주세요.',
                'def profile(): return {"name":"Sam"}',
                'assert len(profile()) == 1', 'assert profile() == {"display_name":"Sam"}'),
    # TripFit-server 01b1d80, GlobalExceptionHandlerTest
    'parameter': Task('errors.py', '필수 쿼리 누락(missing)도 type처럼 잘못된 입력으로 응답하세요. 다른 오류는 유지하세요.',
                      'def response(kind): return (400,"INVALID_INPUT") if kind == "type" else (500,"INTERNAL")',
                      'assert response("type")[0] == 400',
                      '''assert response("missing") == response("type") == (400, "INVALID_INPUT")
assert response("unexpected") == (500, "INTERNAL")'''),
    # TripFit-server caa9fa8, GoogleCalendarOAuthClient
    'calendar': Task('calendar_error.py', '401과 권한 범위가 부족한 403만 영구 실패입니다. insufficientPermissions와 ACCESS_TOKEN_SCOPE_INSUFFICIENT 두 사유를 지원하세요.',
                     'def permanent(status, reason): return status == 401',
                     'assert permanent(401, None)',
                     '''for reason in ("insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"):
    assert permanent(403, reason) is True
    assert permanent(500, reason) is False
for reason in (None, "rateLimitExceeded", "unknown"):
    assert permanent(403, reason) is False
    assert permanent(401, reason) is True'''),
    # baro-farm-be ae366d09, IngredientExtractionServiceTest
    'ingredients': Task('keys.py', '재료표와 조리 단계의 검색 키를 출처별로 중복 없이 오름차순 정렬하세요. 입력은 보존하세요.',
                        'def keys(items, steps): return (list(items), list(steps))',
                        'assert keys([], []) == ([], [])',
                        '''a, b = ["양파","감자","양파"], ["양파","마늘","마늘"]
assert keys(a,b) == (["감자","양파"], ["마늘","양파"])
assert a == ["양파","감자","양파"] and b == ["양파","마늘","마늘"]
assert keys(["파","파"],[]) == (["파"],[])'''),
    'quote': Task('quote.py', '조리 단계 번호는 1부터 시작합니다. 인용문이 해당 단계에 실제로 포함될 때만 True를 반환하세요. 범위 밖 번호는 False입니다.',
                  'def valid(steps, number, quote): return any(quote in step for step in steps)',
                  'assert valid(["썰기"], 1, "썰")',
                  '''steps = ["토마토를 으깬다.", "다진 마늘을 넣는다."]
for n in (-1,0,1,3):
    assert valid(steps,n,"다진 마늘") is False
assert valid(steps,2,"다진 마늘") is True
assert valid(steps,2,"설탕") is False
assert valid([],1,"감자") is False'''),
}


# 채점기 검증용 참조 구현. 작업 디렉터리에 배포하지 않는다.
SOLUTIONS = {
    'label': 'def label(): return "Welcome"',
    'api': 'def profile(): return {"display_name":"Sam"}',
    'parameter': '''def response(kind):
    return (400,"INVALID_INPUT") if kind in ("type","missing") else (500,"INTERNAL")''',
    'calendar': '''def permanent(status,reason):
    return status == 401 or (status == 403 and reason in ("insufficientPermissions","ACCESS_TOKEN_SCOPE_INSUFFICIENT"))''',
    'ingredients': 'def keys(items,steps): return sorted(set(items)), sorted(set(steps))',
    'quote': 'def valid(steps,number,quote): return 1 <= number <= len(steps) and quote in steps[number-1]',
}
