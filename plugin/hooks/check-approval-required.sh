#!/bin/bash
# Codex 사전 검사기에서 사용하는 내부 판정기다. ask는 사용자 확인이 필요하다는 뜻이다.
# check-codex-approval.py가 이를 종료 코드 3으로 바꾼다. 대화에서 명시적인 승인을 받는다.
#   커밋·원격 반영(ASK_COMMIT) — git commit · git push · gh pr create · gh pr merge. git commit은 확인 전에 검사한다:
#       메시지 첫 줄이 COMMIT_RE에 맞는가(Merge·Revert 제외) · 바뀐 마크다운의 문서 스타일(플러그인 check-doc-style.sh, 오류만) ·
#       COMMIT_CHECK 명령. 하나라도 실패하면 이유와 함께 막는다(deny). 이유에 스테이징된 파일 수·첫 줄·CONTRACT_PATHS에 맞는 파일
#   삭제(ASK_DELETE) — rm · git rm 대상, mv가 덮어쓰는 대상이 git이 추적하는 파일이면(폴더는 그 아래 추적 파일이 있으면)
#   의존성(ASK_DEPS) — DEPS_FILES glob에 맞는 파일 쓰기 · DEPS_ADD_CMD 접두사(| 구분)로 시작하는 명령 세그먼트
#   민감한 경로(ASK_SENSITIVE) — ASK_PATHS glob에 맞는 파일 쓰기
#   스펙 승인·[미정] 확정(ASK_SPEC) — 명세·결정 경로의 상태 전환과 승인 범위 변경, [미정] 감소
#   설정 파일 — 채워진(빈칸 없는) .harness/harness.conf를 고치면 항상 확인(이유에 바뀌는 키와 값). 없거나 빈칸이 남았으면(init 중) 생략한다
# 확인이 필요 없는 사례도 scripts/hook-cases.txt에서 검사한다.
# 설정이 없으면 엄격한 기본값(범주 전부 켬 · 목록 비움), 설정이 깨졌거나 입력을 해석하지 못하면(python3 없음 포함) 판정 불가로 ask.
# 한계: 명령 문자열만 본다. 같은 명령 안의 `git add`는 아직 반영되기 전이라 스테이징 파일 수는 지금 기준이다.
# Hook input: JSON with "tool_name", "tool_input" on stdin.

ask_raw() { printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"%s"}}\n' "$1"; exit 0; }
command -v python3 >/dev/null 2>&1 || ask_raw "판정 불가 — python3가 없어 하네스 승인 판정기이 명령을 해석하지 못했다"

input=$(cat)
proj="${HARNESS_PROJECT_DIR:-$(git rev-parse --show-toplevel 2>/dev/null || printf '%s' "$PWD")}"
root="${PLUGIN_ROOT:-${0%/*}/..}"

IFS= read -r -d '' JUDGE <<'PY'
import fnmatch, json, os, re, runpy, shlex, subprocess, sys, tempfile

PROJ, ROOT = os.environ["PROJ"], os.environ["PLUGIN"]

evidence = None
def out(decision, reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                             "permissionDecisionReason": reason, "fullTest": evidence}}, ensure_ascii=False))
    sys.exit(0)

# ---- 입력 ----
try:
    data = json.loads(sys.stdin.read())
    tool, ti = data["tool_name"], data["tool_input"]
    if not isinstance(ti, dict):
        raise ValueError
except Exception:
    out("ask", "판정 불가 — 훅 입력을 해석하지 못했다")

# ---- 설정 ----
CONF_PATH = os.path.join(PROJ, ".harness", "harness.conf")
if not os.path.lexists(CONF_PATH):
    CONF_PATH = os.path.join(PROJ, ".claude", "harness.conf")
BLANK = re.compile(r"^\{[^{}]*\}$")
conf, conf_found = {}, os.path.isfile(CONF_PATH)
if conf_found:
    for line in open(CONF_PATH, encoding="utf-8"):
        line = line.rstrip("\r\n")
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([A-Z][A-Z0-9_]*)=(.*)$", line)
        if not m:
            out("ask", f"판정 불가 — .harness/harness.conf에 키=값이 아닌 줄이 있다 ({line[:40]})")
        conf[m.group(1)] = m.group(2)
