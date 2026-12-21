#!/bin/bash
# 모델을 쓰지 않는 두 에이전트만 사용한다. 결과 폴더는 매번 새로 만든다.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
out=${1:?새 결과 폴더를 지정하세요}
source_dir=${2:?고정한 Superpowers 저장소 경로를 지정하세요}
python3 -B "$here/matrix.py" "$out" "$source_dir"
cd "$out"
export HARBOR_DISABLE_TELEMETRY=1
for agent in oracle nop; do
    harbor run -p tasks -a "$agent" -n 5 --job-name "$agent"
done
python3 -B "$here/collect.py" . > calibration.json
