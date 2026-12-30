# Superchaeyeons

**AI 코딩 에이전트의 자율성과 신뢰성을 높이기 위한 개발 하네스**

## 개발 배경

AI 코딩 에이전트를 활용하면서 개발자가 직접 작성하는 코드는 줄어들었지만, 프로젝트의 개발 규칙을 설명하고 작업 과정과 결과를 검토하는 일은 여전히 반복해야 했습니다.

매번 동일한 지시를 하더라도 AI가 이를 일관되게 수행한다는 보장이 없었고, 이전 세션에서 지적했던 문제가 새로운 세션에서 다시 발생하기도 했습니다.

그렇다고 모든 작업에 사람의 승인 과정을 추가하면 AI를 활용하는 목적이었던 생산성 향상과 멀어진다고 생각했습니다.

**어디까지 AI에게 맡기고, 어느 시점에 사람이 개입해야 할까?**

이 고민에서 시작해 AI가 자율적으로 개발할 수 있는 범위를 정의하고, 반드시 지켜야 하는 조건은 코드로 검증하며, 반복되는 문제는 회고를 통해 개발 환경 자체를 개선할 수 있도록 하네스를 구축했습니다.

## 설계 철학

| 설계 철학 | 구현 방식 |
|---|---|
| **자율성** | 명확한 위임 범위 내에서 AI가 스스로 계획하고 구현하고 검증 |
| **신뢰성** | 반드시 지켜야 하는 조건은 훅과 스크립트로 강제 |
| **지속적인 개선** | 개발 과정에서 얻은 경험과 피드백을 다음 작업에 반영 |

![개발 흐름과 자동 검사, 회고에서 승인한 개선 사항을 다음 작업에 반영하는 과정](docs/workflow.svg)

## 주요 기능

| 구성 | 역할 |
|---|---|
| [규칙](plugin/policies/) | 변경 범위에 따른 개발자 승인 기준 정의 |
| [스킬](plugin/skills/) | 명세 작성 · 버그 재현 · 리팩터링 등 작업별 절차 정의 |
| [에이전트](plugin/agents/) | 작업 분담 · 구현에 참여하지 않은 에이전트가 명세와 변경 코드 대조 |
| [훅](plugin/hooks/) | 명령 실행 전 작업 범위 검사 · 작업 종료 시 테스트 결과 확인 |
| [실행 스크립트](plugin/scripts/dev.sh) | 프로젝트마다 다른 빌드 · 테스트 명령을 `dev.sh`로 통합 |
| [회고 스킬](plugin/skills/retro/SKILL.md) | 회고 요청 시 이전 세션에서 지적한 문제의 재발 여부 확인 및 개선안 제안 |

## 설계와 실험

<a id="어떤-변경에-승인이-필요한가"></a>

### AI의 자율성과 개발자의 개입

- [어디까지 AI에게 맡기고, 어느 시점에 사람이 개입해야 할까?](docs/harness-engineering.md#3-요청과-승인-범위)
- [코드를 작성한 AI에게 그대로 코드 리뷰를 맡겨도 될까?](docs/harness-engineering.md#5-구현과-독립-검토)
- [새로운 세션에서도 같은 실수를 반복하지 않으려면?](docs/harness/README.md#회고와-재발-확인)

### 비결정적인 AI의 동작을 제어하는 방법

- [프롬프트에 금지 사항을 명시하는 것만으로 충분할까?](docs/reports/2026-10-16-harness-effect-measurement.md#비교-실험-결과)
- [AI가 테스트를 통과했다고 말하면 믿어도 될까?](docs/harness/README.md#이벤트-처리)

### 하네스 자체의 실행 효율

- [간단한 오타를 수정할 때도 모든 개발 규칙을 읽어야 할까?](docs/harness-engineering.md#4-규칙--싣는-시점과-예산)
- [검증 절차를 유지하면서 토큰 사용량을 줄일 수 있을까?](docs/reports/2026-12-24-behavior-v4.md#네-차례-평가-비교)
- [코드 리뷰를 여러 에이전트에게 나눠 맡기면 더 빠를까?](docs/harness/delegation-plan.md#짧은-코드-감사-t19)

## 빠른 시작

플러그인을 설치한 뒤 사용할 프로젝트에서 Codex에 이렇게 요청하세요. 프로젝트 루트에 `.harness/harness.conf`가 있어야 훅이 규칙을 전달하고 명령을 검사하며 대화 기록을 남깁니다. 이전 설정만 있는 프로젝트는 `setup`으로 옮기세요.

> `setup`으로 이 프로젝트에 하네스를 적용해 줘. 저장하기 전에 테스트 명령을 보여 줘.

<details>
<summary>설치와 업데이트 방법 보기</summary>

```bash
codex plugin marketplace add chhezue/Superchaeyeons
codex plugin add superchaeyeons@superchaeyeons
```

설치 후 훅을 검토하고 신뢰한 뒤 새 대화를 시작하세요. 회고용 사용자 메시지는 로컬에 기록하며 분석은 요청할 때만 실행합니다.

### 커밋한 버전 배포하기

슈퍼채연 원본 저장소에서 변경을 직접 커밋한 뒤 실행하세요.

```bash
./scripts/release.py
```

[배포 명령](scripts/release.py)은 깨끗한 `main`에서 전체 테스트를 실행하고, 검증한 커밋을 GitHub에 푸시합니다. 이어서 이 Mac의 Codex 플러그인을 갱신하고 설정한 프로젝트를 동기화합니다. `./scripts/release.py --preview`로 대상과 변경 예정 파일만 확인할 수 있습니다.

- Codex가 신뢰한 프로젝트 중 `.harness/harness.conf`가 있는 폴더를 찾습니다. 원본 저장소는 동기화 대상에서 제외합니다.
- 공통 역할 3개와 명령 규칙만 갱신합니다. 프로젝트 설정, 실행 환경, `AGENTS.md`와 개인 파일은 유지합니다. 직접 수정한 생성 파일이나 누락된 필수 설정은 `setup`에서 확인하세요.
- 푸시 후 중단되면 원인을 해결하고 같은 명령을 다시 실행하세요. 새 커밋을 만들지 않습니다. 변경된 훅은 Codex의 `/hooks`에서 검토하고 새 대화를 시작하세요.

### 설치한 플러그인만 업데이트하기

```bash
codex plugin marketplace upgrade superchaeyeons
codex plugin add superchaeyeons@superchaeyeons
```

새 대화에서 변경된 훅을 검토하고 `setup`으로 프로젝트 설정을 확인하세요.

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

[설계 기록](docs/harness-engineering.md) · [실험 보고서](docs/reports/README.md) · [기여 안내](.github/CONTRIBUTING.md)
