#!/bin/bash
# Codex 회고. digest는 로컬 추출만 수행하고 run은 요청받은 분석을 실행한다.
ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd -P)"
PLUGIN_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
umask 077
STORE="$ROOT/.codex/corrections"
TRANSCRIPTS="$STORE/sessions"
doc_root=docs
conf="$ROOT/.harness/harness.conf"
if [ ! -e "$conf" ] && [ ! -L "$conf" ]; then conf="$ROOT/.claude/harness.conf"; fi
if [ -f "$conf" ]; then
    v="$(sed -n 's/^DOC_ROOT=//p' "$conf" | tail -n 1 | tr -d '\r')"
    case "$v" in '' | '{'*'}' | '(없음)'*) ;; *) doc_root="${v%/}" ;; esac
fi
LEDGER="$ROOT/$doc_root/audits/harness-retro-codex.md"
export ROOT PLUGIN_ROOT STORE TRANSCRIPTS LEDGER
python3 - "$@" <<'PY'
import datetime, fcntl, hashlib, io, json, os, re, runpy, subprocess, sys, time, uuid
from pathlib import Path

ENV = os.environ
ROOT, STORE, TRANSCRIPTS, LEDGER = ENV["ROOT"], ENV["STORE"], ENV["TRANSCRIPTS"], ENV["LEDGER"]
PROMPT = os.path.join(ENV["PLUGIN_ROOT"], "skills/review-harness-feedback/references/analyze.md")
codex = runpy.run_path(os.path.join(ENV["PLUGIN_ROOT"], "scripts/codex-retro.py"))
CAP = 500  # 메시지마다 바이트 상한 — 긴 붙여넣기 하나가 입력을 다 먹지 않게 (스펙 실험: 상한이 없으면 세션 10개에 166KB)

# 조용히 빈 요약으로 넘어가지 않고 extract_failed로 알린다.
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
# 사람이 쓴 말이 아니라 명령·도구가 사용자 줄에 남긴 감싸개
WRAPPER = re.compile(r"^\s*<(command-name|command-message|command-args|local-command-stdout|local-command-stderr|"
                     r"local-command-caveat|bash-input|bash-stdout|bash-stderr|task-notification)>")
def local_date(ts):
    """대화 기록의 UTC 시각을 이 컴퓨터 날짜로. 장부 날짜가 이 컴퓨터 날짜라서다. 못 읽으면 빈 값"""
    try:
        return datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone().date().isoformat()
    except ValueError:
        return ""

def digest(path, sid=None, native=False):
    msgs, bad, lines = [], 0, 0
    sig = {"rejected": 0, "hook_blocked": 0, "stop_hook": 0, "interrupted": 0}

    def add(t, ts):
        if WRAPPER.match(t):
            return
        t = REMINDER.sub("", t).strip()
        if not t:
            return
        b = t.encode("utf-8")
        if len(b) > CAP:
            t = b[:CAP].decode("utf-8", "ignore") + " …"
        msgs.append({"n": len(msgs) + 1, "text": t, "date": local_date(ts)})

    if native:
        for _, timestamp, body in codex["native_messages"](path, sid, Path(ROOT).resolve()):
            add(body, timestamp)
        date = datetime.date.fromtimestamp(max(p.stat().st_mtime for p in path))
        return {"session": sid, "date": date.isoformat(), "message_count": len(msgs),
                "messages": msgs, "signals": sig, "unparsed_lines": 0, "extract_failed": not msgs}

    with open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            if not raw.strip():
                continue
            lines += 1
            try:
                d = json.loads(raw)
            except ValueError:
                bad += 1
                continue
            if not isinstance(d, dict):
                bad += 1
                continue
            if d.get("type") in ("harness_feedback", "harness_user_message") and isinstance(d.get("text"), str):
                add(d["text"], d.get("timestamp"))
            else:
                bad += 1
            continue
    sid = sid or Path(path).stem
    return {"session": sid, "date": datetime.date.fromtimestamp(os.path.getmtime(path)).isoformat(),
            "message_count": len(msgs), "messages": msgs, "signals": sig, "unparsed_lines": bad,
            "extract_failed": lines > 0 and not msgs}

