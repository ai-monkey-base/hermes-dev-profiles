"""Hermes v0.23.6 P0 smoke. Run with the isolated Hermes engine and its Python."""

from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from hermes_yaml import YAML
from hermes_cli import kanban_db as kb
from hermes_cli.kanban_db_connect import connect_closing
from hermes_cli.kanban_db_dispatch import dispatch_once
from dev_profiles_p0 import qa_create, implementation_status

ROOT = Path(os.environ["P0_TRIAL"]).resolve()
HOME = Path(os.environ["HERMES_HOME"])
PREPARED = ROOT / "app"
SPEC = importlib.util.spec_from_file_location("p0_fake_llm", os.environ["P0_FAKE_LLM"])
FAKE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = FAKE
SPEC.loader.exec_module(FAKE)


def command(*args, cwd=ROOT, timeout=60):
    result = subprocess.run(args, cwd=cwd, text=True, capture_output=True, timeout=timeout)
    if result.returncode:
        raise AssertionError(f"{args} -> {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result.stdout.strip()


def cli(*args):
    return command(sys.executable, "-m", "hermes_cli.main", *args)


def configure(role, server, extras):
    path = HOME / "profiles" / role if role else HOME
    config_path = path / "config.yaml"
    yaml = YAML(typ="safe")
    config = yaml.load(config_path.read_text()) if config_path.is_file() else {}
    config.setdefault("auth", {})["adopt_external_logins"] = False
    config["mcp_servers"] = {}
    if role == "developer":
        config["platform_toolsets"]["cli"] = ["terminal", "file", "skills"]
    if "kanban-intake" in extras.get("plugins", {}).get("enabled", []):
        config["platform_toolsets"] = {surface: ["kanban-intake"]
                                       for surface in ("cli", "acp", "desktop")}
        config.setdefault("skills", {})["auto_load"] = ["route-profile-tasks"]
    config.update({
        "model": {"provider": "custom", "base_url": server.base_url,
                  "default": FAKE.MODEL_ID, "context_length": 128000},
        "terminal": {"backend": "local"},
        "telemetry": {"shared_metrics": {"enabled": False, "send": False,
                                         "offer_version": FAKE.OFFER_VERSION}},
        **extras,
    })
    with config_path.open("w") as stream:
        yaml.dump(config, stream)
    (path / ".env").write_text("OPENAI_API_KEY=sk-fake-e2e\n")


def wait_card(card_id, status):
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        with connect_closing(board="default") as conn:
            card = kb.get_task(conn, card_id)
            if card.status == status:
                return
            if card.status in {"blocked", "triage"} and card.status != status:
                raise AssertionError((card, [(x.kind, x.payload) for x in kb.list_events(conn, card_id)]))
        time.sleep(0.15)
    with connect_closing(board="default") as conn:
        raise AssertionError((kb.get_task(conn, card_id),
                              [(x.kind, x.payload) for x in kb.list_events(conn, card_id)]))


def dispatch(card, status):
    with connect_closing(board="default") as conn:
        dispatch_once(conn, board="default", max_spawn=1, max_in_progress=1)
    wait_card(card, status)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with connect_closing(board="default") as conn:
            run = kb.latest_run(conn, card)
            if run and any(event.kind == "worker_result" and event.run_id == run.id
                           for event in kb.list_events(conn, card)):
                return
        time.sleep(0.10)
    raise AssertionError(f"Worker did not report its outcome for {card}")


def create_card(title, profile, workspace, **extra):
    with connect_closing(board="default") as conn:
        return kb.create_task(conn, title=title, assignee=profile, workspace_kind="dir",
                              workspace_path=str(workspace), project_id="", board="default", **extra)


def refuse_without_inference(server, card, reason):
    before = len(server.requests)
    dispatch(card, "blocked")
    assert len(server.requests) == before, "Refused worker contacted the provider."
    with connect_closing(board="default") as conn:
        assert any(reason in (event.payload or {}).get("reason", "")
                   for event in kb.list_events(conn, card)), reason


def last_tool(request):
    for message in reversed(request["messages"]):
        if message["role"] == "tool":
            return json.loads(message["content"])
    return None


def main():
    PREPARED.mkdir()
    command("git", "init", "-q", cwd=PREPARED)
    (PREPARED / "AGENTS.md").write_text("TRUSTED_ROOT_RULE_P0\n")
    (PREPARED / "nested").mkdir()
    (PREPARED / "nested" / "value").write_bytes(b"old\n")
    (PREPARED / ".gitignore").write_text("local.input\n")
    (PREPARED / "neighbor.txt").write_text("UNBOUND_REVIEW_INPUT\n")
    (PREPARED / "test_local.py").write_text(
        "from pathlib import Path\nassert Path('nested/value').read_bytes() == b'new\\n'\n"
        "print('p0 assertion passed')\n"
    )
    command("git", "add", ".", cwd=PREPARED)
    command("git", "-c", "user.name=P0 fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", "test fixture", cwd=PREPARED)
    trust = command("git", "rev-parse", "HEAD", cwd=PREPARED)
    (PREPARED / "nested" / "AGENTS.md").write_text("UNTRUSTED_NESTED_RULE_P0\n")
    (PREPARED / "nested" / "local.input").write_text("UNBOUND_IGNORED_REVIEW_INPUT\n")
    intake = {"mode": "implement", "workspace": str(PREPARED), "title": "Synthetic P0 change",
              "request": "Set nested/value to new. python3 test_local.py must pass.",
              "request_id": "p0-smoke-original", "criteria": ["The local assertion exits zero."]}
    handoff = {"summary": "Candidate ready", "reviewer": "reviewer",
               "metadata": {"changed_files": ["nested/value"],
                            "candidate_inputs": ["nested", "test_local.py"]}}
    complete = {"summary": "Read standalone fixture", "metadata": {"review_outcome": "approved"}}
    qa_result = {"summary": "Local check ran", "metadata": {"test_outcome": "passed",
                 "evidence": [{"criterion_id": "local-proof", "cwd": str(PREPARED),
                               "command": "python3 test_local.py", "exit": 0}]}}

    with FAKE.FakeLLMServer() as server:
        configure(None, server, {"kanban": {"dispatch_in_gateway": False}})
        settings = {"board": "default", "workspaces": [str(PREPARED)]}
        configure("orchestrator", server, {"plugins": {"enabled": ["kanban-intake"],
                                         "entries": {"kanban-intake": settings}}})
        configure("developer", server, {})
        configure("reviewer", server, {"dev_profiles_p0": {"review_bases": {
            str(PREPARED): {"commit": trust, "rules": ["AGENTS.md"]}
        }}})
        configure("tester", server, {"dev_profiles_p0": {"test_commands": {
            str(PREPARED): ["pwd -P", "python3 test_local.py"]
        }}})

        cli("-p", "reviewer", "skills", "reset", "sdlc-review", "--restore", "--yes")
        cli("kanban", "init")
        server.push(FAKE.ToolCall("orchestrator_submit", intake), FAKE.Text("Receipt read."))
        cli("-p", "orchestrator", "chat", "-Q", "-q", "Implement this accepted change. Request ID p0-smoke-original.")
        main_call = server.main_requests()
        allowed = {tool["function"]["name"] for tool in main_call[0]["tools"]}
        assert allowed == {"orchestrator_submit", "orchestrator_status"}, allowed
        created = last_tool(main_call[1])
        assert created and created["workspace"] == str(PREPARED) and not created["reused"], created
        assert created["assignee"] == "developer", created
        card = created["card_id"]
        print("Named chat: restricted tools and exact dir receipt", card, flush=True)

        server.push(FAKE.ToolCall("orchestrator_submit", intake), FAKE.Text("Same receipt."))
        cli("-p", "orchestrator", "chat", "-Q", "-q", "Recover the accepted request p0-smoke-original.")
        assert last_tool(server.main_requests()[-1])["card_id"] == card
        assert last_tool(server.main_requests()[-1])["reused"]
        with connect_closing(board="default") as conn:
            assert len(kb.list_tasks(conn)) == 1

        # No writes are made by the provider fixture. Hermes executes these named tool calls.
        server.push(FAKE.ToolCall("read_file", {"path": "nested/value"}),
                    FAKE.ToolCall("write_file", {"path": "nested/value", "content": "first\n"}),
                    FAKE.ToolCall("kanban_request_review", handoff), FAKE.Text("Handed off."))
        dispatch(card, "review")
        assert (PREPARED / "nested" / "value").read_bytes() == b"first\n"

        review_start = len(server.main_requests())
        server.push(FAKE.ToolCall("read_file", {"path": "neighbor.txt"}),
                    FAKE.ToolCall("read_file", {"path": "nested/local.input"}),
                    FAKE.ToolCall("search_files", {"pattern": "UNBOUND", "path": "."}),
                    FAKE.ToolCall("search_files", {"pattern": "first", "path": "nested/value"}),
                    FAKE.ToolCall("read_file", {"path": "nested/value"}),
                    FAKE.ToolCall("kanban_request_changes", {"criterion_id": "expected-value",
                                  "finding_id": "value-is-first", "reason": "Set the requested value to new."}),
                    FAKE.Text("Returned."))
        dispatch(card, "ready")
        review_requests = server.main_requests()[review_start:]
        first_prompt = json.dumps(review_requests[0]["messages"])
        assert "TRUSTED_ROOT_RULE_P0" in first_prompt and "sdlc-review" in first_prompt
        assert all("UNTRUSTED_NESTED_RULE_P0" not in json.dumps(r["messages"]) for r in review_requests)
        responses = [last_tool(request) for request in review_requests[1:]]
        for reply in responses[:3]:
            assert "file covered by the review candidate" in reply["error"], reply
        assert "first" in json.dumps(responses[3].get("matches")), responses[3]
        assert "first" in responses[4]["content"]
        assert not {"terminal", "write_file", "patch"} & {
            tool["function"]["name"] for tool in review_requests[0]["tools"]
        }

        server.push(FAKE.ToolCall("read_file", {"path": "nested/value"}),
                    FAKE.ToolCall("write_file", {"path": "nested/value", "content": "new\n"}),
                    FAKE.ToolCall("kanban_request_review", handoff), FAKE.Text("Corrected."))
        dispatch(card, "review")
        server.push(FAKE.ToolCall("kanban_complete", complete), FAKE.Text("Review approved."))
        dispatch(card, "done")
        with connect_closing(board="default") as conn:
            assert implementation_status(conn, card)["delivery"] == "awaiting_qa_assignment"

        with ThreadPoolExecutor(max_workers=2) as pool:
            receipts = list(pool.map(lambda _: qa_create("default", card, "Independent QA"), range(2)))
        assert len({r["card_id"] for r in receipts}) == 1 and sum(not r["reused"] for r in receipts) == 1
        qa_card = receipts[0]["card_id"]
        qa_start = len(server.main_requests())
        server.push(FAKE.ToolCall("kanban_complete", qa_result),
                    FAKE.ToolCall("terminal", {"command": "pwd -P"}),
                    FAKE.ToolCall("terminal", {"command": "python3 test_local.py"}),
                    FAKE.ToolCall("kanban_complete", qa_result), FAKE.Text("QA done."))
        dispatch(qa_card, "done")
        with connect_closing(board="default") as conn:
            assert implementation_status(conn, card)["delivery"] == "qa_passed"
        requests = server.main_requests()[qa_start:]
        outputs = [m["content"] for r in requests for m in r["messages"] if m["role"] == "tool"]
        assert any("must match an observed command" in data for data in outputs), outputs
        assert any("p0 assertion passed" in data for data in outputs), outputs
        assert any(str(PREPARED) in data for data in outputs), outputs
        print("Managed workers: developer → reviewer → developer → reviewer → QA; local test passed", flush=True)
        server.push(FAKE.ToolCall("orchestrator_status", {"request_id": intake["request_id"]}),
                    FAKE.Text("QA read back."))
        cli("-p", "orchestrator", "chat", "-Q", "-q", "Read the accepted P0 receipt.")
        readback = last_tool(server.main_requests()[-1])
        assert readback["card_id"] == card and readback["delivery"] == "qa_passed", readback

        (PREPARED / "nested" / "value").write_bytes(b"new\r\n")
        with connect_closing(board="default") as conn:
            assert implementation_status(conn, card)["delivery"] == "review_required"
        print("Changing the working bytes invalidated the accepted local result", flush=True)
        (PREPARED / "nested" / "value").write_bytes(b"new\n")

        wrong = create_card("Wrong Git cwd", "developer", PREPARED / "nested")
        refuse_without_inference(server, wrong, "Git root")
        fresh_card = create_card("Additional local candidate", "developer", PREPARED)
        server.push(FAKE.ToolCall("kanban_request_review", handoff), FAKE.Text("Handed off."))
        dispatch(fresh_card, "review")
        (PREPARED / "AGENTS.md").write_text("UNTRUSTED_ROOT_RULE_P0\n")
        refuse_without_inference(server, fresh_card, "differ from the trusted baseline")
        (PREPARED / "AGENTS.md").write_text("TRUSTED_ROOT_RULE_P0\n")

        synthetic = create_card("Manual status without candidate", "reviewer", PREPARED)
        with connect_closing(board="default") as conn:
            assert kb.complete_task(conn, synthetic, summary="Manual status change")
        try:
            qa_create("default", synthetic, "Invalid QA")
        except ValueError as error:
            assert "no implementation handoff" in str(error), error
        else:
            raise AssertionError("Synthetic status admitted QA")

        manual = create_card("Operator approval", "developer", PREPARED)
        server.push(FAKE.ToolCall("kanban_request_review", handoff), FAKE.Text("Handed off."))
        dispatch(manual, "review")
        with connect_closing(board="default") as conn:
            run = kb.latest_run(conn, manual)
            candidate = run.metadata["dev_profiles_p0"]["candidate_id"]
        import dev_profiles_p0
        engine = Path(dev_profiles_p0.__file__).resolve().parents[1]
        operator_cli = Path(__file__).resolve().parents[1] / "scripts" / "p0"
        command(sys.executable, operator_cli, "--engine", engine, "approve", manual,
                "--handoff-run", str(run.id), "--candidate", candidate,
                "--evidence", "Operator inspected candidate")
        manual_qa = qa_create("default", manual, "QA after manual approval")["card_id"]
        (PREPARED / "nested" / "value").write_bytes(b"new\r\n")
        refuse_without_inference(server, manual_qa, "Candidate changed")
        print("Wrong checkout, untrusted rules and stale QA reached zero provider calls", flush=True)

        with connect_closing(board="default") as conn:
            prior_count = len(kb.list_tasks(conn))
        installed_tester = HOME / "profiles" / "tester" / "config.yaml"
        saved_tester = installed_tester.with_suffix(".p0-probe")
        installed_tester.rename(saved_tester)
        try:
            server.push(FAKE.ToolCall("orchestrator_submit", {**intake, "request_id": "missing-role"}),
                        FAKE.Text("Intake rejected."))
            cli("-p", "orchestrator", "chat", "-Q", "-q", "Check admission with a missing tester.")
            assert "Install the tester profile" in last_tool(server.main_requests()[-1])["error"]
        finally:
            saved_tester.rename(installed_tester)
        with connect_closing(board="default") as conn:
            assert len(kb.list_tasks(conn)) == prior_count
        print("Missing role was refused before creating a card", flush=True)

        # The provider handles each client independently. Both clients use the same event ID.
        race = {**intake, "title": "Concurrent intake", "request_id": "p0-smoke-race"}

        def respond(record):
            if last_tool(record["body"]) is None:
                return FAKE.ToolCall("orchestrator_submit", race)
            return FAKE.Text("Read the receipt.")

        before = len(server.main_requests())
        server._responder = respond
        chat = ("-p", "orchestrator", "chat", "-Q", "-q", "Assign p0-smoke-race.")
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: cli(*chat), range(2)))
        results = [last_tool(payload) for payload in server.main_requests()[before:] if last_tool(payload)]
        assert len(results) == 2 and len({result["card_id"] for result in results}) == 1, results
        assert sum(not result["reused"] for result in results) == 1, results
        race_card = results[0]["card_id"]
        with connect_closing(board="default") as conn:
            assert kb.archive_task(conn, race_card)
        cli(*chat)
        assert last_tool(server.main_requests()[-1])["card_id"] == race_card
        assert last_tool(server.main_requests()[-1])["status"] == "archived"
        print("Two named sessions submitted one concurrent Kanban assignment", flush=True)

        interrupted = {**intake, "title": "Intake with an interrupted reply", "request_id": "p0-reply-lost"}

        def lose_reply(record):
            if last_tool(record["body"]) is None:
                return FAKE.ToolCall("orchestrator_submit", interrupted)
            return FAKE.Error(400, "Fixture: reply unavailable after assignment")

        with connect_closing(board="default") as conn:
            prior_count = len(kb.list_tasks(conn))
        server._responder = lose_reply
        retry = ("-p", "orchestrator", "chat", "-Q", "-q", "Assign p0-reply-lost.")
        request = subprocess.run([sys.executable, "-m", "hermes_cli.main", *retry], cwd=ROOT,
                                 text=True, capture_output=True, timeout=60)
        committed = last_tool(server.main_requests()[-1])
        assert committed and not committed["reused"], committed
        assert committed["card_id"] not in request.stdout + request.stderr, request

        def recover_reply(record):
            if last_tool(record["body"]) is None:
                return FAKE.ToolCall("orchestrator_submit", interrupted)
            return FAKE.Text("Read the recovered receipt.")

        server._responder = recover_reply
        cli(*retry)
        recovered = last_tool(server.main_requests()[-1])
        assert recovered["reused"] and recovered["card_id"] == committed["card_id"], recovered
        with connect_closing(board="default") as conn:
            assert len(kb.list_tasks(conn)) == prior_count + 1
            assert kb.archive_task(conn, committed["card_id"])
        print("Retry after a lost reply recovered the only committed Kanban assignment", flush=True)

        if os.environ.get("P0_INJECT_GUARD_FAILURE") == "1":
            assert engine.is_relative_to(ROOT), "Fault injection requires an engine inside this disposable trial."
            guard = Path(dev_profiles_p0.__file__).resolve()
            original = guard.read_bytes()
            try:
                guard.write_bytes(original + b'\n\ndef _launch(*args):\n    raise RuntimeError("fixture mandatory guard failure")\n')
                fault = create_card("Broken startup guard", "developer", PREPARED)
                refuse_without_inference(server, fault, "fixture mandatory guard failure")
            finally:
                guard.write_bytes(original)
            print("A failing mandatory startup guard reached zero provider calls", flush=True)


if __name__ == "__main__":
    main()