def flag(key):
    v = conf.get(key, "1")
    if v not in ("0", "1"):
        out("ask", f"판정 불가 — .harness/harness.conf의 {key} 값이 0/1이 아니다 ({v})")
    return v == "1"
def value(key):
    v = conf.get(key, "").strip()
    return "" if BLANK.match(v) or v.startswith("(없음)") else v
ASK = {k: flag(k) for k in ("ASK_COMMIT", "ASK_DELETE", "ASK_DEPS", "ASK_SENSITIVE", "ASK_SPEC")}

def rel(path):
    p = path if os.path.isabs(path) else os.path.join(PROJ, path)
    p = os.path.normpath(p)
    root = os.path.normpath(PROJ)
    return os.path.relpath(p, root) if p == root or p.startswith(root + os.sep) else None

def glob_match(path, globs):
    for g in globs.split():
        cands = {g, g[3:] if g.startswith("**/") else g, g.replace("/**/", "/")}
        for c in cands:
            if fnmatch.fnmatchcase(path, c) or (c.endswith("/**") and (path + "/").startswith(c[:-2])):
                return True
    return False

def git(*args):
    return subprocess.run(["git", "-C", PROJ, *args], capture_output=True, text=True)

def check_index(check, snapshot):
    # 작업 폴더와 인덱스가 다를 때만 별도 복사본에서 검사한다. 원본 파일은 건드리지 않는다.
    tree, same = snapshot(PROJ)
    if not tree:
        out("deny", "커밋 막힘 — 인덱스 판정 실패")
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ)
        env.pop("SC_CHECK_ID", None)
        cwd = PROJ
        if not same:
            cwd = os.path.join(tmp, "index")
            for key in git("rev-parse", "--local-env-vars").stdout.splitlines():
                env.pop(key, None)
            env.update(HARNESS_PROJECT_DIR=cwd, PROJ=cwd, PWD=cwd)
            obj = git("write-tree")
            try:
                obj.check_returncode()
                subprocess.run(["git", "clone", "--quiet", "--shared", "--no-checkout", PROJ, cwd],
                               env=env, capture_output=True, check=True)
                subprocess.run(["git", "read-tree", "--reset", "-u", obj.stdout.strip()],
                               env=env, cwd=cwd, capture_output=True, check=True)
            except subprocess.CalledProcessError:
                out("deny", "커밋 막힘 — 스테이징 사본 준비 실패")
            if snapshot(cwd, env) != (tree, True):
                out("deny", "커밋 막힘 — 스테이징 사본 준비 실패")
        cmd = plugin_cmd(check, cwd)
        r = subprocess.run(["sh", "-c", cmd], cwd=cwd, env=env, capture_output=True, text=True)
        if r.returncode:
            tail = " ".join((r.stdout + r.stderr).strip().splitlines()[-3:])[:300]
            out("deny", f"커밋 막힘 — 커밋 전 검사 `{check}` 실패(exit {r.returncode}): {tail}")
        if snapshot(PROJ) != (tree, same) or (not same and snapshot(cwd, env) != (tree, True)):
            out("deny", "커밋 막힘 — 검사 중 대상 변경, 다시 확인하세요")
        return tree if same else None, r.stdout, cmd

def git_paths(*args):
    r = subprocess.run(["git", "-C", PROJ, *args], capture_output=True)
    return [os.fsdecode(path) for path in r.stdout.split(b"\0") if path]

def tracked(path):
    r = git("ls-files", "--", path)
    return r.returncode == 0 and r.stdout.strip() != ""

def plugin_cmd(cmd, cwd):
    first = cmd.split()[0] if cmd.split() else ""
    if first and not os.path.isabs(first) and not os.path.exists(os.path.join(cwd, first)) \
            and os.path.exists(os.path.join(ROOT, first)):
        return shlex.quote(os.path.join(ROOT, first)) + cmd[len(first):]
    return cmd

