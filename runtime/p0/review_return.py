"""Classify a managed review finding before Kanban closes the active review."""

import re

from . import candidate, need, operator_review_config, review_handoff, unchanged


EVENT = "dev_profiles_p0_review_finding"
FINDING_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}")


def finding_receipt(conn, kb, task_id, run_id, identifiers, reason):
    events = kb.list_events(conn, task_id)
    current = {event.kind: event.payload for event in events if event.run_id == run_id}
    launch = current.get("dev_profiles_p0_started") or {}
    if "candidate_id" not in launch:
        need(identifiers == (None, None), "Finding IDs require a managed P0 review of a candidate.")
        return None

    run = kb.get_run(conn, run_id)
    need(run and run.profile == "reviewer" and "owner_admitted" in current,
         "Finding IDs require the admitted reviewer of this candidate.")
    criterion_id, finding_id = identifiers
    need(all(isinstance(value, str) and FINDING_ID.fullmatch(value) for value in identifiers),
         "Supply stable criterion_id and finding_id with the observed review finding.")
    task = kb.get_task(conn, task_id)
    handoff = review_handoff(conn, kb, task)
    need(launch["candidate_id"] == handoff["candidate_id"], "The reviewer owns a different candidate.")
    unchanged(task.workspace_path, handoff)
    rules_ref, _ = candidate.rules(task.workspace_path, operator_review_config())
    need(rules_ref == launch.get("rules_ref") == handoff["rules_ref"],
         "The trusted base changed during review.")

    previous = next((event for event in reversed(events) if event.kind == EVENT
                     and (event.payload or {}).get("criterion_id") == criterion_id
                     and (event.payload or {}).get("finding_id") == finding_id), None)
    receipt = {"criterion_id": criterion_id, "finding_id": finding_id, "reason": reason,
               "candidate_id": handoff["candidate_id"], "handoff_run_id": handoff["handoff_run_id"],
               "outcome": "returned"}
    if previous and previous.payload["outcome"] == "returned":
        receipt.update(
            outcome="owner_input",
            previous_run_id=previous.run_id,
            owner_question=(f"Вопрос владельцу по критерию {criterion_id}, замечание {finding_id}. "
                            f"Наблюдение повторилось: {reason}\n\n"
                            "Подтверждаете указанное исправление или нужно уточнить ожидаемое поведение?"),
        )
    return receipt