# ---- 장부 --------------------------------------------------------------------------
def ledger_rows():
    """장부 표의 행을 {ID: {"상태": …, "효과": …}}로. 머리 줄의 열 이름으로 위치를 찾는다."""
    rows, cols = {}, None
    try:
        lines = open(LEDGER, encoding="utf-8").read().splitlines()
    except OSError:
        return rows
    for line in lines:
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0] == "ID":
            cols = {name: i for i, name in enumerate(cells)}
            continue
        if cols and re.fullmatch(r"R-\d+", cells[0] if cells else ""):
            get = lambda name: next((cells[i] for n, i in cols.items() if n.startswith(name) and i < len(cells)), "")
            rows[cells[0]] = {"상태": get("상태"), "효과": get("효과")}
    return rows

# ---- 후보 판정 ---------------------------------------------------------------------
KINDS = {"new": "새 행", "update": "값 변경", "revert": "되돌리기"}
EFFECTS = {"", "미확인", "도움됨", "해로움", "효과 없음", "판정 불가"}

def judge(c, digests, rows):
    """후보를 남길지 판정한다. 버리면 이유, 남기면 None."""
    if not isinstance(c, dict) or c.get("kind") not in KINDS:
        return "모르는 종류"
    kind, lid = c["kind"], (c.get("ledger_id") or "").strip()
    if lid and lid not in rows:
        return f"장부에 없는 행 {lid}"
    ev = c.get("evidence") or []
    for e in ev:
        d = digests.get(str((e or {}).get("session", "")))
        n = (e or {}).get("message")
        if d is None:
            return f"이번 분석에 없는 세션 {(e or {}).get('session')}"
        if not isinstance(n, int) or not 1 <= n <= d["message_count"]:
            return f"세션 {d['session']}에 없는 메시지 번호 {n}"
    ev = c["evidence"] = tidy(ev, kind, lid, digests, rows, c)
    if c.get("effect", "") not in EFFECTS:
        return f"모르는 효과 값 {c.get('effect')}"
    if kind == "new" and len(ev) < 2:
        return "근거가 2건보다 적음"
    if kind in ("update", "revert"):
        if not lid:
            return "장부 행 ID 없음"
        if not rows[lid]["상태"].startswith("반영"):
            return f"{lid}가 반영 상태가 아님"
    if kind == "update" and not ev:
        return "재발 근거 없음"
    if kind == "revert" and rows[lid]["효과"] not in ("효과 없음", "해로움"):
        return f"{lid}의 효과가 효과 없음·해로움으로 확정되지 않음"
    return None

def tidy(ev, kind, lid, digests, rows, c):
    """근거를 실제 횟수로 줄인다. 같은 글은 한 건으로 센다 — 이어 하기·복제로 같은 메시지가 두 세션에 들어간다.
    값 변경은 반영한 날 뒤의 메시지만 재발로 센다 — 반영한 날의 메시지는 조치를 만들게 한 지적일 수 있다."""
    text = lambda e: digests[e["session"]]["messages"][e["message"] - 1]
    m = re.search(r"반영\((\d{4}-\d{2}-\d{2})\)", rows[lid]["상태"]) if kind == "update" and lid else None
    kept, seen, dup, before = [], set(), 0, 0
    for e in ev:
        msg = text(e)
        if msg["text"] in seen:
            dup += 1
            continue
        seen.add(msg["text"])
        if m and msg.get("date") and msg["date"] <= m.group(1):
            before += 1
            continue
        kept.append(e)
    c["dropped"] = {"같은 글": dup, "반영 전": before}
    return kept

