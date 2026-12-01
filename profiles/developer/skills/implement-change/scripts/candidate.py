#!/usr/bin/env python3
"""Describe the actual Git working files used by local review and tests."""

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path


def git(root, *args, data=None, env=None):
    return subprocess.run(
        ["git", "-C", root, *args], input=data, capture_output=True, check=True, env=env,
    ).stdout


def blob_id(algorithm, size, chunks):
    digest = hashlib.new(algorithm, f"blob {size}\0".encode("ascii"))
    for chunk in chunks:
        digest.update(chunk)
    return digest.hexdigest().encode("ascii")


def working_entry(root, path, mode, algorithm):
    # A tracked directory can be replaced by a symlink. Git represents the link, not files below it.
    parent = os.path.dirname(path)
    if os.path.realpath(parent) != parent:
        return None
    try:
        attributes = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    if stat.S_ISLNK(attributes.st_mode):
        contents = os.readlink(path)
        return b"120000", blob_id(algorithm, len(contents), (contents,))
    if stat.S_ISREG(attributes.st_mode):
        with open(path, "rb") as file:
            mode = b"100755" if attributes.st_mode & stat.S_IXUSR else b"100644"
            object_id = blob_id(algorithm, attributes.st_size, iter(lambda: file.read(65536), b""))
            after = os.fstat(file.fileno())
            if (attributes.st_ino, attributes.st_size, attributes.st_mtime_ns) != (
                after.st_ino, after.st_size, after.st_mtime_ns,
            ):
                raise ValueError(f"Working file changed during capture: {os.fsdecode(path)}")
            return mode, object_id
    if stat.S_ISDIR(attributes.st_mode) and mode == b"160000":
        if not os.path.exists(os.path.join(path, b".git")):
            raise ValueError(f"Initialize submodule {os.fsdecode(path)} before capturing it.")
        nested = capture(os.fsdecode(path))
        committed = git(path, "rev-parse", "HEAD^{tree}").strip().decode("ascii")
        if nested["tree"] != committed:
            raise ValueError(f"Capture or commit working changes in submodule {os.fsdecode(path)} separately.")
        return mode, nested["head"].encode("ascii")
    if stat.S_ISDIR(attributes.st_mode) and mode not in (None, b"160000"):
        return None  # The tracked file was replaced by a directory. Its files have their own entries.
    raise ValueError(f"Unsupported working entry in {root}: {os.fsdecode(path)}")


def capture(directory):
    root = os.path.realpath(os.fsdecode(git(directory, "rev-parse", "--show-toplevel").rstrip(b"\n")))
    head = git(root, "rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii")
    algorithm = git(root, "rev-parse", "--show-object-format").strip().decode("ascii")
    tracked = {}
    for record in git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if not record:
            continue
        info, path = record.split(b"\t", 1)
        mode, _, stage = info.split()
        if stage != b"0":
            raise ValueError(f"Resolve the index conflict in {os.fsdecode(path)} first.")
        tracked[path] = mode
    # A staged deletion can leave the old file on disk, even when it is now ignored.
    for record in git(root, "ls-tree", "-r", "-z", head).split(b"\0"):
        if record:
            info, path = record.split(b"\t", 1)
            tracked.setdefault(path, info.split()[0])

    paths = tracked.keys() | set(git(root, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"))
    entries = []
    for path in sorted(paths - {b""}):
        entry = working_entry(root, os.path.join(os.fsencode(root), path), tracked.get(path), algorithm)
        if entry is not None:
            mode, object_id = entry
            entries.append(mode + b" " + object_id + b"\t" + path + b"\0")

    with tempfile.TemporaryDirectory(prefix="hermes-candidate-") as temporary:
        objects = Path(temporary) / "objects"
        objects.mkdir()
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(temporary) / "index"), GIT_OBJECT_DIRECTORY=str(objects))
        # Index entries carry object IDs computed from raw bytes. Only the tree objects need to be written.
        git(root, "update-index", "-z", "--index-info", data=b"".join(entries), env=env)
        tree = git(root, "write-tree", "--missing-ok", env=env).strip().decode("ascii")
    return {"head": head, "tree": tree, "kind": "worktree-v1"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout")
    arguments = parser.parse_args()
    try:
        print(json.dumps(capture(arguments.checkout)))
    except subprocess.CalledProcessError as error:
        sys.exit(error.stderr.decode(errors="replace").strip() or str(error))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
