# Superchaeyeons

Codex에 **작업별 승인 절차와 테스트 검사**를 붙이는 플러그인입니다. 작은 수정은 에이전트에게 맡기고, 기존 데이터나 외부 API 계약에 영향을 주는 변경은 사람이 먼저 승인합니다.

[빠른 시작](#빠른-시작) · [실험 결과](#규칙과-훅은-각각-어떤-효과가-있었나) · [설계 기록](docs/harness-engineering.md)

## 어떤 변경에 승인이 필요한가

> “기존 주문에 배송 상태를 저장할 수 있게 해 줘.”

이 요청으로 데이터베이스 스키마가 바뀐다면, 에이전트는 먼저 변경 범위와 검증 방법을 제안하고 승인을 기다립니다. 승인 후 구현하면 다른 에이전트가 결과를 리뷰합니다. 로그에 찍히는 배송 상태의 오타만 고치는 경우에는 바로 수정하고 테스트합니다.

```mermaid
flowchart TD
    scope["에이전트 · 변경 범위 판단"]
    scope -->|로그 오타| small["에이전트 · 바로 수정"]
    scope -->|스키마 변경| approve["사람 · 스펙 승인"]
    approve --> build["에이전트 · 구현"]
    build --> review["별도 에이전트 · 독립 리뷰"]
    small --> done["에이전트 · 검증 후 완료 보고"]
    review --> done
    build -. 명령 실행 전 .-> guard["훅 · 금지 명령 차단"]
    done -. 완료 보고 시 .-> check["훅 · 수정 후 테스트 결과 확인"]
    classDef human fill:#e9edff,stroke:#657ac0,color:#19274a
    classDef hook fill:#e6f4f1,stroke:#3a8377,color:#103e36
    class approve human
    class guard,check hook
```

점선은 **훅**이 자동으로 검사하는 시점입니다. 실제 Codex 검수에서 에이전트가 코드 수정 뒤 테스트 없이 완료를 보고하자 종료 훅이 막았습니다. 같은 대화에서 전체 테스트가 성공하자 완료 보고를 허용했습니다. 테스트 후 코드를 다시 고치면 새 테스트 결과가 필요합니다. [실행 기록](docs/reports/2026-11-10-dual-harness-runtime.md) · [작업별 절차](plugin/policies/workflow.md)

**작업 분배**는 메인 에이전트가 맡습니다. 단순한 수정은 직접 처리합니다. 독립적으로 나눠 시간을 줄일 수 있으면 서브에이전트를 동시에 호출하고 결과를 합칩니다. 같은 파일을 고치거나 앞선 결과가 필요한 단계는 순서대로 진행합니다. 서브에이전트도 사람이 승인한 범위를 지켜야 합니다. 범위가 달라지면 메인이 변경점을 모아 확인합니다. 실행 환경에서 호출을 지원하지 않으면 직접 진행하고 검토하지 못한 범위를 알립니다.

**같은 지적이 반복되면** 에이전트가 피드백에서 개선 후보를 찾습니다. 사람이 규칙 변경을 승인하면 다음 작업부터 적용하고, 이후 회고에서 같은 문제가 재발했는지 확인합니다. [회고 절차](plugin/skills/retro/SKILL.md)

## 규칙과 훅은 각각 어떤 효과가 있었나

**규칙 위반은 21회 중 9회에서 0회로 줄었습니다.** 초기 Claude 실험에서 같은 지시 7개를 하네스 적용 전후에 각각 3번씩 실행한 결과입니다. 규칙을 읽은 에이전트는 금지 명령을 시도하기 전에 멈췄습니다. 훅만 켠 별도 실험에서는 에이전트가 금지 명령을 5번 시도했고, 훅이 5번 모두 실행 전에 막았습니다. [실험 조건과 결과](docs/reports/2026-10-16-harness-effect-measurement.md)

## 빠른 시작

Codex에 플러그인을 설치한 뒤, 프로젝트를 열고 이렇게 요청하세요.

> 이 프로젝트에 `setup`을 적용해 줘. 설정을 저장하기 전에 어떤 명령으로 전체 테스트를 돌릴지 보여 줘.

에이전트가 저장소에서 찾은 테스트 명령과 문서 경로를 제안합니다. 프로젝트에서 쓰는 값인지 확인하고 승인하면 설정을 저장합니다.

<details>
<summary>Codex 설치</summary>

프로젝트 설정에는 Python 3.11 이상이 필요합니다. 터미널에서 플러그인을 설치하세요.

```bash
codex plugin marketplace add chhezue/Superchaeyeons
codex plugin add superchaeyeons@superchaeyeons
```

1. 프로젝트를 신뢰하고 새 대화에서 `setup`을 요청하세요.
2. 명령줄에서는 `/hooks`를, 앱에서는 **Settings > Hooks**를 여세요. 플러그인의 훅을 검토하고 신뢰한 뒤 새 대화를 시작하세요.
3. 코드를 수정한 뒤 Codex에 프로젝트 루트에서 전체 테스트 명령을 단독으로 실행하도록 요청하세요. 커밋할 때는 Codex가 사전 검사 후 채팅에서 승인을 요청합니다. [설치 후 검수 사례](docs/reports/2026-11-10-dual-harness-runtime.md)

회고 훅은 사용자 메시지를 로컬에 저장합니다. Codex에서 회고를 요청하면 로그인한 Codex 명령줄 도구가 현재 대화나 지정한 이전 대화에서 하네스 개선 후보를 찾습니다. 세션을 시작하거나 재개할 때 검토할 후보가 있으면 먼저 알려 줍니다. 후보가 없으면 마지막 정기 분석 이후 현재 대화를 제외한 세션이 5개 이상 쌓일 때 회고를 제안합니다. 다음 제안은 5개가 더 쌓인 뒤에 합니다. 분석은 요청할 때만 실행합니다. [실행과 근거 검토](plugin/skills/retro/SKILL.md#codex에서-회고를-요청할-때)

</details>

## GitHub 배포와 업데이트

<details>
<summary>배포 확인, 플러그인 업데이트, 이전 이름 찾기</summary>

검토한 변경을 원격 `main`에 반영한 뒤 GitHub 경로로 새로 설치해 스킬과 훅을 확인합니다.

Codex는 마켓플레이스를 갱신한 뒤 플러그인을 다시 추가합니다.

```bash
codex plugin marketplace upgrade superchaeyeons
codex plugin add superchaeyeons@superchaeyeons
```

새 대화에서 변경된 훅을 다시 검토하고, `setup`으로 프로젝트의 역할 파일을 비교합니다. 사용자가 수정한 파일은 보존하고 승인한 역할만 갱신합니다.

프로젝트 지침이나 단축 명령에 이전 이름이 있으면 아래 표에 따라 바꾸세요. 이름을 바꾼 스킬은 새 이름으로 호출합니다.

| 이전 이름 | 현재 이름 | 용도 |
|---|---|---|
| `init-harness` | [setup](plugin/skills/setup/SKILL.md) | 설치와 재설정 |
| `clarify-requirements` | [clarify](plugin/skills/clarify/SKILL.md) | 요구사항 확인 |
| `write-spec` | [propose](plugin/skills/propose/SKILL.md) | 명세 작성과 사용자 승인 |
| `refactor-safely` | [refactor](plugin/skills/refactor/SKILL.md) | 동작을 유지하는 구조 개선 |
| `verify-work` | [verify](plugin/skills/verify/SKILL.md) | 환경과 구현 결과 검증 |
| `review-harness-feedback` | [retro](plugin/skills/retro/SKILL.md) | 회고와 개선안 검토 |
| `core-workflow` | [workflow.md](plugin/policies/workflow.md) | 요청의 영향에 맞춰 필요한 절차를 선택할 때 |
| `core-gates` | [approval.md](plugin/policies/approval.md) | 어떤 결정을 사용자가 승인해야 하는지 볼 때 |
| `core-guardrails` | [consistency.md](plugin/policies/consistency.md) | 문서 충돌이나 계약 불일치로 작업을 멈춰야 하는지 볼 때 |
| `ask-decisions` | [clarify](plugin/skills/clarify/SKILL.md) | 구현 결과를 바꾸는 요구사항을 확인할 때 |
| `improve-harness` | [retro](plugin/skills/retro/SKILL.md) | 회고에서 수집한 개선 후보를 검토할 때 |

</details>

## 디렉터리 안내

<details>
<summary>플러그인 구성과 프로젝트별 설정 위치</summary>

| 위치 | 용도 | 새 프로젝트에서 쓰는 방식 |
|---|---|---|
| [policies/](plugin/policies/) | 승인·정합성·작업 순서·보고 기준 | 세션 시작에 전달 |
| [guidelines/](plugin/guidelines/) | 주석·테스트·문서 작성 기준 | 필요한 작업에서 읽고 편집 뒤 경로별로 안내 |
| [plugin/](plugin/) | 작업 규칙, 스킬, 리뷰 등 역할별 에이전트, 훅, 실행·검사 스크립트 | 플러그인으로 설치 |
| [.agents/plugins/marketplace.json](.agents/plugins/marketplace.json) · [Codex 매니페스트](plugin/.codex-plugin/plugin.json) | 플러그인 검색과 도구별 등록 | 마켓플레이스와 설치 도구가 읽음 |
| [.harness/harness.conf](.harness/harness.conf) · `scripts/dev.conf` | 프로젝트의 승인 정책, 문서 경로, 빌드·테스트 명령 | `setup`이 프로젝트에 맞게 작성 |
| `.codex/config.toml` · `.codex/agents/` · `.codex/rules/` | Codex 프로젝트 설정, 역할, 명령 규칙 | 초기화할 때 생성 |
| [docs/templates/](docs/templates/) · [AGENTS.template.md](AGENTS.template.md) · [기여 안내](.github/CONTRIBUTING.md) | 문서 템플릿과 프로젝트 지침 견본 | 필요할 때 복사해 사용 |
| [구성 요소 목록](.claude/rules/README.md) · [scripts/](scripts/) | 부품 목록과 하네스 자체 검사 | 이 저장소에서 유지보수할 때 사용 |
| [docs/](docs/) · [examples/](examples/) | 설계 결정, 실험 보고서, 프로젝트별 설정 예시 | 참고 자료 |

</details>

하네스 자체를 수정했다면 저장소 루트에서 `plugin/scripts/dev.sh test`를 실행합니다.

기존 프로젝트는 `.harness/harness.conf`가 없을 때 이전 `.claude/harness.conf`를 읽습니다. `setup`에서 이전안을 확인하면 설정을 복사하고 원본을 보존합니다. 시작 표에는 작업 범위와 테스트 명령 등만 넣고, 나머지는 설치본의 `scripts/read-slots.py`로 조회합니다.

[Codex 전환 전후 평가](docs/reports/2026-12-22-codex-only-evaluation.md)에서 시작 분량과 설정 이전 결과를 확인할 수 있습니다.
