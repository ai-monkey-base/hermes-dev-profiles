"""Candidate approval through the authenticated Hermes Kanban dashboard."""

from . import review_handoff


def candidate_review(conn, kb, task):
    if task.status != "review":
        return None
    try:
        handoff = review_handoff(conn, kb, task)
    except ValueError:
        return None
    return {
        "handoff_run_id": handoff["handoff_run_id"],
        "candidate_id": handoff["candidate_id"],
        "workspace_path": task.workspace_path,
    }


def approve_candidate(conn, kb, task_id, handoff_run_id, candidate_id, evidence):
    from agent.redact import redact_sensitive_text

    evidence = evidence.strip()
    if not evidence:
        raise ValueError("Supply the evidence for this candidate review.")
    if not kb.complete_task(conn, task_id, summary=redact_sensitive_text(evidence, force=True),
                            p0_manual=(handoff_run_id, candidate_id, "webapp")):
        raise ValueError("The review was not accepted. Read the card before retrying.")
