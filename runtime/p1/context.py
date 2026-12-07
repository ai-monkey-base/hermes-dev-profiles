"""Resolve a versioned ALFA execution map and read approved repository data."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

HERE = Path(__file__).resolve().parent
MAPS = HERE / "maps" if (HERE / "maps").is_dir() else HERE.parents[1] / "maps"
RULES = frozenset({"AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "HERMES.md", ".hermes.md"})


def relative(name):
    if not isinstance(name, str) or not name or "\\" in name:
        raise ValueError("A map path must be checkout-relative.")
    path = PurePosixPath(name)
    if path.is_absolute() or path.as_posix() != name or any(
        item in ("..", ".git") for item in path.parts
    ):
        raise ValueError("A map path leaves its checkout.")
    return path


def file_inside(root, name):
    path = root / relative(name)
    if not path.resolve().is_relative_to(root) or path.resolve() != path:
        raise ValueError(f"Untrusted link in map path: {name}")
    return path


def git(root, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        return subprocess.run(["git", "--no-replace-objects", "-C", root, *args], env=env,
                              check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=8).stdout.rstrip(b"\n")
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"Git observation failed: {args[0]}") from error


def exact_root(root):
    root = Path(root)
    if not root.is_absolute() or not root.is_dir() or root.resolve() != root:
        raise ValueError("Use the existing absolute path of the approved checkout.")
    if Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel"))) != root:
        raise ValueError("The operation requires the approved Git root.")
    return root


def resolve(checkout, map_id, scenario, environment):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", map_id):
        raise ValueError("Use a named ALFA map.")
    path = MAPS / (map_id + ".json")
    if not path.is_file():
        raise ValueError("The requested ALFA map is not installed.")
    source = path.read_bytes()
    mapping = json.loads(source)
    entry = mapping["scenarios"].get(scenario)
    if entry is None or entry["environment"] != environment:
        raise ValueError("The map does not authorize this scenario and environment.")
    root = Path(checkout)
    if not root.is_absolute() or not root.is_dir() or root.resolve() != root:
        raise ValueError("Use the existing absolute path of the approved checkout.")
    if not entry.get("aggregator"):
        exact_root(root)
    for rule in mapping["rules"]:
        if not file_inside(root, rule).is_file():
            raise ValueError(f"Missing rule file: {rule}")
    variants = [item for item in entry["variants"]
                if all(file_inside(root, name).is_file() for name in item["markers"])]
    if len(variants) != 1:
        raise ValueError("Could not select one verification variant from the installed modules.")
    variant = variants[0]
    if entry.get("aggregator"):
        roots = sorted({Path(os.fsdecode(git(file_inside(root, marker).parent, "rev-parse",
                                             "--show-toplevel")))
                        for marker in variant["markers"] if marker.startswith("ita-objects-classes/")})
        if any(not observed.is_relative_to(root) for observed in roots):
            raise ValueError("A BO input resolves to a Git root outside the approved aggregator.")
    else:
        roots = [root]
    return root, dict(entry, **variant), {
        "map_id": map_id, "map_version": mapping["version"], "map_sha256": hashlib.sha256(source).hexdigest(),
        "scenario": scenario, "environment": environment, "checkout": str(root),
        "revisions": {str(item): git(item, "rev-parse", "HEAD").decode("ascii") for item in roots},
    }


def read_resource(root, paths, policy):
    root = exact_root(root)
    approved = policy.get("read_paths", [])
    if not isinstance(paths, list) or not isinstance(approved, list):
        raise ValueError("Declare the approved repository input files.")
    if len(paths) > 24 or not all(isinstance(name, str) and name in approved for name in paths):
        raise ValueError("At least one requested input is outside the approved read resource.")
    commit = policy.get("rules_commit", "")
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise ValueError("Pin the trusted rules to a full commit ID.")
    if git(root, "rev-parse", "--verify", commit + "^{commit}").decode() != commit:
        raise ValueError("Trusted rule base must name the exact commit.")
    rule_paths = policy.get("rule_paths", [])
    if not isinstance(rule_paths, list):
        raise ValueError("Declare the trusted rule paths.")
    rev = git(root, "rev-parse", "HEAD").decode()
    data = {"checkout": str(root), "head": rev, "rules_commit": commit, "rules": {}, "files": {}}
    size = 0
    for name in sorted(set(rule_paths)):
        relative(name)
        entry = git(root, "ls-tree", "-z", commit, "--", ":(top,literal)" + name)
        if not entry.startswith((b"100644 blob ", b"100755 blob ")):
            raise ValueError(f"Trusted rule is unavailable: {name}")
        blob = entry.partition(b"\t")[0].split()[-1].decode("ascii")
        if int(git(root, "cat-file", "-s", blob)) > 64 * 1024:
            raise ValueError(f"Trusted rule exceeds 64 KiB: {name}")
        raw = git(root, "cat-file", "blob", blob)
        data["rules"][name] = raw.decode("utf-8")
        size += len(raw)
    for name in sorted(set(paths)):
        path = file_inside(root, name)
        if path.name.casefold() in {item.casefold() for item in RULES} or path.name.startswith(".env"):
            raise ValueError(f"Use trusted rules and approved data files: {name}")
        with path.open("rb") as stream:
            raw = stream.read(64 * 1024 + 1)
        if len(raw) > 64 * 1024:
            raise ValueError(f"Read resource exceeds 64 KiB: {name}")
        data["files"][name] = raw.decode("utf-8")
        size += len(raw)
    if size > 200 * 1024 or git(root, "rev-parse", "HEAD").decode() != rev:
        raise ValueError("The approved read resource changed revision or exceeded its size limit.")
    return data
