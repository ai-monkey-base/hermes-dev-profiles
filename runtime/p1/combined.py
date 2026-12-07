"""Assemble the shared checkout from the current, verified P1 parts."""

import json
from pathlib import Path
import sqlite3

from . import planning, workflow


EVENT = "dev_profiles_p1_combined"
PREFIX = "p1-combined:"


def assignment(conn, kb, task):
    if not (task.idempotency_key or "").startswith(PREFIX):
        return None
    records = [event.payload for event in kb.list_events(conn, task.id) if event.kind == EVENT]
    if len(records) != 1 or not isinstance(records[0], dict):
        raise ValueError("The combined card has no unique assembly receipt.")
    return records[0]


def accepted_plan(conn, kb, plan_id):
    plan = kb.get_task(conn, plan_id)
    operation = workflow.route(conn, plan_id)
    run = kb.latest_run(conn, plan_id)
    if (plan is None or plan.status != "done" or operation is None or operation["mode"] != "plan_delivery"
            or operation["checkout"] != plan.workspace_path or plan.workspace_kind != "dir"
            or run is None or run.profile != "planner" or run.outcome != "completed"):
        raise ValueError("Complete the accepted plan_delivery workflow first.")
    receipt = (run.metadata or {}).get("dev_profiles_p1")
    saved = conn.execute("SELECT run_id, revision FROM dev_profiles_p1_runs WHERE card=?", (plan_id,)).fetchone()
    events = {event.kind for event in kb.list_events(conn, plan_id) if event.run_id == run.id}
    if (not isinstance(receipt, dict) or receipt.get("mode") != "plan_delivery" or not saved
            or not saved["run_id"] or not saved["revision"] or receipt.get("run_id") != saved["run_id"]
            or receipt.get("graph_revision") != saved["revision"]
            or not {"owner_admitted", "dev_profiles_p0_started", "completed"} <= events
            or (receipt.get("result") or {}).get("status") != "ready"):
        raise ValueError("The plan lacks a verified Workflows result.")
    execution = json.loads(operation["inputs"]).get("execution_map")
    if receipt.get("execution_map") != execution:
        raise ValueError("The plan result refers to a different verification map.")
    return plan, receipt


def part_evidence(conn, kb, part, definition):
    from dev_profiles_p0 import CONTRACT, approval, implementation_status, qa_admission, terminal_evidence
    from dev_profiles_p0.candidate import in_scope, relative

    evidence = implementation_status(conn, part.id)
    if evidence["delivery"] != "qa_passed":
        raise ValueError(f"{part.id}: {evidence['delivery']}.")
    handoff, _, review = approval(conn, kb, part)
    tester = kb.get_task(conn, evidence["qa_card_id"])
    run = kb.latest_run(conn, tester.id)
    saved = run.metadata or {}
    accepted = qa_admission(conn, kb, tester)
    verdict = saved.get(CONTRACT) or {}
    if verdict.get("test_outcome") != "passed" or any(
        verdict.get(key) != value for key, value in accepted.items()
    ):
        raise ValueError(f"{part.id}: the QA attempt does not match the approved part.")
    checks = saved.get("evidence")
    if not isinstance(checks, list) or not set(definition["criteria"]) <= {
        row.get("criterion_id") for row in checks if isinstance(row, dict)
    }:
        raise ValueError(f"{part.id}: QA does not cover the part criteria.")
    report = terminal_evidence(conn, kb, tester, run.id, saved, handoff.get("mapped_candidate"))
    if not report_at_receipt(report, verdict):
        raise ValueError(f"{part.id}: the verified QA artifact is missing or changed.")
    author = kb.get_run(conn, handoff["handoff_run_id"])
    changed = (author.metadata or {}).get("changed_files")
    if not isinstance(changed, list) or not changed or any(
        not in_scope(relative(path), handoff["inputs"]) for path in changed
    ):
        raise ValueError(f"{part.id}: the handoff does not identify its changed files.")
    return {
        "part": definition["id"], "card_id": part.id, "candidate_id": handoff["candidate_id"],
        "handoff_run_id": handoff["handoff_run_id"], "review_run_id": review.id, "qa_card_id": tester.id,
        "qa_run_id": run.id, "criteria": definition["criteria"], "inputs": handoff["inputs"],
        "changed_files": changed, "evidence": checks, "mapped_report": report,
    }


