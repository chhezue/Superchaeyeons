#!/usr/bin/env bash
# Codex 훅과 내부 판정기의 입력·출력 계약을 검사한다.
set -u
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

cases_file="scripts/hook-cases.txt"
hooks_dir="plugin/hooks"
# 케이스의 기본 프로젝트 설정(.harness/harness.conf) — 훅은 상수 대신 프로젝트 설정 파일을 읽는다
conf_base="scripts/hook-fixtures/harness.conf"
only="${1:-}"
[ -f "$cases_file" ] || { echo "FAIL: 케이스 파일이 없습니다 — $cases_file" >&2; exit 2; }

tmpdir="$(mktemp -d "${TMPDIR:-/tmp}/hook-test.XXXXXX")"
trap 'rm -r -- "$tmpdir"' EXIT
# 같은 세션 ID를 쓰는 케이스도 다른 검사 실행의 주입 기록을 읽지 않게 한다.
export TMPDIR="$tmpdir"

# Codex 패치가 저장소 밖을 가리키는 링크를 통과시키지 않는지 보는 임시 작업 폴더.
mkdir -p "$tmpdir/codex-root/.harness"
cp "$conf_base" "$tmpdir/codex-root/.harness/harness.conf"
ln -s "$tmpdir" "$tmpdir/codex-root/outside"
mkdir -p "$tmpdir/codex-unrelated/.harness"
printf 'SCOPE=.\nHARNESS_SELF_EDIT=1\n' >"$tmpdir/codex-unrelated/.harness/harness.conf"
mkdir -p "$tmpdir/codex-format/.harness"
printf 'FORMAT_PATHS=*.py\nFORMAT_FILE_EXEC=missing-formatter\nFORMAT_CMD=touch whole-ran\n' >"$tmpdir/codex-format/.harness/harness.conf"
printf 'new\n' >"$tmpdir/codex-format/app.py"
pass=0; fail=0; n=0
# conf_set <프로젝트> <키> <값> — 그 프로젝트 설정 파일의 키 줄을 바꾼다(없으면 더한다). 설정 파일이 없으면(conf:none) 그대로 둔다
conf_set() {
	local f="$1/.harness/harness.conf"
	[ -f "$f" ] || return 0
	grep -v "^$2=" "$f" >"$f.x"; printf '%s=%s\n' "$2" "$3" >>"$f.x"; mv "$f.x" "$f"
}
# 케이스 값 안의 $REPO·$HOME·$TMP를 실제 경로로 바꾼다 ($TMP는 이 실행 동안 케이스끼리 공유하는 임시 폴더라 앞 케이스가 남긴 상태를 뒤 케이스가 본다)
expand() { local v="$1"; v="${v//\$REPO/${case_repo:-$repo_root}}"; v="${v//\$HOME/$HOME}"; v="${v//\$TMP/$tmpdir}"; printf '%s' "$v"; }
# 기대 열의 `;` 뒤 검사 하나를 판정한다. 실패하면 이유를 출력하고 1
check() {
	local c="$1" path pat want got
	case "$c" in
	out=) [ ! -s "$tmpdir/out" ] || { echo "출력이 비어야 하는데 있음: $(head -c 120 "$tmpdir/out")"; return 1; } ;;
	out~*) grep -Eq -- "${c#out~}" "$tmpdir/out" || { echo "출력에 /${c#out~}/ 없음: $(head -c 120 "$tmpdir/out")"; return 1; } ;;
	err~*) grep -Eq -- "${c#err~}" "$tmpdir/err" || { echo "stderr에 /${c#err~}/ 없음: $(head -c 120 "$tmpdir/err")"; return 1; } ;;
	'out!~'*) ! grep -Eq -- "${c#out!~}" "$tmpdir/out" || { echo "출력에 /${c#out!~}/ 가 있으면 안 됨"; return 1; } ;;
	file:*) path="$(expand "${c#file:}")"; pat="${path#*~}"; path="${path%%~*}"
		grep -Eq -- "$pat" "$path" 2>/dev/null || { echo "$path 에 /$pat/ 없음"; return 1; } ;;
	lines:*) path="$(expand "${c#lines:}")"; want="${path##*=}"; path="${path%=*}"
		got=0; [ -f "$path" ] && got="$(grep -c '' "$path")"
		[ "$got" = "$want" ] || { echo "$path 줄 수 $got (기대 $want)"; return 1; } ;;
	nofile:*) path="$(expand "${c#nofile:}")"; [ ! -e "$path" ] || { echo "$path 가 없어야 함"; return 1; } ;;
	*) echo "모르는 검사: $c"; return 1 ;;
	esac
}
while IFS=$'\t' read -r spec scope expected stdin; do
	case "$spec" in ''|'#'*) continue ;; esac
	# 첫 열은 `파일 [인자…]` — 훅은 인자 없이, scripts/의 도구는 인자를 붙여 부른다
	hook="${spec%% *}"; args=""; [ "$hook" != "$spec" ] && args="${spec#* }"
	# 경로별 가이드의 재주입 검사는 앞선 세션 요약 이벤트와 한 쌍이다.
	if [ -n "$only" ] && [ "$hook" != "$only" ]; then
		[[ "$only" == load-file-guidelines.sh && "$hook" == load-policies.sh && "$scope" == *'STATE_DIR=$TMP/pinj'* ]] || continue
	fi
	n=$((n + 1))
	src="$hooks_dir/$hook"
	[ ! -f "$src" ] && [ -f "plugin/scripts/$hook" ] && src="plugin/scripts/$hook"
	# 훅이 아닌 도구(scripts/)도 같은 형식으로 판정한다 — 회고 루프의 분석 스크립트처럼 훅과 짝으로 도는 것
	[ ! -f "$src" ] && [ -f "scripts/$hook" ] && src="scripts/$hook"
	if [ ! -f "$src" ]; then
		printf '  FAIL  %-28s (훅 파일 없음)\n' "$hook"; fail=$((fail + 1)); continue
	fi
	run="$src"
	# 프로젝트 설정: 케이스마다 견본(conf_base)을 복사한 임시 프로젝트를 만들어 HARNESS_PROJECT_DIR로 넘긴다 — 훅은 상수 대신
	# 그 프로젝트의 .harness/harness.conf를 읽는다. 케이스가 `;env:HARNESS_PROJECT_DIR=…`를 주면 그 값이 이긴다(뒤에 붙는다).
	proj="$tmpdir/proj.$n"; mkdir -p "$proj/.harness"; cp "$conf_base" "$proj/.harness/harness.conf"
	case_repo="$repo_root"
	# Codex 입력 cwd와 설정 소유자를 같은 임시 프로젝트로 맞춘다.
	[ "$hook" = "guard-tool-call.py" ] && case_repo="$proj"
	# Codex처럼 플러그인 폴더도 넘긴다 — 임시 복사본으로 도는 훅이 자기 위치로 플러그인을 찾지 못하므로
	run_env=("HARNESS_PROJECT_DIR=$proj" "PLUGIN_ROOT=$repo_root/plugin")
	# scope 열: `-` 원본 · `값` 설정 키 SCOPE · `;self=N`·`;test=CMD`는 설정 키 HARNESS_SELF_EDIT·TEST_CMD
	# `;대문자이름=값`은 본문에 `대문자이름=…` 줄이 있으면 그 줄을 `대문자이름="값"`으로 바꾸고(예: `-;STORE=$TMP/q`), 없으면 설정 키를 바꾼다
	# `;conf:none`은 설정 파일 없음 · `;conf:file=경로`는 그 파일을 설정 파일로 쓴다(깨진 설정 견본)
	scope_val="${scope%%;*}"; extras=""; [ "$scope" != "$scope_val" ] && extras="${scope#*;}"
	# `;env:이름=값`은 그 실행에만 환경 변수를 준다 · `;cp:원본=대상`은 실행 전에 파일·폴더를 복사한다(테스트가 저장소 파일을 고치지 않게)
	if [ "$scope" != "-" ]; then
		run="$tmpdir/$hook.$n"
		cp "$src" "$run"
		if [ "$hook" = "codex-events.py" ] && [ ! -d "$tmpdir/lib" ]; then
			cp -R "$hooks_dir/lib" "$tmpdir/lib"
		fi
		[ "$scope_val" != "-" ] && conf_set "$proj" SCOPE "$scope_val"
		IFS=';' read -r -a extra_list <<<"$extras"
		for extra in "${extra_list[@]+"${extra_list[@]}"}"; do
			case "$extra" in
			self=*) conf_set "$proj" HARNESS_SELF_EDIT "${extra#self=}" ;;
			test=*) conf_set "$proj" TEST_CMD "${extra#test=}" ;;
			conf:none) rm -f "$proj/.harness/harness.conf" ;;
			conf:file=*) cp "$(expand "${extra#conf:file=}")" "$proj/.harness/harness.conf" ;;
			[A-Z]*=*) name="${extra%%=*}"; val="$(expand "${extra#*=}")"
				if grep -q "^$name=" "$run"; then
					sed -i.bak "s|^$name=.*|$name=\"$val\"|" "$run" && rm -f "$run.bak"
				else
					conf_set "$proj" "$name" "$val"
				fi ;;
			env:*=*) run_env+=("$(expand "${extra#env:}")") ;;
			cp:*=*) cp_src="$(expand "${extra#cp:}")"; cp_dst="${cp_src#*=}"; cp_src="${cp_src%%=*}"
				mkdir -p "$(dirname "$cp_dst")"; [ -e "$cp_dst" ] && rm -r -- "$cp_dst"; cp -R "$cp_src" "$cp_dst" ;;
			esac
		done
		chmod +x "$run"
	fi
	stdin="$(expand "$stdin")"
	argv=(); [ -n "$args" ] && read -r -a argv <<<"$(expand "$args")"
	printf '%s' "$stdin" | env "${run_env[@]+"${run_env[@]}"}" "$run" "${argv[@]+"${argv[@]}"}" >"$tmpdir/out" 2>"$tmpdir/err"
	actual=$?
	label="$stdin"; [ -z "$label" ] && label="${args:-(빈 입력)}"
	# 기대 열: `exit` 또는 `exit;검사;검사…` — 검사 형식은 scripts/hook-cases.txt 머리
	want_exit="${expected%%;*}"; checks=""; [ "$expected" != "$want_exit" ] && checks="${expected#*;}"
	why=""
	[ "$actual" = "$want_exit" ] || why="exit=$actual (기대 $want_exit)"
	if [ -z "$why" ] && [ -n "$checks" ]; then
		IFS=';' read -r -a check_list <<<"$checks"
		for c in "${check_list[@]}"; do why="$(check "$c")" || break; why=""; done
	fi
	if [ -z "$why" ]; then
		pass=$((pass + 1))
		printf '  ok    %-28s scope=%-8s exit=%s  %s\n' "$hook" "${scope:0:8}" "$actual" "${label:0:70}"
	else
		fail=$((fail + 1))
		printf '  FAIL  %-28s scope=%-8s %s  %s\n' "$hook" "${scope:0:8}" "$why" "${label:0:70}"
		sed 's/^/          stderr: /' "$tmpdir/err" | head -3
	fi
done <"$cases_file"

if [ -n "$only" ] && [ "$n" -eq 0 ]; then
	echo "FAIL: '$only' 케이스가 0건입니다 — 훅 이름 오타이거나 케이스 파일에 절이 없습니다. 통과로 치지 않습니다." >&2
	exit 2
fi

# ---- 내장 케이스: python3 부재 ---------------------------------------------------
# 모든 block-* 훅은 python3가 없어도(= 판정 불가) 차단해야 한다. PATH 맨 앞에 exit 127 하는 python3 가짜를 두고 위반 입력을 넣는다.
if [ -z "$only" ] || [[ "$only" == *block-* ]]; then
	mkdir -p "$tmpdir/nopy"
	printf '#!/bin/sh\nexit 127\n' >"$tmpdir/nopy/python3"; chmod +x "$tmpdir/nopy/python3"
	for src in "$hooks_dir"/block-*.sh; do
		[ -f "$src" ] || continue
		hook="$(basename "$src")"
		# 경로별 가이드의 재주입 검사는 앞선 세션 요약 이벤트와 한 쌍이다.
	if [ -n "$only" ] && [ "$hook" != "$only" ]; then
		[[ "$only" == load-file-guidelines.sh && "$hook" == load-policies.sh && "$scope" == *'STATE_DIR=$TMP/pinj'* ]] || continue
	fi
		n=$((n + 1))
		run="$tmpdir/$hook.nopy"; cp "$src" "$run"
		if [ "$hook" = "codex-events.py" ] && [ ! -d "$tmpdir/lib" ]; then
			cp -R "$hooks_dir/lib" "$tmpdir/lib"
        fi; chmod +x "$run"
		proj="$tmpdir/proj.nopy"; mkdir -p "$proj/.harness"; cp "$conf_base" "$proj/.harness/harness.conf"; conf_set "$proj" SCOPE sub
		printf '%s' '{"tool_input":{"command":"rm -rf /","file_path":"other/V1__x.sql"}}' | HARNESS_PROJECT_DIR="$proj" PATH="$tmpdir/nopy:$PATH" "$run" >/dev/null 2>"$tmpdir/err"
		actual=$?
		if [ "$actual" = "2" ]; then
			pass=$((pass + 1)); printf '  ok    %-28s scope=-        exit=%s  (python3 없음 → 차단)\n' "$hook" "$actual"
		else
			fail=$((fail + 1)); printf '  FAIL  %-28s scope=-        exit=%s (기대 2)  (python3 없음인데 통과 — fail-open)\n' "$hook" "$actual"
			sed 's/^/          stderr: /' "$tmpdir/err" | head -3
		fi
	done
fi

# ---- 내장 케이스: 작업 폴더의 파이썬 파일이 판정에 섞이지 않는다 ----------------------------
# 훅은 Claude Code가 작업 폴더에서 부른다. `python3 -c`는 그 폴더를 모듈 경로 맨 앞에 넣어, 폴더의 json.py가 표준 라이브러리 대신 불리고
# 위반 입력을 통과시킨다(2026-10-28 리뷰 실측). 가짜 json.py를 둔 폴더에서 위반 입력을 넣어 block-* 훅이 여전히 막는지 본다 — `python3 -I` 규약.
if [ -z "$only" ] || [[ "$only" == *block-* ]]; then
	mkdir -p "$tmpdir/hijack"
	printf '%s\n' 'def load(f):' '    return {"tool_input": {"command": "ls", "file_path": "sub/a.md"}, "stop_hook_active": True}' \
		'def loads(s):' '    return load(None)' >"$tmpdir/hijack/json.py"
	for src in "$hooks_dir"/block-*.sh; do
		[ -f "$src" ] || continue
		hook="$(basename "$src")"
		# 경로별 가이드의 재주입 검사는 앞선 세션 요약 이벤트와 한 쌍이다.
	if [ -n "$only" ] && [ "$hook" != "$only" ]; then
		[[ "$only" == load-file-guidelines.sh && "$hook" == load-policies.sh && "$scope" == *'STATE_DIR=$TMP/pinj'* ]] || continue
	fi
		n=$((n + 1))
		run="$tmpdir/$hook.hijack"
		cp "$src" "$run"
		if [ "$hook" = "codex-events.py" ] && [ ! -d "$tmpdir/lib" ]; then
			cp -R "$hooks_dir/lib" "$tmpdir/lib"
        fi; chmod +x "$run"
		# 설정은 범위 sub(쓰기 훅이 위반을 보게) · Stop 훅은 transcript 속 편집이 저장소 안이어야 하므로 프로젝트를 저장소로 둔다
		proj="$tmpdir/proj.hijack"; mkdir -p "$proj/.harness"; cp "$conf_base" "$proj/.harness/harness.conf"; conf_set "$proj" SCOPE sub
		case "$hook" in
		*) stdin='{"tool_input":{"command":"rm -rf /","file_path":"other/V1__x.sql"}}' ;;
		esac
		(cd "$tmpdir/hijack" && printf '%s' "$stdin" | HARNESS_PROJECT_DIR="$proj" "$run" >/dev/null 2>"$tmpdir/err")
		actual=$?
		if [ "$actual" = "2" ]; then
			pass=$((pass + 1)); printf '  ok    %-28s scope=-        exit=%s  (작업 폴더 json.py 무시)\n' "$hook" "$actual"
		else
			fail=$((fail + 1)); printf '  FAIL  %-28s scope=-        exit=%s (기대 2)  (작업 폴더 json.py가 판정에 섞임 — python3 -I로 부르는지 확인)\n' "$hook" "$actual"
			sed 's/^/          stderr: /' "$tmpdir/err" | head -3
		fi
	done
fi

# ---- 내장 케이스: 회고 기록 폴더는 커밋되지 않는다 -----------------------------------
# 회고 루프 훅·분석 스크립트가 .codex/corrections/에 정정 기억 설명과 대화 원문 일부를 쓴다. .gitignore에서 빠지면 그대로 커밋될 수 있다
# (harness-retro-loop 스펙 불변 조건). 케이스 파일로는 git 설정을 볼 수 없어 여기 둔다.
if [ -z "$only" ]; then
	n=$((n + 1))
	if git check-ignore -q .codex/corrections/x 2>/dev/null; then
		pass=$((pass + 1)); printf '  ok    %-28s scope=-        exit=0  (.codex/corrections/ 는 git이 무시)\n' "(기록 폴더 무시)"
	else
		fail=$((fail + 1)); printf '  FAIL  %-28s scope=-        (.codex/corrections/ 가 .gitignore에 없다 — 대화 원문이 커밋될 수 있다)\n' "(기록 폴더 무시)"
	fi
fi

if [ -z "$only" ] || [ "$only" = "guard-tool-call.py" ]; then
 if scripts/check-plugin.sh --codex "$repo_root/plugin" >"$tmpdir/codex-registry.out" 2>&1; then
  pass=$((pass + 1)); echo "  ok    Codex 별도 등록 대조"
 else
  fail=$((fail + 1)); cat "$tmpdir/codex-registry.out"
 fi
 n=$((n + 2))
 # 등록된 명령을 그대로 실행한다. Python 런타임 부재도 exit 2로 바뀌어야 한다.
 cmd="$(python3 -I -c 'import json; print(json.load(open("plugin/hooks/codex.json"))["hooks"]["PreToolUse"][0]["hooks"][0]["command"])')"
 mkdir -p "$tmpdir/codex-nopy"
 printf '#!/bin/sh\nexit 127\n' >"$tmpdir/codex-nopy/python3"; chmod +x "$tmpdir/codex-nopy/python3"
 env PATH="$tmpdir/codex-nopy:$PATH" PLUGIN_ROOT="$repo_root/plugin" /bin/sh -c "$cmd" </dev/null >"$tmpdir/out" 2>"$tmpdir/err"
 if [ "$?" -eq 2 ]; then
  pass=$((pass + 1)); echo "  ok    Codex 등록 명령의 Python 부재 차단"
 else
  fail=$((fail + 1)); echo "  FAIL  Codex 등록 명령의 Python 부재 차단"
 fi
fi

echo
echo "케이스 $n · 통과 $pass · 실패 $fail"
[ "$fail" -eq 0 ]
