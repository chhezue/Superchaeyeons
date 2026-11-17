#!/usr/bin/env bash
# 기계 검증 17개를 순서대로 돌리고 하나라도 실패하면 exit 1. 이 저장소의 {{테스트 명령}}(`plugin/scripts/dev.sh test`)이 루트 dev.conf의 TEST_CMD로 이 파일을 부른다.
#   1. plugin/scripts/check-portability.sh   배달물 부품 계약 · 슬롯·구성 요소 목록 대조 · always-load 예산
#   2. scripts/test-hooks.sh          훅 공통 규약 (케이스 파일 + python3 부재 fail-closed + 등록·매처 대조)
#   3. plugin/scripts/check-doc-style.sh     문서 스타일 (추적·미추적 .md 전부, 오류만 판정)
#   4. scripts/test-dev.sh            dev.sh 엔진(plugin/scripts/dev.sh) (가짜 명령으로 동사·종료 코드·출력 형식)
#   5. scripts/test-codex-plugin.sh  Codex 등록 정적 검사 계약 (임시 fixture)
#   6. scripts/test-codex-context.sh   Codex 이벤트·완료 증거
#   7. scripts/test-harness-config.sh  도구 선택·설정 보존
#   8. scripts/test-codex-retro.sh     도구별 기록·분석
#   9. scripts/check-plugin.sh        Codex 매니페스트
#  10. scripts/measure-startup-context.py   Codex 시작 훅 출력 총량
#  11. scripts/test-publish-feedback.py   승인된 패치의 발행·실패·재시도
#  12. scripts/audit-harness.py          프로젝트 설정과 실행 파일 정적 검사
#  13. scripts/test-offline-evaluation.py  모의 응답으로 과제 채점·문서 작성 계약 확인
#  14. evals/replay.py  Codex 모델 없는 비교 평가
#  15. evals/test_matrix.py  비교 환경과 모의 채점 검증
#  16. evals/test_public.py  공개 정답 어댑터와 사용자 승인 경계
#  17. evals/test_scenarios.py  자체 대표 상황 8개와 승인·검증 경계
#
# 출력: 통과한 단계는 마지막 요약 줄만, 실패한 단계는 전체 출력을 보인다. 이 명령은 코드 편집 뒤마다 돌기 때문에
# 통과 출력(케이스 100여 줄 · 문서 경고 수십 줄)이 매번 컨텍스트에 쌓이지 않게 한다. 전체를 보려면 VERIFY_VERBOSE=1.
set -u
cd "$(dirname "${BASH_SOURCE[0]}")/.."
verbose="${VERIFY_VERBOSE:-0}"
status=0
checked=0
for step in "plugin/scripts/check-portability.sh" "scripts/test-hooks.sh" "plugin/scripts/check-doc-style.sh --all" "scripts/test-dev.sh" "scripts/test-codex-plugin.sh" "scripts/test-codex-context.sh" "scripts/test-harness-config.sh" "scripts/test-codex-retro.sh" "scripts/check-plugin.sh --codex plugin" "scripts/measure-startup-context.py --check" "python3 -B scripts/test-publish-feedback.py" "python3 -B scripts/audit-harness.py --summary" "python3 -B scripts/test-offline-evaluation.py" "python3 -B evals/replay.py" "python3 -B evals/test_matrix.py" "python3 -B evals/test_public.py" "python3 -B evals/test_scenarios.py"; do
	# shellcheck disable=SC2086
	out="$($step 2>&1)"
	rc=$?
	if [ "$rc" -eq 0 ]; then
		checked=$((checked + 1))
		if [ "$verbose" = "1" ]; then
			echo "▶ $step"; printf '%s\n\n' "$out"
		else
			echo "  ✓ $step — $(printf '%s\n' "$out" | grep -v '^[[:space:]]*$' | tail -1)"
		fi
	else
		status=1
		echo "▶ $step"
		printf '%s\n' "$out"
		echo "  ✗ 실패: $step"
		echo
	fi
done
[ "$status" -eq 0 ] && echo "실행 ${checked}개 · 건너뜀 0개" || echo "verify: 실패 있음"
exit "$status"
