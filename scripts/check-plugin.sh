#!/bin/bash
# Codex 플러그인 등록 검사
set -u
judge_codex() {
 python3 -I - "$1" <<'CODEX_PY'
import json, pathlib, re, sys

SKILLS = ("setup", "clarify", "propose", "test-first",
          "refactor", "fix-bug", "verify", "retro")
try:
    root = pathlib.Path(sys.argv[1]).resolve(strict=True)

    def local_path(value):
        if not isinstance(value, str) or not value.startswith("./"):
            raise ValueError("경로는 ./로 시작해야 합니다")
        path = (root / value).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError("플러그인 루트 밖 경로입니다")
        return path

    manifest_path = root / ".codex-plugin/plugin.json"
    if not manifest_path.resolve(strict=True).is_relative_to(root):
        raise ValueError("매니페스트가 루트 밖을 가리킵니다")
    manifest = json.loads(manifest_path.read_text())
    if manifest.get("name") != "superchaeyeons":
        raise ValueError("플러그인 이름이 다릅니다")
    skills = local_path(manifest["skills"])
    if skills != (root / "skills").resolve():
        raise ValueError("공통 skills 원본을 참조해야 합니다")
    for name in SKILLS:
        skill = (skills / name / "SKILL.md").resolve(strict=True)
        if not skill.is_file() or not skill.is_relative_to(root):
            raise ValueError("스킬 원본이 없거나 루트 밖입니다: " + name)

        header = skill.read_text().split("---", 2)
        if len(header) < 3 or not re.search(r"^name: +" + re.escape(name) + r" *$", header[1], re.M):
            raise ValueError("스킬 이름과 폴더가 다릅니다: " + name)
    if (root / "hooks/codex-events.py").is_file():
        for part in ("session-context", "execution-tracker", "completion-check"):
            module = local_path("./hooks/lib/" + part + ".py")
            if not module.is_file():
                raise ValueError("이벤트 모듈이 없습니다: " + part)
            compile(module.read_text(), str(module), "exec")

    paths = manifest["hooks"]
    paths = [paths] if isinstance(paths, str) else paths
    if not isinstance(paths, list) or not paths:
        raise ValueError("Codex 훅 파일 경로가 필요합니다")
    seen_files, seen_handlers, referenced = set(), set(), set()
    claude_hooks = (root / "hooks/hooks.json").resolve()
    for value in paths:
        path = local_path(value)
        if path == claude_hooks:
            raise ValueError("Claude 기본 훅을 Codex에 연결할 수 없습니다")
        if path in seen_files:
            raise ValueError("훅 파일 중복 등록입니다")
        seen_files.add(path)
        events = json.loads(path.read_text())["hooks"]
        if not isinstance(events, dict) or not events:
            raise ValueError("hooks는 이벤트 객체여야 합니다")
        for event, groups in events.items():
            if not isinstance(groups, list) or not groups:
                raise ValueError("이벤트 그룹은 배열이어야 합니다")
            for group in groups:
                matcher = group.get("matcher", "")
                handlers = group["hooks"]
                if not isinstance(matcher, str) or not isinstance(handlers, list) or not handlers:
                    raise ValueError("잘못된 매처 또는 핸들러입니다")
                for handler in handlers:
                    command = handler.get("command")
                    if handler.get("type") != "command" or not isinstance(command, str) or not command.strip():
                        raise ValueError("명령 핸들러가 필요합니다")
                    if "check-approval-required.sh" in command:
                        raise ValueError("Claude check-approval-required 훅을 Codex에 연결할 수 없습니다")
                    if "CLAUDE_PLUGIN_ROOT" in command:
                        raise ValueError("Codex 설치 경로를 사용해야 합니다")
                    for ref in re.findall(r"\$\{PLUGIN_ROOT\}/([^\s\"';]+)", command):
                        target = local_path("./" + ref)
                        if not target.is_file():
                            raise ValueError("훅 실행 파일이 없습니다")
                        referenced.add(target)
                    key = (event, matcher, command.strip())
                    if key in seen_handlers:
                        raise ValueError("같은 매처의 핸들러 중복 등록입니다")
                    seen_handlers.add(key)
    for hook in (root / "hooks").glob("*.py"):
        if hook.resolve() not in referenced:
            raise ValueError("Codex Python 훅이 등록돼 있지 않습니다: " + hook.name)
except Exception as error:
    # 파일·JSON 오류도 한 줄로 보고하고 실패한다. 입력 원문은 출력하지 않는다.
    reason = str(error).replace("\n", " ").replace("\r", " ")
    print("Codex 등록 오류: " + reason, file=sys.stderr)
    sys.exit(1)
print("Codex 등록 검사 통과 (정적 검사 · 실행/신뢰는 별도)")
CODEX_PY
}

case "${1:-}" in
--codex)
 [ "$#" -eq 2 ] || { echo "사용법: scripts/check-plugin.sh --codex <plugin-root>" >&2; exit 2; }
 judge_codex "$2"
 ;;
*) echo "사용법: scripts/check-plugin.sh --codex <plugin-root>" >&2; exit 2 ;;
esac