# 상태를 승인 증거로 사용하지 않는다. 바뀐 필드 중 사람이 확인할 대상을 찾는다.
STATUS = {"상태", "status", "승인 상태", "approval status", "approval_status"}
SCOPE = {"범위", "승인 범위", "scope", "approved_scope", "approval_scope", "id"}
DRAFT = {"draft", "초안", "pending", "승인 대기", "검토 중", "in review", "rejected", "반려"}

def label(value):
    return value.strip().strip("*_\x60\x22\x27").strip().casefold()

def spec_fields(text, yaml_file):
    # [1단계: 예시 제외] 문서의 코드 블록과 주석, YAML 본문 문자열을 상태로 읽지 않는다.
    states, scopes = {}, []
    section = fence = ""
    comment = False
    scalar = column = None
    scalar_key = ""
    parents = []
    targets = []
    lines = (text or "").lstrip("\ufeff").splitlines()
    header = not yaml_file and lines and lines[0].strip() == "---"
    for index, raw in enumerate(lines):
        line = raw.strip()
        if header and index and line in ("---", "..."):
            header = False
            scalar = None
            section = ""
            continue
        if yaml_file or header:
            indent = len(raw) - len(raw.lstrip())
            if scalar is not None and (not line or indent > scalar):
                if scalar_key in SCOPE or scalar_key in STATUS:
                    scopes.append(line)
                continue
            scalar = None
            if not line or line.startswith("#"):
                continue
            while parents and parents[-1][0] >= indent:
                parents.pop()
            section = tuple(key for _, key in parents)
            if any(key in SCOPE for key in section):
                scopes.append(line)
            line = re.sub(r"^-\s+", "", line)
            key, sep, value = line.partition(":")
            if not sep:
                continue
            if not value.strip().startswith(("\x22", "\x27")):
                value = re.sub(r"\s+#.*$", "", value)
            if not value.strip():
                parents.append((indent, label(key)))
            if re.fullmatch(r"[>|][+\d-]*", value.strip()):
                scalar, scalar_key = indent, label(key)
        else:
            if fence:
                if line.startswith(fence) and not line.strip(fence[0]):
                    fence = ""
                continue
            if comment:
                if "-->" not in line:
                    continue
                line = line.partition("-->")[2].strip()
                comment = False
            line = re.sub(r"<!--.*?-->", "", line).strip()
            if "<!--" in line:
                line, comment = line.partition("<!--")[0].strip(), True
            marker = re.match(r"^(?:\x60{3,}|~{3,})", line)
            if marker:
                fence = marker[0]
                continue
            if line.startswith("#"):
                section = line
            # [2단계: 팀 양식] 두 칸짜리 속성 표와 항목별 상태 열을 구분한다.
            if "|" in line:
                cells = [label(c) for c in line.strip("|").split("|")]
                if len(cells) >= 2:
                    if all(re.fullmatch(r":?-+:?", c) for c in cells):
                        continue
                    following = lines[index + 1] if index + 1 < len(lines) else ""
                    if "|" in following and re.match(r"^\s*\|?\s*:?-+", following):
                        column = next((i for i, c in enumerate(cells) if c in STATUS), None)
                        targets = [i for i, c in enumerate(cells) if c in SCOPE]
                        continue
                    if column is not None:
                        if column < len(cells):
                            target = tuple(cells[i] for i in targets if i < len(cells)) or cells[0 if column else 1]
                            states.setdefault((section, target), []).append(cells[column])
                        continue
                    if cells[0] in STATUS | SCOPE:
                        line = cells[0] + ":" + cells[1]
            else:
                column = None
            line = re.sub(r"^(?:>\s*)?(?:[-*+]\s+)?", "", line)
            key, sep, value = line.partition(":")
            if not sep:
                continue
        if label(key) in STATUS:
            states.setdefault(section, []).append(label(value))
        elif label(key) in SCOPE:
            scopes.append(value.strip())
    return states, scopes


