#!/usr/bin/env python3
"""Publish one reviewed harness patch and refresh the invoking project's plugin."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

NAME = "superchaeyeons"
PLUGIN_ID = f"{NAME}@{NAME}"
UPSTREAM = "https://github.com/chhezue/Superchaeyeons.git"


def output(args, cwd):
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def git(repo, *args):
    return output(["git", *args], repo)


def full_sha(value):
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise argparse.ArgumentTypeError("expected a full Git commit ID")
    return value


def verify(repo):
    command = ["plugin/scripts/dev.sh", "test"]
    # The repository validator consumes Claude's JSON manifest report.
    if not shutil.which("claude") or "--json" not in output(["claude", "plugin", "validate", "--help"], repo):
        command = ["npm", "exec", "--yes", "--package=@anthropic-ai/claude-code@2.1.335", "--", *command]
    env = dict(os.environ, DEV_CONF=str(repo / "dev.conf"), CLAUDE_PROJECT_DIR=str(repo),
               CLAUDE_PLUGIN_ROOT=str(repo / "plugin"), PLUGIN_ROOT=str(repo / "plugin"))
    subprocess.run(command, cwd=repo, env=env, check=True)


def publish(repo, args, patch):
    if git(repo, "rev-parse", "HEAD") != args.base:
        raise ValueError("Upstream changed. Prepare the diff on its new tip and review it again.")
    subprocess.run(["git", "apply", "--index", "--binary", "-"], cwd=repo, input=patch, check=True)
    approved_tree = git(repo, "write-tree")
    if approved_tree == git(repo, "rev-parse", "HEAD^{tree}"):
        raise ValueError("No changes to publish.")
    verify(repo)
    subprocess.run(["git", "diff", "--quiet"], cwd=repo, check=True)
    if git(repo, "rev-parse", "HEAD") != args.base or git(repo, "write-tree") != approved_tree:
        raise ValueError("Verification changed the staged patch.")
    git(repo, "commit", "-m", args.message)
    if git(repo, "rev-parse", "HEAD^{tree}") != approved_tree:
        raise ValueError("Commit differs from the reviewed tree.")
    commit = git(repo, "rev-parse", "HEAD")
    branch = git(repo, "symbolic-ref", "HEAD")
    print(f"Commit {commit}. After a successful push, retry installation with sync --commit {commit}.", flush=True)
    subprocess.run(["git", "push", "origin", f"{commit}:{branch}"], cwd=repo, check=True)
    return commit


def installed_files(directory, paths=None):
    # Runtime-generated Python bytecode and Finder metadata are not plugin payload.
    files = {}
    for path in directory.rglob("*") if paths is None else paths:
        rel = path.relative_to(directory)
        if "__pycache__" in rel.parts or path.name == ".DS_Store":
            continue
        if path.is_symlink():
            files[rel] = ("link", os.readlink(path))
        elif path.is_file():
            files[rel] = (bool(path.stat().st_mode & 0o111), hashlib.sha256(path.read_bytes()).digest())
    return files


def codex_entry(project):
    data = json.loads(output(["codex", "plugin", "list", "--marketplace", NAME, "--json"], project))
    for entry in data["installed"]:
        if entry["pluginId"] == PLUGIN_ID and entry["installed"] and entry["enabled"]:
            source = entry.get("marketplaceSource", {})
            upstream_urls = {UPSTREAM, UPSTREAM.removesuffix(".git"), "git@github.com:chhezue/Superchaeyeons.git"}
            if source.get("sourceType") != "git" or source.get("source") not in upstream_urls:
                raise ValueError("This Codex marketplace does not use the official Git source.")
            return entry
    raise ValueError(f"Enable {PLUGIN_ID} in this project first.")


def refresh(project, runtime, expected):
    if runtime == "codex":
        codex_entry(project)
        subprocess.run(["codex", "plugin", "marketplace", "upgrade", NAME], cwd=project, check=True)
        entry = codex_entry(project)
        home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        cache = home / "plugins" / "cache" / NAME / NAME / entry["version"]
        if installed_files(cache) != expected:
            source = entry.get("source", {})
            if source.get("source") != "local" or installed_files(Path(source["path"])) != expected:
                raise ValueError("Marketplace snapshot differs from the published source. Check its pin and retry sync.")
            subprocess.run(["codex", "plugin", "add", PLUGIN_ID], cwd=project, check=True)
            cache = cache.parent / codex_entry(project)["version"]
    else:
        def entry():
            rows = json.loads(output(["claude", "plugin", "list", "--json"], project))
            matches = [r for r in rows if r["id"] == PLUGIN_ID and r["enabled"]
                       and (not r.get("projectPath") or Path(r["projectPath"]).resolve() == project)]
            if len(matches) != 1:
                raise ValueError("Could not identify one enabled Claude installation in this project.")
            return matches[0]
        scope = entry()["scope"]
        subprocess.run(["claude", "plugin", "marketplace", "update", NAME], cwd=project, check=True)
        subprocess.run(["claude", "plugin", "update", PLUGIN_ID, "--scope", scope], cwd=project, check=True)
        cache = Path(entry()["installPath"])
    if installed_files(cache) != expected:
        raise ValueError("Installed files differ from the published plugin. Check the marketplace source or pin.")
    print(f"Verified {runtime} installation: {cache}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, choices=["codex", "claude"])
    commands = parser.add_subparsers(dest="command", required=True)
    release = commands.add_parser("publish")
    release.add_argument("--base", type=full_sha, required=True)
    release.add_argument("--patch", type=Path, required=True)
    release.add_argument("--sha256", required=True)
    release.add_argument("--message", required=True)
    commands.add_parser("sync").add_argument("--commit", type=full_sha, required=True)
    args = parser.parse_args()
    patch = None
    if args.command == "publish":
        patch = args.patch.read_bytes()
        if hashlib.sha256(patch).hexdigest() != args.sha256:
            raise ValueError("Patch digest differs from the approval.")
    project = Path.cwd().resolve()
    # Inherited Git worktree/index overrides must not redirect writes to the caller.
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        os.environ.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="superchaeyeons-release-") as temp:
        repo = Path(temp) / "source"
        subprocess.run(["git", "clone", "--quiet", "--single-branch", UPSTREAM, str(repo)], check=True)
        if args.command == "publish":
            commit = publish(repo, args, patch)
        else:
            commit = args.commit
            subprocess.run(["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=repo, check=True)
        tip = git(repo, "rev-parse", "HEAD")
        print(f"Published {commit}; refreshing {args.runtime} for {project} at {tip}", flush=True)
        tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "plugin"], cwd=repo)
        paths = [repo / os.fsdecode(name) for name in tracked.split(b"\0") if name]
        refresh(project, args.runtime, installed_files(repo / "plugin", paths))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, KeyError) as error:
        sys.exit(f"Feedback release stopped: {error}")