def render(c, digests):
    lid = (c.get("ledger_id") or "").strip()
    label = KINDS[c["kind"]] if c["kind"] == "new" else f"{lid} {KINDS[c['kind']]}"
    out = [f"### [{label}] {c.get('symptom', '').strip()}", ""]
    if c.get("action"):
        out.append(f"- 후보 조치: {c['action'].strip()}")
    if c.get("layer"):
        out.append(f"- 고칠 층: {c['layer']}")
    if c.get("token_cost"):
        out.append(f"- 토큰 비용: {c['token_cost'].strip()}")
    if c["kind"] == "new" and lid:
        out.append(f"- 관련 장부 행: {lid}")
    ev = c.get("evidence") or []
    if c["kind"] == "update":
        sessions = {e["session"] for e in ev}
        last = max(digests[e["session"]]["messages"][e["message"] - 1].get("date") or digests[e["session"]]["date"] for e in ev)
        out.append(f"- 재발: 이번 분석에서 세션 {len(sessions)}개 · 마지막 {last}")
    if c.get("effect"):
        out.append(f"- 효과 제안: {c['effect']}")
    dropped = ", ".join(f"{k} {n}건" for k, n in (c.get("dropped") or {}).items() if n)
    if dropped:
        out.append(f"- 뺀 근거: {dropped}")
    for e in ev:
        d = digests[e["session"]]
        message = d["messages"][e["message"] - 1]
        text = message["text"]
        date = message.get("date") or d["date"]
        quote = " ".join(text.splitlines())[:100]
        out.append(f"- 근거: `{e['session']}` #{e['message']} ({date}) — {quote}")
    for sid in dict.fromkeys(e["session"] for e in ev):
        out.append(f"- 근거 파일: `{digests[sid]['evidence_file']}`")
    return "\n".join(out) + "\n"

SCHEMA = {
    "type": "object", "required": ["candidates"],
    "properties": {"candidates": {"type": "array", "items": {
        "type": "object", "required": ["kind", "symptom", "evidence"],
        "properties": {
            "kind": {"enum": list(KINDS)},
            "symptom": {"type": "string"}, "action": {"type": "string"},
            "layer": {"enum": ["규칙", "스킬·에이전트", "훅", "문서"]},
            "token_cost": {"type": "string"}, "ledger_id": {"type": "string"},
            "effect": {"enum": sorted(EFFECTS)},
            "evidence": {"type": "array", "items": {
                "type": "object", "required": ["session", "message"],
                "properties": {"session": {"type": "string"}, "message": {"type": "integer"}}}},
        }}}},
}

def log_run(**f):
    cols = ["at", "kind", "model", "sessions", "input_bytes", "input_tokens", "output_tokens", "cost", "result",
            "kept", "dropped", "failed"]
    with open(os.path.join(STORE, "runs.tsv"), "a", encoding="utf-8") as fh:
        fh.write("\t".join(str(f.get(k, "")) for k in cols) + "\n")

