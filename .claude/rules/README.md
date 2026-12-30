# Codex 하네스 구성 요소 목록

이 파일은 저장소의 구성 검사에서 사용하는 목록이다. 실행 설정은 `.harness/harness.conf`에 둔다.

## 배포 구성

아래 파일은 `plugin/`에서 배포한다.

```text
plugin/                               배달물 — 붙인 프로젝트는 플러그인으로 받는다. Codex 마켓플레이스 등록은 .agents/plugins/marketplace.json
├── .codex-plugin/plugin.json         매니페스트 — version 없음(커밋 SHA가 버전). scripts/check-plugin.sh가 검사
├── policies/                         주입 훅이 넣는다 (훅 하나당 9,000자 이하, check-portability.sh)
│   ├── consistency.md                세션 시작·서브에이전트 — ⛔ STOP: 문서·구현 정합 · [미정] · 승인된 교체 범위 정리 · 현재동작 요약 갱신
│   ├── approval.md                   세션 시작·서브에이전트 — 통제/위임 영역 · 멈추는 신호 · 자동으로 하지 않는 것
│   ├── workflow.md                   세션 시작·서브에이전트 — 요청 확인, 필요한 변경, 증거로 마무리
│   └── reporting.md                  세션 시작·서브에이전트 — 사용자 보고 문체
├── guidelines/                       작업별 가이드
│   ├── code-comments.md              소스 파일을 다룰 때(paths:) — 주석 원칙
│   ├── testing.md                    테스트 파일을 다룰 때(paths:) — 테스트 원칙 S1~S8
│   └── documentation.md              마크다운 편집 전 직접 확인, 패치 후 안내(paths:) — 문서 유형·구조·문장
├── skills/
│   ├── setup/                        설치와 재설정 — 실측값 승인 후 적용 또는 선택한 역할만 갱신
│   ├── clarify/                      승인 앞 — 구현 결과가 달라지는 요구사항 질문
│   ├── propose/                      기능 — 스펙 → 승인. 범위를 다른 이슈로 미룰 때도
│   ├── test-first/                   구현 — 승인된 테스트 먼저 지점 · 버그 재현 테스트
│   ├── refactor/                     구조 개선 — 감사 → 승인 → 구현 → 기계 검증 (사용자 호출)
│   ├── fix-bug/                      버그 — 재현 → 원인 분리 → 최소 수정
│   ├── verify/                       변경 전 환경과 변경 후 증거 확인
│   └── retro/                        별도 요청 — 회고 분석이 낸 하네스 개선 후보를 사람과 검토해 장부에 (분석 지시문 references/analyze.md)
├── agents/                           셋 다 omitStartupRules — 주입 규칙 없이 시작, 슬롯 값은 .harness/harness.conf를 읽는다
│   ├── researcher.md                 근거 조사 — 외부 문서 조사, 결론·근거만 반환
│   ├── test-writer.md                test-first 1단계 — 통제 영역 지점의 테스트를 스펙만 보고 작성 (Bash 없음)
│   └── doc-reviewer.md               검증 — 문서 유형·구조·문장 리뷰 (advisory)
├── hooks/
│   ├── codex.json                    세션과 도구 이벤트 등록
│   ├── codex-events.py               이벤트 분기와 공통 상태 경로
│   ├── lib/session-context.py        세션 지시·프로젝트 설정·회고 알림
│   ├── lib/execution-tracker.py      편집·포맷·실행 증거·회고 기록
│   ├── lib/completion-check.py       종료 시 완료 주장과 검증 결과 대조
│   ├── guard-tool-call.py            Bash·apply_patch 입력 판정
│   ├── block-dangerous-commands.sh   위험 명령 차단
│   ├── block-out-of-scope-writes.sh  범위와 하네스 보호
│   ├── check-approval-required.sh    승인 사전 검사 내부 판정기
│   ├── load-policies.sh              공통 규칙
│   ├── load-project-settings.sh      초기 슬롯과 전체 설정 검증
│   ├── load-file-guidelines.sh       파일별 규칙
│   ├── format-edited-files.sh        자동 포맷
│   ├── queue-retro-candidates.sh     피드백 대기열
│   └── notify-retro-candidates.sh    회고 알림
└── scripts/
    analyze-corrections.sh
    check-codex-approval.py
    check-doc-style.sh
    check-portability.sh
    codex-retro.py
    completion-policy.py
    configure-harness.py
    dev.sh
    doc-style-patterns.txt
    harness-keys.txt
    setup-probe.sh
    inspect-copied-harness.py
    portability-patterns.txt
    publish-feedback.py
    read-slots.py
```

## 프로젝트 설정과 검사

프로젝트별 설정은 `.harness/harness.conf`, 이 저장소의 실행 명령은 루트 `dev.conf`에 둔다. 루트 파일이 없는 프로젝트에서는 `scripts/dev.conf`를 사용한다. `.agents/skills/local-track-issues/SKILL.md`는 이 저장소의 이슈 연결 방법이다. `.agents/plugins/marketplace.json`이 Codex에 플러그인 위치를 알린다.

중단 조건과 승인 조건을 먼저 확인한다. 기계적으로 판별할 금지는 훅에, 작업 순서는 규칙에, 필요한 때만 쓰는 절차는 스킬에 둔다. 변경한 훅은 `scripts/hook-cases.txt`에서 먼저 재현한다. 차단 훅이 판정할 수 없으면 실행하지 않는다.

원본 저장소의 `scripts/release.py`는 기본 브랜치의 커밋을 검증하고 푸시한 뒤 설치본과 프로젝트의 공통 생성물을 동기화한다. [배포 절차](../../README.md#커밋한-버전-배포하기)

설정 조사기는 `scripts/audit-harness.py`다. `scripts/offline_tasks.py`의 정답과 오답은 `scripts/test-offline-evaluation.py`에서 검사한다. `evals/replay.py`는 이벤트를 재생한다. `evals/score.py`는 관찰값을 채점하고 `evals/compare.py`는 이전 설정과 슬롯을 대조한다. `scripts/evaluate-task-routing.py`를 직접 실행하면 모델을 호출한다. 전체 검사에는 포함하지 않는다.

세 환경의 비교 준비는 `evals/matrix.py`, 모의 대화와 사건 기록은 `evals/dialogues.json`과 `evals/traces.json`에 있다. `evals/test_matrix.py`는 전체 검사에서 모의 채점을 검증한다. 별도 Docker 검증은 `evals/image/Dockerfile`로 이미지를 준비한 뒤 `evals/calibrate.sh`로 실행한다. `evals/collect.py`는 Harbor 결과의 누락과 오판을 확인한다.

공개 자료는 `evals/fetch_public.sh`와 `evals/public_data.py`로 받는다. `evals/image/public.Dockerfile`과 `evals/public_controls.py`가 평가기를 검증한다. `evals/harbor_public.py`는 Harbor 비교, `evals/policy_runner.py`는 Codex 승인 정책 확인, `evals/public_report.py`는 결과 집계를 맡는다. `evals/public_calibration.json`은 검증 기록이고 `evals/test_public.py`는 전체 검사에 포함된다.
