"""Rehearse a Git Source switch and rollback with real Kanban and Workflows."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import p0_smoke as support
from dev_profiles_p0.p1.bridge import PLUGIN_PIN
from dev_profiles_p0.p1.port import operator_action
from hermes_cli import kanban_db as kb
from hermes_cli.kanban_db_connect import connect_closing
from hermes_yaml import YAML


ROOT, HOME, APP, FAKE = support.ROOT, support.HOME, support.PREPARED, support.FAKE
REPO = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "source"
PROFILE_SOURCES = SOURCE / "profiles"
ENGINE = Path(os.environ["PYTHONPATH"]).resolve()
CRITERIA = [{"id": "C1", "expected": "Return one result.", "negative": "Duplicates are rejected.",
             "control": "A distinct key is accepted.", "source": "approved.txt"}]
LEGACY = "workflows/library/retired-fixture.json"


def commit(path, message):
    support.command("git", "add", ".", cwd=path)
    support.command("git", "-c", "user.name=P3", "-c", "user.email=p3@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-qm", message, cwd=path)
    return support.command("git", "rev-parse", "HEAD", cwd=path)


def snapshots():
    YAML_SAFE = YAML(typ="safe")
    shutil.copytree(REPO / "profiles", PROFILE_SOURCES, ignore=shutil.ignore_patterns("__pycache__"))
    support.command("git", "init", "-q", cwd=SOURCE)
    planner = PROFILE_SOURCES / "planner"
    manifest_path = planner / "distribution.yaml"
    current = YAML_SAFE.load(manifest_path.read_text())
    owned = current["distribution_owned"]
    old = {**current, "version": "0.6.0", "distribution_owned": [*owned, LEGACY]}
    graph_path = planner / "workflows/library/plan-change.json"
    graph = json.loads(graph_path.read_text())
    original_goal = graph["graph"]["nodes"][0]["goal"]
    legacy_graph = planner / LEGACY
    legacy_graph.write_text(json.dumps({"graph": {"name": "retired-fixture", "result": "result",
        "nodes": [{"id": "result", "type": "echo", "output": "old result"}]}}))
    intake = PROFILE_SOURCES / "orchestrator/plugins/kanban-intake/__init__.py"
    intake_manifest = PROFILE_SOURCES / "orchestrator/distribution.yaml"
    current_intake, current_intake_manifest = intake.read_text(), intake_manifest.read_text()
    start = current_intake.index("        if conn.execute(\n            \"SELECT 1 FROM sqlite_master WHERE type='trigger'")
    end = current_intake.index("        roles =", start)
    intake.write_text(current_intake[:start] + current_intake[end:])
    intake_version = YAML_SAFE.load(current_intake_manifest)["version"]
    intake_manifest.write_text(current_intake_manifest.replace(f'version: "{intake_version}"', 'version: "0.2.1"'))

    def write(manifest, marker):
        with manifest_path.open("w") as stream:
            YAML_SAFE.dump(manifest, stream)
        graph["graph"]["nodes"][0]["goal"] = original_goal + " " + marker
        graph_path.write_text(json.dumps(graph, ensure_ascii=False))

    write(old, "P3_PRIOR_GRAPH")
    old_revision = commit(SOURCE, "Rehearsal baseline")
    legacy_graph.unlink()
    intake.write_text(current_intake)
    intake_manifest.write_text(current_intake_manifest)
    write({**current, "version": "0.6.1", "distribution_owned": owned}, "P3_NEXT_GRAPH")
    new_revision = commit(SOURCE, "Rehearsal candidate")
    support.command("git", "switch", "--detach", old_revision, cwd=SOURCE)
    return old_revision, new_revision


def p3(*args, expected_error=None):
    result = subprocess.run(
        [sys.executable, str(REPO / "scripts/p3"), "--engine", str(ENGINE),
         "--home", str(HOME), "--source", str(SOURCE), *args],
        capture_output=True, text=True, timeout=120,
    )
    if expected_error is not None:
        assert result.returncode and expected_error in result.stderr, result
        return
    assert result.returncode == 0, result
    return json.loads(result.stdout)


def main():
    previous, candidate = snapshots()
    roles = sorted(path.parent.name for path in PROFILE_SOURCES.glob("*/distribution.yaml"))
    for role in roles:
        support.cli("profile", "install", str(PROFILE_SOURCES / role), "--yes")
    actual_plugin = Path(os.environ["P3_WORKFLOWS_SOURCE"])
    for role in ("planner", "devops", "profile-maintainer"):
        plugin = HOME / "profiles" / role / "plugins/hermes-workflows"
        support.command("git", "clone", "--quiet", "--shared", str(actual_plugin), str(plugin))
        support.command("git", "checkout", "--detach", PLUGIN_PIN, cwd=plugin)
    APP.mkdir()
    support.command("git", "init", "-q", cwd=APP)
    (APP / "AGENTS.md").write_text("P3 approved rules.\n")
    (APP / "approved.txt").write_text("P3 approved input.\n")
    rules = commit(APP, "Approved repository")
    wrapper = ROOT / "hermes"
    wrapper.write_text(f"#!/bin/sh\nexec '{sys.executable}' -m hermes_cli.main \"$@\"\n")
    wrapper.chmod(0o700)
    scenario = {"request": None, "seen": set()}

    def reply(record):
        body = record["body"]
        messages = body["messages"]
        texts = "\n".join(str(message.get("content")) for message in messages
                          if message["role"] in {"user", "system"})
        last = any(message["role"] == "tool" for message in messages)
        tools = {item["function"]["name"] for item in body.get("tools", [])}
        if "orchestrator_submit" in tools:
            return FAKE.Text("Receipt.") if last else FAKE.ToolCall("orchestrator_submit", scenario["request"])
        if "Выполни этап планирования" in texts:
            for mark in ("P3_PRIOR_GRAPH", "P3_NEXT_GRAPH"):
                if mark in texts:
                    scenario["seen"].add(mark)
            data = {"criteria": CRITERIA}
            if "Собери итог плана" in texts:
                data.update(status="ready", decision="Use the approved input.", verification=["Check C1."],
                            parts=[], reason="Completed on the pinned template.")
            elif "Задай один конкретный вопрос" in texts:
                data.update(decision="Use the approved input.", question="Каков лимит?" if "OWNER_GATE" in texts else "")
            else:
                data["questions"] = []
            return FAKE.Text(json.dumps(data, ensure_ascii=False))
        if "run_p1_workflow" in tools:
            return FAKE.Text("Workflow recorded.") if last else FAKE.ToolCall("run_p1_workflow", {})
        if "kanban_complete" in tools:
            return FAKE.Text("Review recorded.") if last else FAKE.ToolCall(
                "kanban_complete", {"summary": "Reviewed", "metadata": {"review_outcome": "approved"}})
        return FAKE.Text("Fixture response.")

    with FAKE.FakeLLMServer(reply) as server:
        support.configure(None, server, {"kanban": {"dispatch_in_gateway": False}})
        for role in roles:
            settings = {}
            if role == "orchestrator":
                settings = {"plugins": {"enabled": ["kanban-intake"], "entries": {
                    "kanban-intake": {"board": "default", "workspaces": [str(APP)]}}}}
            elif role == "planner":
                settings = {"platform_toolsets": {"cli": ["todo"]},
                    "plugins": {"enabled": ["p1-delivery", "hermes-workflows"], "entries": {
                    "hermes-workflows": {"settings": {"hermes_bin": str(wrapper)}}}},
                    "dev_profiles_p1": {"read_resources": {str(APP): {
                        "read_paths": ["approved.txt"], "rules_commit": rules, "rule_paths": ["AGENTS.md"],
                    }}}}
            elif role in {"analyst", "architect"}:
                settings = {"platform_toolsets": {"cli": ["todo"]}}
            elif role == "reviewer":
                settings = {"dev_profiles_p0": {"review_bases": {
                    str(APP): {"commit": rules, "rules": ["AGENTS.md"]},
                }}}
            support.configure(role, server, settings)
        support.cli("-p", "reviewer", "skills", "reset", "sdlc-review", "--restore", "--yes")
        support.cli("kanban", "init")
        before_config = {role: [(HOME / "profiles" / role / name).read_bytes()
                                for name in ("config.yaml", ".env")] for role in roles}

        def submit(name, mode="plan_only", blocked=False):
            scenario["request"] = {"mode": mode, "request_id": "p3-" + name, "title": name,
                                   "workspace": str(APP), "request": name,
                                   "route_inputs": {"paths": ["approved.txt"]}}
            support.cli("-p", "orchestrator", "chat", "-Q", "-q", name)
            for message in reversed(server.main_requests()[-1]["messages"]):
                if message["role"] == "tool":
                    result = json.loads(message["content"])
                    if blocked:
                        assert "error" in result, result
                        return
                    assert "error" not in result, result
                    return result["card_id"]
            raise AssertionError("Expected the orchestrator receipt.")

        held = submit("OWNER_GATE")
        support.dispatch(held, "blocked")
        old_run = operator_action("default", held, "status")
        old_id = old_run["run"]
        old_revision = old_run["status"]["graph_revision"]
        assert old_run["status"]["status"] == "held"
        queued = submit("QUEUED")
        claimed = submit("CLAIM", "review_only")
        with connect_closing(board="default") as conn:
            abandoned = kb.claim_task(conn, claimed, claimer="p3-rehearsal-abandoned")
            assert abandoned.current_run_id
            location = conn.execute("SELECT location FROM dev_profiles_p1_runs WHERE card=?",
                                    (held,)).fetchone()["location"]
        graph = Path(location) / old_id / "graph.json"
        graph_before = graph.with_suffix(".p3-hidden")
        graph.rename(graph_before)
        try:
            p3("close", expected_error="Workflows run or graph missing")
            submit("DECLINED_WITH_MISSING_GRAPH", blocked=True)
        finally:
            graph_before.rename(graph)
        locked = p3("close")["boards"]["default"]
        assert {item["card"]: item["state"] for item in locked["active"]} == {
            held: "blocked", queued: "ready", claimed: "running",
        }
        submit("DECLINED", blocked=True)
        assert submit("QUEUED") == queued
        p3("switch", "--target", candidate, expected_error="Drain outstanding cards and claims")
        p3("retire", "--previous", previous, expected_error="Drain outstanding cards and claims")
        assert p3("inventory")["revision"] == previous
        assert operator_action("default", held, "answer", old_revision, "Проверить нулевой лимит.")["run"] == old_id
        with connect_closing(board="default") as conn:
            assert kb.reclaim_task(conn, claimed, reason="P3 abandoned attempt")
        support.dispatch(held, "done")
        support.dispatch(queued, "done")
        support.dispatch(claimed, "done")
        assert scenario["seen"] == {"P3_PRIOR_GRAPH"}
        print("Closed intake protected a queued graph, a held run and a live claim.", flush=True)

        old_board = p3("inventory")["boards"]["default"]
        updated = p3("switch", "--target", candidate)
        assert updated["boards"]["default"] == old_board
        assert LEGACY in updated["profiles"]["planner"]["formerly_owned"]
        legacy = HOME / "profiles/planner" / LEGACY
        original = legacy.read_bytes()
        legacy.write_bytes(original + b"\n")
        p3("retire", "--previous", previous, expected_error="Preserve locally changed obsolete path")
        assert legacy.read_bytes() == original + b"\n"
        legacy.write_bytes(original)
        retired = p3("retire", "--previous", previous)
        assert retired["retired_files"] == {"planner": [LEGACY]}
        assert not legacy.exists() and retired["boards"]["default"] == old_board
        assert not p3("retire", "--previous", previous)["retired_files"]
        assert operator_action("default", held, "status")["run"] == old_id
        assert p3("switch", "--target", candidate)["boards"]["default"] == old_board
        p3("open")
        latest = submit("AFTER_SWITCH")
        support.dispatch(latest, "done")
        latest_id = operator_action("default", latest, "status")["run"]
        assert "P3_NEXT_GRAPH" in scenario["seen"]
        print("Stock update preserved old runs and sent the next card through the candidate template.", flush=True)

        pre_rollback = p3("close")["boards"]["default"]
        rolled_back = p3("switch", "--target", previous)
        assert rolled_back["boards"]["default"] == pre_rollback
        assert legacy.read_bytes() == original
        for role in roles:
            assert before_config[role] == [(HOME / "profiles" / role / name).read_bytes()
                                           for name in ("config.yaml", ".env")]
        assert operator_action("default", held, "status")["run"] == old_id
        assert operator_action("default", latest, "status")["run"] == latest_id
        p3("open")
        scenario["seen"].clear()
        back = submit("AFTER_ROLLBACK")
        support.dispatch(back, "done")
        assert scenario["seen"] == {"P3_PRIOR_GRAPH"}
        assert not support.command("git", "status", "--short", cwd=APP)
        print("Stock rollback restored the prior route and retained cards, runs and local settings.", flush=True)


if __name__ == "__main__":
    main()