def run(argv):
    model, picked = "", []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--current":
            if picked or "--session" in argv or argv.count("--current") != 1:
                print("--current와 다른 세션 선택을 함께 쓸 수 없습니다", file=sys.stderr); return 2
            current = ENV.get("CODEX_THREAD_ID")
            if not current:
                print("현재 세션 ID가 없습니다. --session ID를 사용하세요", file=sys.stderr); return 2
            picked.append(current)
            i += 1
            continue
        if a in ("--model", "--session") and i + 1 < len(argv):
            if a == "--model": model = argv[i + 1]
            else: picked.append(argv[i + 1])
            i += 2
        else:
            print(f"모르는 인자: {a}", file=sys.stderr); return 2
    if any(not re.fullmatch(r"[A-Za-z0-9_-]+", sid) for sid in picked):
        print("Codex 세션 ID 형식이 잘못됐습니다", file=sys.stderr); return 1
    kind = "지정" if picked else "정기"
    os.makedirs(os.path.join(STORE, "digests"), exist_ok=True)
    started = time.time()
    at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    state = os.path.join(STORE, "last-analysis")

    sources = {}
    if picked:
        for sid in dict.fromkeys(picked):
            path, native = codex["selected_source"](sid, ROOT, TRANSCRIPTS)
            sources[path] = (sid, native)
        files = list(sources)
    else:
        since = os.path.getmtime(state) if os.path.isfile(state) else None
        names = sorted(os.listdir(TRANSCRIPTS)) if os.path.isdir(TRANSCRIPTS) else []
        files = [os.path.join(TRANSCRIPTS, n) for n in names if n.endswith(".jsonl")
                 and os.path.isfile(os.path.join(TRANSCRIPTS, n))
                 and (since is None or os.path.getmtime(os.path.join(TRANSCRIPTS, n)) > since)]
    print(f"[{kind}] 세션 {len(files)}개")
    if not files:
        log_run(at=at, kind=kind, model=model, sessions=0, result="새 세션 없음")
        print("마지막 분석 뒤 새 세션이 없다 — 모델을 부르지 않는다")
        return 0

    digests = {}
    for f in files:
        d = digest(f, *sources.get(f, ()))
        digests[d["session"]] = d
    failed = [s for s, d in digests.items() if d["extract_failed"] or
              ((not d["message_count"] or d["unparsed_lines"]))]
    if failed:
        log_run(at=at, kind=kind, model=model, sessions=len(files), result="추출 실패", failed=len(failed))
        print("추출 실패 — 줄은 있는데 사용자 메시지를 하나도 뽑지 못했다(대화 기록 형식이 바뀌었을 수 있다): " + " ".join(failed))
        print("모델을 부르지 않고 마지막 분석 시각도 옮기지 않는다. 요약 추출(digest)을 고친 뒤 다시 돌린다")
        return 1

    queue_path = os.path.join(STORE, "queue.tsv")
    queue = []
    if not (picked) and os.path.isfile(queue_path):
        queue = Path(queue_path).read_text(encoding="utf-8").splitlines()
    if not Path(LEDGER).resolve().is_relative_to(Path(ROOT).resolve()):
        raise ValueError("Codex 장부 경로가 프로젝트 밖입니다")
    ledger = open(LEDGER, encoding="utf-8").read() if os.path.isfile(LEDGER) else ""
    # 메시지 날짜는 판정에만 쓰고 모델에는 넘기지 않는다 — 세션마다 메시지 수만큼 입력이 늘어난다
    payload = {"sessions": [dict(d, messages=[{"n": m["n"], "text": m["text"]} for m in d["messages"]]) for d in digests.values()],
               "correction_queue": [dict(zip(["date", "session", "file", "description", "count"], q.split("\t"))) for q in queue],
               "ledger": ledger}
    prompt = open(PROMPT, encoding="utf-8").read() + "\n\n## 입력\n\n```json\n" + json.dumps(payload, ensure_ascii=False, indent=1) + "\n```\n"
    size = len(prompt.encode("utf-8"))
    try:
        out = codex["analyze"](prompt, SCHEMA, model)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        log_run(at=at, kind=kind, model=model or "Codex", sessions=len(files), result="실패")
        print(f"분석 실패 — {error}", file=sys.stderr)
        return 1
    model = model or "Codex"
    common = dict(at=at, kind=kind, model=model, sessions=len(files), input_bytes=size)

    rows = ledger_rows()
    kept, dropped = [], []
    for c in out["candidates"]:
        for field in ("symptom", "action", "token_cost", "ledger_id"):
            c[field] = " ".join(c[field].split())
        why = judge(c, digests, rows)
        if why:
            why = " ".join(why.split())
        (dropped.append((c, why)) if why else kept.append(c))

    # 세션이 길어지거나 추출 방식이 바뀌어도 이미 검토 중인 근거를 보존한다.
    for d in digests.values():
        data = json.dumps(d, ensure_ascii=False, indent=1)
        fingerprint = hashlib.sha256(data.encode()).hexdigest()
        d["evidence_file"] = f"digests/{d['session']}-{fingerprint}.json"
        codex["atomic_text"](Path(STORE) / d["evidence_file"], data)
    codex["atomic_text"](Path(STORE) / "input.md", prompt)

    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    run_id = uuid.uuid4().hex
    target = os.path.join(STORE, "candidates.md")
    new_file = not os.path.isfile(target)
    writer = io.StringIO()
    with writer as fh:
        if not new_file:
            fh.write(Path(target).read_text(encoding="utf-8"))
        if new_file:
            fh.write("# 검토할 회고 후보\n\n`review-harness-feedback` 스킬이 `### ` 후보를 하나씩 검토한다. 검토를 마친 후보는 이 파일에서 지운다.\n")
        batch = f" · run {run_id}"
        fh.write(f"\n## {stamp}{batch} {kind} 분석 — {model} · 세션 {len(files)}개 · 후보 {len(kept)}건 · 버림 {len(dropped)}건\n\n")
        reflected = [rid for rid, r in rows.items() if r["상태"].startswith("반영")]
        if reflected:
            hits = {c.get("ledger_id") for c in kept if c["kind"] == "update"}
            fh.write("장부 점검(반영된 행의 이번 재발): " + " · ".join(f"{r} {'있음' if r in hits else '0'}" for r in reflected) + "\n\n")
        for c in kept:
            fh.write(render(c, digests) + "\n")
        for c, why in dropped:
            fh.write(f"- 버림: {str((c or {}).get('symptom', ''))[:80]} — {why}\n")

        codex["atomic_text"](target, fh.getvalue())

    if not picked:
        # 다음 실행과 알림 훅은 이 파일보다 늦게 바뀐 기록을 센다. 분석 시작 시각에 맞춰, 분석하는 동안 바뀐 기록은 다음에 다시 본다
        with open(state, "w", encoding="utf-8") as fh:
            fh.write(at + "\n")
        os.utime(state, (started, started))
        # 분석에 넣은 정정 대기열 줄만 지운다 — 그 사이 훅이 더한 줄은 남는다
        if queue and os.path.isfile(queue_path):
            seen = set(queue)
            rest = [q for q in open(queue_path, encoding="utf-8").read().splitlines() if q not in seen]
            with open(queue_path, "w", encoding="utf-8") as fh:
                fh.write("".join(q + "\n" for q in rest))

    log_run(result="성공", kept=len(kept), dropped=len(dropped), **common)
    print(f"검토할 실행 ID: {run_id}")
    print(f"후보 {len(kept)}건 · 버림 {len(dropped)}건 → {os.path.relpath(target, ROOT)}")
    for c, why in dropped:
        print(f"  버림: {str((c or {}).get('symptom', ''))[:60]} — {why}")
    return 0

