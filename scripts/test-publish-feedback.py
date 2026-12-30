"""Exercise approval and retry boundaries against a temporary Git remote."""
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "plugin/scripts/publish-feedback.py"
spec = importlib.util.spec_from_file_location("publish_feedback", SCRIPT)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class PublishTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "proposal"
        self.remote = self.root / "remote.git"
        env = patch.dict(os.environ, GIT_CONFIG_GLOBAL=str(self.root / "gitconfig"),
                         GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="file",
                         GIT_AUTHOR_NAME="fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
                         GIT_COMMITTER_NAME="fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid")
        env.start()
        self.addCleanup(env.stop)
        release.git(self.root, "init", "-q", "-b", "release", str(self.source))
        (self.source / "plugin").mkdir()
        rule = self.source / "plugin/rule.md"
        rule.write_text("before\n")
        release.git(self.source, "add", ".")
        release.git(self.source, "commit", "-qm", "initial")
        release.git(self.root, "clone", "--quiet", "--bare", str(self.source), str(self.remote))
        self.base = release.git(self.remote, "rev-parse", "HEAD")
        rule.write_text("approved\n")
        release.git(self.source, "add", "plugin/rule.md")
        (self.source / "private-notes").write_text("never publish")
        self.patchfile = self.root / "proposal.diff"
        self.patchfile.write_bytes(subprocess.check_output(["git", "diff", "--cached", "--binary"], cwd=self.source))
        self.digest = hashlib.sha256(self.patchfile.read_bytes()).hexdigest()

    def test_verify_uses_repository_default_dev_conf(self):
        runner = self.source / "plugin/scripts/dev.sh"
        runner.parent.mkdir()
        observed = Path(f"{runner}.observed")
        runner.write_text(
            '#!/bin/sh\n{ pwd -P; printf "%s\\n" "$#" "$1" "${DEV_CONF+set}"; } > "$0.observed"\n'
        )
        runner.chmod(0o755)
        for value in (None, "/caller/dev.conf"):
            with self.subTest(value=value), patch.dict(os.environ):
                os.environ.pop("DEV_CONF", None)
                if value is not None:
                    os.environ["DEV_CONF"] = value
                release.verify(self.source)
                self.assertEqual(os.environ.get("DEV_CONF"), value)
                self.assertEqual(observed.read_text().splitlines(),
                                 [str(self.source.resolve()), "1", "test", ""])
                observed.unlink()

    def run_command(self, args, verify=None, refresh=None):
        with patch.object(sys, "argv", ["publisher", "--runtime", "codex", *args]), \
             patch.object(release, "UPSTREAM", str(self.remote)), \
             patch.object(release, "verify", side_effect=verify) as verifier, \
             patch.object(release, "refresh", side_effect=refresh) as updater:
            release.main()
        return verifier, updater

    def publish_args(self):
        return ["publish", "--base", self.base, "--patch", str(self.patchfile),
                "--sha256", self.digest, "--message", "Fix: approved change"]

    def test_release_and_retry_after_update_failure(self):
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.run_command(self.publish_args(), refresh=ValueError("unavailable"))
        commit = release.git(self.remote, "rev-parse", "HEAD")
        self.assertEqual(release.git(self.remote, "rev-parse", "HEAD^"), self.base)
        self.assertEqual(release.git(self.remote, "ls-tree", "--name-only", "-r", "HEAD"), "plugin/rule.md")
        self.assertEqual(release.git(self.remote, "show", "HEAD:plugin/rule.md"), "approved")
        verify, update = self.run_command(["sync", "--commit", commit])
        verify.assert_not_called()
        update.assert_called_once()
        self.assertEqual(release.git(self.remote, "rev-parse", "HEAD"), commit)

    def test_changed_patch_or_upstream_stops_before_publication(self):
        self.patchfile.write_bytes(self.patchfile.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.run_command(self.publish_args())
        self.digest = hashlib.sha256(self.patchfile.read_bytes()).hexdigest()
        self.base = "0" * 40
        with self.assertRaisesRegex(ValueError, "Upstream changed"):
            self.run_command(self.publish_args())
        self.assertEqual(release.git(self.remote, "rev-list", "--count", "HEAD"), "1")

    def test_failed_verify_or_modified_index_never_pushes(self):
        def change(repo):
            (repo / "plugin/rule.md").write_text("unapproved\n")
            release.git(repo, "add", ".")
        for verify, error in [(ValueError("test failure"), "test failure"), (change, "staged patch")]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.run_command(self.publish_args(), verify=verify)
            self.assertEqual(release.git(self.remote, "rev-parse", "HEAD"), self.base)

    def test_sync_rejects_unpublished_commit(self):
        release.git(self.source, "commit", "-qm", "unpublished")
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_command(["sync", "--commit", release.git(self.source, "rev-parse", "HEAD")])

    def test_main_release_requires_clean_verified_main_and_pushes_only_main(self):
        spec = importlib.util.spec_from_file_location("main_release", Path(__file__).with_name("release.py"))
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {spec.name: module}):
            spec.loader.exec_module(module)
        git = lambda *args: release.git(self.source, *args)
        remote = lambda ref: release.git(self.remote, "rev-parse", ref)
        release.git(self.remote, "branch", "main", self.base)
        git("remote", "add", "origin", str(self.remote))
        with patch.object(release, "UPSTREAM", str(self.remote)), patch.object(release, "verify") as verify:
            publish = lambda: module.publish_main(self.source, release)
            git("switch", "-c", "main")
            self.assertRaises(ValueError, publish)
            git("commit", "-m", "update rule")
            self.assertRaises(ValueError, publish)
            (self.source / "private-notes").unlink()
            rule = self.source / "plugin/rule.md"
            rule.write_text(rule.read_text() + "\nlocal edit\n")
            self.assertRaises(ValueError, publish)
            git("restore", "plugin/rule.md")
            git("switch", "release")
            self.assertRaises(ValueError, publish)
            git("switch", "main")
            verify.side_effect = RuntimeError("test failed")
            self.assertRaises(RuntimeError, publish)
            self.assertEqual(remote("main"), self.base)
            verify.side_effect = None
            self.assertEqual(publish(), git("rev-parse", "main"))
            self.assertEqual(remote("main"), git("rev-parse", "main"))
            self.assertEqual(remote("release"), self.base)


