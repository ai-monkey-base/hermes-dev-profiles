"""Verify the Webapp candidate approval through Chromium and managed Hermes workers."""

from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

from hermes_cli import kanban_db as kb
from hermes_cli.kanban_db_connect import connect_closing

from dev_profiles_p0 import qa_admission, qa_create
from p0_smoke import (FAKE, HOME, PREPARED, ROOT, cli, command, configure, create_card,
                      dispatch, refuse_without_inference)


def available_port():
    with closing(socket.socket()) as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def wait_webapp(process, port):
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.2)
    raise AssertionError("The isolated Webapp listener did not start. See webapp-gateway.log.")


def seed_checkout():
    PREPARED.mkdir()
    command("git", "init", "-q", cwd=PREPARED)
    (PREPARED / "AGENTS.md").write_text("Trust only this synthetic checkout.\n")
    (PREPARED / "value.txt").write_text("original\n")
    command("git", "add", ".", cwd=PREPARED)
    command("git", "-c", "user.name=P0 fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", "Synthetic checkout", cwd=PREPARED)
    trusted = command("git", "rev-parse", "HEAD", cwd=PREPARED)
    (PREPARED / "value.txt").write_text("candidate\n")
    return trusted


def seed_cards(server):
    cards, fingerprints, handoffs = {}, {}, {}
    for kind in ("valid", "plain", "stale"):
        title = f"P0 Webapp fixture {kind}"
        card = create_card(title, "developer", PREPARED)
        server.push(FAKE.ToolCall("kanban_request_review", {
            "summary": "Candidate ready",
            "reviewer": "reviewer",
            "metadata": {"changed_files": ["value.txt"], "candidate_inputs": ["value.txt"]},
        }), FAKE.Text("Handed off."))
        dispatch(card, "review")
        with connect_closing(board="default") as conn:
            run = kb.latest_run(conn, card)
            fingerprints[kind] = run.metadata["dev_profiles_p0"]["candidate_id"]
            handoffs[kind] = run.id
        cards[kind] = {"id": card, "title": title}
    return cards, fingerprints, handoffs


@contextmanager
def webapp(port):
    with (ROOT / "webapp-gateway.log").open("w") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "hermes_cli.main", "--profile", "default", "gateway", "run"],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            wait_webapp(process, port)
            yield
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def browser_actions(payload):
    launch = subprocess.run(
        [sys.executable, "-m", "hermes_cli.main", "--profile", "default", "webapp",
         "--skip-build", "--no-open"],
        cwd=ROOT, capture_output=True, text=True, timeout=40,
    )
    urls = re.findall(r"^\s+(http://127\.0\.0\.1:[^\s]+)\s*$", launch.stdout, re.M)
    assert launch.returncode == 0 and len(urls) == 1, "Could not mint a private fixture Webapp session."
    subprocess.run(
        [os.environ.get("P0_NODE", "node"), str(Path(__file__).with_name("p0_webapp_browser.mjs"))],
        input=json.dumps({**payload, "url": urls[0]}), text=True, cwd=ROOT, timeout=80, check=True,
    )


def reject_case(server, case, reason):
    parent = case["id"]
    try:
        qa_create("default", parent, "Refused operator QA")
    except ValueError as error:
        assert reason in str(error), error
    else:
        raise AssertionError("The operator QA entry accepted an invalid review.")
    with connect_closing(board="default") as conn:
        assert not kb.child_ids(conn, parent)
    # Exercise the worker too, in case a card is assigned through a generic board action.
    qa = create_card("Check managed QA admission", "tester", PREPARED, parents=[parent])
    refuse_without_inference(server, qa, reason)
    return qa


def main():
    assert HOME.resolve().is_relative_to(ROOT) and not HOME.exists(), "Use a fresh, isolated HERMES_HOME."
    HOME.mkdir()
    repo = Path(__file__).resolve().parents[1]
    for role in ("developer", "reviewer", "tester"):
        cli("profile", "install", str(repo / "pilots/p0/profiles" / role), "--yes")
    trust = seed_checkout()
    port = available_port()
    local_credentials = {"auth": {"adopt_external_logins": False}}
    with FAKE.FakeLLMServer() as server:
        configure(None, server, {**local_credentials,
                                 "kanban": {"dispatch_in_gateway": False, "review_dispatch": False},
                                 "webapp": {"enabled": True, "host": "127.0.0.1", "port": port}})
        configure("developer", server, local_credentials)
        configure("reviewer", server, {**local_credentials, "dev_profiles_p0": {
            "review_bases": {str(PREPARED): {"commit": trust, "rules": ["AGENTS.md"]}}
        }})
        configure("tester", server, local_credentials)
        cli("kanban", "init")
        with webapp(port):
            cards, fingerprints, handoffs = seed_cards(server)
            browser_actions({"cards": cards, "candidate": fingerprints,
                             "handoff": handoffs, "workspace": str(PREPARED)})
            with connect_closing(board="default") as conn:
                for kind in ("valid", "stale"):
                    events = kb.list_events(conn, cards[kind]["id"])
                    event, = [e for e in events if e.kind == "dev_profiles_p0_manual_approval"]
                    proof = event.payload["dev_profiles_p0"]
                    assert proof["operator"] == "webapp" and proof["candidate_id"] == fingerprints[kind]
                    assert proof["handoff_run_id"] == handoffs[kind]
                    assert kb.latest_run(conn, cards[kind]["id"]).summary == (
                        "Operator inspected the displayed checkout and candidate.")
                assert not any(e.kind == "dev_profiles_p0_manual_approval"
                               for e in kb.list_events(conn, cards["plain"]["id"]))
            missing_approval = "The card has no candidate-bound review approval."
            stale_candidate = "Candidate changed in the approved checkout."
            plain_qa = reject_case(server, cards["plain"], missing_approval)
            stale_qa = qa_create("default", cards["stale"]["id"], "QA for the candidate that will change")["card_id"]
            changed = PREPARED / "value.txt"
            changed.write_text("changed after review\n")
            refuse_without_inference(server, stale_qa, stale_candidate)
            changed.write_text("candidate\n")
            accepted = qa_create("default", cards["valid"]["id"], "QA after explicit Webapp approval")
            with connect_closing(board="default") as conn:
                task = kb.get_task(conn, accepted["card_id"])
                admitted = qa_admission(conn, kb, task)
                assert task.assignee == "tester" and task.workspace_path == str(PREPARED)
                assert admitted["candidate_id"] == accepted["candidate_id"] == fingerprints["valid"]
        print(json.dumps({"approved": cards["valid"]["id"], "qa": accepted["card_id"],
                          "candidate_id": admitted["candidate_id"], "workspace": str(PREPARED),
                          "plain": cards["plain"]["id"], "plain_blocked_qa": plain_qa,
                          "plain_refusal": missing_approval,
                          "stale": cards["stale"]["id"], "stale_blocked_qa": stale_qa,
                          "stale_refusal": stale_candidate,
                          "negative_provider_calls": 0}, indent=2))


if __name__ == "__main__":
    main()