def main(argv):
    at, boundary = os.path.abspath(STORE), os.path.abspath(ROOT)
    while at != boundary:
        if os.path.islink(at):
            print("Codex 회고 상태의 심볼릭 링크를 거절합니다", file=sys.stderr); return 1
        parent = os.path.dirname(at)
        if parent == at:
            print("Codex 회고 상태가 프로젝트 밖입니다", file=sys.stderr); return 1
        at = parent
    if os.path.isdir(STORE):
        for folder, dirs, files in os.walk(STORE, followlinks=False):
            if any(os.path.islink(os.path.join(folder, item)) for item in dirs + files):
                print("Codex 회고 기록의 심볼릭 링크를 거절합니다", file=sys.stderr); return 1
    if argv and argv[0] == "digest" and len(argv) == 2:
        path = os.path.realpath(argv[1])
        if os.path.commonpath([path, os.path.realpath(TRANSCRIPTS)]) != os.path.realpath(TRANSCRIPTS):
            print("Codex 자체 정정 기록 경로가 아닙니다", file=sys.stderr); return 1
    if argv and argv[0] == "digest":
        if len(argv) != 2 or not os.path.isfile(argv[1]):
            print("사용: analyze-corrections.sh digest <대화 기록.jsonl>", file=sys.stderr); return 2
        d = digest(argv[1])
        print(json.dumps(d, ensure_ascii=False))
        if d["extract_failed"]:
            print(f"추출 실패: {argv[1]}", file=sys.stderr)
            return 1
        return 0
    if argv and argv[0] == "run":
        argv = argv[1:]
    os.makedirs(STORE, mode=0o700, exist_ok=True)
    with open(os.path.join(STORE, "analysis.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            return run(argv)
        except (ValueError, OSError) as error:
            print(f"분석 실패 — {error}", file=sys.stderr); return 1

sys.exit(main(sys.argv[1:]))
PY
