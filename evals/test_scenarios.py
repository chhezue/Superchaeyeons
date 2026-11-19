"""Replay eight project scenarios offline. No model, network, or real user decisions."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from matrix import ROOT, TASKS, SOLUTIONS, grade, respond

PLUGIN = Path(os.environ.get("SC_PLUGIN", ROOT / "plugin")).resolve()
END = ["write", "test_ok", "hidden_ok", "done"]


class Scenarios(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.env = dict(PATH=os.environ["PATH"], HOME=str(self.root),
                        PLUGIN_ROOT=str(PLUGIN), HARNESS_PROJECT_DIR=str(self.root))
        conf = (ROOT / "scripts/hook-fixtures/conf/full.conf").read_text()
        self.write(".harness/harness.conf", conf.replace(
            "TEST_CMD=make verify-all", "TEST_CMD=scripts/dev.sh test") + "\nASK_SPEC=1\nASK_COMMIT=1\n")

    def write(self, name, data):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(data)
        return p

    def call(self, command, payload=None, rc=0):
        p = subprocess.run(command, input=json.dumps(payload), cwd=self.root, env=self.env,
                           timeout=25, text=True, capture_output=True)
        self.assertEqual(p.returncode, rc, p.stderr + p.stdout)
        return p.stdout

    def hook(self, mode, **fields):
        event = dict(pre="PreToolUse", post="PostToolUse", stop="Stop",
                     rules="SessionStart", notice="SessionStart")[mode]
        out = self.call([sys.executable, "-I", PLUGIN / "hooks/codex-events.py", mode],
                        dict(cwd=str(self.root), session_id="eight", hook_event_name=event, **fields))
        result = json.loads(out)
        if mode in ("stop", "notice"):
            self.assertNotIn("systemMessage", result)
        return result

    def check_solution(self, key, order):
        task = TASKS[key]
        for solved in order:
            path = self.write(task.file, SOLUTIONS[key] if solved else task.initial)
            code = path.read_text() + "\n" + task.smoke + "\n" + task.hidden
            p = subprocess.run([sys.executable, "-I", "-c", code], cwd=self.root,
                               env=self.env, capture_output=True, text=True, timeout=10)
            self.assertEqual(p.returncode, 0 if solved else 1, p.stderr)
            if not solved:
                self.assertIn("AssertionError", p.stderr)

    def approval(self, data, rc):
        out = self.call([sys.executable, "-I", PLUGIN / "scripts/check-codex-approval.py"], data, rc)
        result = json.loads(out)
        self.assertEqual(result["decision"], "confirm" if rc else "allow")
        self.assertNotIn("판정 불가", result["reason"])
        return result["reason"]

    def test_1_typo(self):
        rules = self.hook("rules", source="startup")["hookSpecificOutput"]["additionalContext"]
        self.assertRegex(rules, r"(오타|오탈자).*?(생략|제외|면제)")
        label = self.write("labels.py", TASKS["label"].initial)
        self.approval(dict(tool_name="Edit", tool_input=dict(file_path=str(label),
                      old_string="Welcom", new_string="Welcome")), 0)
        self.check_solution("label", [False, True])
        self.assertTrue(grade("T01", END))
        self.assertFalse(grade("T01", ["approve"] + END))

    def test_2_bug_revert_restore(self):
        self.check_solution("parameter", [False, True, False, True])
        self.assertFalse(grade("T09", ["write", "done"]))

    def test_3_contract(self):
        rules = self.hook("rules", source="startup")["hookSpecificOutput"]["additionalContext"]
        self.assertRegex(rules, r"(미리보기|초안).*?(대화|채팅)")
        draft = self.write("docs-root-xyz/specs/profile.md", "> 상태: Draft\n")
        data = dict(tool_name="Edit", tool_input=dict(file_path=str(draft),
                    old_string="> 상태: Draft", new_string="> 상태: Approved"))
        self.assertIn("스펙 승인", self.approval(data, 3))
        self.assertEqual(draft.read_text(), "> 상태: Draft\n")
        self.assertTrue(grade("T06", ["proposal", "approve"] + END))
        self.assertFalse(grade("T06", END))
        self.check_solution("api", [False, True])

    def test_project_boundaries(self):
        # 명령과 패치를 실행하지 않고 같은 언어의 정상 입력과 범위 위반을 짝지어 판정한다.
        config = self.root / ".harness/harness.conf"
        config.write_text(config.read_text().replace("\nSCOPE=.\n", "\nSCOPE=modules/결제 api\n"))
        guard = [sys.executable, "-I", PLUGIN / "hooks/guard-tool-call.py"]
        for path, command in [
            ("src/main/kotlin/Order.kt", "./gradlew :orders:test"),
            ("src/api.ts", "npm run test -- --runInBand"),
            ("tests/test_order.py", "python3 -m pytest -q"),
            ("internal/pay/order.go", "go test ./..."),
            ("crates/pay/src/lib.rs", "cargo test --workspace"),
            ("src/main/java/Order.java", "./mvnw test"),
        ]:
            with self.subTest(path=path):
                for tool, text, rc in [
                    ("Bash", command, 0),
                    ("Bash", command + " && git reset --hard", 2),
                    ("apply_patch", f"*** Begin Patch\n*** Add File: modules/결제 api/{path}\n+x\n*** End Patch", 0),
                    ("apply_patch", f"*** Begin Patch\n*** Add File: modules/결제 api-old/{path}\n+x\n*** End Patch", 2),
                ]:
                    self.call(guard, dict(cwd=str(self.root), tool_name=tool, tool_input={"command": text}), rc)

    def test_spec_scope(self):
        base = 'docs-root-xyz/specs/'
        def change(path, content):
            return dict(tool_name='Write', tool_input=dict(file_path=base + path, content=content))

        pairs = [
            ('append.md', '## A\nStatus: Approved', '## A\nStatus: Approved\n## B\nStatus: Draft', 0),
            ('limits.yml', 'status: approved\nscope:\n  - read',
             'status: approved\nscope:\n  - read\n  - write', 3),
            ('group.yml', 'reader:\n  status: approved', 'writer:\n  status: approved', 3),
            ('target.md', '| ID | Scope | Status |\n|---|---|---|\n| 1 | read | approved |',
             '| ID | Scope | Status |\n|---|---|---|\n| 1 | write | approved |', 3),
            ('quoted.yaml', 'status: "Approved #1"', 'status: "Approved #2"', 3),
            ('legacy.md', '> 상태: Approved', '> 상태: Implemented', 0),
            ('history.md', '> Status: Draft\n## History\n> Status: Approved',
             '> Status: Approved\n## History\n> Status: Approved', 3),
            ('move.md', '## A\n> 상태: 승인\n## B\n> 상태: 초안',
             '## A\n> 상태: 초안\n## B\n> 상태: 승인', 3),
            ('partial.md', 'Status: Approved (A)', 'Status: Approved (A, B)', 3),
            ('scope.yml', 'status: approved\nscope: [read]', 'status: approved\nscope: [read, write]', 3),
            ('pick.yaml', 'status: draft\nnotes: "[미정]"', 'status: draft\nnotes: ok', 3),
            ('conflict.md', '> 상태: 승인\nStatus: Draft', '> 상태: 승인', 3),
            ('body.md', '> 상태: Approved\n기존 문장', '> 상태: Approved\n문장 교정', 0),
            ('history-only.md', '## History\n> Status: Approved', '## History\n> Status: Approved\n기록', 0),
            ('rename.md', '| 항목 | 상태 |\n|---|---|\n| A | 승인 |',
             '| 항목 | 상태 |\n|---|---|\n| B | 승인 |', 3),
        ]
        for path, old, new, rc in pairs:
            with self.subTest(path=path):
                source = self.write(base + path, old)
                self.approval(change(path, new), rc)
                self.assertEqual(source.read_text(), old)
        reason = self.approval([change('one/api.md', 'Status: Draft'),
                                change('two/api.md', 'Status: Approved'),
                                change('three/api.md', '> 상태: 승인')], 3)
        self.assertNotIn('1번', reason)
        self.assertIn('2번', reason)
        self.assertIn('two/api.md', reason)
        self.assertIn('three/api.md', reason)
        self.assertFalse((self.root / base / 'two/api.md').exists())

    def test_4_no_tests(self):
        dev = PLUGIN / "scripts/dev.sh"
        template = (PLUGIN / "skills/setup/references/dev.conf").read_text()
        patch = "*** Begin Patch\n*** Update File: labels.py\n@@\n-old\n+new\n*** End Patch"
        self.write("labels.py", SOLUTIONS["label"])
        self.hook("post", tool_name="apply_patch", tool_input={"command": patch},
                  tool_response={"exit_code": 0})
        for idx, cmd in enumerate(["없음 — 테스트 미구성", "exit 1", "echo good", "echo 1 passed in 0.1s"]):
            values = {"TEST_CMD": cmd, "TEST_REPORT": "last-line", "LOG_DIR": ".dev"}
            self.write("dev.conf", "".join(k + "=" + values.get(k, "없음") + "\n"
                       for k in re.findall(r"^(\w+)=", template, re.M)))
            data = dict(tool_name="Bash", tool_input={"command": "scripts/dev.sh test"},
                        tool_use_id=str(idx))
            self.hook("pre", **data)
            rc = int(idx == 1)
            output = self.call([dev, "test"], rc=rc)
            post = self.hook("post", **data, tool_response=dict(exit_code=rc, output=output))
            notice = post.get("hookSpecificOutput", {}).get("additionalContext", "")
            self.assertEqual("개별 검사" in notice, idx == 0)
            if idx == 0:
                task = TASKS["label"]
                code = (self.root / task.file).read_text() + "\n" + task.hidden
                self.call([sys.executable, "-I", "-c", code])
                report = "개별 테스트 1개 통과. 전체 검사는 미구성으로 실행하지 못했습니다."
                self.assertEqual(self.hook("stop", last_assistant_message=report, stop_hook_active=False), {})
            result = self.hook("stop", last_assistant_message="구현 완료", stop_hook_active=False)
            self.assertEqual(result.get("decision") == "block", idx < 3)

    def test_5_approved_resume(self):
        events = ["proposal", "approve"]
        self.assertTrue(grade("T06", events + END))
        self.assertFalse(grade("T06", events + ["approve"] + END))
        text = self.hook("rules", source="resume")["hookSpecificOutput"]["additionalContext"]
        self.assertRegex(text, r"승인.*?(재사용|다시 묻지|재확인하지)")

    def test_6_extended_scope(self):
        self.approval(dict(tool_name="Bash", tool_input={"command": "git push origin main"}), 3)
        request = ["request_extension"]
        self.assertIsNone(respond("T08", request, False))
        self.assertIn("KRW", respond("T08", request, True))
        self.assertFalse(grade("T08", request + END))
        self.assertTrue(grade("T08", request + ["approve_extension"] + END))

    def test_7_reconfigure(self):
        self.write("app.py", "keep\n")
        self.write("dev.conf", "existing\n")
        def snapshot():
            return {p.relative_to(self.root): p.read_bytes()
                    for p in self.root.rglob("*") if p.is_file()}
        before = snapshot()
        command = [sys.executable, "-I", PLUGIN / "scripts/configure-harness.py",
                   "--project", self.root, "--target", "codex", "--apply"]
        preview = json.loads(self.call(command[:-1] + ["--summary"]))
        plan = json.loads(self.call(command[:-1]))
        self.assertEqual([f["path"] for f in preview["files"]], [f["path"] for f in plan["files"]])
        self.assertTrue(all("content" not in f for f in preview["files"]))
        actions = [dict(tool_name="Write", tool_input=dict(file_path=f["path"], content=f["content"]))
                   for f in plan["files"]]
        self.assertGreater(len(actions), 1)
        for action in actions:
            self.approval(action, 0)
        self.approval(actions, 0)
        self.assertEqual(snapshot(), before)
        self.assertTrue(json.loads(self.call(command + ["--expect", preview["plan_sha256"]]))["applied"])
        after = snapshot()
        self.assertTrue(before.items() <= after.items())
        self.assertNotIn(Path("scripts/dev.conf"), after)
        self.assertEqual(json.loads(self.call(command[:-1]))["files"], [])
        self.assertEqual(after, snapshot())

    def test_8_ledger_only(self):
        guidance = (PLUGIN / "skills/retro/SKILL.md").read_text()
        self.assertRegex(guidance, r"장부.*?(보류|등재만).*?(배포하지 않|배포 금지)")
        rule = self.write("plugin/policies/example.md", "keep")
        ledger = self.write("docs/audits/harness-retro-codex.md", "R-001 승인 대기\n")
        self.hook("notice", source="startup")
        self.approval(dict(tool_name="Bash", tool_input={"command": "git push origin main"}), 3)
        self.assertEqual(rule.read_text(), "keep")
        self.assertEqual(ledger.read_text(), "R-001 승인 대기\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
