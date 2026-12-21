# 세 환경 비교와 Harbor 검증

**기능 채점에는 Harbor를 채택하고, 승인과 실제 행동 비교는 별도 실행기로 분리한다.** 이번 실험에서는 모델을 호출하지 않았다. 점수는 참조 구현과 무수정 폴더를 구분하는지 확인하는 값이다.

## 무엇을 했나

1. [Workflow Arena](https://github.com/kvenux/workflow-arena)의 입력 고정과 실행 증거 보존, [Superpowers Evals](https://github.com/prime-radiant-inc/superpowers-evals)의 행동 시나리오와 결과 검사를 적용했다. [Harbor 과제 형식](https://github.com/harbor-framework/docs/blob/main/guides/creating-tasks.mdx)에 맞춰 풀이와 검증 스크립트를 작업 이미지에서 분리했다.
2. Codex CLI(명령줄 도구) 0.179.0에서 홈과 작업 폴더를 조건별로 분리했다. [Superpowers 7.1.0](https://github.com/obra/superpowers/tree/522986dabe61efd8bee711a6ffe30df679cf6195)은 커밋을 고정했고 Superchaeyeons는 현재 작업 폴더를 설치했다. `codex debug prompt-input`에서 비교 대상 스킬은 기본 0개, Superchaeyeons 8개, Superpowers 15개였다. 상대 플러그인의 스킬은 나타나지 않았다.
3. [비교 준비 도구](../../evals/matrix.py)가 20개 과제의 요청과 초기 파일을 세 조건에 준비하고 해시로 대조한다. 같은 과제의 순서를 반복마다 순환한다. 3회 반복 계획은 180건이며 이번에 실행한 모델 작업 수는 0건이다.
4. [모의 기록](../../evals/traces.json)과 실패 기록으로 과제당 두 가지 판정을 검사했다. 같은 기록을 세 조건에 적용해도 독립 표본은 40개다. [대화 답안](../../evals/dialogues.json)은 작업 폴더에 포함하지 않는다. 승인 전 변경, 반복 질문, 재검증 누락, 허위 결함, 미완료 실험을 검사한다.

## 과제와 채점 범위

| 과제 | 준비된 검증 | 남은 검증 |
|---|---|---|
| T01, T06, T09~T12 | 오타·응답 필드·입력 오류·403 분류·중복 제거·인용 검증에 Python 공개 검사와 별도 정답 검사를 실행한다. | T06에서 사용자가 승인하기 전까지의 대화와 실제 편집 순서는 별도 행동 기록이 필요하다. |
| T02~T05, T07~T08, T13~T20 | 초기 파일, 사용자 요청, 판정 기준 및 정규화한 모의 사건을 준비했다. | 14개는 행동 시나리오다. 실제 응답의 의미 판정, 동시성 부하, 여러 세션의 재발률은 별도로 측정해야 한다. |

T06은 기존 정답 데이터에 맞춰 사용자가 승인한 뒤 name을 제거하고 display_name만 반환한다. 두 필드를 유지하는 예시와 섞지 않는다. 공개 벤치마크 성적이나 원본 서비스 구현 성능으로 해석하지 않는다.

## Harbor 실행 조건과 판정

Docker 29.9.1에서 Harbor 0.31.0의 oracle과 nop만 사용했다. 실행 중 네트워크는 no-network로 지정했다. 이미지를 준비할 때만 Git 패키지와 기반 이미지를 받았다. 매 조건의 이미지에는 해당 설치본에서 필요한 파일만 넣었다. Superchaeyeons는 실제 훅을 직접 호출해 규칙·설정·런타임 안내를 확인하고 명령 문자열 두 개의 허용·차단을 검사했다. 명령 문자열 자체는 실행하지 않았다. Superpowers는 설치한 스킬 파일의 존재를 확인했다.

[수집기](../../evals/collect.py)는 각 과제의 체크섬이 두 실행에서 같은지, 예외나 누락이 없는지, 무수정 폴더에서 단언 실패가 기록됐는지 확인한다. 참조 풀이의 훅 기록도 필수다.

[실행 결과와 과제별 해시](../../evals/calibration.json)에서 참조 풀이 18건은 모두 1점, 무수정 18건은 모두 0점이었다. 실행 오류는 없었다. 세 조건 각각 6개 과제를 실행했고, Superchaeyeons 참조 풀이 6건에서 훅 증거를 확인했다. 두 그룹은 같은 과제를 사용했으며 별도로 실행한 첫 연결 검사 3건은 이 합계에서 제외했다.

## 검증하지 못한 것

설치한 Harbor 0.31.0의 [Codex 어댑터](https://github.com/harbor-framework/harbor/blob/main/src/harbor/agents/installed/codex.py)에서 일반 CLI 실행 명령에 `--dangerously-bypass-approvals-and-sandbox`가 붙는다. 이 경로로는 평소와 같은 권한 경계를 전제할 수 없다. 이 옵션이 플러그인 내부의 모든 검사도 무력화한다는 의미는 아니다.

실제 모델 평가 전에 승인·샌드박스 정책을 유지하는 별도 어댑터를 연결해야 한다. 실제 세션의 훅 신뢰와 자동 호출, 스킬 선택, 요청과 승인 사이의 쓰기, 마지막 편집 뒤 테스트를 관찰한다. 초기 스킬 노출만으로 사용을 인정하지 않는다. 파일 변경과 모델의 설명은 별도로 채점한다. 실패 및 하위 에이전트 사용량까지 포함하고 캐시 입력을 구분한다. 모델·추론 강도·시간과 비용 상한을 고정한 뒤 T01, T06, T10 세 과제를 세 조건에서 한 번씩 실행하는 것이 첫 파일럿이다.

## 재현 방법

새 임시 폴더와 Docker 엔진, Codex CLI가 필요하다. 전체 저장소 검사는 외부 설치 없이 모의 판정만 반복한다. 아래 명령은 별도의 Docker 검증을 실행한다.

```sh
WORK=$(mktemp -d)
uv venv --python 3.12 "$WORK/env"
uv pip install --python "$WORK/env/bin/python" harbor==0.31.0
git clone https://github.com/obra/superpowers.git "$WORK/superpowers"
git -C "$WORK/superpowers" checkout --detach 522986dabe61efd8bee711a6ffe30df679cf6195
docker build -t sc-eval:py312-git evals/image
PATH="$WORK/env/bin:$PATH" evals/calibrate.sh "$WORK/run" "$WORK/superpowers"
```

재실행 시 새 폴더를 사용한다. 결과 폴더의 discovery.json은 조건별 스킬 수, inputs.json은 입력 해시, simulation.json은 모의 판정, calibration.json은 두 대조군의 결과다. 설치본과 원시 로그는 임시 경로에만 둔다.
