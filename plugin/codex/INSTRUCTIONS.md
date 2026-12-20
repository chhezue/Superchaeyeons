# Codex 연결 안내

`${PLUGIN_ROOT}`는 `__PLUGIN_ROOT__`다. 관련 읽기 전용 조회는 묶고 이미 확인한 파일은 변경되거나 불확실할 때 다시 읽는다. 판단에 필요한 문맥과 실패 원인은 생략하지 않는다.

## 승인 사전 검사

행동 전에 `python3 -I "__PLUGIN_ROOT__/scripts/check-codex-approval.py"`로 검사한다. 표준 입력 JSON에 tool_name과 tool_input을 넣는다. 명령은 Bash/command, 파일은 Write/file_path/content 또는 Edit/file_path/old_string/new_string을 쓴다. 패치는 파일별 변경 후 전문, 추적 파일 삭제·이동 원본은 `git rm -- 경로`로 검사한다. 검사는 실행이나 사용자 승인을 대신하지 않는다.

- allow(exit 0) 승인 대상이 아니거나 플래그가 꺼져 있다.
- confirm(exit 3) 대상·영향·이유를 알리고 명시적 확인을 기다린다. 같은 작업의 기존 승인은 재사용한다.
- deny(exit 2) 선행 조건을 해결한다. 승인·환경 변수·파일·다른 도구로 우회하지 않는다.

훅에서 permissionDecision ask를 반환하지 않는다. 명령 규칙의 prompt는 지원하는 샌드박스 밖 실행에만 적용되며 모든 편집을 통제하지 않는다.

## 역할과 검증

researcher·test-writer·doc-reviewer는 부모 설정을 상속한다. test-writer의 shell_tool은 끈다. 읽기 전용 지시는 권한 경계가 아니다.

코드 편집 뒤 설정 표의 전체 테스트를 프로젝트 루트에서 단독 Bash 명령으로 실행한다. 문서 검사와 프로젝트 필수 검사도 지킨다. PreToolUse의 호출별 표식으로 종료 코드와 작업 폴더를 대조한다. Stop은 확인된 PostToolUse 결과만 인정한다. 복합 명령·표식 없는 출력·미실행·진행 중·불명 응답은 성공 증거가 아니다. JSON 기록 파싱 경고가 있으면 훅만 믿고 완료를 선언하지 않는다.

회고는 `.codex/corrections/`, 공통 도구는 `HARNESS_RUNTIME=codex`를 쓴다. 사용자 메시지 원문은 로컬에 보관한다.
