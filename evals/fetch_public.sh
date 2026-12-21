#!/bin/bash
# 소스와 정답은 저장소 외부의 새 폴더에만 받는다.
set -eu
dest=${1:?비어 있는 새 경로를 지정하세요}
mkdir -m 700 "$dest"
cd "$dest"
fetch_commit() {
    git init -q "$1"
    git -C "$1" remote add origin "https://github.com/$2.git"
    if [ "$1" = tb ]; then
        git -C "$1" sparse-checkout set cancel-async-tasks
        git -C "$1" fetch --depth=1 --filter=blob:none origin "$3"
    else
        git -C "$1" fetch --depth=1 origin "$3"
    fi
    git -C "$1" checkout -q --detach FETCH_HEAD
}
fetch_commit clar Jialei-03/SWE-Clar b9223a6911d75c836ac90ca30604b096ee63fc0b
fetch_commit ccb fangz-cs/ClarifyCodeBench 5e2d5b5ce6259daa034cebb69f65e5e4c6dec3e9
fetch_commit tb harbor-framework/terminal-bench-2 2fd12b88aafdd04a52c298e3940bcb189f9766d6
fetch_commit requests psf/requests 39d0fdd9096f7dceccbc8f82e1eda7dd64717a8e
curl -fsSL https://huggingface.co/datasets/SWE-bench/SWE-bench_Verified/resolve/78f471bf655a3137b2e8a75af1501690ec009ec3/data/test-00000-of-00001.parquet -o verified.parquet
