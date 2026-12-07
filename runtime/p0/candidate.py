"""Read-only local candidate and trusted rules for the v1 Kanban contract."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import time

VERSION = 1


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def git(root, *args, timeout=5):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        return subprocess.run(
            ["git", "--no-replace-objects", "-C", root, *args], env=env,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=timeout,
        ).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"Git observation failed: {args[0]}.") from error


def workspace(path):
    directory = Path(path)
    if not directory.is_absolute() or not directory.is_dir() or directory.resolve() != directory:
        raise ValueError("The card requires an existing canonical absolute Git checkout.")
    top, gitdir = git(directory, "rev-parse", "--path-format=absolute",
                      "--show-toplevel", "--absolute-git-dir").splitlines()
    if Path(os.fsdecode(top)).resolve() != directory:
        raise ValueError("The card workspace must be the Git root.")
    return {"path": str(directory), "gitdir": str(Path(os.fsdecode(gitdir)).resolve(strict=True))}


def relative(value):
    if not isinstance(value, str) or not value or "\x00" in value or "\\" in value:
        raise ValueError("Use literal checkout-relative input paths.")
    path = PurePosixPath(value)
    if path.is_absolute() or path.as_posix() != value or any(
        item == ".." or item.lower() == ".git" for item in path.parts
    ):
        raise ValueError(f"Input leaves the checkout or is not canonical: {value!r}.")
    return value


def input_paths(values):
    if not isinstance(values, list) or not values:
        raise ValueError("Declare candidate_inputs with files or directories used by verification.")
    return sorted({relative(value) for value in values}, key=os.fsencode)


def in_scope(path, inputs):
    return any(item == "." or item == path or path.startswith(item + "/") for item in inputs)


def mapping(root, inputs):
    index = {}
    for entry in git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if not entry:
            continue
        attributes, raw_path = entry.split(b"\t", 1)
        path = os.fsdecode(raw_path)
        if not in_scope(path, inputs):
            continue
        mode, oid, stage = attributes.decode("ascii").split()
        if stage != "0":
            raise ValueError(f"Resolve the index conflict at {path}.")
        if mode == "160000":
            raise ValueError(f"Declare a separate checkout for the submodule {path}.")
        index[path] = [mode, oid]
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0")
    paths = set(index)
    paths.update(os.fsdecode(path) for path in untracked if path and in_scope(os.fsdecode(path), inputs))
    # Include explicitly named ignored files and absent paths. Directory scopes
    # expand through Git's listings and record the directory's own presence.
    paths.update(inputs)
    return index, sorted(paths, key=os.fsencode)


def review_file(root, files, value):
    error = "Use a single file covered by the review candidate."
    root = Path(root)
    try:
        filename = root / value
        name = relative(filename.relative_to(root).as_posix())
        target = filename.resolve(strict=True)
        resolved_name = relative(target.relative_to(root).as_posix())
    except (OSError, RuntimeError, TypeError, ValueError) as failure:
        raise ValueError(error) from failure
    if name not in files or files.get(resolved_name, [None])[0] != "regular":
        raise ValueError(error)
    deadline = time.monotonic() + 30
    for path in dict.fromkeys((name, resolved_name)):
        if file_entry(root, path, files, deadline, None)[2:] != files[path]:
            raise ValueError(f"{path} changed since the start of review. Obtain a fresh handoff.")
    return str(target)


def identity(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def file_entry(root, name, paths, deadline, index_entry):
    path = root / name
    if path.parent.resolve() != path.parent:
        raise ValueError(f"Input traverses a symbolic link: {name}.")
    try:
        before = path.lstat()
    except FileNotFoundError:
        return [name, index_entry, "absent"]
    if stat.S_ISDIR(before.st_mode):
        entry = ["directory"]
    elif stat.S_ISLNK(before.st_mode):
        target = path.resolve(strict=True)
        if not target.is_file() or not target.is_relative_to(root) or str(target.relative_to(root)) not in paths:
            raise ValueError(f"Declare the regular in-checkout target of symbolic link {name}.")
        entry = ["symlink", hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()]
    elif stat.S_ISREG(before.st_mode):
        content = hashlib.sha256()
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if identity(os.fstat(stream.fileno())) != identity(before):
                raise ValueError(f"Input changed during observation: {name}.")
            while chunk := stream.read(1024 * 1024):
                if time.monotonic() > deadline:
                    raise ValueError("Candidate observation timed out.")
                content.update(chunk)
        entry = ["regular", bool(before.st_mode & stat.S_IXUSR), content.hexdigest()]
    else:
        raise ValueError(f"Unsupported candidate input type: {name}.")
    if identity(before) != identity(path.lstat()):
        raise ValueError(f"Input changed during observation: {name}.")
    return [name, index_entry, *entry]


def snapshot(root, inputs, deadline, for_review=False):
    if time.monotonic() > deadline:
        raise ValueError("Candidate observation timed out.")
    ref = workspace(root)
    head = git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    index, names = mapping(root, inputs)
    paths = set(names)
    files = [file_entry(Path(root), name, paths, deadline, index.get(name)) for name in names]
    data = {"contract_version": VERSION, "workspace_ref": ref, "head": head, "inputs": inputs,
            "candidate_id": digest([VERSION, ref, head, inputs, files])}
    if for_review:
        data["review_files"] = {entry[0]: entry[2:] for entry in files if entry[2] in {"regular", "symlink"}}
    return data


def observe(root, inputs, *, for_review=False):
    inputs = input_paths(inputs)
    deadline = time.monotonic() + 30
    first = snapshot(root, inputs, deadline, for_review)
    if snapshot(root, inputs, deadline, for_review) != first:
        raise ValueError("Candidate changed during observation. Capture it again.")
    return first


def rules(root, config):
    policy = config.get("dev_profiles_p0", {}).get("review_bases", {}).get(root)
    if not isinstance(policy, dict):
        raise ValueError("Configure the trusted review base for the exact checkout.")
    commit = policy.get("commit", "")
    if not isinstance(commit, str) or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", commit):
        raise ValueError("Pin the trusted review base to a complete Git commit ID.")
    if git(root, "rev-parse", "--verify", commit + "^{commit}").decode().strip() != commit:
        raise ValueError("The trusted review base is not a commit.")
    names = policy.get("rules")
    if not isinstance(names, list):
        raise ValueError("Declare the rule paths in the trusted review base.")
    contents = []
    for name in sorted({relative(value) for value in names}, key=os.fsencode):
        records = git(root, "ls-tree", "-z", commit, "--", ":(top,literal)" + name)
        attrs, _, entry_name = records.rstrip(b"\0").partition(b"\t")
        if entry_name != os.fsencode(name) or not attrs.startswith((b"100644 blob ", b"100755 blob ")):
            raise ValueError(f"Trusted rule is unavailable or is not a regular file: {name}.")
        data = git(root, "cat-file", "blob", attrs.split()[-1].decode("ascii"))
        if len(data) > 64 * 1024:
            raise ValueError(f"Trusted rule exceeds 64 KiB: {name}.")
        path = Path(root) / name
        if path.resolve() != path or not path.is_file() or path.read_bytes() != data:
            raise ValueError(f"Working rules differ from the trusted baseline: {name}.")
        contents.append((name, data.decode("utf-8")))
    return {"commit": commit, "paths": [name for name, _ in contents]}, contents