class ReleaseSyncTest(unittest.TestCase):
    def setUp(self):
        import json
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("DEV_CONF", None)
        self.source = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("release", Path(__file__).with_name("release.py"))
        self.release = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {spec.name: self.release}):
            spec.loader.exec_module(self.release)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home = root / "codex"
        self.home.mkdir()
        self.project, self.untrusted, self.unset = (root / name for name in ("my project", "untrusted", "unset"))
        entries = [(self.project, "trusted"), (self.untrusted, "untrusted"), (self.unset, "trusted")]
        (self.home / "config.toml").write_text("".join(
            f'[projects."{path}"]\ntrust_level = "{trust}"\n' for path, trust in entries))
        conf = Path(".harness/harness.conf")
        for project, _ in entries:
            (project / ".harness").mkdir(parents=True)
            if project != self.unset:
                (project / conf).write_bytes((self.source / conf).read_bytes())
        cmd = [sys.executable, str(self.source / "plugin/scripts/configure-harness.py"),
               "--project", str(self.project)]
        plan = json.loads(subprocess.check_output(cmd, text=True))
        subprocess.run(cmd + ["--apply", "--expect", plan["plan_sha256"]], check=True, capture_output=True)
        self.agent = next((self.project / ".codex/agents").glob("*.toml"))
        self.rules = self.project / ".codex/rules/harness.rules"
        (self.project / "scripts").mkdir(exist_ok=True)
        for name in ("AGENTS.md", "scripts/dev.conf", ".codex/agents/local-custom.toml"):
            (self.project / name).write_text("# local settings\n")
        body = "# previous version\n"
        stale = ("# Generated by superchaeyeons; edits require review.\n"
                 f"# content-sha256: {hashlib.sha256(body.encode()).hexdigest()}\n{body}")
        for other in (self.untrusted, self.unset):
            path = other / self.rules.relative_to(self.project)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(stale)
        self.expected = self.snapshot()
        for path in (self.agent, self.rules):
            self.assertNotEqual(path.read_text(), stale)
            path.write_text(stale)

    def snapshot(self):
        return {p: p.read_bytes() for p in self.home.parent.rglob("*") if p.is_file()}

    def test_preview_then_sync_only_trusted_configured_project_twice(self):
        before = self.snapshot()
        self.assertTrue(self.release.sync_projects(self.source, self.home, preview=True))
        self.assertEqual(self.snapshot(), before)
        for _ in range(2):
            self.assertTrue(self.release.sync_projects(self.source, self.home))
            self.assertEqual(self.snapshot(), self.expected)

    def test_preserves_user_edits_and_reports_conflict(self):
        for path in (self.agent, self.rules):
            with self.subTest(path=path):
                edited = path.read_text() + "# user edit\n"
                path.write_text(edited)
                self.assertFalse(self.release.sync_projects(self.source, self.home))
                self.assertEqual(path.read_text(), edited)
                path.write_bytes(self.expected[path])

    def test_missing_slot_and_symlink_leave_project_unchanged(self):
        conf = self.project / ".harness/harness.conf"
        original = conf.read_text()
        lines = original.splitlines(keepends=True)
        conf.write_text("".join(line for line in lines if line.partition("=")[0].strip() != "SCOPE"))
        self.assertNotEqual(conf.read_text(), original)
        before = self.snapshot()
        self.assertFalse(self.release.sync_projects(self.source, self.home))
        self.assertEqual(self.snapshot(), before)
        conf.unlink()
        conf.symlink_to(self.untrusted / ".harness/harness.conf")
        before = self.snapshot()
        self.assertTrue(self.release.sync_projects(self.source, self.home))
        self.assertTrue(conf.is_symlink())
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
