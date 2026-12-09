"""Verify combined delivery against the pinned Hermes and Workflows runner."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import sys
import time

import p0_smoke as support
from dev_profiles_p0 import candidate as candidate_snapshot, implementation_status, qa_create
from dev_profiles_p0.p1 import parallel, planning, workflow
from hermes_cli import kanban_db as kb
from hermes_cli.kanban_db_connect import connect_closing
from hermes_cli.kanban_db_dispatch import dispatch_once


ROOT, APP, FAKE = support.ROOT, support.PREPARED, support.FAKE
REPO = Path(__file__).resolve().parents[1]
ENGINE = Path(os.environ["PYTHONPATH"]).resolve()
CASES = {"unit": "42", "integration": "1", "load": "192"}
IDS = dict(zip(CASES, ("C1", "C2", "C3"), strict=True))
MEASUREMENT = {"command": "python3 -B qa.py load", "signal": "requests and errors in the output",
               "threshold": "192 requests and 0 errors", "negative_control": "41 is rejected as the rounded result",
               "cleanup": "Fixture directory removed"}
CRITERIA = [{"id": name, "expected": f"The {path} check passes with the approved value.",
             "negative": "Wrong value", "control": "Baseline", "source": "AGENTS.md",
             **({"measurement": MEASUREMENT} if path == "load" else {})}
            for path, name in IDS.items()]
PARTS = [{"id": path, "title": f"Edit {path}.txt", "scope": f"Edit only {path}.txt.",
          "write_paths": [f"{path}.txt"],
          "verification_paths": [f"{path}.txt", "qa.py", "release.txt",
                                 *({"unit": ["integration.txt"], "integration": ["unit.txt"]}.get(path, []))],
          "criteria": [criterion], "after": []}
         for path, criterion in IDS.items()]
RECEIPTS = ROOT / "parallel-checks"


def dispatch_batch():
    with connect_closing(board="default") as conn:
        dispatch_once(conn, board="default", max_spawn=3, max_in_progress=3,
                      max_in_progress_per_profile=3)


def finished_attempts(cards, status):
    for card in cards.values():
        support.wait_card(card, status)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        with connect_closing(board="default") as conn:
            runs = {case: kb.latest_run(conn, card) for case, card in cards.items()}
            if all(run and any(event.kind == "worker_result" and event.run_id == run.id
                               for event in kb.list_events(conn, cards[case]))
                   for case, run in runs.items()):
                return runs
        time.sleep(0.1)
    raise AssertionError(f"Workers did not finalize their attempts: {cards}")


def observed_starts(cards):
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        paths = {case: RECEIPTS / f"{case}.start.json" for case in cards}
        if all(path.is_file() for path in paths.values()):
            with connect_closing(board="default") as conn:
                running = {case: kb.get_task(conn, card) for case, card in cards.items()}
                assert all(task.status == "running" and task.workspace_path == str(APP)
                           for task in running.values()), running
                assert len({task.current_run_id for task in running.values()}) == len(cards)
            return {case: {"admitted_run_id": running[case].current_run_id,
                           **json.loads(path.read_text())} for case, path in paths.items()}
        time.sleep(0.05)
    raise AssertionError("The three managed workers did not reach their check barrier.")


def main():
    APP.mkdir()
    RECEIPTS.mkdir()
    support.command("git", "init", "-q", cwd=APP)
    (APP / "AGENTS.md").write_text("Own files only. Review and QA use the specified checkout.\n")
    for path in ("unit.txt", "integration.txt", "load.txt", "extra.txt"):
        (APP / path).write_text("before\n")
    (APP / "release.txt").write_text("fixture-release-42\n")
    shutil.copyfile(REPO / "tests" / "fixtures" / "p1_parallel_checks.py", APP / "qa.py")
    support.command("git", "add", ".", cwd=APP)
    support.command("git", "-c", "user.name=P1", "-c", "user.email=fixture@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "approved fixture", cwd=APP)
    base = support.command("git", "rev-parse", "HEAD", cwd=APP)
    wrapper = ROOT / "hermes"
    wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m hermes_cli.main "$@"\n')
    wrapper.chmod(0o700)
    phase = {"operation": None}
    part_cards = {}
    request = {"mode": "plan_delivery", "request_id": "p1-combined", "title": "Three independent checks",
               "workspace": str(APP), "request": "Prepare the unit, integration and load checks separately.",
               "route_inputs": {"design": False, "paths": [f"{case}.txt" for case in CASES]}}
    commands = {key: f"python3 -B qa.py {key}" for key in (*CASES, "all")}
    unrelated = "printf unrelated"
    stand = {"environment": "stand", "target_version": "fixture-release-42",
             "observation": "192 requests passed", "cleanup": "Fixture directory removed"}

    def done_qa(ids, cmd, observation=None):
        evidence = [{"criterion_id": item, "command": cmd, "cwd": str(APP), "exit": 0} for item in ids]
        if observation is not None:
            metrics = json.loads(json.loads(observation)["output"].splitlines()[-1])["load"]
            load = next(row for row in evidence if row["criterion_id"] == IDS["load"])
            load["measurement"] = {
                "observed": f"{metrics['requests']} requests and {metrics['errors']} errors",
                "negative_observed": f"Rounded result is {metrics['negative_result']}, not 41",
                "cleanup_observed": f"Cleanup exit {metrics['cleanup_exit']}",
            }
        return FAKE.ToolCall("kanban_complete", {"summary": "Executed checks", "metadata": {
            "test_outcome": "passed", "evidence": evidence,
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
                data.update(status="ready", decision="Independent files.", verification=["Run all three checks"],
                            parts=PARTS, reason="Plan verified",
                            checks=[{"criterion_id": key, "command": commands[case], "environment": "local",
                                     "combined_command": commands["all"], **(stand if case == "load" else {})}
                                    for case, key in IDS.items()])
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
            if not replies:
                return FAKE.ToolCall("kanban_show", {})
            case = json.loads(replies[0])["task"]["title"].removeprefix("Edit ").removesuffix(".txt")
            path = case + ".txt"
            if len(replies) == 1:
                return FAKE.ToolCall("read_file", {"path": path})
            if len(replies) == 2:
                if case == "integration":
                    support.wait_card(part_cards["unit"], "review")
                    with connect_closing(board="default") as conn:
                        _, handoff = parallel.handoff(conn, kb, part_cards["unit"])
                        assert handoff["pending_review"], handoff
                        assert kb.claim_review_task(conn, part_cards["unit"]) is None
                return FAKE.ToolCall("write_file", {"path": "extra.txt", "content": "out of scope\n"})
            if case == "unit" and len(replies) == 3:
                assert "Write outside the planned scope" in replies[-1], replies[-1]
                return FAKE.ToolCall("patch", {"patch": "*** Begin Patch\n"
                                                       "*** Move File: unit.txt -> forbidden.txt\n*** End Patch"})
            if len(replies) == 3 + (case == "unit"):
                assert "Write outside the planned scope" in replies[-1], replies[-1]
                return FAKE.ToolCall("write_file", {"path": path, "content": CASES[case] + "\n"})
            if len(replies) == 4 + (case == "unit"):
                return FAKE.ToolCall("kanban_request_review", {"reviewer": "reviewer", "summary": "Prepared",
                    "metadata": {"changed_files": [path], "candidate_inputs": [path, "qa.py", "release.txt"]}})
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
        elif op == "part_qa":
            if not replies:
                return FAKE.ToolCall("kanban_show", {})
            case = json.loads(replies[0])["task"]["title"].removeprefix("Part QA: ")
            if case == "load":
                assert "192 requests and 0 errors" in texts and "Fixture directory removed" in texts
            if len(replies) == 1:
                return FAKE.ToolCall("terminal", {"command": commands[case]})
            if len(replies) == 2:
                assert json.loads(replies[-1])["exit_code"] == 0, replies[-1]
                return done_qa([IDS[case]], commands[case], replies[-1] if case == "load" else None)
        elif op == "combined_qa":
            cmd = commands["all"]
            assert "192 requests and 0 errors" in texts and commands["all"] in texts
            if not replies:
                return FAKE.ToolCall("terminal", {"command": unrelated})
            if len(replies) == 1:
                return done_qa(list(IDS.values()), unrelated)
            if "differs from the planned verification check" in replies[-1]:
                return FAKE.ToolCall("terminal", {"command": cmd})
            if "must cover every planned criterion" in replies[-1]:
                return done_qa(list(IDS.values()), cmd)
            if "passed QA needs the measured signal" in replies[-1]:
                return done_qa(list(IDS.values()), cmd, replies[2])
            if len(replies) == 3:
                return done_qa([IDS["unit"]], cmd)
        return FAKE.Text("Recorded.")

    with FAKE.FakeLLMServer(respond) as server:
        local_credentials = {"auth": {"adopt_external_logins": False}}
        support.configure(None, server, {**local_credentials, "kanban": {"dispatch_in_gateway": False}})
        support.configure("orchestrator", server, {**local_credentials, "plugins": {
            "enabled": ["kanban-intake"], "entries": {"kanban-intake": {
                "board": "default", "workspaces": [str(APP)],
            }},
        }})
        support.configure("planner", server, {**local_credentials, "platform_toolsets": {"cli": ["todo"]}, "plugins": {
            "enabled": ["p1-delivery", "hermes-workflows"], "entries": {
                "hermes-workflows": {"settings": {"hermes_bin": str(wrapper)}},
            },
        }, "dev_profiles_p1": {"read_resources": {str(APP): {
            "read_paths": [f"{case}.txt" for case in CASES], "rules_commit": base, "rule_paths": ["AGENTS.md"],
        }}}})
        support.configure("developer", server, local_credentials)
        for role in ("analyst", "architect"):
            support.configure(role, server, {**local_credentials, "platform_toolsets": {"cli": ["todo"]}})
        support.configure("reviewer", server, {**local_credentials, "dev_profiles_p0": {"review_bases": {
            str(APP): {"commit": base, "rules": ["AGENTS.md"]},
        }}})
        support.configure("tester", server, {**local_credentials, "dev_profiles_p0": {"test_commands": {
            str(APP): [*commands.values(), unrelated],
        }}})
        support.cli("-p", "reviewer", "skills", "reset", "sdlc-review", "--restore", "--yes")
        support.cli("kanban", "init")
        support.cli("-p", "orchestrator", "chat", "-Q", "-q", "Prepare all three checks.")
        plan = support.last_tool(server.main_requests()[-1])["card_id"]
        support.dispatch(plan, "done")
        with connect_closing(board="default") as conn:
            receipt = kb.latest_run(conn, plan).metadata["dev_profiles_p1"]
            parts = workflow.bound_parts(conn, kb, kb.get_task(conn, plan), receipt)
            part_cards.update({part["id"]: task.id for part, task in parts})
            assert part_cards.keys() == CASES.keys()

        def progress():
            with connect_closing(board="default") as conn:
                return workflow.delivery_progress(conn, kb, plan, receipt)

        phase["operation"] = "edit"
        dispatch_batch()
        authors = finished_attempts(part_cards, "review")
        assert (APP / "extra.txt").read_text() == "before\n"
        assert not (APP / "forbidden.txt").exists()
        for case, expected in CASES.items():
            assert (APP / f"{case}.txt").read_text() == expected + "\n"
            assert (authors[case].metadata or {})["changed_files"] == [f"{case}.txt"]
        phase["operation"] = "review"
        dispatch_batch()
        finished_attempts(part_cards, "done")
        with connect_closing(board="default") as conn:
            unit = part_cards["unit"]
            events = kb.list_events(conn, unit)
            assert any(event.kind == parallel.WAIT and part_cards["integration"] in event.payload["reason"]
                       for event in events)
            _, handoff = parallel.handoff(conn, kb, unit)
            assert not handoff.get("pending_review") and "integration.txt" in handoff["inputs"]
            assert candidate_snapshot.observe(str(APP), handoff["inputs"])["candidate_id"] == handoff["candidate_id"]
        inputs = [".", *(path for run in authors.values()
                         for path in run.metadata["dev_profiles_p0"]["inputs"])]
        shared = candidate_snapshot.observe(str(APP), inputs)
        qa_cards = {case: qa_create("default", card, f"Part QA: {case}")["card_id"]
                    for case, card in part_cards.items()}
        assert progress()["delivery"] == "awaiting_parts_qa"
        phase["operation"] = "part_qa"
        dispatch_batch()
        kb.create_board("competing-work")
        with connect_closing(board="competing-work") as other:
            def competing_card(name):
                path = name + ".txt"
                card = kb.create_task(other, title=name, assignee="developer", created_by="planner",
                                      workspace_kind="dir", workspace_path=str(APP), board="competing-work",
                                      idempotency_key=f"p1-part:competing:{name}")
                with kb.write_txn(other):
                    kb._append_event(other, card, parallel.PART,
                                     {"plan_contract": planning.SCOPED_VERSION, "source_plan": card,
                                      "write_paths": [path], "verification_paths": [path]})
                return card

            collision = competing_card("unit")
            independent = competing_card("extra")
            assert kb.claim_task(other, collision) is None
            independent_run = kb.claim_task(other, independent).current_run_id
        try:
            starts = observed_starts(qa_cards)
            assert candidate_snapshot.observe(str(APP), inputs) == shared
            (RECEIPTS / "release-checks").touch()
            finished_attempts({case: qa_cards[case] for case in ("unit", "integration")}, "done")
            with connect_closing(board="default") as conn:
                assert kb.get_task(conn, qa_cards["load"]).status == "running"
                assert not any((task.idempotency_key or "").startswith("p1-combined:")
                               for task in kb.list_tasks(conn))
            assert progress()["delivery"] == "awaiting_parts_qa"
        finally:
            for flag in ("release-checks", "release-load"):
                (RECEIPTS / flag).touch()
        qa_attempts = finished_attempts(qa_cards, "done")
        assert candidate_snapshot.observe(str(APP), inputs) == shared
        assert progress()["delivery"] == "awaiting_combined_candidate"
        with connect_closing(board="default") as conn:
            dispatch_once(conn, board="default", max_spawn=1, max_in_progress=3)
            assert not any((task.idempotency_key or "").startswith("p1-combined:") for task in kb.list_tasks(conn))
        with connect_closing(board="competing-work") as other:
            assert kb.block_task(other, independent, reason="End unrelated write",
                                 expected_run_id=independent_run)
        checks = {}
        for case, run in qa_attempts.items():
            assert run.id == starts[case]["admitted_run_id"]
            result = json.loads((RECEIPTS / f"{case}.result.json").read_text())
            checks[case] = {"part_card": part_cards[case], "qa_card": qa_cards[case],
                            "author_run_id": authors[case].id, "run_id": run.id,
                            "worker_start": run.started_at, "worker_end": run.ended_at,
                            **starts[case], **result}
        overlap_ns = min(check["ended_ns"] for check in checks.values()) - max(
            check["started_ns"] for check in checks.values())
        assert overlap_ns > 0 and len({run.id for run in qa_attempts.values()}) == 3
        assert len({check["pid"] for check in checks.values()}) == 3
        assert max(run.started_at for run in qa_attempts.values()) <= min(
            run.ended_at for run in qa_attempts.values())
        phase["operation"] = "assemble"
        with connect_closing(board="default") as conn:
            assert not any((task.idempotency_key or "").startswith("p1-combined:") for task in kb.list_tasks(conn))
            dispatch_once(conn, board="default", max_spawn=1, max_in_progress=3)
        created = progress()
        combined = created["combined_card_id"]
        candidate = created["combined"]["candidate_id"]
        assert candidate == shared["candidate_id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            retries = pool.map(lambda _: json.loads(support.command(
                sys.executable, REPO / "scripts/p1", "--engine", ENGINE, "assemble", plan)), range(2))
            assert all(row["reused"] and row["combined_card_id"] == combined for row in retries)

        support.wait_card(combined, "review")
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
        with connect_closing(board="competing-work") as other:
            resumed = kb.claim_task(other, collision)
            assert resumed is not None
            assert kb.block_task(other, collision, reason="End overlap fixture",
                                 expected_run_id=resumed.current_run_id)
        assert set(item["criterion_id"] for item in final["combined"]["evidence"]) == set(IDS.values())
        measured = next(item for item in final["combined"]["evidence"] if item["criterion_id"] == IDS["load"])
        assert measured["measurement"]["observed"] == MEASUREMENT["threshold"]
        assert set(json.loads((RECEIPTS / "combined-result.json").read_text())) == CASES.keys()
        responses = [message["content"] for record in server.main_requests()[start:]
                     for message in record["messages"] if message["role"] == "tool"]
        assert any("differs from the planned verification check" in response for response in responses)
        assert any("must cover every planned criterion" in response for response in responses)
        phase["operation"] = "status"
        support.cli("-p", "orchestrator", "chat", "-Q", "-q", "Read the combined delivery.")
        outcome = support.last_tool(server.main_requests()[-1])
        assert outcome["delivery"] == "qa_passed" and outcome["combined_card_id"] == combined
        print("Three parallel checks spawned one aggregate; independent review and QA verified all criteria.",
              flush=True)

        extra = APP / "extra.txt"
        extra.write_text("changed outside old part inputs\n")
        assert progress()["delivery"] == "awaiting_combined_candidate"
        with connect_closing(board="default") as conn:
            assert implementation_status(conn, combined)["delivery"] == "review_required"
        changed = json.loads(support.command(sys.executable, REPO / "scripts/p1", "--engine", ENGINE,
                                             "assemble", plan))
        assert not changed["reused"] and changed["candidate_id"] != candidate
        assert changed["combined_card_id"] != combined and progress()["delivery"] == "in_progress"
        # A fresh assembly must not inherit the previous candidate's QA while it awaits review.
        with connect_closing(board="default") as conn:
            replacement = changed["combined_card_id"]
            assert not kb.child_ids(conn, replacement)
            writer = kb.create_task(conn, title="New development sharing the checkout", assignee="developer",
                                    workspace_kind="dir", workspace_path=str(APP), project_id="")
            assert kb.claim_task(conn, writer) is None
            waits = [event.payload["reason"] for event in kb.list_events(conn, writer)
                     if event.kind == parallel.WAIT]
            assert waits == [f"Checkout is frozen for final verification of {replacement}."], waits
        extra.write_text("before\n")
        assert progress()["delivery"] == "qa_passed"
        with connect_closing(board="default") as conn:
            claimed = kb.claim_task(conn, writer)
            assert claimed is not None, "A stale assembly still reserves the checkout."
            assert kb.get_task(conn, replacement).status == "ready"
            assert kb.block_task(conn, writer, reason="End checkout reservation fixture",
                                 expected_run_id=claimed.current_run_id)
            assert kb.archive_task(conn, parts[0][1].id)
        assert progress()["delivery"] == "awaiting_parts_qa"
        print("A different combined tree and an archived required part cannot reuse the accepted delivery.", flush=True)
        with connect_closing(board="default") as conn:
            review_run = kb.latest_run(conn, combined).id
            qa_run = kb.latest_run(conn, qa["card_id"]).id
        print(json.dumps({"workspace": str(APP), "plan": plan, "checks": checks, "overlap_ns": overlap_ns,
                          "combined_card": combined, "combined_candidate_id": candidate,
                          "combined_review_run": review_run, "combined_qa_card": qa["card_id"],
                          "combined_qa_run": qa_run, "combined_criteria": list(IDS.values()),
                          "stale_rejected": True, "replacement": changed}, ensure_ascii=False))


if __name__ == "__main__":
    main()