def report_at_receipt(report, verdict):
    import hashlib

    if report != verdict.get("mapped_report"):
        return False
    if report is None:
        return True
    path = Path(report["report"])
    if path.resolve(strict=True) != path:
        return False
    with path.open("rb") as stream:
        data = stream.read(128 * 1024 + 1)
    return len(data) <= 128 * 1024 and hashlib.sha256(data).hexdigest() == report["report_sha256"]


def require_criteria(binding, checks):
    required = {item["id"] for item in binding["criteria"]}
    cited = {row.get("criterion_id") for row in checks if isinstance(row, dict)}
    if not required <= cited:
        raise ValueError(f"Combined QA lacks evidence for criteria: {', '.join(sorted(required - cited))}.")


def visible_changes(candidate, root, proofs):
    names = {path for part in proofs for path in part["changed_files"]}
    for args in (
        ("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-only", "-z", "--"),
        ("diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-only", "-z", "HEAD", "--"),
        ("ls-files", "--others", "--exclude-standard", "-z"),
    ):
        names.update(path.decode("utf-8", "surrogateescape") for path in candidate.git(root, *args).split(b"\0")
                     if path)
    return sorted(names)


def capture(conn, kb, plan_id, *, accepted=None):
    from dev_profiles_p0 import candidate, operator_review_config
    from .verification import snapshot

    plan, receipt = accepted or accepted_plan(conn, kb, plan_id)
    result = receipt["result"]
    parts = workflow.bound_parts(conn, kb, plan, receipt)
    if len(parts) < 2:
        raise ValueError("Combined delivery requires at least two verified plan parts.")
    proofs = [part_evidence(conn, kb, task, definition) for definition, task in parts]
    root = plan.workspace_path
    rules, _ = candidate.rules(root, operator_review_config())
    inputs = [".", *(path for part in proofs for path in part["inputs"])]
    data = {**candidate.observe(root, inputs), "rules_ref": rules}
    if receipt.get("execution_map") is not None:
        data["mapped_candidate"] = snapshot(receipt["execution_map"])
    binding = {"plan": plan.id, "workflow_run_id": receipt["run_id"], "graph_revision": receipt["graph_revision"],
               "parts": proofs, "criteria": result["criteria"], "candidate": data,
               "changed_files": visible_changes(candidate, root, proofs)}
    if "check_bindings" in result:
        binding["check_bindings"] = result["check_bindings"]
    if result.get("plan_contract") == planning.SCOPED_VERSION:
        binding["plan_contract"] = planning.SCOPED_VERSION
    return binding


def key(binding):
    # QA references prevent an older approval from applying to the same bytes after a part was re-approved.
    return PREFIX + binding["plan"] + ":" + workflow.digest(binding)


def locate(conn, kb, binding):
    rows = conn.execute("SELECT id FROM tasks WHERE idempotency_key=?", (key(binding),)).fetchall()
    if len(rows) > 1:
        raise ValueError("Several cards share the same assembly receipt.")
    if not rows:
        return None
    task = kb.get_task(conn, rows[0]["id"])
    verify_card(conn, kb, task, binding)
    return task


def verify_card(conn, kb, task, binding):
    if (task.workspace_kind != "dir" or task.workspace_path != binding["candidate"]["workspace_ref"]["path"]
            or task.created_by != "planner" or task.assignee not in {"developer", "reviewer"}
            or task.idempotency_key != key(binding)
            or set(kb.parent_ids(conn, task.id)) != {part["card_id"] for part in binding["parts"]}
            or assignment(conn, kb, task) != binding):
        raise ValueError("The combined card differs from its admitted assembly.")


def current(conn, kb, task, binding):
    verify_card(conn, kb, task, binding)
    if capture(conn, kb, binding["plan"]) != binding:
        raise ValueError("The combined checkout or required part evidence changed. Assemble a fresh candidate.")


