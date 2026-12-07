"""Verify combined delivery against the pinned Hermes and Workflows runner."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys

import p0_smoke as support
from dev_profiles_p0 import implementation_status, qa_create
from dev_profiles_p0.p1 import workflow
from hermes_cli import kanban_db as kb
from hermes_cli.kanban_db_connect import connect_closing


ROOT, APP, FAKE = support.ROOT, support.PREPARED, support.FAKE
REPO = Path(__file__).resolve().parents[1]
ENGINE = Path(os.environ["PYTHONPATH"]).resolve()
CRITERIA = [{"id": name, "expected": f"File {path}.txt has the expected value.",
             "negative": "Wrong value", "control": "Baseline", "source": "AGENTS.md"}
            for name, path in (("C1", "alpha"), ("C2", "beta"))]
PARTS = [{"id": path, "title": f"Edit {path}.txt", "scope": f"Edit only {path}.txt.",
          "criteria": [criterion], "after": []}
         for path, criterion in (("alpha", "C1"), ("beta", "C2"))]


def main():
    APP.mkdir()
    support.command("git", "init", "-q", cwd=APP)
    (APP / "AGENTS.md").write_text("Own files only. Review and QA use the specified checkout.\n")
    for path in ("alpha.txt", "beta.txt", "extra.txt"):
        (APP / path).write_text("before\n")
    (APP / "qa.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "paths = ('alpha', 'beta') if sys.argv[1] == 'both' else (sys.argv[1],)\n"
        "assert all(Path(name + '.txt').read_text() == 'after\\n' for name in paths)\n"
        "print('Current candidate passed.')\n"
    )
    support.command("git", "add", ".", cwd=APP)
    support.command("git", "-c", "user.name=P1", "-c", "user.email=fixture@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "approved fixture", cwd=APP)
    base = support.command("git", "rev-parse", "HEAD", cwd=APP)
    wrapper = ROOT / "hermes"
    wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m hermes_cli.main "$@"\n')
    wrapper.chmod(0o700)
    phase = {"operation": None, "path": None}
    request = {"mode": "plan_delivery", "request_id": "p1-combined", "title": "Two independent changes",
               "workspace": str(APP), "request": "Update alpha and beta separately.",
               "route_inputs": {"design": False, "paths": ["alpha.txt", "beta.txt"]}}
    commands = {key: f"python3 qa.py {key}" for key in ("alpha", "beta", "both")}

    def done_qa(ids, cmd):
        return FAKE.ToolCall("kanban_complete", {"summary": "Executed checks", "metadata": {
            "test_outcome": "passed", "evidence": [
                {"criterion_id": item, "command": cmd, "cwd": str(APP), "exit": 0} for item in ids
            ],
        }})

    def respond(record):
        body = record["body"]
        texts = "\n".join(str(m.get("content")) for m in body["messages"] if m["role"] in {"user", "system"})
        replies = [m["content"] for m in body["messages"] if m["role"] == "tool"]
        names = {item["function"]["name"] for item in body.get("tools", [])}
        if "orchestrator_submit" in names:
            if replies:
                return FAKE.Text("Receipt.")
            if phase["operation"] == "status":
                return FAKE.ToolCall("orchestrator_status", {"request_id": request["request_id"]})
            return FAKE.ToolCall("orchestrator_submit", request)
        if "Выполни этап планирования" in texts:
            data = {"criteria": CRITERIA}
            if "Собери итог плана" in texts:
                data.update(status="ready", decision="Independent files.", verification=["Check both"],
                            parts=PARTS, reason="Plan verified")
            elif "Задай один конкретный вопрос" in texts:
                data.update(decision="Independent files.", question="")
            else:
                data["questions"] = []
            return FAKE.Text(json.dumps(data, ensure_ascii=False))
        if "run_p1_workflow" in names:
            result = json.loads(replies[-1]) if replies else {}
            if result.get("error"):
                return FAKE.ToolCall("kanban_block", {"reason": result["error"]})
            if result.get("state") in {"done", "blocked", "needs_owner"}:
                return FAKE.Text("Plan recorded.")
            return FAKE.ToolCall("run_p1_workflow", {})
        op = phase["operation"]
        if op == "edit":
            path = phase["path"] + ".txt"
            if not replies:
                return FAKE.ToolCall("read_file", {"path": path})
            if len(replies) == 1:
                return FAKE.ToolCall("write_file", {"path": path, "content": "after\n"})
            if len(replies) == 2:
                return FAKE.ToolCall("kanban_request_review", {"reviewer": "reviewer", "summary": "Prepared",
                    "metadata": {"changed_files": [path], "candidate_inputs": [path, "qa.py"]}})
        elif op == "assemble":
            if not replies:
                assert "Сборка проверена адаптером" in texts and "kanban_request_review" in names
                assert not names & {"terminal", "write_file", "patch"}, names
                if "kanban_create" in names:
                    return FAKE.ToolCall("kanban_create", {"title": "Forbidden assembly child"})
            if not replies or "Only the review handoff" in replies[-1]:
                return FAKE.ToolCall("kanban_request_review", {"reviewer": "reviewer", "summary": "Shared checkout"})
        elif op == "review" and not replies:
            return FAKE.ToolCall("kanban_complete", {"summary": "Reviewed", "metadata": {"review_outcome": "approved"}})
        elif op in {"part_qa", "combined_qa"}:
            key = phase["path"] if op == "part_qa" else "both"
            cmd = commands[key]
            if not replies:
                return FAKE.ToolCall("terminal", {"command": cmd})
            if op == "combined_qa" and "lacks evidence for criteria" in replies[-1]:
                return done_qa(["C1", "C2"], cmd)
            if len(replies) == 1:
                return done_qa(["C2" if key == "beta" else "C1"], cmd)
        return FAKE.Text("Recorded.")

    with FAKE.FakeLLMServer(respond) as server:
        support.configure(None, server, {"kanban": {"dispatch_in_gateway": False}})
        support.configure("orchestrator", server, {"plugins": {
            "enabled": ["kanban-intake"], "entries": {"kanban-intake": {
                "board": "default", "workspaces": [str(APP)],
            }},
        }})
        support.configure("planner", server, {"plugins": {
            "enabled": ["p1-delivery", "hermes-workflows"], "entries": {
                "hermes-workflows": {"settings": {"hermes_bin": str(wrapper)}},
            },
        }, "dev_profiles_p1": {"read_resources": {str(APP): {
            "read_paths": ["alpha.txt", "beta.txt"], "rules_commit": base, "rule_paths": ["AGENTS.md"],
        }}}})
        for role in ("analyst", "architect", "developer"):
            support.configure(role, server, {})
        support.configure("reviewer", server, {"dev_profiles_p0": {"review_bases": {
            str(APP): {"commit": base, "rules": ["AGENTS.md"]},
        }}})
        support.configure("tester", server, {"dev_profiles_p0": {"test_commands": {
            str(APP): list(commands.values()),
        }}})
        support.cli("-p", "reviewer", "skills", "reset", "sdlc-review", "--restore", "--yes")
        support.cli("kanban", "init")
        support.cli("-p", "orchestrator", "chat", "-Q", "-q", "Implement two changes.")
        plan = support.last_tool(server.main_requests()[-1])["card_id"]
        support.dispatch(plan, "done")
        with connect_closing(board="default") as conn:
            receipt = kb.latest_run(conn, plan).metadata["dev_profiles_p1"]
            parts = workflow.bound_parts(conn, kb, kb.get_task(conn, plan), receipt)
            assert len(parts) == 2
            with kb.write_txn(conn):
                conn.execute("UPDATE tasks SET priority=1 WHERE id=?", (parts[0][1].id,))

        def progress():
            with connect_closing(board="default") as conn:
                return workflow.delivery_progress(conn, kb, plan, receipt)

        for part, task in parts:
            phase.update(operation="edit", path=part["id"])
            support.dispatch(task.id, "review")
            phase["operation"] = "review"
            support.dispatch(task.id, "done")
        for part, task in parts:
            qa = qa_create("default", task.id, "Part QA")["card_id"]
            phase.update(operation="part_qa", path=part["id"])
            support.dispatch(qa, "done")
            if part["id"] == "alpha":
                assert progress()["delivery"] == "awaiting_parts_qa"
        created = progress()
        combined = created["combined_card_id"]
        candidate = created["combined"]["candidate_id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            retries = pool.map(lambda _: json.loads(support.command(
                sys.executable, REPO / "scripts/p1", "--engine", ENGINE, "assemble", plan)), range(2))
            assert all(row["reused"] and row["combined_card_id"] == combined for row in retries)

        phase["operation"] = "assemble"
        support.dispatch(combined, "review")
        with connect_closing(board="default") as conn:
            assert kb.latest_run(conn, combined).metadata["dev_profiles_p0"]["candidate_id"] == candidate
            assert set(kb.parent_ids(conn, combined)) == {task.id for _, task in parts}
            assert not any(task.title == "Forbidden assembly child" for task in kb.list_tasks(conn))
        try:
            qa_create("default", combined, "Premature QA")
        except ValueError as error:
            assert "completed review" in str(error), error
        else:
            raise AssertionError("The combined card admitted QA before its own review.")
        phase["operation"] = "review"
        support.dispatch(combined, "done")
        assert progress()["delivery"] == "awaiting_qa_assignment"
        qa = qa_create("default", combined, "Combined QA")
        assert qa["candidate_id"] == candidate
        phase["operation"] = "combined_qa"
        start = len(server.main_requests())
        support.dispatch(qa["card_id"], "done")
        final = progress()
        assert final["delivery"] == "qa_passed" and final["combined"]["candidate_id"] == candidate
        assert set(item["criterion_id"] for item in final["combined"]["evidence"]) == {"C1", "C2"}
        assert any("lacks evidence for criteria" in message["content"]
                   for record in server.main_requests()[start:] for message in record["messages"]
                   if message["role"] == "tool")
        phase["operation"] = "status"
        support.cli("-p", "orchestrator", "chat", "-Q", "-q", "Read the combined delivery.")
        outcome = support.last_tool(server.main_requests()[-1])
        assert outcome["delivery"] == "qa_passed" and outcome["combined_card_id"] == combined
        print("Two parts spawned one aggregate; managed review and independent QA verified all criteria.", flush=True)

        extra = APP / "extra.txt"
        extra.write_text("changed outside old part inputs\n")
        assert progress()["delivery"] == "awaiting_combined_candidate"
        with connect_closing(board="default") as conn:
            assert implementation_status(conn, combined)["delivery"] == "review_required"
        changed = json.loads(support.command(sys.executable, REPO / "scripts/p1", "--engine", ENGINE,
                                             "assemble", plan))
        assert not changed["reused"] and changed["candidate_id"] != candidate
        assert changed["combined_card_id"] != combined and progress()["delivery"] == "in_progress"
        extra.write_text("before\n")
        assert progress()["delivery"] == "qa_passed"
        with connect_closing(board="default") as conn:
            assert kb.archive_task(conn, parts[0][1].id)
        assert progress()["delivery"] == "awaiting_parts_qa"
        print("A different combined tree and an archived required part cannot reuse the accepted delivery.", flush=True)


if __name__ == "__main__":
    main()
