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


if __name__ == "__main__":
    unittest.main()
