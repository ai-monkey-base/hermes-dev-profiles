#!/usr/bin/env python3
"""Check the operator-pinned project rules before a Hermes Kanban review."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath


TRUSTED_REF = "refs/worktree/hermes/review-base"
CONTEXT_NAMES = {".hermes.md", "hermes.md", "agents.override.md", "agents.md", "claude.md", ".cursorrules"}
PATHSPECS = [f":(glob,icase)**/{name}" for name in sorted(CONTEXT_NAMES)]
PATHSPECS.extend([":(glob,icase)**/.cursor", ":(glob,icase)**/.cursor/rules", ":(glob,icase)**/.cursor/rules/*.mdc"])


def is_rule(path):
    parts = PurePosixPath(os.fsdecode(path).lower()).parts
    return parts[-1] in CONTEXT_NAMES or (
        parts[-3:-1] == (".cursor", "rules") and parts[-1].endswith(".mdc")
    )


def check_rules(directory):
    deadline = time.monotonic() + 8

    def git(cwd, *args):
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise ValueError("The trusted rules check timed out.")
        return subprocess.run(
            ["git", "-C", cwd, *args], capture_output=True, check=True, timeout=seconds,
        ).stdout

    root = Path(os.fsdecode(git(directory, "rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve()
    try:
        base = git(root, "rev-parse", "--verify", TRUSTED_REF + "^{commit}").strip().decode("ascii")
    except subprocess.CalledProcessError as error:
        raise ValueError(f"The operator must pin the trusted commit in {TRUSTED_REF} for this worktree.") from error

    trusted = {}
    for record in git(root, "ls-tree", "-r", "-z", base).split(b"\0"):
        if not record:
            continue
        data, path = record.split(b"\t", 1)
        if is_rule(path):
            mode, kind, object_id = data.split()
            if kind != b"blob" or mode == b"120000":
                raise ValueError(f"Pin a regular context file for {os.fsdecode(path)}.")
            trusted[path] = object_id

    paths = set(git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", *PATHSPECS).split(b"\0"))
    paths.update(git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", *PATHSPECS).split(b"\0"))
    for path in sorted((set(trusted) | paths) - {b""}):
        file = root / os.fsdecode(path)
        if file.resolve() != file or file.is_symlink():
            raise ValueError(f"Context path is a symbolic link: {os.fsdecode(path)}.")
        if not is_rule(path):
            continue
        if not file.exists() and path not in trusted:
            continue
        if not file.is_file() or path not in trusted:
            raise ValueError(f"Context file differs from {base}: {os.fsdecode(path)}.")
        if git(root, "hash-object", "--no-filters", "--", os.fsdecode(path)).strip() != trusted[path]:
            raise ValueError(f"Context file differs from {base}: {os.fsdecode(path)}.")


def main():
    try:
        payload = json.load(sys.stdin)
        extra = payload["extra"]
        if not isinstance(extra, dict):
            raise ValueError("Invalid Hermes hook payload.")
        if extra.get("kanban_task_id"):
            check_rules(payload["cwd"])
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.SubprocessError) as error:
        # Always return a directive. Hermes treats a crashing pre_llm_call hook as non-blocking.
        print(json.dumps({"action": "block", "message": f"Проверка доверенных правил ревью остановлена. {error}"}))


if __name__ == "__main__":
    main()
