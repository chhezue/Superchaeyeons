"""Codex 회고의 로컬 기록 선택과 격리된 구조화 출력 실행."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


def project_of(cwd):
    path = Path(cwd)
    if not path.is_absolute():
        raise ValueError("rollout에 절대 프로젝트 경로가 없습니다")
    path = path.resolve()
    return next((p for p in (path, *path.parents) if (p / ".git").exists()), path)


@contextmanager
def rollout_stream(path, *, header_only=False):
    if path.suffix != ".zst":
        with path.open(encoding="utf-8") as stream:
            yield stream
        return
    try:
        proc = subprocess.Popen(["zstd", "-dc", "--", str(path)], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    except FileNotFoundError:
        raise ValueError("압축된 Codex 기록을 읽으려면 zstd가 필요합니다") from None
    with proc, proc.stdout:
        try:
            yield proc.stdout
        finally:
            proc.stdout.close()
        if proc.wait() and not header_only:
            raise ValueError("Codex 압축 기록을 끝까지 읽지 못했습니다")


def user_text(text):
    text = text.strip()
    if not text or text.startswith(("# AGENTS.md instructions", "<environment_context>",
            "<codex_internal_context", "<hook_prompt", "<task-notification", "<subagent_notification",
            "<permissions instructions>", "<skill>")):
        return ""
    if text.startswith("<send_user_message_question_reply>"):
        encoded = text.removeprefix("<send_user_message_question_reply>").removesuffix("</send_user_message_question_reply>")
        return "\n".join(item["answer"] for item in json.loads(encoded)
                         if isinstance(item, dict) and isinstance(item.get("answer"), str))
    if text.startswith("# Response annotations:") and "<response-annotations>" in text:
        encoded, end, tail = text.partition("<response-annotations>")[2].partition("</response-annotations>")
        if not end:
            raise ValueError("Codex 주석 메시지가 완전하지 않습니다")
        comments = [item["annotation"] for item in json.loads(encoded)
                    if isinstance(item, dict) and isinstance(item.get("annotation"), str)]
        request = tail.strip().removeprefix("## My request:").strip()
        return "\n".join(comments + ([request] if request else []))
    return text


def native_messages(paths, sid, root):
    # 같은 턴에서 두 표현으로 저장된 발언은 한 번 센다. 다른 시각의 실제 재질문은 남긴다.
    records = {}
    for path in paths:
        turn = None
        occurrences = Counter()
        with rollout_stream(path) as stream:
            for line, raw in enumerate(stream, 1):
                if not raw.strip():
                    continue
                row = json.loads(raw)
                kind, payload = row["type"], row["payload"]
                if line == 1 and kind != "session_meta":
                    raise ValueError("Codex 기록의 세션 헤더가 달라졌습니다")
                if kind == "session_meta":
                    if payload.get("id") != sid or project_of(payload.get("cwd", "")) != root:
                        raise ValueError("rollout의 세션 ID 또는 프로젝트가 달라졌습니다")
                    continue
                if kind == "turn_context":
                    if payload.get("cwd") and project_of(payload["cwd"]) != root:
                        raise ValueError("rollout에 다른 프로젝트의 턴이 있습니다")
                    turn = payload.get("turn_id")
                    continue
                if kind == "event_msg" and payload.get("type") == "user_message":
                    body = payload.get("message")
                elif (kind == "response_item" and payload.get("type") == "message"
                      and payload.get("role") == "user"):
                    body = "\n".join(part["text"] for part in payload.get("content", [])
                                     if part.get("type") == "input_text" and isinstance(part.get("text"), str))
                else:
                    continue
                if not isinstance(body, str) or not (body := user_text(body)):
                    continue
                ts = row.get("timestamp")
                if not ts:
                    raise ValueError("Codex 사용자 발언의 시각이 없습니다")
                moment = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                # 두 파일에 복제된 동일 이벤트의 순서와 본문은 원래 줄 기준으로 안정적이다.
                key = (moment, body, kind)
                occurrences[key] += 1
                records.setdefault((*key, occurrences[key]), (turn, ts))
    grouped = {}
    for (moment, body, kind, _), (turn, ts) in records.items():
        pair = grouped.setdefault((turn or moment, body), {})
        pair.setdefault(kind, []).append((moment, ts, body))
    result = []
    for pair in grouped.values():
        events = sorted(pair.get("event_msg", []))
        responses = sorted(pair.get("response_item", []))
        result.extend(events if len(events) >= len(responses) else responses)
    return sorted(result, key=lambda item: item[0])


def selected_source(sid, root, transcripts):
    """원래 세션 ID를 해시하는 수집 훅과 하네스 설치 전의 네이티브 기록을 지원한다."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", sid):
        raise ValueError("Codex 세션 ID 형식이 잘못됐습니다")
    local = Path(transcripts)
    if re.fullmatch(r"[0-9a-f]{64}", sid) and (local / (sid + ".jsonl")).is_file():
        return local / (sid + ".jsonl"), False
    # 설치 전부터 이어진 세션도 전체 사용자 근거를 볼 수 있도록 네이티브 기록을 먼저 찾는다.
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
    matches = []
    native_id = re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", sid)
    for dirname in ("sessions", "archived_sessions") if native_id else ():
        directory = home / dirname
        if directory.is_symlink():
            raise ValueError("Codex 세션 폴더의 심볼릭 링크를 거절합니다")
        for path in directory.rglob("rollout-*" + sid + "*.jsonl*"):
            if not re.search(r"(?:-|_)" + re.escape(sid) + r"(?:_[^.]+)?\.jsonl(?:\.zst)?$", path.name):
                continue
            if path.resolve() != path or not path.is_file():
                raise ValueError("Codex rollout 경로가 유효하지 않습니다")
            with rollout_stream(path, header_only=True) as stream:
                first = json.loads(stream.readline())
            meta = first.get("payload", {})
            if first.get("type") != "session_meta" or meta.get("id") != sid:
                continue
            if project_of(meta.get("cwd", "")) != Path(root).resolve():
                raise ValueError("지정한 세션이 현재 프로젝트 소속이 아닙니다")
            matches.append(path)
    if matches:
        return tuple(sorted(matches)), True
    record = local / (hashlib.sha256(sid.encode()).hexdigest() + ".jsonl")
    if record.is_file():
        return record, False
    raise ValueError("현재 프로젝트에서 지정한 Codex 세션을 찾지 못했습니다")


