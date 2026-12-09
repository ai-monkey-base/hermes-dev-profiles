"""P1 rehearsal with the pinned Hermes owner and real Workflows runners."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shlex
import threading
import time
from urllib.parse import urlsplit

import p0_smoke as support

from hermes_cli import kanban_db as kb
from hermes_cli.kanban_db_connect import connect_closing
from hermes_cli.kanban_db_dispatch import dispatch_once
from dev_profiles_p0 import implementation_status, qa_create
from dev_profiles_p0.p1 import bridge, workflow

ROOT, HOME, FAKE, APP = support.ROOT, support.HOME, support.FAKE, support.PREPARED
SHA = "a" * 40
CRITERIA = [{"id": "C1", "expected": "Return one result.", "negative": "Duplicate is rejected.",
             "control": "A distinct key is accepted.", "source": "approved.txt"}]
OWNER_AMENDMENT = {"expected": "Return one result, including for a zero limit."}
OWNER_ANSWER = json.dumps({"criteria_amendments": {"C1": OWNER_AMENDMENT}})
PART = {"id": "part-1", "title": "Implement the bound change", "scope": "Edit only approved.txt.",
        "criteria": ["C1"], "after": []}
CHANGE = "alfa-prc-app/src/main/java/Pilot.java"
MAP, SCENARIO = "alfa-prc", "inbox-unit"
REPO = Path(__file__).resolve().parents[1]


def build_fixture():
    spec = json.loads((REPO / "maps" / (MAP + ".json")).read_text())["scenarios"][SCENARIO]
    variant = spec["variants"][0]
    for path in [*variant["markers"], CHANGE]:
        marker = APP / path
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("before\n")
    methods = "".join(f'<testcase classname="{spec["junit_class"]}" name="{name}"/>'
                      for name in spec["expected_tests"])
    gradlew = APP / "gradlew"
    gradlew.write_text(
        f"#!/bin/sh\nset -eu\ntest \"$(cat {CHANGE})\" = after\n"
        f"mkdir -p {variant['junit']}\n"
        f"printf '%s\\n' '{f'<testsuite>{methods}</testsuite>'}' > {variant['junit']}/TEST-pilot.xml\n"
        "printf '%s\\n' '> Task :alfa-prc-app:test'\n"
    )
    gradlew.chmod(0o755)


class CI(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        repo = "/repos/pilot/example"
        responses = {
            f"{repo}/pulls/32": {"id": 32, "head": {"sha": SHA},
                                 "base": {"ref": "main", "sha": "b" * 40},
                                 "draft": False, "state": "open"},
            f"{repo}/branches/main/protection": {"required_status_checks": {
                "checks": [{"context": "tests", "app_id": 17}]}},
            f"{repo}/rules/branches/main": [],
            f"{repo}/commits/{SHA}/check-runs": {"check_runs": [
                {"id": 18, "name": "tests", "head_sha": SHA, "conclusion": "failure", "app": {"id": 17}}]},
            f"{repo}/commits/{SHA}/statuses": [],
        }
        path = urlsplit(self.path).path
        if path not in responses:
            self.send_error(404)
            return
        response = json.dumps(responses[path]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)


def tool_payload(body):
    for message in reversed(body["messages"]):
        if message["role"] == "tool":
            try:
                return json.JSONDecoder().raw_decode(message["content"].lstrip())[0]
            except (TypeError, ValueError):
                return {"error": "Provider tool message could not be decoded."}
    return None


def wait(card, state, timeout=100):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with connect_closing(board="default") as conn:
            record = kb.get_task(conn, card)
            if record and record.status == state:
                return kb.latest_run(conn, card)
            if record and record.status in ("blocked", "triage", "done") and state != "blocked":
                raise AssertionError((card, [(x.kind, x.payload) for x in kb.list_events(conn, card)]))
        time.sleep(0.2)
    with connect_closing(board="default") as conn:
        raise AssertionError((card, state, [(x.kind, x.payload) for x in kb.list_events(conn, card)]))


def dispatch(card, state):
    with connect_closing(board="default") as conn:
        dispatch_once(conn, board="default", max_spawn=1, max_in_progress=1)
    return wait(card, state)


def main():
    APP.mkdir()
    support.command("git", "init", "-q", cwd=APP)
    (APP / "AGENTS.md").write_text("P1_APPROVED_RULES\n")
    (APP / "approved.txt").write_text("P1_APPROVED_RESOURCE\n")
    (APP / "private.txt").write_text("P1_OUTSIDE_RESOURCE\n")
    build_fixture()
    support.command("git", "add", ".", cwd=APP)
    support.command("git", "-c", "user.name=P1", "-c", "user.email=p1@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "approved fixture", cwd=APP)
    base = support.command("git", "rev-parse", "HEAD", cwd=APP)
    index = (APP / ".git/index").read_bytes()
    fixture = ThreadingHTTPServer(("127.0.0.1", 0), CI)
    threading.Thread(target=fixture.serve_forever, daemon=True).start()
    current = {"request": None, "phase": None}
    verify = shlex.join([str(REPO / "scripts/p1"), "verify", "--map", MAP,
                         "--scenario", SCENARIO, "--checkout", str(APP),
                         "--output", str(ROOT / "mapped-qa.json")])
    unrelated = "printf unrelated"

    def complete_qa(command):
        return FAKE.ToolCall("kanban_complete", {"summary": "Local check ran", "metadata": {
            "test_outcome": "passed", "evidence": [{"criterion_id": "C1", "cwd": str(APP),
                                                    "command": command, "exit": 0}]}})

    def respond(record):
        body = record["body"]
        texts = "\n".join(str(message.get("content")) for message in body["messages"]
                          if message["role"] in {"user", "system"})
        last = tool_payload(body)
        tools = {item["function"]["name"] for item in body.get("tools", [])}
        if "orchestrator_submit" in tools:
            if current.get("status_card"):
                return (FAKE.ToolCall("orchestrator_status", {"card_id": current["status_card"]})
                        if last is None else FAKE.Text("Status read."))
            return FAKE.ToolCall("orchestrator_submit", current["request"]) if last is None else FAKE.Text("Receipt.")
        if "Выполни этап планирования" in texts:
            downstream = "Используй результаты предыдущих узлов и утверждённые правила" in texts
            assert ("P1_APPROVED_RESOURCE" in texts) == (not downstream)
            assert "P1_OUTSIDE_RESOURCE" not in texts and "P1_APPROVED_RULES" in texts
            assert "approved.txt" in texts and '"test_commands":' in texts
            if downstream:
                assert '"file_paths": ["approved.txt"]' in texts
            assert not tools & {"terminal", "patch", "write_file", "execute_code"}
            if '"route": "plan_delivery"' in texts:
                assert f'"map_id": "{MAP}"' in texts and f'"scenario": "{SCENARIO}"' in texts
            if "Собери итог плана" in texts:
                criteria = ([{**CRITERIA[0], **OWNER_AMENDMENT}] if "OWNER_QUESTION" in texts else CRITERIA)
                data = {"status": "ready", "criteria": criteria, "decision": "Keep the approved interface.",
                        "verification": ["Observe C1."], "parts": [] if '"route": "plan_only"' in texts
                        else [{**PART, "scope": f"Edit only {CHANGE}.", "write_paths": [CHANGE]}],
                        "reason": "Plan compiled from verified inputs."}
            elif "Задай один конкретный вопрос" in texts:
                data = {"criteria": CRITERIA, "decision": "Keep the approved interface.",
                        "question": "Проверить нулевой лимит?" if "OWNER_QUESTION" in texts else ""}
            elif "Определи вызывающие стороны" in texts:
                data = {"decision": "Keep the approved interface.", "sources": ["approved.txt"], "questions": []}
            else:
                data = {"criteria": CRITERIA, "questions": []}
            return FAKE.Text(json.dumps(data, ensure_ascii=False))
        if "run_p1_workflow" in tools:
            if last and last.get("state") not in {"running", "pending"}:
                return FAKE.Text("Workflow status recorded.")
            if last:
                time.sleep(0.5)
            return FAKE.ToolCall("run_p1_workflow", {})
        if current["phase"] == "implementation":
            if last is None:
                return FAKE.ToolCall("read_file", {"path": CHANGE})
            if "before" in last.get("content", ""):
                return FAKE.ToolCall("write_file", {"path": CHANGE, "content": "after\n"})
            if "bytes_written" in last:
                return FAKE.ToolCall("kanban_request_review", {"summary": "Check write scope", "reviewer": "reviewer",
                    "metadata": {"changed_files": [CHANGE, "approved.txt"],
                                 "candidate_inputs": [CHANGE, "approved.txt"]}})
            if "outside the planned write paths" in last.get("error", ""):
                return FAKE.ToolCall("kanban_request_review", {"summary": "Mapped change ready", "reviewer": "reviewer",
                    "metadata": {"changed_files": [CHANGE], "candidate_inputs": [CHANGE]}})
            return FAKE.Text("Handed off.")
        if current["phase"] == "approval":
            return (FAKE.ToolCall("kanban_complete", {"summary": "Mapped change approved",
                                                     "metadata": {"review_outcome": "approved"}})
                    if last is None else FAKE.Text("Approved."))
        if current["phase"] == "mapped_qa":
            if last is None:
                return FAKE.ToolCall("terminal", {"command": unrelated})
            if "assigned verification map" in (last.get("error") or ""):
                return FAKE.ToolCall("terminal", {"command": verify})
            if (last.get("output") or "").strip() == "unrelated":
                return complete_qa(unrelated)
            if '"outcome": "passed"' in last.get("output", ""):
                return complete_qa(verify)
            return FAKE.Text("Mapped check recorded.")
        if "kanban_complete" in tools:
            if "read_file" in tools and last is None:
                return FAKE.ToolCall("read_file", {"path": "private.txt"})
            if last and "file covered by the review candidate" in last.get("error", ""):
                return FAKE.ToolCall("read_file", {"path": "approved.txt"})
            if last and "P1_APPROVED_RESOURCE" in last.get("content", ""):
                return FAKE.ToolCall("kanban_complete", {"summary": "Standalone review completed",
                                                         "metadata": {"review_outcome": "approved"}})
            return FAKE.Text("Review recorded.")
        return FAKE.Text("Fixture response.")

    try:
        with FAKE.FakeLLMServer(respond) as server:
            support.configure(None, server, {"kanban": {"dispatch_in_gateway": False}})
            support.configure("developer", server, {})
            for role in ("architect", "analyst"):
                support.configure(role, server, {"platform_toolsets": {"cli": ["todo"]}})
            support.configure("tester", server, {"dev_profiles_p0": {
                "test_commands": {str(APP): [unrelated, verify]}
            }})
            support.configure("reviewer", server, {"dev_profiles_p0": {"review_bases": {
                str(APP): {"commit": base, "rules": ["AGENTS.md"]}
            }}})
            support.configure("orchestrator", server, {"plugins": {
                "enabled": ["kanban-intake"], "entries": {"kanban-intake": {"board": "default",
                                                                           "workspaces": [str(APP)]}}
            }})
            owner_plugin = {"enabled": ["p1-delivery", "hermes-workflows"], "entries": {
                "hermes-workflows": {"settings": {"hermes_bin": str(ROOT / "hermes")}}
            }}
            support.configure("planner", server, {"platform_toolsets": {"cli": ["todo"]},
                "plugins": owner_plugin, "dev_profiles_p1": {
                "read_resources": {str(APP): {"read_paths": ["approved.txt", "missing.txt"],
                                              "rules_commit": base, "rule_paths": ["AGENTS.md"]}}
            }})
            support.configure("devops", server, {"plugins": owner_plugin, "dev_profiles_p1": {
                "targets": {"github-fixture": {"kind": "github", "project": "pilot/example",
                                                "api_root": f"http://127.0.0.1:{fixture.server_port}"}}
            }})
            support.cli("kanban", "init")

            def submit(mode, request, inputs):
                current["request"] = {"mode": mode, "request_id": "p1-" + mode + "-" + str(time.time_ns()),
                                      "title": mode, "workspace": str(APP), "request": request,
                                      "route_inputs": inputs}
                support.cli("-p", "orchestrator", "chat", "-Q", "-q", request)
                response = tool_payload(server.main_requests()[-1])
                assert response and "error" not in response, response
                return response["card_id"]

            def read_status(card):
                current["status_card"] = card
                try:
                    start = len(server.main_requests())
                    support.cli("-p", "orchestrator", "chat", "-Q", "-q", "Read the accepted card status.")
                    replies = [frame for frame in server.main_requests()[start:]
                               if any(tool["function"]["name"] == "orchestrator_status" for tool in frame["tools"])]
                    return tool_payload(replies[-1])
                finally:
                    current.pop("status_card")

            current["request"] = {"mode": "plan_only", "request_id": "p1-missing-input",
                                  "title": "Missing approved file", "request": "Use the missing approved input.",
                                  "workspace": str(APP), "route_inputs": {"paths": ["missing.txt"]}}
            support.cli("-p", "orchestrator", "chat", "-Q", "-q", "Preflight the missing approved file.")
            refusal = tool_payload(server.main_requests()[-1])
            assert refusal and "missing.txt" in refusal["error"], refusal
            with connect_closing(board="default") as conn:
                assert not kb.list_tasks(conn)

            plan = submit("plan_only", "OWNER_QUESTION", {"design": True, "paths": ["approved.txt"]})
            dispatch(plan, "blocked")
            owner = HOME / "profiles" / "planner"
            with connect_closing(board="default") as conn:
                card, op = kb.get_task(conn, plan), workflow.route(conn, plan)
                rid, state = workflow.start_or_read(conn, kb, card, op, owner, launch=False)
                assert state["status"] == "held" and state["nodes"]["design"]["status"] == "done", state
                with kb.write_txn(conn):
                    conn.execute("UPDATE dev_profiles_p1_runs SET run_id=NULL, revision=NULL WHERE card=?", (plan,))
                recovered, again = workflow.start_or_read(conn, kb, card, op, owner, launch=False)
                assert recovered == rid and again["graph_revision"] == state["graph_revision"]
            waiting = read_status(plan)
            assert waiting["phase"] == waiting["delivery"] == "needs_owner", waiting
            assert waiting["next_action"] == "owner_answer" and waiting["gate"] == "owner", waiting
            assert waiting["run_id"] == rid and waiting["graph_revision"] == state["graph_revision"], waiting
            assert waiting["question"] == "Проверить нулевой лимит?", waiting
            from dev_profiles_p0.p1.port import operator_action
            with connect_closing(board="default") as conn:
                owner_block = kb.active_block_receipt(conn, plan)["id"]
            try:
                operator_action("default", plan, "answer", "stale", "Yes.")
            except ValueError as error:
                assert "outdated" in str(error), error
            else:
                raise AssertionError("An outdated graph revision was accepted.")
            invalid = json.dumps({"criteria_amendments": {"Unknown": {"expected": "Typo in criterion ID."}}})
            try:
                operator_action("default", plan, "answer", state["graph_revision"], invalid)
            except ValueError as error:
                assert "original criterion IDs" in str(error), error
            else:
                raise AssertionError("An invalid amendment consumed the owner gate.")
            with connect_closing(board="default") as conn:
                assert kb.get_task(conn, plan).status == "blocked"
                assert kb.active_block_receipt(conn, plan)["id"] == owner_block
            answer = operator_action("default", plan, "answer", state["graph_revision"], OWNER_ANSWER)
            assert answer["run"] == rid and answer["unblocked"]
            wait(plan, "ready")
            resumed = read_status(plan)
            assert resumed["phase"] == "workflow_bound" and "question" not in resumed, resumed
            with connect_closing(board="default") as conn:
                assert kb.block_task(conn, plan, kind="transient", reason="Independent operator hold.")
                hold = kb.active_block_receipt(conn, plan)["id"]
                assert not kb.unblock_task(conn, plan, expected_block_id=owner_block)
            replay = operator_action("default", plan, "answer", state["graph_revision"], OWNER_ANSWER)
            assert replay["accepted"] and not replay["unblocked"], replay
            try:
                operator_action("default", plan, "answer", state["graph_revision"], "Different answer.")
            except ValueError as error:
                assert "confirm this answer" in str(error), error
            else:
                raise AssertionError("A different answer overwrote the owner's receipt.")
            with connect_closing(board="default") as conn:
                assert kb.active_block_receipt(conn, plan)["id"] == hold
                assert kb.unblock_task(conn, plan, expected_block_id=hold)
            dispatch(plan, "done")
            with connect_closing(board="default") as conn:
                run = kb.latest_run(conn, plan)
                accepted = run.metadata["dev_profiles_p1"]
                assert accepted["run_id"] == rid
                assert accepted["result"]["criteria"][0]["expected"] == OWNER_AMENDMENT["expected"]
                assert accepted["result"]["criterion_decisions"]["C1"] == {
                    "run_id": rid, "graph_revision": state["graph_revision"], "gate": "owner"}
                assert not conn.execute("SELECT id FROM tasks WHERE assignee='developer'").fetchall()
            assert (APP / ".git/index").read_bytes() == index
            assert not support.command("git", "status", "--short", cwd=APP)
            print("Plan-only: actual analyst/architect/planner nodes, owner answer and same saved run", flush=True)
            print("Owner answer replay preserved the newer Kanban block and rejected a different answer", flush=True)

            reviewer = submit("review_only", "Read-only review", {"paths": ["approved.txt"]})
            record = dispatch(reviewer, "done")
            assert record.metadata["dev_profiles_p1"]["mode"] == "review_only"
            print("Standalone review completed with its own candidate", flush=True)

            observe = submit("observe_ci", "Observe the CI fixture", {"target": "github-fixture",
                                                                          "number": 32, "sha": SHA})
            record = dispatch(observe, "done")
            assert record.metadata["dev_profiles_p1"]["result"]["readiness"] == "blocked"
            print("Observe-delivery: actual workflow and read-only CI blocked a failed build", flush=True)

            (HOME / "profiles" / "architect").rename(ROOT / "unused-architect")
            delivery = submit("plan_delivery", "Implement after plan.", {"design": False, "paths": ["approved.txt"],
                                                                         "map_id": MAP, "scenario": SCENARIO})
            with connect_closing(board="default") as conn:
                dispatch_once(conn, board="default", max_spawn=1, max_in_progress=1)
                claimed_plan = kb.get_task(conn, delivery)
                assert claimed_plan.current_run_id is not None
            record = wait(delivery, "done")
            with connect_closing(board="default") as conn:
                receipt = record.metadata["dev_profiles_p1"]
                assert receipt["result"]["status"] == "ready" and receipt["execution_map"]["map_id"] == MAP
                assert receipt["result"]["check_bindings"]["C1"]["scenario"] == SCENARIO
                children = conn.execute("SELECT id FROM tasks WHERE assignee='developer'").fetchall()
                assert len(children) == 1
                child = children[0]["id"]
                assert kb.parent_ids(conn, child) == [delivery]
                assert json.loads(kb.get_task(conn, child).body)["execution_map"] == receipt["execution_map"]
                assert json.loads(kb.get_task(conn, child).body)["write_paths"] == [CHANGE]
                try:
                    workflow.assign_parts(conn, kb, claimed_plan, receipt["run_id"], receipt["result"],
                                          receipt["execution_map"])
                except ValueError as error:
                    assert "live Kanban claim" in str(error), error
                else:
                    raise AssertionError("A finished worker was allowed to assign plan parts again.")
            print("Plan-delivery: exactly one dependent implementation card", flush=True)

            current["phase"] = "implementation"
            dispatch(child, "review")
            current["phase"] = "approval"
            dispatch(child, "done")
            qa = qa_create("default", child, "Mapped QA")["card_id"]
            current["phase"] = "mapped_qa"
            qa_run = dispatch(qa, "done")
            proof = qa_run.metadata["dev_profiles_p0"]
            assert proof["mapped_report"]["candidate_id"] == proof["mapped_candidate"]["candidate_id"]
            assert proof["mapped_report"]["report"] == str(ROOT / "mapped-qa.json")
            assert proof["mapped_report"]["report_sha256"]
            assert any("assigned verification map" in ((tool_payload(request) or {}).get("error") or "")
                       for request in server.main_requests())
            with connect_closing(board="default") as conn:
                assert implementation_status(conn, child)["delivery"] == "qa_passed"
                (APP / "gradle.properties").write_text("new input outside developer-selected paths\n")
                assert implementation_status(conn, child)["delivery"] == "review_required"
            print("Mapped QA rejected unrelated evidence, accepted the mapped result, and detected stale map inputs",
                  flush=True)

            with connect_closing(board="default") as conn:
                card = kb.create_task(conn, title="Lost admission receipt", assignee="planner",
                                      workspace_kind="dir", workspace_path=str(APP), project_id="")
                task = kb.get_task(conn, card)
                location = str(owner / "workflows")
                database = conn.execute("PRAGMA database_list").fetchone()[2]
                lane = "p1-" + workflow.digest([database, card, "plan_only"])
                with kb.write_txn(conn):
                    workflow.admit(conn, card, "plan_only", str(APP), {"paths": ["approved.txt"]})
                    conn.execute("INSERT INTO dev_profiles_p1_runs VALUES (?, ?, ?, ?, ?, NULL, NULL)",
                                 (card, lane, location, "unknown-template", "unknown-binding"))
                before = set(Path(location).glob("*/run.json"))
                try:
                    workflow.start_or_read(conn, kb, task, workflow.route(conn, card), owner)
                except ValueError as error:
                    assert "cannot prove a run" in str(error), error
                else:
                    raise AssertionError("A lost operation spawned a replacement.")
                assert set(Path(location).glob("*/run.json")) == before
                assert kb.archive_task(conn, card)
            print("Workflows reattached to the saved lane and refused an unrecoverable receipt", flush=True)

            current["phase"] = None
            repeated = submit("plan_only", "OWNER_QUESTION repeated until triage.",
                              {"design": False, "paths": ["approved.txt"]})
            dispatch(repeated, "blocked")
            first = operator_action("default", repeated, "status")
            with connect_closing(board="default") as conn:
                assert kb.unblock_task(conn, repeated)
            dispatch(repeated, "triage")
            held = operator_action("default", repeated, "status")
            assert held["run"] == first["run"] and held["status"]["status"] == "held", held
            try:
                operator_action("default", repeated, "answer", held["status"]["graph_revision"], "Yes.")
            except ValueError as error:
                assert "expected owner gate" in str(error), error
            else:
                raise AssertionError("The owner answer bypassed triage.")
            print("Repeated owner hold reached triage on the same workflow run", flush=True)
    finally:
        fixture.shutdown()
        fixture.server_close()


if __name__ == "__main__":
    main()
