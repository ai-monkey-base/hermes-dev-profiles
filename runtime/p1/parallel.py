"""Coordinate scoped writers and review snapshots in the shared Kanban Home."""

from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
from pathlib import Path
import sqlite3

from . import context, planning


WAIT = "dev_profiles_p1_scope_wait"
PART = "dev_profiles_p1_part"
CONTRACT = "dev_profiles_p0"


def part_scope(conn, kb, card):
    rows = [event.payload for event in kb.list_events(conn, card)
            if event.kind == PART and (event.payload or {}).get("plan_contract") == planning.SCOPED_VERSION]
    if len(rows) > 1:
        raise ValueError("The part must have one approved write scope.")
    return rows[0] if rows else None


def guard_edit(root, scope, name, arguments):
    from tools.patch_parser import PatchShape, parse_v4a_patch, patch_shape

    if name in {"kanban_show", "kanban_request_review", "kanban_block", "kanban_heartbeat",
                "read_file", "search_files", "skill_view"}:
        return
    if name == "terminal" and arguments.get("command") == "pwd -P" and not arguments.get("background"):
        if arguments.get("workdir") in (None, ".", root):
            return
    if name == "write_file":
        paths = [arguments.get("path")]
    elif name == "patch":
        shape = patch_shape(arguments)
        if shape is None:
            raise ValueError("Supply the paths for a scoped patch.")
        paths = [arguments["path"]] if arguments.get("path") else []
        if shape is PatchShape.V4A:
            operations, error = parse_v4a_patch(arguments["patch"])
            if error or not operations:
                raise ValueError(error or "Supply a nonempty scoped patch.")
            paths.extend(path for op in operations for path in (op.file_path, op.new_path) if path)
    else:
        raise ValueError("Use scoped file tools. Commands with wider effects need a separate local task.")
    allowed = [planning.path_key(root, path) for path in planning.write_paths(scope, root)]
    for raw in paths:
        if not isinstance(raw, str) or not raw or raw.startswith("~"):
            raise ValueError("Supply an exact path in the planned write scope.")
        path = Path(raw)
        if path.is_absolute():
            path = path.relative_to(root)
        resolved = planning.scoped_path(root, context.relative(path.as_posix()))
        key = planning.path_key(root, resolved.relative_to(root))
        if not key.parts or not any(key.is_relative_to(claim) for claim in allowed):
            raise ValueError(f"Write outside the planned scope: {path}")


@contextmanager
def lock(kb, root):
    home = kb.kanban_home() / "dev-profiles-p1-scope"
    home.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(str(root).encode()).hexdigest()
    with (home / key).open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


@contextmanager
def claim_lock(conn, kb, card):
    task = kb.get_task(conn, card)
    if task and task.workspace_kind == "dir" and task.assignee in {"developer", "reviewer", "tester"}:
        with lock(kb, task.workspace_path):
            yield
    else:
        yield


def board_tasks(conn, kb, root):
    current = Path(conn.execute("PRAGMA database_list").fetchone()[2]).resolve()
    sql = """SELECT id FROM tasks WHERE workspace_kind='dir' AND workspace_path=?
             AND status<>'archived' AND (status<>'done' OR idempotency_key LIKE 'p1-%')"""
    for row in conn.execute(sql, (root,)).fetchall():
        yield conn, kb.get_task(conn, row["id"])
    for board in kb.list_boards(include_archived=False):
        slug = board["slug"]
        path = ((kb.kanban_home() if slug == kb.DEFAULT_BOARD else kb.board_dir(slug)) / "kanban.db").resolve()
        if path == current or not path.is_file():
            continue
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as other:
            other.row_factory = sqlite3.Row
            for row in other.execute(sql, (root,)).fetchall():
                yield other, kb.get_task(other, row["id"])


def is_writer(task):
    return (task.status == "running" and task.assignee == "developer"
            and not (task.idempotency_key or "").startswith("p1-combined:"))


def active_writes(conn, kb, root):
    return any(is_writer(task) for _, task in board_tasks(conn, kb, root))


def handoff(conn, kb, card):
    runs = kb.list_runs(conn, card, state_type="outcome", state_name="review_requested")
    if not runs:
        return None, {}
    run = max(runs, key=lambda item: item.id)
    return run, (run.metadata or {}).get(CONTRACT, {})