def strict_schema(schema):
    """Codex 구조화 출력은 모든 객체 속성을 필수로 선언한다. 선택 텍스트는 빈 값으로 받는다."""
    node = dict(schema)
    if "enum" in node:
        node.setdefault("type", "string")
    if "properties" in node:
        node["additionalProperties"] = False
        node["required"] = list(node["properties"])
        node["properties"] = {k: strict_schema(v) for k, v in node["properties"].items()}
    if "items" in node:
        node["items"] = strict_schema(node["items"])
    return node


def matches_schema(value, schema):
    kind = schema["type"]
    if kind == "object":
        fields = schema["properties"]
        return isinstance(value, dict) and value.keys() == fields.keys() and all(
            matches_schema(value[k], v) for k, v in fields.items())
    if kind == "array":
        return isinstance(value, list) and all(matches_schema(v, schema["items"]) for v in value)
    if kind == "integer":
        return type(value) is int
    return isinstance(value, str) and ("enum" not in schema or value in schema["enum"])


def analyze(prompt, schema, model):
    schema = strict_schema(schema)
    with tempfile.TemporaryDirectory(prefix="codex-retro-") as directory:
        work = Path(directory)
        contract, result = work / "schema.json", work / "result.json"
        contract.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
        cmd = ["codex", "exec", "--ignore-user-config", "--ephemeral", "--disable", "hooks",
               "--disable", "plugins", "--disable", "apps", "--disable", "shell_tool",
               "--sandbox", "read-only", "--skip-git-repo-check", "--output-schema", str(contract),
               "--output-last-message", str(result)]
        if model:
            cmd.extend(["--model", model])
        # CLI 진단에는 입력 전문이 들어갈 수 있으므로 터미널이나 실행 기록에 복사하지 않는다.
        run = subprocess.run([*cmd, "-"], input=prompt, text=True, cwd=work,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
        if run.returncode:
            raise ValueError(f"codex exec 종료 코드 {run.returncode}. codex login status와 CLI 옵션을 확인하세요")
        output = json.loads(result.read_text(encoding="utf-8"))
        if not matches_schema(output, schema):
            raise ValueError("Codex 구조화 응답이 후보 스키마와 다릅니다")
        return output


def atomic_text(path, content):
    path = Path(path)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as fh:
        try:
            fh.write(content)
            fh.flush()
            os.replace(fh.name, path)
        finally:
            Path(fh.name).unlink(missing_ok=True)
