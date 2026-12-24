# Codex 실행

`${PLUGIN_ROOT}`는 `__PLUGIN_ROOT__`다. 검색·주입 결과를 재사용하고 누락·변경·불확실한 부분만 읽는다. 지침은 `cat`, 슬롯은 `read-slots.py`로 묶는다. 이름은 `--list`로 찾는다.

행동 전 `python3 -I "__PLUGIN_ROOT__/scripts/check-codex-approval.py"`에 JSON(tool_name, tool_input)을 표준 입력한다. 독립 조회 여러 건이나 같은 패치의 파일별 검사는 배열 한 번으로 묶고 상태·대상 변경 시 재검사한다.

Bash/command, Write/file_path/content, Edit/file_path/old_string/new_string. 패치는 파일별 변경 후 전문, 추적 삭제·이동 원본은 `git rm -- 경로`로 검사한다.

- allow(0)는 동의가 아니다. confirm(3)·deny(2)는 묶음을 멈춘다.
- 판정 불가 사유가 있으면 confirm이어도 중단하고 원인을 해결한 뒤 재검사한다. 사용자 승인으로 대신할 수 없다.
- 그 밖의 confirm은 대상·영향·이유를 알리고 명시적 확인을 받는다. 승인 후 같은 범위는 재사용해 이어간다.
- deny는 우회 없이 선행 조건을 해결한다. 훅은 ask를 반환하지 않는다. 샌드박스 밖 prompt는 편집을 통제하지 않는다.

전체 테스트는 프로젝트 루트에서 설정 표의 단독 Bash 명령으로 실행한다. Stop은 PreToolUse 표식과 PostToolUse 종료 코드·작업 폴더를 확인한다. 복합·미실행·진행 중·불명 응답은 제외한다. JSON 경고는 직접 검증한다.

세 역할은 부모 설정을 상속한다. test-writer는 shell_tool을 끈다. 읽기 전용 지시는 권한 경계가 아니다. 회고는 `.codex/corrections/`, 공통 도구는 `HARNESS_RUNTIME=codex`를 쓴다. 사용자 원문은 로컬에 보관한다.
