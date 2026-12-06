# 승인한 회고를 공통 플러그인에 배포하기

Codex와 Claude에서 공통 규칙·스킬을 수정할 때 에이전트가 실행한다. 원본 저장소 쓰기 권한과 현재 프로젝트의 활성 플러그인 설치가 필요하다. 프로젝트별 장부와 세션 근거는 해당 프로젝트에 보관한다.

1. 공식 원본 `https://github.com/chhezue/Superchaeyeons.git`의 기본 브랜치를 임시 폴더에 clone한다. 이 복사본에서 수정안을 만들고 관련 파일만 `git add -- <파일들>`로 지정한다.
2. 기준 커밋은 `git rev-parse HEAD`로 읽는다. 복사본 밖의 임시 파일에 `git diff --cached --binary --full-index --no-ext-diff HEAD` 출력을 저장하고 SHA-256을 구한다. 이 파일의 diff와 커밋 제목, 푸시 대상, 설치본 갱신 범위를 사용자에게 보여 준다. 사용자에게 명령 실행을 맡기지 않는다.
3. 사용자가 실제 반영을 승인하면 **원래 요청한 프로젝트 루트**에서 아래 명령을 실행한다. `runtime`은 현재 도구(`codex` 또는 `claude`), `publisher`는 세션에 주입된 플러그인 경로 아래의 `scripts/publish-feedback.py`다. 인자는 2단계에서 확인한 값을 쓴다.

```sh
python3 "$publisher" --runtime "$runtime" publish \
  --base "$base" --patch "$patch" --sha256 "$digest" --message "$title"
```

배포기는 공식 원본의 새 복사본에서 승인된 패치만 적용하고 `plugin/scripts/dev.sh test`를 실행한다. 전체 검사가 통과하면 커밋을 만들고 기본 브랜치에 일반 푸시한다. Codex에서는 마켓플레이스를 갱신하고 필요하면 플러그인을 다시 설치한다. Claude에서는 활성 설치 범위를 유지해 플러그인을 갱신한다. 배포 파일과 설치 파일이 일치하는지 확인한 뒤 커밋과 결과를 보고한다. 새 세션에서 변경된 규칙을 읽는다.

패치나 원격 기준이 달라지면 바뀐 diff를 다시 제시한다. 푸시 거부·권한 오류는 원인을 보고한다. 이미 푸시한 뒤 설치 단계만 실패하면 출력된 커밋으로 아래 명령을 재실행한다. 해당 커밋이 원격 기본 브랜치에 포함된 것을 확인한 뒤 최신 설치본을 검증한다.

```sh
python3 "$publisher" --runtime "$runtime" sync --commit "$published_commit"
```

프로젝트 장부는 원격 푸시와 설치 검증이 모두 끝난 뒤 반영으로 표시한다. 먼저 푸시만 성공했다면 커밋과 갱신 대기 상태를 기록한다. 사용자 캐시를 공유하는 프로젝트에는 같은 설치본이 적용된다. 다른 머신이나 독립 설치 환경은 해당 환경에서 동기화한다.