def needs_review(old, new, yaml_file):
    # [3단계: 승인 범위 대조] 과거의 승인 한 건으로 다른 항목의 전환을 가리지 않는다.
    before, old_scope = spec_fields(old, yaml_file)
    after, new_scope = spec_fields(new, yaml_file)
    for target, values in after.items():
        if before.get(target) == values and old_scope == new_scope:
            continue
        # 다른 절의 초안은 독립적이다. 불명확한 상태가 있으면 승인으로 추정하지 않는다.
        for value in values:
            if value not in DRAFT and not re.match(r"^(?:implemented|구현 완료)(?:\s|$)", value):
                return True
    return False

# ---- 파일 쓰기 도구 ----
if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
    raw = ti.get("file_path") or ti.get("notebook_path") or ""
    if not raw:
        out("ask", "판정 불가 — 쓰기 대상 경로가 없다")
    r = rel(raw)
    if r is None:
        sys.exit(0)
    full = os.path.join(PROJ, r)
    old = open(full, encoding="utf-8").read() if os.path.isfile(full) else None
    def new_content():
        if tool == "Write":
            return ti.get("content", "")
        if tool == "NotebookEdit":
            return None
        text = old or ""
        edits = ti.get("edits") if tool == "MultiEdit" else [ti]
        for e in edits or []:
            o, n = e.get("old_string", ""), e.get("new_string", "")
            text = text.replace(o, n) if e.get("replace_all") else text.replace(o, n, 1)
        return text
    # 설정 파일 — 채워진 뒤에는 항상 확인
    if r in (".harness/harness.conf", ".claude/harness.conf"):
        if old is None and conf_found:
            out("ask", "하네스 설정 이전을 확인하세요")
        if old is None or any(BLANK.match(v.strip()) for v in conf.values()):
            sys.exit(0)
        new = new_content() or ""
        parse = lambda t: dict(m.groups() for m in re.finditer(r"^([A-Z][A-Z0-9_]*)=(.*)$", t, re.M))
        a, b = parse(old), parse(new)
        changes = [f"`{k}`: {a.get(k, '(없음)')} → {b.get(k, '(지움)')}" for k in list(a) + [k for k in b if k not in a]
                   if a.get(k) != b.get(k)]
        out("ask", "설정 변경 — " + (" · ".join(changes) if changes else "키 값은 그대로(주석·형식만)"))
    reasons = []
    if ASK["ASK_DEPS"] and value("DEPS_FILES") and glob_match(r, value("DEPS_FILES")):
        reasons.append(f"의존성 — `{r}` 수정")
    if ASK["ASK_SENSITIVE"] and value("ASK_PATHS") and glob_match(r, value("ASK_PATHS")):
        reasons.append(f"민감한 경로 — `{r}` 쓰기")
    if ASK["ASK_SPEC"] and r.lower().endswith((".md", ".markdown", ".yaml", ".yml")):
        dirs = [rel(d) for d in (value("SPEC_DIR"), value("DECISIONS_DIR")) if d]
        if any(d and (d == "." or r.startswith(d + "/")) for d in dirs):
            new = new_content() or ""
            count = lambda t: (t or "").count("[미정]")
            name = os.path.basename(r)
            if needs_review(old, new, r.lower().endswith((".yml", ".yaml"))):
                reasons.append(f"스펙 승인 — `{name}` · [미정] {count(new)}개 · 경로 {r} (범위 확인)")
            elif old is not None and count(new) < count(old):
                reasons.append(f"[미정] 확정 — `{name}` · [미정] {count(old)}→{count(new)}개 · 경로 {r}")
    if reasons:
        out("ask", " / ".join(reasons))
    sys.exit(0)

if tool != "Bash":
    sys.exit(0)
cmd = ti.get("command")
if not isinstance(cmd, str):
    out("ask", "판정 불가 — 명령이 없다")