def qa_outcome(conn, kb, task, data):
    from dev_profiles_p0 import qa_key

    if task.status != "done" or not data.get("candidate_id"):
        return None
    review = kb.latest_run(conn, task.id)
    if (not review or review.profile != "reviewer" or review.outcome != "completed"
            or (review.metadata or {}).get(CONTRACT, {}).get("candidate_id") != data["candidate_id"]):
        return None
    key = qa_key(task.id, review.id, data)
    for row in conn.execute("SELECT id FROM tasks WHERE idempotency_key=? AND status='done'", (key,)):
        run = kb.latest_run(conn, row["id"])
        verdict = (run.metadata or {}).get(CONTRACT, {}) if run else {}
        if (run and run.profile == "tester" and run.outcome == "completed"
                and verdict.get("test_outcome") in {"passed", "failed"} and verdict.get("qa_run_id") == run.id
                and verdict.get("parent_id") == task.id and verdict.get("review_run_id") == review.id
                and verdict.get("candidate_id") == data["candidate_id"]
                and kb.parent_ids(conn, row["id"]) == [task.id]
                and any(event.kind == "dev_profiles_p0_started" and event.run_id == run.id
                        for event in kb.list_events(conn, row["id"]))):
            return verdict["test_outcome"]
    return None


def part_finished(conn, kb, task, scope, data):
    if qa_outcome(conn, kb, task, data) != "passed":
        return False
    plan = kb.latest_run(conn, scope["source_plan"])
    result = (plan.metadata or {}).get("dev_profiles_p1", {}).get("result", {}) if plan else {}
    if len(result.get("parts", [])) <= 1:
        return True
    prefix = f"p1-combined:{scope['source_plan']}:%"
    for row in conn.execute("SELECT id FROM tasks WHERE idempotency_key LIKE ? AND status='done'", (prefix,)):
        assembly = kb.get_task(conn, row["id"])
        _, combined_data = handoff(conn, kb, assembly.id)
        if qa_outcome(conn, kb, assembly, combined_data) == "passed":
            return True
    return False


def plan_paths(conn, kb, scope):
    run = kb.latest_run(conn, scope["source_plan"])
    result = (run.metadata or {}).get("dev_profiles_p1", {}).get("result", {}) if run else {}
    parts = result.get("parts") or [scope]
    return tuple([context.relative(path) for part in parts for path in part[field]]
                 for field in ("write_paths", "verification_paths"))


def has_active_readers(conn, kb, task, data):
    from dev_profiles_p0 import qa_key

    if task.status == "running":
        return True
    if task.status != "done":
        return False
    review = kb.latest_run(conn, task.id)
    if review is None:
        return False
    return conn.execute("SELECT 1 FROM tasks WHERE idempotency_key=? AND status='running'",
                        (qa_key(task.id, review.id, data),)).fetchone() is not None


