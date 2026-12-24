#!/bin/bash
# Codex 세션 시작 시 누적량에 따라 회고를 제안한다. 분석은 사용자가 요청할 때만 한다.
STORE="${HARNESS_PROJECT_DIR:-$PWD}/.codex/corrections"
input=$(cat)
cur=""
if [[ $input =~ \"transcript_path\"[[:space:]]*:[[:space:]]*\"([^\"]*)\" ]]; then
	cur="${BASH_REMATCH[1]##*/}"
fi
# Codex에서는 네이티브 transcript 경로를 따라가지 않고 자체 정정 기록만 센다.
dir="$STORE/sessions"
state="$STORE/last-analysis"

sessions=0
for file in "$dir"/*.jsonl; do
	[ -f "$file" ] && [ ! -L "$file" ] && [ "${file##*/}" != "$cur" ] || continue
	[ ! -f "$state" ] || [ "$file" -nt "$state" ] || continue
	sessions=$((sessions + 1))
done
queued=0
[ -f "$STORE/queue.tsv" ] && queued="$(grep -c '' "$STORE/queue.tsv" 2>/dev/null)"
candidates=0
[ -f "$STORE/candidates.md" ] && candidates="$(grep -c '^### ' "$STORE/candidates.md" 2>/dev/null)"

[ "$sessions" = 0 ] && [ "$queued" = 0 ] && [ "$candidates" = 0 ] && exit 0

# 동시 시작에도 한 번만 제안한다. 분석 시각과 제안 당시 개수만 별도로 저장한다.
claim_notice() {
	python3 -I - "$STORE" "$sessions" "$cur" <<'PY'
import fcntl, os, stat, sys
from pathlib import Path

store, count = Path(sys.argv[1]), int(sys.argv[2])
state = store / 'last-analysis'
fd = os.open(store / 'last-suggestion', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
with os.fdopen(fd, 'r+b') as marker:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        sys.exit(1)
    fcntl.flock(fd, fcntl.LOCK_EX)
    stamp = state.stat().st_mtime_ns if state.is_file() else -1
    # 집계 중 정기 분석이 끝났으면 새 기준에 옛 개수를 기록하지 않는다.
    if stamp >= 0 and count != sum(1 for f in (store / 'sessions').glob('*.jsonl')
                                  if f.name != sys.argv[3] and not f.is_symlink()
                                  and f.is_file() and f.stat().st_mtime_ns > stamp):
        sys.exit(1)
    epoch = str(stamp).encode()
    previous, _, total = marker.read(100).partition(b' ')
    if previous == epoch and total.isdigit() and count < int(total) + 5:
        sys.exit(1)
    marker.seek(0)
    marker.write(epoch + b' ' + str(count).encode())
    marker.truncate()
PY
}

counts="세션 ${sessions}개 · 정정 기억 ${queued}건 · 검토할 후보 ${candidates}건"
if [ -f "$state" ]; then
	when="$(head -1 "$state" 2>/dev/null)"; when="${when%%T*}"; when="${when//[^0-9-]/}"
	line="[회고] 마지막 정기 분석(${when:-날짜 모름}) 뒤 $counts"
else
	line="[회고] 정기 분석 기록 없음 — $counts"
fi
if [ "$candidates" != 0 ]; then
	line="$line — retro 스킬로 검토"
	hint="검토할 후보가 있으니 사용자에게 retro 스킬을 제안한다."
elif [ "$sessions" -ge 5 ] && claim_notice; then
	line="$line — 지금 회고할까요? (HARNESS_RUNTIME=codex)"
	hint="사용자에게 회고를 제안하고, 사용자가 요청할 때만 retro 스킬로 분석한다."
else
	line="$line — retro에서 회고 요청 (HARNESS_RUNTIME=codex)"
	hint="사용자가 회고를 요청하면 retro 스킬로 분석한다."
fi
printf '{"systemMessage":"%s","hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"%s %s"}}\n' "$line" "$line" "$hint"
exit 0
