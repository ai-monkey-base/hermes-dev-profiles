"""Tool and operator boundaries for bound P1 routes."""

import json
import os
from pathlib import Path
import subprocess

from . import bridge, planning, workflow


DELIVERY_ACTIONS = {
    "plan_blocked": "resolve_block",
    "implementation_binding_missing": "inspect_card",
    "in_progress": "await_implementation",
    "review_required": "request_review",
    "awaiting_qa_assignment": "assign_qa",
    "awaiting_qa": "await_qa",
    "qa_failed": "review_failed_qa",
    "qa_passed": "read_result",
    "awaiting_parts_qa": "read_part_progress",
    "combined_blocked": "resolve_combined_block",
    "awaiting_combined_candidate": "assemble_candidate",
}


def owner_question(status):
    draft = status.get("nodes", {}).get("draft", {}).get("output") or {}
    return draft.get("question")


def gate_reason(question, run_id, revision):
    return f"{question}\nWorkflow {run_id}, gate owner, revision {revision}."


def stopped_reason(run_id, state):
    return f"The bound workflow {run_id} stopped in {state}. Inspect its recorded status."


def matching_block(conn, kb, card, reason):
    event = kb.active_block_receipt(conn, card)
    if event and json.loads(event["payload"] or "{}").get("reason") == reason:
        return event["id"]
    return None


def planning_status(conn, kb, card, mode, accepted):
    from agent.redact import redact_sensitive_text

    task = kb.get_task(conn, card)
    if workflow.route(conn, card) is None:
        raise ValueError("This card has no accepted planning route.")
    row = conn.execute("SELECT run_id, revision FROM dev_profiles_p1_runs WHERE card=?", (card,)).fetchone()
    bound = {"run_id": row["run_id"], "graph_revision": row["revision"]} if row and row["run_id"] else {}
    if task.status == "blocked":
        block = kb.active_block_receipt(conn, card)
        payload = json.loads(block["payload"] or "{}") if block else {}
        reason = payload.get("reason") or ""
        if bound and payload.get("kind") == "needs_input":
            suffix = gate_reason("", bound["run_id"], bound["graph_revision"])
            if reason.endswith(suffix) and len(reason) > len(suffix):
                return {**bound, "phase": "needs_owner", "delivery": "needs_owner", "gate": "owner",
                        "question": redact_sensitive_text(reason[:-len(suffix)], force=True),
                        "next_action": "owner_answer"}
        return {**bound, "phase": "blocked", "delivery": "plan_blocked", "next_action": "resolve_block"}
    if task.status in {"triage", "archived"}:
        return {**bound, "phase": task.status, "delivery": task.status, "next_action": "inspect_card"}
    if not isinstance(accepted, dict):
        phase = "workflow_bound" if bound else ("workflow_receipt_pending" if row else "awaiting_plan")
        action = "read_bound_run" if row else "await_planner"
        return {**bound, "phase": phase, "delivery": "awaiting_plan", "next_action": action}
    if mode == "plan_delivery":
        outcome = workflow.delivery_progress(conn, kb, card, accepted)
        phase = outcome["delivery"]
        return {**bound, **outcome, "phase": phase, "next_action": DELIVERY_ACTIONS.get(phase, "inspect_card")}
    phase = "plan_ready" if accepted.get("result", {}).get("status") == "ready" else "plan_blocked"
    action = "read_plan" if phase == "plan_ready" else "resolve_block"
    return {**bound, "phase": phase, "delivery": phase, "next_action": action}


def load_task(conn, kb, card):
    task = kb.get_task(conn, card)
    operation = workflow.route(conn, card)
    if task is None or operation is None:
        raise ValueError("This card has no accepted P1 route.")
    return task, operation


def run_tool(args, **_):
    from hermes_cli import kanban_db as kb
    from hermes_cli.kanban_db_connect import connect_closing
    from hermes_constants import get_hermes_home

    try:
        if args:
            raise ValueError("This tool takes the exact current managed card.")
        card = os.environ["HERMES_KANBAN_TASK"]
        current = int(os.environ["HERMES_KANBAN_RUN_ID"])
        home = get_hermes_home().resolve()
        with connect_closing(Path(os.environ["HERMES_KANBAN_DB"])) as conn:
            task, operation = load_task(conn, kb, card)
            if task.status != "running" or task.current_run_id != current or task.assignee != home.name:
                raise ValueError("The live Kanban claim does not belong to this workflow owner.")
            rid, status = workflow.start_or_read(conn, kb, task, operation, home)
            if status["status"] in {"running", "pending"}:
                bridge.invoke(home, "watch", {"run_id": rid})
                rid, status = workflow.start_or_read(conn, kb, task, operation, home, launch=False)
            state = status["status"]
            if state == "held":
                if json.loads(operation["inputs"]).get("plan_contract") in planning.PLANNED_VERSIONS:
                    planning.preserved_draft(status["nodes"])
                question = owner_question(status)
                if not question or status["gate"].get("id") != "owner":
                    raise ValueError("The held run lacks the expected owner question.")
                reason = gate_reason(question, rid, status["graph_revision"])
                if not kb.block_task(conn, card, kind="needs_input", reason=reason, expected_run_id=current):
                    raise ValueError("Could not save the owner question against this live attempt.")
                state = "triage" if kb.get_task(conn, card).status == "triage" else "needs_owner"
                output = {"state": state, "question": question}
            elif state in {"running", "pending"}:
                output = {"state": state}
            elif state == "done":
                mode = operation["mode"]
                result = workflow.checked_result(mode, operation, status)
                execution = json.loads(operation["inputs"]).get("execution_map")
                children = []
                if mode == "plan_delivery" and result["status"] == "ready":
                    children = workflow.assign_parts(conn, kb, task, rid, result, execution)
                receipt = {"mode": mode, "run_id": rid,
                           "graph_revision": status["graph_revision"], "result": result}
                if execution is not None:
                    receipt["execution_map"] = execution
                metadata = {"dev_profiles_p1": receipt}
                if not kb.complete_task(conn, card, summary=result.get("reason") or result.get("decision")
                                        or f"Workflow {rid}", metadata=metadata,
                                        created_cards=children, expected_run_id=current):
                    raise ValueError("Could not commit the verified result to the live claim.")
                output = {"state": "done", "result": result, "created_cards": children}
            else:
                reason = stopped_reason(rid, state)
                if not kb.block_task(conn, card, kind="needs_input", reason=reason, expected_run_id=current):
                    raise ValueError("Could not save the bound workflow failure on this attempt.")
                output = {"state": state, "reason": reason}
            output["run_id"] = rid
            output["graph_revision"] = status["graph_revision"]
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError) as error:
        output = {"error": str(error)}
    return json.dumps(output, ensure_ascii=False)