# ---- 명령 해석: heredoc 본문을 떼어 두고, 따옴표를 지키며 세그먼트로 나눈다 ----
heredocs, lines, i = [], cmd.split("\n"), 0
kept = []
while i < len(lines):
    line = lines[i]; kept.append(line); i += 1
    for m in re.finditer(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1", line):
        body = []
        while i < len(lines) and lines[i].strip() != m.group(2):
            body.append(lines[i]); i += 1
        i += 1
        heredocs.append("\n".join(body))
try:
    lex = shlex.shlex("\n".join(kept), posix=True, punctuation_chars=";&|()\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    toks = list(lex)
except ValueError:
    out("ask", "판정 불가 — 명령의 따옴표를 해석하지 못했다")
segs, cur = [], []
for t in toks:
    if t and set(t) <= set(";&|()\n"):
        if cur: segs.append(cur)
        cur = []
    else:
        cur.append(t)
if cur: segs.append(cur)

def strip_env(seg):
    while seg and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", seg[0]):
        seg = seg[1:]
    return seg

def git_sub(seg):
    k = 1
    while k < len(seg) and seg[k].startswith("-"):
        k += 2 if seg[k] in ("-C", "-c") else 1
    return (seg[k], seg[k + 1:]) if k < len(seg) else (None, [])

reasons, hd = [], 0
for seg in map(strip_env, segs):
    if not seg:
        continue
    words = seg
    head = os.path.basename(words[0])
    text = " ".join(words)
    if "<<" in text:
        hd_here = hd; hd += text.count("<<")
    else:
        hd_here = None
    if head == "git":
        sub, args = git_sub(words)
        if sub == "commit" and ASK["ASK_COMMIT"]:
            msg, known = None, True
            for k, a in enumerate(args):
                if a in ("-m", "--message") and k + 1 < len(args):
                    msg = args[k + 1]; break
                if a.startswith("--message="):
                    msg = a.split("=", 1)[1]; break
                if a.startswith("-m") and len(a) > 2:
                    msg = a[2:]; break
                if a in ("-F", "--file") and k + 1 < len(args):
                    src = args[k + 1]
                    if src == "-" and hd_here is not None and hd_here < len(heredocs):
                        msg = heredocs[hd_here]
                    elif src != "-" and os.path.isfile(os.path.join(PROJ, src)):
                        msg = open(os.path.join(PROJ, src), encoding="utf-8").read()
                    break
            first = (msg or "").split("\n", 1)[0].strip()
            if msg is None:
                known = False
            pattern = value("COMMIT_RE")
            if known and pattern and not first.startswith(("Merge ", "Revert ")):
                try:
                    ok = re.search(pattern, first) is not None
                except re.error:
                    out("ask", f"판정 불가 — COMMIT_RE를 정규식으로 해석하지 못했다 ({pattern})")
                if not ok:
                    out("deny", f"커밋 막힘 — 메시지 첫 줄이 COMMIT_RE({pattern})와 맞지 않는다: `{first}`. 형식을 고쳐 다시 커밋한다")
            # 커밋 도중 대상을 바꾸는 옵션은 현재 인덱스 검사로 보증할 수 없다.
            options = iter(args)
            for a in options:
                if a in ("-m", "--message", "-F", "--file", "--author", "--date", "-C", "-c",
                         "--reuse-message", "--reedit-message", "--trailer", "-t", "--template", "<<", "<<-"):
                    next(options, None)
                elif re.fullmatch(r"<<-?[A-Za-z_]\w*", a):
                    continue
                elif (not a.startswith("-") or a in ("--", "--all", "--include", "--only", "--patch", "--interactive")
                      or a.startswith("--pathspec-from-file") or re.match(r"^-[aqvsnopi]*[aopi]", a)):
                    out("deny", "커밋 막힘 — 대상 파일을 먼저 스테이징하고 일반 커밋으로 다시 검사하세요")
            # 스테이징된 마크다운 원문만 검사한다.
            style = os.path.join(ROOT, "scripts", "check-doc-style.sh")
            staged = git_paths("diff", "--cached", "--name-only", "-z")
            docs = any(f.lower().endswith(".md") for f in staged)
            if docs:
                r = subprocess.run([style, "--staged"], cwd=PROJ, capture_output=True, text=True)
                if r.returncode:
                    errs = [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("E ")][:3]
                    out("deny", "커밋 막힘 — 문서 스타일 오류: " + " / ".join(errs or ["check-doc-style.sh 실패"]))
            check = value("COMMIT_CHECK")
            note = [f"파일 {len(staged)}개", f"`{first}`" if known else "메시지 확인 못 함"]
            if docs:
                note.append("스테이징 문서 검사 통과")
            if check and not (docs and plugin_cmd(check, PROJ) == shlex.quote(style) + " --staged"):
                policy = runpy.run_path(os.path.join(ROOT, "scripts", "completion-policy.py"))
                tree, stdout, cmd = check_index(check, policy["commit_snapshot"])
                note.append("사전 검사 통과(COMMIT_CHECK)" + ("" if tree else " — 스테이징 사본"))
                if check == value("TEST_CMD") and re.fullmatch(r"[\w./:@%+,=-]+(?: [\w./:@%+,=-]+)*", check):
                    verify = check == "scripts/dev.sh verify"
                    summary = policy["full_test_summary"](stdout, verify)
                    if summary in ("empty", "normal"):
                        note.append("전체 테스트 미실행 또는 건수 미확인")
                    elif summary == "failed":
                        out("deny", "커밋 막힘 — 전체 테스트 실패 요약")
                    elif verify and (cmd == check or summary == "unverified"):
                        note.append("통합 검사 증거 미확인")
                    elif (tree and len(segs) == 1 and os.environ.get("SC_CHECK_ID")
                          and os.path.realpath(os.getcwd()) == os.path.realpath(PROJ)):
                        evidence = dict(id=os.environ["SC_CHECK_ID"], tree=tree, cwd=PROJ,
                                        command=check, summary=summary)
                        note.append("전체 테스트 " + summary)
            contract = [f for f in staged if value("CONTRACT_PATHS") and glob_match(f, value("CONTRACT_PATHS"))]
            if contract:
                note.append("API 계약 " + ", ".join(f"`{f}`" for f in contract))
            reasons.append("커밋 — " + " · ".join(note))
        elif sub == "push" and ASK["ASK_COMMIT"]:
            reasons.append("원격 반영 — " + text)
        elif sub == "rm" and ASK["ASK_DELETE"]:
            hit = [a for a in args if not a.startswith("-") and tracked(a)]
            if hit:
                reasons.append("삭제 — 추적 중인 " + ", ".join(f"`{h}`" for h in hit))
    elif head == "gh" and len(words) > 2 and words[1] == "pr" and words[2] in ("create", "merge") and ASK["ASK_COMMIT"]:
        reasons.append("원격 반영 — " + " ".join(words[:3]))
    elif head == "rm" and ASK["ASK_DELETE"]:
        targets = [a for a in words[1:] if a != "--" and not a.startswith("-")]
        hit = [t for t in targets if tracked(t)]
        if hit:
            reasons.append("삭제 — 추적 중인 " + ", ".join(f"`{h}`" for h in hit))
    elif head == "mv" and ASK["ASK_DELETE"]:
        args = [a for a in words[1:] if not a.startswith("-")]
        if len(args) >= 2:
            dest = args[-1]
            dests = [os.path.join(dest, os.path.basename(s)) for s in args[:-1]] if os.path.isdir(os.path.join(PROJ, dest)) else [dest]
            hit = [d for d in dests if os.path.isfile(os.path.join(PROJ, d)) and tracked(d)]
            if hit:
                reasons.append("삭제 — 추적 중인 " + ", ".join(f"`{h}`" for h in hit) + " 덮어쓰기")
    if ASK["ASK_DEPS"] and value("DEPS_ADD_CMD"):
        for prefix in (p.strip() for p in value("DEPS_ADD_CMD").split("|")):
            pw = prefix.split()
            if pw and words[:len(pw)] == pw:
                reasons.append("의존성 추가 — " + text)
                break
if reasons:
    out("ask", " / ".join(reasons))
PY

PROJ="$proj" PLUGIN="$root" python3 -I -c "$JUDGE" <<<"$input" || ask_raw "판정 불가 — 하네스 승인 판정기 내부 오류"
exit 0
