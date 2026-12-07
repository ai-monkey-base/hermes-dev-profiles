"""Verify repeat findings in a real managed reviewer turn on a local fixture."""

import json
from pathlib import Path

from p0_smoke import FAKE, HOME, ROOT, cli, command, configure, create_card, dispatch

from dev_profiles_p0 import implementation_status
from dev_profiles_p0.review_return import EVENT
from hermes_cli import kanban_db as kb
from hermes_cli.kanban_db_connect import connect_closing
from hermes_cli.kanban_db_dispatch import dispatch_once


CRITERION = "total-in-rub"
AMOUNT = "rounding-amount"
CURRENCY = "currency-unit"


def fixture(name):
    root = ROOT / name
    root.mkdir()
    command("git", "init", "-q", cwd=root)
    (root / "AGENTS.md").write_text("The total for this example is 42 RUB.\n")
    (root / "total.txt").write_text("amount=42\ncurrency=RUB\n")
    command("git", "add", ".", cwd=root)
    command("git", "-c", "user.name=P0 fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", "Approved rules", cwd=root)
    return root, command("git", "rev-parse", "HEAD", cwd=root)


def handoff(server, card, root, amount, unit, note):
    content = f"amount={amount}\ncurrency={unit}\nnote={note}\n"
    server.push(FAKE.ToolCall("read_file", {"path": "total.txt"}),
                FAKE.ToolCall("write_file", {"path": "total.txt", "content": content}),
                FAKE.ToolCall("kanban_request_review", {
                    "reviewer": "reviewer", "summary": "Prepared a candidate for review.",
                    "metadata": {"changed_files": ["total.txt"], "candidate_inputs": ["total.txt"]},
                }), FAKE.Text("Handed off."))
    dispatch(card, "review")
    assert (root / "total.txt").read_text() == content


def return_finding(server, card, finding, reason, status, observed):
    offset = len(server.main_requests())
    server.push(FAKE.ToolCall("read_file", {"path": "total.txt"}),
                FAKE.ToolCall("kanban_request_changes", {
                    "criterion_id": CRITERION, "finding_id": finding, "reason": reason,
                }), FAKE.Text("Review verdict recorded."))
    dispatch(card, status)
    assert any(observed in message["content"]
               for frame in server.main_requests()[offset:] for message in frame["messages"]
               if message["role"] == "tool")
    with connect_closing(board="default") as conn:
        run = kb.latest_run(conn, card)
        event, = [e for e in kb.list_events(conn, card) if e.kind == EVENT and e.run_id == run.id]
        assert event.payload["criterion_id"] == CRITERION and event.payload["finding_id"] == finding
        assert event.payload["reason"] == reason
        assert run.profile == "reviewer"
        return run.id, event.payload


