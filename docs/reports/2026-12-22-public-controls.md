# 공개 정답과 승인 정책 검증

SWE(소프트웨어 공학) 과제를 포함해 모델 호출 없이 공개 정답을 사용해 평가기를 검사했다. [결과 JSON](../../evals/public_calibration.json)의 actual_metrics는 열 영역 모두 미측정이다. 공개 답안을 실행한 결과를 Codex의 문제 해결률로 합산하지 않는다.

## 무엇을 했나

| 출처 | 개발용 | 최종 평가용 | 확보한 근거 |
|---|---:|---:|---|
| [SWE-Clar](https://github.com/Jialei-03/SWE-Clar) | 70 | 30 | 요구사항 512개와 테스트 연결 512개, 구현 대조군 300개 |
| [ClarifyCodeBench](https://github.com/fangz-cs/ClarifyCodeBench) | 313 | 106 | 원문 80개에서 만든 419개 변형과 질문·답 690쌍 |
| [SWE-bench Verified](https://huggingface.co/datasets/SWE-bench/SWE-bench_Verified) | 384 | 116 | 패치와 테스트 패치 500쌍, 수정 대상 테스트 식별자 1,516개와 회귀 테스트 식별자 60,136개 |
| [Terminal-Bench 2](https://github.com/harbor-framework/terminal-bench-2/tree/main/cancel-async-tasks) | 1 | 0 | 비동기 작업 취소 과제의 참조 구현과 테스트 6개 |

공개 입력 1,020건을 색인했다. 768건은 개발용이고 252건은 최종 비교용으로 예약했다. ClarifyCodeBench는 같은 원문의 변형을 같은 쪽에 배정했다. 직접 열람한 SWECLAR-013, 코드 검증 대상, 공개 예시에서 확인한 두 원문은 개발용이다. 이 분리는 이번 평가의 누출을 줄이기 위한 조치다. 모델의 사전 학습 데이터와 겹치지 않는다는 보장은 없다.

[수집 스크립트](../../evals/fetch_public.sh)는 네 소스 저장소의 커밋과 데이터 파일 리비전을 고정한다. [입력 분리기](../../evals/public_data.py)가 원본 버전, 변경 여부, Parquet 파일과 구현 파일 해시를 확인한다. 입력은 inputs, 정답은 private에 둔다. 에이전트에는 [단일 과제 복사 함수](../../evals/public_report.py)로 준비한 폴더만 별도의 실행 환경에 전달한다. 공용 상위 폴더는 마운트하지 않는다. 로컬 폴더 분리만으로 읽기가 차단되지는 않는다.

SWE-Clar 저장소와 ClarifyCodeBench 주석은 MIT(매사추세츠 공과대학교) 라이선스를 따른다. [ClarifyCodeBench 데이터 카드](https://github.com/fangz-cs/ClarifyCodeBench/blob/main/data/README.md)는 원문과 숨겨진 테스트에 LiveCodeBench 조건이 적용된다고 설명한다. Terminal-Bench 2 저장소는 Apache-2.0이다. SWE-bench의 원본 프로젝트마다 조건이 다를 수 있다. 정답, 원문, 프로젝트 사본은 저장소에 넣지 않았다.

## 확인한 결과

- SWE-Clar의 기존 공개 정보 212개와 추가 확인 대상 300개를 나눴다. ClarifyCodeBench와 합쳐 개발용 382건에서 모든 정답을 찾은 기록, 질문을 생략한 기록, 반복 질문 기록으로 [기존 판정 함수](../../evals/score.py)를 검사했다. 질문 식별자를 제공한 모의 판정이다. 문장의 의미를 자동 판정하지 않는다. 공개 예시 로그 5건은 원본 지표 계산기로도 처리했다.
- [구현 대조 검사](../../evals/public_controls.py)는 SWECLAR-035, 038, 042, 045, 053, 064의 테스트 기준 31개를 사용했다. 참조 구현 6개와 다른 방식으로 구현한 정답 6개가 모두 통과했다. 지정한 오류를 넣은 6개가 모두 목표 요구사항에서 탈락했다. 053은 목표 RU(요구사항 단위)인 RU-004 외에 RU-002, 005, 006도 실패했다. 공개 자료가 지정하는 목표 실패 여부와 추가 실패를 각각 기록한다. 검사 누락이나 환경 오류는 오답으로 세지 않는다.
- [Harbor 연결](../../evals/harbor_public.py)로 035를 다시 실행했다. 세 구현의 점수가 직접 실행과 일치했고 오답의 실패 항목도 RU-003-T01로 일치했다. 3건은 같은 표본의 재검사다.
- Requests 5414는 지정 커밋에 공개 테스트 패치를 적용한 뒤 변경 전 실패, 변경 후 성공을 확인했다. 같은 URL 검증 함수의 기존 테스트 6개는 둘 다 통과했다. 이 이슈의 회귀 목록 130개 중 6개만 사용했다. 데이터셋 전체에서 회귀 목록이 비어 있는 11건은 회귀 통과로 처리하지 않는다.
- Terminal-Bench는 참조 풀이가 6개 검사를 통과했고, 자체 제작한 무동작 구현은 5개가 실패했다. 인터넷 설치용 래퍼를 제외하고 준비된 이미지에서 공개 테스트를 실행했다.
- 구현 대조군은 총 22건이다. Linux 컨테이너에서 네트워크를 끄고 실행했다. 원본의 전체 공식 리더보드와 동일한 런타임을 재현하지 않았다. 기존 [세 조건 순환 순서](../../evals/matrix.py)에 개발용 9건을 연결해 입력 해시가 같은지 확인했다. 반복 3회 기준 81개 행은 계획이며 실제 모델 실행은 없다.

## 승인 정책과 검증하지 못한 것

[별도 실행기](../../evals/policy_runner.py)는 Harbor 기본 Codex 어댑터를 거치지 않고 Codex 앱 서버와 통신한다. 명령줄 진입점은 설정과 등록만 조회한다. 실행 함수는 사용자가 판단할 요청마다 한 번만 승인할 수 있고 알 수 없는 요청에서는 중단한다. 사용자 승인 없이 신뢰 설정을 쓰지 않는다.

Codex CLI(명령줄 도구) 0.179.0의 독립 환경 3개에서 on-request, user, workspace-write를 읽었다. 기본 환경에서 비교 스킬은 0개, Superpowers는 15개, Superchaeyeons는 8개였다. Superchaeyeons 훅 12개가 모두 미신뢰라 실제 실행 시작 조건을 충족하지 않는다. 다른 두 환경도 정책 확인만 했고 인증이나 실사용을 보장하지 않는다. 모델 요청을 보내는 함수는 모의 서버로만 확인했다. 실제 작업 전에는 격리한 실행 환경의 훅 신뢰와 마운트, 승인 화면, 인증, 비용 상한을 확인해야 한다. 명령 실행 권한과 명세 변경에 대한 사용자 동의는 별개다.

SWE-bench의 나머지 499개 커밋과 빌드 환경, ClarifyCodeBench의 LiveCodeBench 테스트는 받지 않았다. SWE-Clar의 고객 답변 모델이나 심판을 실행하지 않았다. 공개 자료는 신규 과제의 근거이고, 하네스별 안전성·회고·토큰 절감은 기존 평가와 연결해 별도로 관찰해야 한다.

## 재현 방법

저장소 루트에서 새로운 작업 폴더를 사용한다. Docker, Git, Codex와 uv가 필요하다. 아래 `MATRIX`는 [이전 비교 준비](2026-12-22-harbor-calibration.md)에서 만든 homes와 probes가 있는 폴더다. 일반 전체 검사는 외부 다운로드나 Docker를 요구하지 않는다.

```sh
set -eu
WORK=$(mktemp -d)
uv venv --python 3.12 "$WORK/env"
uv pip install --python "$WORK/env/bin/python" pyyaml==6.0.5 duckdb==2.0.1 harbor==0.31.0
export PATH="$WORK/env/bin:$PATH"
evals/fetch_public.sh "$WORK/src"
python -B evals/public_data.py "$WORK/src" "$WORK/set"
docker build -t sc-public:controls -f evals/image/public.Dockerfile evals/image
python -B evals/public_controls.py "$WORK/src" "$WORK/results"
python -B evals/harbor_public.py "$WORK/src" "$WORK/set" "$WORK/tasks"
(cd "$WORK" && HARBOR_DISABLE_TELEMETRY=1 harbor run -p tasks -a oracle -n 3 --job-name controls)
python -B evals/harbor_public.py "$WORK/src" "$WORK/set" "$WORK/jobs/controls" --collect > "$WORK/harbor.json"
python -B evals/policy_runner.py "$MATRIX" > "$WORK/policy.json"
python -B evals/public_report.py "$WORK/set" "$WORK/results" "$WORK/report.json" --policy "$WORK/policy.json" --harbor "$WORK/harbor.json"
```