def register(ctx):
    ctx.register_tool(
        name="run_p1_workflow", toolset="p1-delivery", handler=run_tool,
        schema={"name": "run_p1_workflow",
                "description": "Start or read the bound P1 Workflows run of the current managed card and import its result.",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False}},
    )


def operator_action(board, card, action, revision=None, answer=None):
    from hermes_cli import kanban_db as kb
    from hermes_cli.kanban_db_connect import connect_closing
    from hermes_cli.profiles import get_profile_dir

    if not kb.board_exists(board):
        raise ValueError("Select an existing Kanban board.")
    with connect_closing(board=board) as conn:
        task, operation = load_task(conn, kb, card)
        role, template = workflow.ROUTES[operation["mode"]]
        if template is None:
            raise ValueError("The selected card has no Workflows run.")
        home = get_profile_dir(role)
        rid, status = workflow.start_or_read(conn, kb, task, operation, home, launch=False)
        if action == "status":
            return {"card": card, "board": board, "run": rid, "status": status}
        if action == "answer":
            return apply_answer(conn, kb, task, home, rid, status, revision, answer)
        if action == "resume":
            if status["status"] != "interrupted":
                raise ValueError("Only the bound interrupted run can be resumed here.")
            block_id = matching_block(conn, kb, card, stopped_reason(rid, "interrupted"))
            if task.status == "blocked" and block_id is None:
                raise ValueError("The card has a different block. Resolve it before resuming the workflow.")
            if role == "planner":
                workflow.check_planning_profiles(home, json.loads(operation["inputs"]).get("design"))
            result = bridge.invoke(home, "resume", {"run_id": rid, "timeout": 1})
            unblocked = bool(block_id is not None and result.get("status") in {"pending", "running", "done"}
                             and kb.unblock_task(conn, card, expected_block_id=block_id))
            return {"card": card, "run": rid, "status": result, "unblocked": unblocked}
    raise ValueError("Unknown operator action.")


def apply_answer(conn, kb, task, home, rid, status, revision, answer):
    from agent.redact import redact_sensitive_text

    if not revision or revision != status["graph_revision"]:
        raise ValueError("The answer refers to an outdated graph revision.")
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 4000:
        raise ValueError("Provide the approved owner answer.")
    answer = redact_sensitive_text(answer, force=True)
    question = owner_question(status)
    block_id = matching_block(conn, kb, task.id, gate_reason(question, rid, revision)) if question else None
    receipt = conn.execute("SELECT location FROM dev_profiles_p1_runs WHERE card=?", (task.id,)).fetchone()
    path = Path(receipt["location"]) / rid / "gates" / "owner.json"
    accepted = (status.get("nodes", {}).get("owner", {}).get("output") or {}).get("answer")
    if accepted is None and path.is_file():
        accepted = json.loads(path.read_text()).get("answer")
    if accepted is None:
        if block_id is None or (status.get("gate") or {}).get("id") != "owner":
            raise ValueError("The bound run is not waiting at the expected owner gate.")
        operation = workflow.route(conn, task.id)
        inputs = json.loads(operation["inputs"]) if operation is not None else {}
        workflow.check_planning_profiles(home, inputs.get("design"))
        if inputs.get("plan_contract") in planning.PLANNED_VERSIONS:
            planning.owner_amendments(answer, planning.preserved_draft(status["nodes"]))
        try:
            bridge.invoke(home, "release", {"run_id": rid, "gate_id": "owner",
                                          "graph_revision": revision, "answer": answer})
        except (ValueError, subprocess.SubprocessError):
            pass  # The response may have been lost. The durable gate receipt decides the outcome.
        if path.is_file():
            accepted = json.loads(path.read_text()).get("answer")
    if accepted != answer:
        raise ValueError("Readback could not confirm this answer on the same gate.")
    unblocked = block_id is not None and kb.unblock_task(conn, task.id, expected_block_id=block_id)
    return {"card": task.id, "run": rid, "gate": "owner", "graph_revision": revision,
            "accepted": True, "unblocked": unblocked}
