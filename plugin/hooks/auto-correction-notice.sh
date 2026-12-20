#!/bin/bash
# Codex 세션 시작 시 대기 중인 항목 수만 알린다. 분석은 사용자가 요청할 때만 한다.
STORE="${HARNESS_PROJECT_DIR:-$PWD}/.codex/corrections"
input=$(cat)
dir=""; cur=""
if [[ $input =~ \"transcript_path\"[[:space:]]*:[[:space:]]*\"([^\"]*)\" ]]; then
	dir="${BASH_REMATCH[1]%/*}"; cur="${BASH_REMATCH[1]##*/}"
fi
# Codex에서는 네이티브 transcript 경로를 따라가지 않고 자체 정정 기록만 센다.
dir="$STORE/sessions"
state="$STORE/last-analysis"

sessions=0
if [ -n "$dir" ] && [ -d "$dir" ]; then
	if [ -f "$state" ]; then
		list="$(find "$dir" -maxdepth 1 -type f -name '*.jsonl' ! -name "$cur" -newer "$state" 2>/dev/null)"
	else
		list="$(find "$dir" -maxdepth 1 -type f -name '*.jsonl' ! -name "$cur" 2>/dev/null)"
	fi
	[ -n "$list" ] && sessions="$(printf '%s\n' "$list" | grep -c '')"
fi
queued=0
[ -f "$STORE/queue.tsv" ] && queued="$(grep -c '' "$STORE/queue.tsv" 2>/dev/null)"
candidates=0
[ -f "$STORE/candidates.md" ] && candidates="$(grep -c '^### ' "$STORE/candidates.md" 2>/dev/null)"

[ "$sessions" = 0 ] && [ "$queued" = 0 ] && [ "$candidates" = 0 ] && exit 0

counts="세션 ${sessions}개 · 정정 기억 ${queued}건 · 검토할 후보 ${candidates}건"
if [ -f "$state" ]; then
	when="$(head -1 "$state" 2>/dev/null)"; when="${when%%T*}"; when="${when//[^0-9-]/}"
	line="[회고] 마지막 회고 분석(${when:-날짜 모름}) 뒤 $counts"
else
	line="[회고] 회고 분석을 한 번도 돌리지 않았다 — $counts"
fi
if [ "$candidates" != 0 ]; then
	line="$line — review-harness-feedback 스킬로 검토"
	hint="검토할 후보가 있으니 사용자에게 review-harness-feedback 스킬을 제안한다."
else
    line="$line — review-harness-feedback에서 회고 요청 (HARNESS_RUNTIME=codex)"
    hint="사용자가 회고를 요청하면 review-harness-feedback으로 분석한다."
fi
printf '{"systemMessage":"%s","hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"%s %s"}}\n' "$line" "$line" "$hint"
exit 0
