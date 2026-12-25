#!/bin/bash
# 공통 포맷 — 고친 파일이 설정 FORMAT_PATHS(glob)에 맞으면 설정 FORMAT_CMD({{포맷 명령}})를 프로젝트 폴더에서 돌린다.
# (harness-plugin-delivery 스펙 — git 훅은 버전마다 바뀌는 플러그인 경로를 따라갈 수 없어 지웠다).
# FORMAT_CMD가 비어 있거나 (없음)·빈칸이면 아무것도 하지 않는다. 첫 단어가 프로젝트에 없는 상대 경로인데 플러그인 폴더에 있으면
# 플러그인 쪽을 부른다(예: scripts/dev.sh fmt — 엔진은 플러그인에, 실제 포맷 명령은 프로젝트 dev.conf에 있다).
# 막지 않는다 — 어떤 입력에도 exit 0. 포맷이 실패하면 systemMessage로 알린다.
# Hook input: JSON with "tool_input.file_path"/"notebook_path" on stdin.

proj="${HARNESS_PROJECT_DIR:-$PWD}"
root="${PLUGIN_ROOT:-${0%/*}/..}"
conf="$proj/.harness/harness.conf"
if [ ! -e "$conf" ] && [ ! -L "$conf" ]; then conf="$proj/.claude/harness.conf"; fi
[ -f "$conf" ] || exit 0

cmd=""; paths=""; test_cmd=""; explicit=0
while IFS= read -r line || [ -n "$line" ]; do
	line="${line%$'\r'}"
	case "$line" in TEST_CMD=*) test_cmd="${line#TEST_CMD=}" ;; FORMAT_CMD=*) explicit=1; cmd="${line#FORMAT_CMD=}" ;; FORMAT_PATHS=*) paths="${line#FORMAT_PATHS=}" ;; esac
done <"$conf"
[ -n "$paths" ] || exit 0

# Codex의 파일별 실행도 기존 Bash 패턴과 같은 기준으로 대상을 고른다.
mode="${1:-}"
case "$mode" in
--matches-file|--matches-files|--format-files) shift ;;
*)
	input=""
	IFS= read -r -d '' input || :
	path=""
	[[ $input =~ \"(file_path|notebook_path)\"[[:space:]]*:[[:space:]]*\"([^\"]*)\" ]] && path="${BASH_REMATCH[2]}"
	set -- "$path" ;;
esac

# Bash 패턴의 의미를 유지하며 일치한 인자 번호만 돌려준다. 전체 포맷은 첫 일치에서 멈춘다.
matches() {
	local rel g c p='/**/' r='/'
	case "$1" in "$proj"/*) rel="${1#"$proj"/}" ;; /*|'') return 1 ;; *) rel="$1" ;; esac
	for g in $paths; do
		for c in "$g" "${g#"**/"}" "${g//"$p"/$r}"; do
			[[ $rel == $c ]] && return 0
		done
	done
	return 1
}
set -f
indices=""; index=0
for path in "$@"; do
	if matches "$path"; then
		indices="${indices}${indices:+,}$index"
		[ "$mode" = --matches-files ] || break
	fi
	index=$((index + 1))
done
set +f
case "$mode" in
--matches-files) printf '{"indices":[%s]}\n' "$indices"; exit 0 ;;
--matches-file) [ -z "$indices" ] || printf '%s\n' '{"matches":true}'; exit 0 ;;
esac
[ -n "$indices" ] || exit 0
if [[ $explicit == 0 && $test_cmd == 'scripts/dev.sh verify' ]]; then
	# 자동 포맷은 경로와 실행 설정이 모두 지정된 경우에만 허용한다.
	(cd "$proj" && "$root/scripts/dev.sh" slots) | grep -qx 'fmt=사용' || exit 0
	printf -v cmd '%q fmt' "$root/scripts/dev.sh"
fi
case "$cmd" in '' | '(없음)'* | '{'*'}') exit 0 ;; esac

first="${cmd%% *}"
if [[ $first != /* ]] && [ ! -e "$proj/$first" ] && [ -e "$root/$first" ]; then
	cmd="$root/$cmd"
fi
if ! out="$(cd "$proj" && sh -c "$cmd" 2>&1)"; then
	out="${out//\\/\\\\}"; out="${out//\"/\\\"}"; out="${out//$'\n'/ }"
	printf '{"systemMessage":"포맷 실패 — %s (%s)"}\n' "${cmd//\"/\\\"}" "${out:0:300}"
fi
exit 0