def enqueue(conn, kb, plan_id):
    from . import parallel

    plan, _ = accepted_plan(conn, kb, plan_id)
    with parallel.lock(kb, plan.workspace_path), kb.write_txn(conn, allow_nested=True):
        admitted = accepted_plan(conn, kb, plan_id)
        plan, receipt = admitted
        if (receipt["result"].get("plan_contract") == planning.SCOPED_VERSION
                and parallel.active_writes(conn, kb, plan.workspace_path)):
            raise ValueError("Combined verification waits for the current checkout writers.")
        binding = capture(conn, kb, plan_id, accepted=admitted)
        task = locate(conn, kb, binding)
        if task is None:
            data = binding["candidate"]
            card = kb.create_task(conn, title="Собрать общий кандидат", assignee="developer",
                                  body=json.dumps({"plan": plan_id, "criteria": binding["criteria"],
                                                   "parts": [part["card_id"] for part in binding["parts"]]},
                                                  ensure_ascii=False),
                                  created_by="planner", workspace_kind="dir",
                                  workspace_path=data["workspace_ref"]["path"], project_id="",
                                  parents=[part["card_id"] for part in binding["parts"]],
                                  creator_task_id=plan_id, idempotency_key=key(binding))
            kb._append_event(conn, card, EVENT, binding)
        return {"combined_card_id": task.id if task else card,
                "candidate_id": binding["candidate"]["candidate_id"], "reused": task is not None}


def retry_scoped_assemblies(conn, kb):
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' "
                    "AND name='dev_profiles_p3_close_intake'").fetchone():
        return
    rows = conn.execute(
        """SELECT DISTINCT t.id FROM tasks t
           JOIN task_events e ON e.task_id=t.id AND e.kind='dev_profiles_p0_started'
           WHERE t.status='done' AND t.assignee='planner'
             AND EXISTS (SELECT 1 FROM task_links d JOIN tasks p ON p.id=d.child_id
                         WHERE d.parent_id=t.id AND p.idempotency_key LIKE 'p1-part:%')
             AND NOT EXISTS (
                 SELECT 1 FROM task_links d JOIN tasks p ON p.id=d.child_id
                 WHERE d.parent_id=t.id AND p.idempotency_key LIKE 'p1-part:%'
                   AND NOT EXISTS (
                       SELECT 1 FROM task_links q JOIN tasks qa ON qa.id=q.child_id
                       WHERE q.parent_id=p.id AND qa.status='done' AND qa.assignee='tester'))
             AND NOT EXISTS (SELECT 1 FROM tasks a
                             WHERE a.idempotency_key LIKE 'p1-combined:' || t.id || ':%'
                               AND a.status<>'archived')"""
    ).fetchall()
    for row in rows:
        plan_id = row["id"]
        try:
            _, receipt = accepted_plan(conn, kb, plan_id)
            result = receipt["result"]
            if result.get("plan_contract") == planning.SCOPED_VERSION and len(result["parts"]) >= 2:
                enqueue(conn, kb, plan_id)
        except (ValueError, KeyError, TypeError, OSError, RuntimeError, sqlite3.Error):
            continue


def after_qa(conn, kb, task_id, run_id):
    qa = kb.get_task(conn, task_id)
    run = kb.latest_run(conn, task_id)
    if qa is None or qa.status != "done" or run is None or run.id != run_id or run.profile != "tester":
        return
    parent = ((run.metadata or {}).get("dev_profiles_p0") or {}).get("parent_id")
    if not parent or parent not in kb.parent_ids(conn, task_id):
        return
    part = kb.get_task(conn, parent)
    if part is None or not (part.idempotency_key or "").startswith("p1-part:"):
        return
    for plan_id in kb.parent_ids(conn, parent):
        operation = workflow.route(conn, plan_id)
        if operation is None or operation["mode"] != "plan_delivery":
            continue
        if json.loads(operation["inputs"]).get("plan_contract") == planning.SCOPED_VERSION:
            # Managed workers are pinned to one board. The dispatcher can see the
            # other boards sharing this checkout and admits the combined candidate.
            continue
        try:
            enqueue(conn, kb, plan_id)
        except (ValueError, KeyError, TypeError, OSError, RuntimeError, sqlite3.Error):
            # The completed part remains durable. Status explains the obstacle and p1 assemble can replay.
            continue
