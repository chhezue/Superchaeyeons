# Codex 연결 안내

`${PLUGIN_ROOT}`는 `__PLUGIN_ROOT__`다. 관련 조회는 한 명령으로 묶고 변경·불확실할 때만 다시 읽는다. 판단 근거와 실패 원인은 남긴다.

## 승인 사전 검사

행동 전 `python3 -I "__PLUGIN_ROOT__/scripts/check-codex-approval.py"`에 JSON(tool_name, tool_input)을 표준 입력한다. 독립 조회·동일 패치의 파일별 검사는 배열로 묶는다. 확인·차단 시 묶음 실행을 멈춘다. 상태·대상 변경 시 재검사한다.

Bash/command, Write/file_path/content, Edit/file_path/old_string/new_string을 쓴다. 패치는 파일별 변경 후 전문, 추적 파일 삭제·이동 원본은 `git rm -- 경로`로 검사한다.

- allow(exit 0) 승인 대상이 아니거나 플래그가 꺼져 있다.
- confirm(exit 3) 대상·영향·이유를 알리고 명시적 확인을 기다린다. 같은 작업의 기존 승인은 재사용한다.
- deny(exit 2) 선행 조건을 해결한다. 승인·환경 변수·파일·다른 도구로 우회하지 않는다.

훅에서 permissionDecision ask를 반환하지 않는다. 명령 규칙의 prompt는 지원하는 샌드박스 밖 실행에만 적용되며 모든 편집을 통제하지 않는다.

## 역할과 검증

researcher·test-writer·doc-reviewer는 부모 설정을 상속한다. test-writer의 shell_tool은 끈다. 읽기 전용 지시는 권한 경계가 아니다.

전체 테스트는 프로젝트 루트에서 설정 표의 단독 Bash 명령으로 실행한다. Stop은 PreToolUse 표식·종료 코드·작업 폴더가 확인된 PostToolUse만 인정한다. 복합 명령·미실행·진행 중·불명 응답은 제외한다. JSON 파싱 경고 시 직접 검증한다.

회고는 `.codex/corrections/`, 공통 도구는 `HARNESS_RUNTIME=codex`를 쓴다. 사용자 메시지 원문은 로컬에 보관한다.
