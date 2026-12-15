"""Capture review evidence and verify local Kanban candidates."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import time


COMMIT = re.compile(r"[a-f0-9]{40}|[a-f0-9]{64}")


def git(root, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        return subprocess.check_output(
            ["git", "--no-replace-objects", "--literal-pathspecs", "-C", root, *args],
            env=env, stderr=subprocess.DEVNULL, timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"Git observation failed: {args[0]}.") from error


def reviewed_paths(values):
    if not values:
        raise ValueError("Specify the reviewed files relative to the checkout.")
    for value in values:
        path = PurePosixPath(value)
        if not path.parts or path.is_absolute() or path.as_posix() != value or any(
            part == ".." or part.casefold() == ".git" for part in path.parts
        ) or "\0" in value:
            raise ValueError(f"Invalid reviewed file: {value!r}.")
    return sorted(set(values), key=os.fsencode)


def identity(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def observe_file(root, name, scope, algorithm, deadline):
    path = root / name
    if path.parent.resolve() != path.parent:
        raise ValueError(f"Reviewed file traverses a symbolic link: {name}.")
    try:
        before = path.lstat()
    except FileNotFoundError:
        return ["absent"], None

    blob = hashlib.new(algorithm)
    content = hashlib.sha256()
    link_target = None
    if stat.S_ISLNK(before.st_mode):
        target = path.resolve(strict=True)
        if not target.is_file() or not target.is_relative_to(root) or target.relative_to(root).as_posix() not in scope:
            raise ValueError(f"Include the regular in-checkout target of symbolic link {name} in the reviewed files.")
        link_target = target.relative_to(root).as_posix()
        data = os.fsencode(os.readlink(path))
        blob.update(f"blob {len(data)}\0".encode())
        blob.update(data)
        content.update(data)
        mode = "120000"
    elif stat.S_ISREG(before.st_mode):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if identity(os.fstat(stream.fileno())) != identity(before):
                raise ValueError(f"Reviewed file changed during observation: {name}.")
            blob.update(f"blob {before.st_size}\0".encode())
            while chunk := stream.read(1024 * 1024):
                if time.monotonic() > deadline:
                    raise ValueError("Review evidence observation timed out.")
                blob.update(chunk)
                content.update(chunk)
        mode = "100755" if before.st_mode & stat.S_IXUSR else "100644"
    else:
        raise ValueError(f"Use a reviewed file, not a directory or special file: {name}.")
    if identity(path.lstat()) != identity(before):
        raise ValueError(f"Reviewed file changed during observation: {name}.")
    entry = [mode, content.hexdigest()]
    if link_target is not None:
        entry.append(link_target)
    return entry, [mode, blob.hexdigest()]


def head_entries(root, head, names):
    entries = {}
    for record in git(root, "ls-tree", "-r", "-z", head, "--", *names).split(b"\0"):
        if record:
            attrs, path = record.split(b"\t", 1)
            mode, kind, oid = attrs.decode("ascii").split()
            if kind == "blob":
                entries[os.fsdecode(path)] = [mode, oid]
    return entries


def capture(checkout, paths):
    names = reviewed_paths(paths)
    if not Path(checkout).is_absolute():
        raise ValueError("Use an absolute Git checkout path.")
    root = Path(checkout).resolve(strict=True)
    top = os.fsdecode(git(root, "rev-parse", "--show-toplevel").rstrip(b"\n"))
    if root != Path(top).resolve():
        raise ValueError("Use the Git checkout root.")
    head = git(root, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
    if not COMMIT.fullmatch(head):
        raise ValueError("Cannot confirm Git HEAD.")
    scope = set(names)
    deadline = time.monotonic() + 30
    algorithm = "sha1" if len(head) == 40 else "sha256"
    files, blobs = {}, {}
    for name in names:
        entry, blob = observe_file(root, name, scope, algorithm, deadline)
        files[name] = entry
        if blob is not None:
            blobs[name] = blob
    proof = {"workspace": str(root), "head": head, "files": files}
    if not git(root, "status", "--porcelain=v1", "-z", "--untracked-files=normal", "--ignore-submodules=none"):
        if head_entries(root, head, names) == blobs:
            proof["commit_sha"] = head
    if git(root, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip() != head:
        raise ValueError("Git HEAD changed during observation.")
    return proof


def delivery_paths(checkout, base_sha, commit_sha, inputs):
    for sha in (base_sha, commit_sha):
        if (not isinstance(sha, str) or not COMMIT.fullmatch(sha)
                or git(checkout, "rev-parse", "--verify", f"{sha}^{{commit}}").decode().strip() != sha):
            raise ValueError("Delivery requires full Git commit SHAs for the base and candidate.")
    changed = git(checkout, "diff", "--no-ext-diff", "--no-renames", "--ignore-submodules=none",
                  "--name-only", "-z", base_sha, commit_sha, "--")
    return reviewed_paths([os.fsdecode(name) for name in changed.split(b"\0") if name] + list(inputs))


def capture_delivery(checkout, base_sha, commit_sha, inputs):
    proof = capture(checkout, delivery_paths(checkout, base_sha, commit_sha, inputs))
    if proof.get("commit_sha") != commit_sha:
        raise ValueError("Delivery requires a clean checkout at the candidate commit.")
    proof["base_sha"] = base_sha
    return proof


def verify(checkout, expected, delivery=None, inputs=()):
    if not isinstance(expected, dict) or not isinstance(expected.get("files"), dict):
        raise ValueError("Supply the review's qa_candidate JSON.")
    if not Path(checkout).is_absolute() or str(Path(checkout).resolve(strict=True)) != expected.get("workspace"):
        raise ValueError("QA checkout differs from the reviewed checkout.")
    if delivery is None and "base_sha" in expected:
        delivery = expected["base_sha"], expected.get("commit_sha")
    if delivery is not None:
        base_sha, commit_sha = delivery
        if (expected.get("base_sha"), expected.get("commit_sha")) != delivery:
            raise ValueError("Approval does not identify the expected delivery range.")
        required = delivery_paths(checkout, base_sha, commit_sha, inputs)
        missing = [path for path in required if path not in expected["files"]]
        if missing:
            raise ValueError("Approval omits delivery paths: " + ", ".join(missing))
    current = capture(checkout, list(expected["files"]))
    if current["head"] != expected.get("head"):
        raise ValueError("Git HEAD differs from the reviewed candidate.")
    for name, value in current["files"].items():
        if value != expected["files"][name]:
            raise ValueError(f"Reviewed file changed: {name}. Obtain a new review approval.")
    if delivery is not None:
        if current.get("commit_sha") != commit_sha:
            raise ValueError("Delivery requires a clean checkout at the candidate commit.")
        current["base_sha"] = base_sha
    if "commit_sha" not in expected:
        current.pop("commit_sha", None)
    if current != expected:
        raise ValueError("QA checkout no longer matches the approved revision evidence.")
    return current


def read_card(board, task_id):
    try:
        output = subprocess.check_output(
            ["hermes", "kanban", "--board", board, "show", task_id, "--json"],
            stderr=subprocess.DEVNULL, timeout=15,
        )
        return json.loads(output)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise ValueError(f"Cannot read Kanban card {task_id}.") from error


def current_review(checkout, task_id, state):
    task = state["task"]
    runs = state["runs"]
    if task["id"] != task_id or task["status"] != "done" or not runs:
        raise ValueError(f"{task_id} has no current completed review.")
    latest = runs[-1]
    metadata = latest.get("metadata") or {}
    if (latest["profile"] != "reviewer"
            or latest["outcome"] != "completed" or metadata.get("review_outcome") != "approved"):
        raise ValueError(f"{task_id} has no current approval by a reviewer.")
    if (task["workspace_kind"] != "dir" or task["workspace_path"] != checkout
            or metadata.get("workspace") != checkout):
        raise ValueError(f"The approved checkout of {task_id} differs from the verification checkout.")
    return latest


def verify_review(checkout, expected, board, task_id, review_run_id, delivery=None, inputs=()):
    latest = current_review(checkout, task_id, read_card(board, task_id))
    if latest["id"] != review_run_id:
        raise ValueError(f"The current approval of {task_id} changed. Run QA for the current review.")
    if (latest.get("metadata") or {}).get("qa_candidate") != expected:
        raise ValueError(f"The approved candidate of {task_id} differs from the pre-test evidence.")
    return verify(checkout, expected, delivery, inputs)


def current_qa(checkout, review_id, qa_id, state):
    task, runs = state["task"], state["runs"]
    if task["id"] != qa_id or task["status"] != "done" or not runs:
        raise ValueError(f"{qa_id} has no current passed QA.")
    latest = runs[-1]
    if (latest["profile"] != "tester" or latest["outcome"] != "completed"
            or (latest.get("metadata") or {}).get("test_outcome") != "passed"):
        raise ValueError(f"{qa_id} has no current passed QA by a tester.")
    if review_id not in state["parents"]:
        raise ValueError(f"QA card {qa_id} requires review parent {review_id}.")
    if task["workspace_kind"] != "dir" or task["workspace_path"] != checkout:
        raise ValueError(f"The QA checkout of {qa_id} differs from the verification checkout.")
    return latest


def verify_delivery(checkout, board, review_id, qa_id, base_sha, commit_sha, inputs):
    review = current_review(checkout, review_id, read_card(board, review_id))
    qa = current_qa(checkout, review_id, qa_id, read_card(board, qa_id))
    proof = review["metadata"].get("qa_candidate")
    metadata = qa["metadata"]
    if metadata.get("review_run_id") != review["id"]:
        raise ValueError(f"QA card {qa_id} refers to a different review run.")
    if metadata.get("commit_sha") != commit_sha or metadata.get("qa_candidate") != proof:
        raise ValueError(f"QA card {qa_id} tested a different candidate.")
    verify(checkout, proof, (base_sha, commit_sha), inputs)
    if (current_review(checkout, review_id, read_card(board, review_id)) != review
            or current_qa(checkout, review_id, qa_id, read_card(board, qa_id)) != qa):
        raise ValueError("Review or QA changed during delivery verification.")
    return {"workspace": checkout, "board": board, "base_sha": base_sha, "commit_sha": commit_sha,
            "review_task_id": review_id, "review_run_id": review["id"],
            "qa_task_id": qa_id, "qa_run_id": qa["id"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    record = modes.add_parser("capture", help="Print evidence for the given reviewed files.")
    record.add_argument("checkout")
    record.add_argument("files", nargs="+")
    full = modes.add_parser("capture-delivery", help="Capture the full diff of a clean candidate.")
    full.add_argument("checkout")
    full.add_argument("base_sha")
    full.add_argument("commit_sha")
    full.add_argument("files", nargs="*")
    check = modes.add_parser("verify", help="Check the checkout against evidence supplied on stdin.")
    check.add_argument("checkout")
    review = modes.add_parser("verify-review", help="Check the current Kanban approval and the local checkout.")
    review.add_argument("checkout")
    review.add_argument("board")
    review.add_argument("task_id")
    review.add_argument("review_run_id", type=int)
    review.add_argument("--delivery", nargs=2, metavar=("BASE_SHA", "COMMIT_SHA"))
    review.add_argument("--input", dest="inputs", action="append", default=[])
    final = modes.add_parser("verify-delivery", help="Verify current review and QA for the full diff.")
    final.add_argument("checkout")
    final.add_argument("board")
    final.add_argument("review_id")
    final.add_argument("qa_id")
    final.add_argument("base_sha")
    final.add_argument("commit_sha")
    final.add_argument("--input", dest="inputs", action="append", default=[])
    args = parser.parse_args()
    try:
        if args.mode == "capture":
            proof = capture(args.checkout, args.files)
        elif args.mode == "capture-delivery":
            proof = capture_delivery(args.checkout, args.base_sha, args.commit_sha, args.files)
        elif args.mode == "verify":
            proof = verify(args.checkout, json.load(sys.stdin))
        elif args.mode == "verify-review":
            delivery = tuple(args.delivery) if args.delivery else None
            if args.inputs and delivery is None:
                raise ValueError("Use --input with --delivery.")
            proof = verify_review(args.checkout, json.load(sys.stdin), args.board, args.task_id,
                                  args.review_run_id, delivery, args.inputs)
        else:
            proof = verify_delivery(args.checkout, args.board, args.review_id, args.qa_id,
                                    args.base_sha, args.commit_sha, args.inputs)
        print(json.dumps(proof, sort_keys=True))
        return 0
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