def repeat_scenario(server, root):
    card = create_card("Repeat the same rounding finding", "developer", root)
    handoff(server, card, root, 41, "RUB", "first")
    first, returned = return_finding(server, card, AMOUNT, "Amount is 41. Round the total to 42.",
                                     "ready", "amount=41")
    assert returned["outcome"] == "returned"
    handoff(server, card, root, 41, "RUB", "second")
    second, escalated = return_finding(server, card, AMOUNT, "The total still reads 41 instead of 42.",
                                       "blocked", "amount=41")
    question = escalated["owner_question"]
    assert escalated["outcome"] == "owner_input" and escalated["previous_run_id"] == first
    assert escalated["candidate_id"] != returned["candidate_id"]
    assert CRITERION in question and AMOUNT in question and escalated["reason"] in question and question.endswith("?")
    with connect_closing(board="default") as conn:
        task = kb.get_task(conn, card)
        run = kb.latest_run(conn, card)
        events = kb.list_events(conn, card)
        block, = [event for event in events if event.kind == "blocked" and event.run_id == second]
        assert block.payload["reason"] == question == run.summary
        assert block.payload["source_status"] == "review"
        assert task.assignee == "reviewer" and task.block_kind == "needs_input"
        assert len([event for event in events if event.kind == "changes_requested"]) == 1
        dispatch_once(conn, board="default", max_spawn=1)
        assert kb.get_task(conn, card).status == "blocked"
        assert kb.latest_run(conn, card).id == second
        assert kb.unblock_task(conn, card)
        assert kb.get_task(conn, card).status == "review"
    return_finding(server, card, AMOUNT, "The same amount still needs an adjustment.", "ready", "amount=41")
    handoff(server, card, root, 41, "RUB", "after-owner-unblock")
    triage_run, triage = return_finding(server, card, AMOUNT, "The amount is still 41 after the new handoff.",
                                       "triage", "amount=41")
    with connect_closing(board="default") as conn:
        task = kb.get_task(conn, card)
        loop, = [event for event in kb.list_events(conn, card)
                 if event.kind == "block_loop_detected" and event.run_id == triage_run]
        assert task.block_recurrences == loop.payload["recurrences"] == 2
        assert loop.payload["reason"] == triage["owner_question"]
    return {"card": card, "first_review_run": first, "second_review_run": second,
            "owner_question": question, "criterion_id": CRITERION, "finding_id": AMOUNT,
            "first_candidate": returned["candidate_id"], "second_candidate": escalated["candidate_id"],
            "triage_run": triage_run, "block_recurrences": 2}


def distinct_scenario(server, root):
    card = create_card("Different findings under the same criterion", "developer", root)
    handoff(server, card, root, 41, "RUB", "first")
    first, returned = return_finding(server, card, AMOUNT, "Amount is 41. Round the total to 42.",
                                     "ready", "amount=41")
    handoff(server, card, root, 42, "USD", "second")
    second, distinct = return_finding(server, card, CURRENCY, "Amount is correct. Use RUB instead of USD.",
                                      "ready", "currency=USD")
    assert returned["outcome"] == distinct["outcome"] == "returned"
    assert returned["finding_id"] != distinct["finding_id"] and "owner_question" not in distinct
    handoff(server, card, root, 42, "RUB", "corrected")
    server.push(FAKE.ToolCall("read_file", {"path": "total.txt"}),
                FAKE.ToolCall("kanban_complete", {"summary": "42 RUB confirmed.",
                                               "metadata": {"review_outcome": "approved"}}),
                FAKE.Text("Approved."))
    dispatch(card, "done")
    with connect_closing(board="default") as conn:
        assert implementation_status(conn, card)["delivery"] == "awaiting_qa_assignment"
        assert len([e for e in kb.list_events(conn, card) if e.kind == "changes_requested"]) == 2
        approved = kb.latest_run(conn, card).id
    return {"card": card, "criterion_id": CRITERION, "findings": [AMOUNT, CURRENCY],
            "return_runs": [first, second], "approved_run": approved}


def main():
    assert HOME.resolve().is_relative_to(ROOT) and not HOME.exists(), "Use a fresh isolated Hermes Home."
    HOME.mkdir()
    repo = Path(__file__).resolve().parents[1]
    for role in ("developer", "reviewer"):
        cli("profile", "install", str(repo / "pilots/p0/profiles" / role), "--yes")
    repeated, repeat_rules = fixture("same-finding")
    different, different_rules = fixture("new-finding")
    settings = {"auth": {"adopt_external_logins": False}}
    with FAKE.FakeLLMServer() as server:
        configure(None, server, {**settings, "kanban": {"dispatch_in_gateway": False}})
        configure("developer", server, settings)
        configure("reviewer", server, {**settings, "dev_profiles_p0": {"review_bases": {
            str(repeated): {"commit": repeat_rules, "rules": ["AGENTS.md"]},
            str(different): {"commit": different_rules, "rules": ["AGENTS.md"]},
        }}})
        cli("-p", "reviewer", "skills", "reset", "sdlc-review", "--restore", "--yes")
        cli("kanban", "init")
        print(json.dumps({"repeat": repeat_scenario(server, repeated),
                          "different": distinct_scenario(server, different)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