def wait_reason(conn, kb, task, scope, reviewing=False):
    root = task.workspace_path
    requested = scope["verification_paths" if reviewing else "write_paths"] if scope else ["."]
    paths = [context.relative(value) for value in requested]
    checked_plans = set()
    for board, peer in board_tasks(conn, kb, root):
        if peer.id == task.id and board is conn:
            continue
        peer_scope = part_scope(board, kb, peer.id)
        assembly = (peer.idempotency_key or "").startswith("p1-combined:")
        writing = is_writer(peer)
        siblings = bool(scope and peer_scope and board is conn and peer_scope["source_plan"] == scope["source_plan"])
        if not reviewing and scope and peer_scope and not siblings:
            plan_key = (board.execute("PRAGMA database_list").fetchone()[2], peer_scope["source_plan"])
            if plan_key not in checked_plans:
                _, data = handoff(board, kb, peer.id) if peer.assignee == "reviewer" else (None, {})
                if writing or (peer.assignee == "reviewer" and not part_finished(board, kb, peer, peer_scope, data)):
                    checked_plans.add(plan_key)
                    writes, inputs = plan_paths(conn, kb, scope)
                    peer_writes, peer_inputs = plan_paths(board, kb, peer_scope)
                    # Admit an intersecting plan as a unit so neither can hold a part
                    # the other needs before reaching its combined QA.
                    if planning.overlaps(root, writes, peer_writes + peer_inputs) or planning.overlaps(root, inputs, peer_writes):
                        return f"Checkout inputs wait for intersecting plan {peer_scope['source_plan']}."
        future_sibling = (reviewing and siblings and peer.assignee == "developer"
                          and peer.status in {"ready", "todo", "scheduled", "blocked", "triage"})
        if (writing and (scope or peer_scope)) or future_sibling:
            writes = [context.relative(value) for value in peer_scope["write_paths"]] if peer_scope else [context.relative(".")]
            if planning.overlaps(root, paths, writes):
                return f"Checkout inputs wait for writes from {peer.id}."
        if reviewing:
            continue
        if peer_scope and peer.assignee == "reviewer":
            _, data = handoff(board, kb, peer.id)
            if not part_finished(board, kb, peer, peer_scope, data):
                claimed = [context.relative(value) for value in peer_scope["write_paths"]]
                if data.get("candidate_id") and (not siblings or has_active_readers(board, kb, peer, data)):
                    claimed += [context.relative(value) for value in peer_scope["verification_paths"]]
                if planning.overlaps(root, paths, claimed):
                    return f"Checkout paths are reserved through review and QA by {peer.id}."
        if assembly and peer.status in {"ready", "todo", "running", "review", "done"}:
            from . import combined

            binding = combined.assignment(board, kb, peer)
            if binding and binding.get("plan_contract") == planning.SCOPED_VERSION:
                _, data = handoff(board, kb, peer.id)
                if qa_outcome(board, kb, peer, data):
                    continue
                try:
                    combined.current(board, kb, peer, binding)
                except (ValueError, KeyError, TypeError, OSError, RuntimeError):
                    continue
                return f"Checkout is frozen for final verification of {peer.id}."
    return None


def record_wait(conn, kb, card, reason):
    event = kb._latest_event(conn, card, WAIT)
    payload = {"reason": reason}
    if event is None or json.loads(event["payload"]) != payload:
        kb._append_event(conn, card, WAIT, payload)


def freeze_review(conn, kb, task, scope=None):
    from dev_profiles_p0 import candidate, operator_review_config, unchanged
    from .verification import snapshot

    scope = scope or part_scope(conn, kb, task.id)
    if scope is None:
        return True
    run, data = handoff(conn, kb, task.id)
    reason = wait_reason(conn, kb, task, scope, reviewing=True)
    if reason:
        record_wait(conn, kb, task.id, reason)
        return False
    if not data.get("pending_review"):
        return True
    try:
        unchanged(task.workspace_path, data["write_snapshot"])
        rules, _ = candidate.rules(task.workspace_path, operator_review_config())
        if rules != data["rules_ref"]:
            raise ValueError("The review baseline changed while the part waited.")
        frozen = {**candidate.observe(task.workspace_path, data["inputs"]),
                  "handoff_run_id": run.id, "rules_ref": rules}
        if scope.get("execution_map"):
            frozen["mapped_candidate"] = snapshot(scope["execution_map"])
    except (ValueError, OSError, RuntimeError) as error:
        record_wait(conn, kb, task.id, str(error))
        return False
    metadata = {**run.metadata, CONTRACT: frozen}
    conn.execute("UPDATE task_runs SET metadata=? WHERE id=?", (json.dumps(metadata, ensure_ascii=False), run.id))
    kb._append_event(conn, task.id, "dev_profiles_p1_candidate_frozen",
                     {"candidate_id": frozen["candidate_id"]}, run_id=run.id)
    return True


def prepare_claim(conn, kb, card, reviewing=False):
    task = kb.get_task(conn, card)
    if task is None or task.workspace_kind != "dir" or task.status != ("review" if reviewing else "ready"):
        return True
    scope = part_scope(conn, kb, card)
    if reviewing and scope:
        return freeze_review(conn, kb, task, scope)
    reason = None
    if (not reviewing and task.assignee == "developer"
            and not (task.idempotency_key or "").startswith("p1-combined:")):
        reason = wait_reason(conn, kb, task, scope)
    elif not reviewing and task.assignee == "tester":
        parents = kb.parent_ids(conn, card)
        if len(parents) == 1 and (parent_scope := part_scope(conn, kb, parents[0])):
            parent = kb.get_task(conn, parents[0])
            reason = wait_reason(conn, kb, parent, parent_scope, reviewing=True)
    if reason:
        record_wait(conn, kb, card, reason)
        return False
    return True
