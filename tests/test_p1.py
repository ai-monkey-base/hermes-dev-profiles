import hashlib
import importlib.util
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from runtime import p0
from runtime.p1.ci import observe
from runtime.p1.context import read_resource
from runtime.p1.verification import junit_evidence, observed_report
from runtime.p1.workflow import committed_inputs, parts_in_order

SHA = "a" * 40
OTHER = "b" * 40


class MulticaIntake(unittest.TestCase):
    def test_reads_only_the_exact_active_agent_assignment(self):
        plugin = (Path(__file__).resolve().parents[1]
                  / "pilots/p0/profiles/orchestrator/plugins/kanban-intake/__init__.py")
        spec = importlib.util.spec_from_file_location("p1_multica_intake", plugin)
        intake = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(intake)
        issue_id, workspace, agent = (f"{index:08d}-0000-4000-8000-000000000001" for index in range(1, 4))
        with TemporaryDirectory() as directory:
            cli = Path(directory) / "multica"
            cli.touch()
            policy = {"cli": str(cli), "profile": "pilot", "server_url": "http://127.0.0.1:8080",
                      "workspace_id": workspace, "agent_id": agent}
            issue = {"id": issue_id, "workspace_id": workspace, "assignee_id": agent, "assignee_type": "agent",
                     "status": "todo", "title": "Pilot", "description": "Approved input"}
            redact = SimpleNamespace(redact_sensitive_text=lambda value, **_: value)
            with (patch.dict(sys.modules, {"agent.redact": redact}),
                  patch.object(intake, "settings", return_value=(None, {"multica": policy}, "default")),
                  patch.object(intake.subprocess, "run") as call):
                call.return_value = SimpleNamespace(stdout=json.dumps(issue))
                result = intake.multica_issue({"issue_id": issue_id}, None)
                self.assertEqual(f"multica-ref: {workspace}/{issue_id}", result["source_marker"])
                self.assertEqual(f"multica:{workspace}:{issue_id}", result["request_id"])
                self.assertEqual(["issue", "get", issue_id, "--output", "json"], call.call_args.args[0][-5:])
                for field in ("workspace_id", "assignee_id", "status"):
                    with self.subTest(field=field):
                        call.return_value = SimpleNamespace(stdout=json.dumps({**issue, field: "different"}))
                        with self.assertRaisesRegex(ValueError, "outside this agent's active assignment"):
                            intake.multica_issue({"issue_id": issue_id}, None)


class CIObservation(unittest.TestCase):
    def jenkins(self, states):
        class Fixture:
            def __init__(self, _):
                self.states = iter(states)

            def get(self, path, **params):
                if path != "job/example/32/api/json" or "tree" not in params:
                    raise AssertionError(path)
                result, queue = next(self.states)
                return {"number": 32, "building": False, "result": result, "queueId": queue,
                        "actions": [{"_class": "hudson.plugins.git.util.BuildData",
                                     "lastBuiltRevision": {"SHA1": SHA}}]}
        return Fixture

    def test_exact_jenkins_evidence_and_unstable_attempt(self):
        target = {"kind": "jenkins", "api_root": "https://ci.example.invalid", "project": "example",
                  "policy": {"source": "configured job SCM", "scm": "single-git-build-data"}}
        config = {"targets": {"jenkins": target}}
        proof = {"sha": SHA, "review": "approved", "qa": "passed"}
        for expected, events, requested in [
            ("ready_for_owner", [("SUCCESS", 81), ("SUCCESS", 81)], SHA),
            ("pending", [("SUCCESS", 81), ("SUCCESS", 82)], SHA),
            ("blocked", [("FAILURE", 81), ("FAILURE", 81)], SHA),
            ("blocked", [("SUCCESS", 81), ("SUCCESS", 81)], OTHER),
        ]:
            with self.subTest(expected=expected, events=events, requested=requested):
                result = observe(config, "jenkins", 32, requested, proof, self.jenkins(events))
                self.assertEqual(expected, result["readiness"], result)
        result = observe(config, "jenkins", 32, SHA, None, self.jenkins([("SUCCESS", 81)] * 2))
        self.assertEqual(result["readiness"], "pending")

    def test_wrong_gitlab_pipeline_kind_stays_pending(self):
        class GitLab:
            def __init__(self, _):
                pass

            def get(self, path):
                if path.endswith("/merge_requests/3"):
                    return {"sha": SHA, "target_project_id": 8, "target_branch": "main",
                            "head_pipeline": {"id": 41, "project_id": 8}}
                if "/branches/" in path:
                    return {"commit": {"id": OTHER}}
                return {"ref": "main", "source": "push", "sha": SHA}

            def pages(self, _):
                return [{"id": 41}]

        config = {"targets": {"gl": {"kind": "gitlab", "api_root": "https://gitlab.example.invalid/api/v4",
                                    "project": "team/project", "pipeline_projects": [8]}}}
        result = observe(config, "gl", 3, SHA, client_factory=GitLab)
        self.assertEqual("pending", result["readiness"])
        self.assertIn("detached MR", result["reason"])

    def test_github_app_identity_and_skipped_checks(self):
        class GitHub:
            app = 17
            conclusion = "skipped"

            def __init__(self, _):
                pass

            def get(self, path):
                if path.endswith("/pulls/3"):
                    return {"id": 8, "head": {"sha": SHA}, "base": {"sha": OTHER, "ref": "main"},
                            "draft": False, "state": "open"}
                return {"required_status_checks": {"checks": [{"context": "tests", "app_id": 17}]}}

            def pages(self, path, key=None, **_):
                if key == "check_runs":
                    return [{"id": 40, "head_sha": SHA, "name": "tests", "conclusion": self.conclusion,
                             "app": {"id": self.app}}]
                return []

        config = {"targets": {"gh": {"kind": "github", "api_root": "https://api.github.example.invalid",
                                    "project": "team/project"}}}
        proof = {"sha": SHA, "review": "approved", "qa": "passed"}
        self.assertIn("does not prove execution", observe(config, "gh", 3, SHA, proof, GitHub)["reason"])
        GitHub.conclusion, GitHub.app = "success", 28
        self.assertEqual("pending", observe(config, "gh", 3, SHA, proof, GitHub)["readiness"])
        GitHub.app = 17
        self.assertEqual("ready_for_owner", observe(config, "gh", 3, SHA, proof, GitHub)["readiness"])


class LocalEvidence(unittest.TestCase):
    def test_release_checks_committed_bytes_even_for_unchanged_flagged_input(self):
        with TemporaryDirectory() as temporary, patch.dict("sys.modules", {"dev_profiles_p0": p0}):
            root = Path(temporary).resolve()

            def git(*args):
                return subprocess.check_output(["git", "-C", root, *args], text=True).strip()

            git("init", "-q")
            source = root / "source.txt"
            source.write_text("committed\n")
            git("add", "source.txt")
            git("-c", "user.name=P1", "-c", "user.email=p1@example.invalid",
                "-c", "commit.gpgsign=false", "commit", "-qm", "release input")
            handoff = p0.candidate.observe(root, ["source.txt", "optional.properties"])
            self.assertTrue(committed_inputs(root, handoff))
            git("update-index", "--assume-unchanged", "source.txt")
            source.write_text("current\n")
            self.assertFalse(committed_inputs(root, handoff))

    def test_only_mapped_verifier_results_become_report_receipts(self):
        result = {
            "map_id": "alfa-prc", "map_version": 1, "map_sha256": "a" * 64,
            "scenario": "inbox-unit", "environment": "local", "checkout": "/work",
            "revisions": {"/work": SHA}, "candidate_id": "b" * 64, "outcome": "passed",
        }
        with TemporaryDirectory() as temporary:
            path = Path(temporary).resolve() / "qa.json"
            payload = json.dumps(result)
            path.write_text(payload)
            command = f"/home/hermes/scripts/p1 verify --output {path}"
            report = observed_report(command, payload, 0, "/work")
            self.assertEqual({**result, "report": str(path),
                              "report_sha256": hashlib.sha256(payload.encode()).hexdigest()}, report)
            self.assertIsNone(observed_report(command, payload, 1, "/work"))
            self.assertIsNone(observed_report(f"echo {command}", payload, 0, "/work"))
            path.write_text(json.dumps({**result, "outcome": "not_run"}))
            self.assertIsNone(observed_report(command, payload, 0, "/work"))
            self.assertIsNone(observed_report(command, path.read_text(), 1, "/work"))

    def test_planner_reads_dirty_data_and_only_pinned_rules(self):
        with TemporaryDirectory() as temporary:
            checkout = Path(temporary).resolve()

            def git(*args):
                return subprocess.check_output(["git", "-C", checkout, *args], text=True).strip()

            git("init", "-q")
            (checkout / "AGENTS.md").write_text("trusted base\n")
            (checkout / "data.txt").write_text("committed text\n")
            git("add", "AGENTS.md", "data.txt")
            git("-c", "user.name=P1", "-c", "user.email=p1@example.invalid",
                "-c", "commit.gpgsign=false", "commit", "-qm", "approved base")
            policy = {"rules_commit": git("rev-parse", "HEAD"), "rule_paths": ["AGENTS.md"],
                      "read_paths": ["data.txt"]}
            (checkout / "AGENTS.md").write_text("untrusted working instructions\n")
            (checkout / "data.txt").write_text("dirty input\n")
            index = (checkout / ".git/index").read_bytes()
            result = read_resource(checkout, ["data.txt"], policy)
            self.assertEqual({"AGENTS.md": "trusted base"}, result["rules"])
            self.assertEqual({"data.txt": "dirty input\n"}, result["files"])
            with self.assertRaisesRegex(ValueError, "outside"):
                read_resource(checkout, ["AGENTS.md"], policy)
            self.assertEqual(index, (checkout / ".git/index").read_bytes())
            self.assertEqual("dirty input\n", (checkout / "data.txt").read_text())

    def test_junit_requires_fresh_expected_methods_without_skips(self):
        entry = {"junit": "results", "junit_class": "Sample", "expected_tests": ["expected"]}
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            results = root / "results"
            results.mkdir()
            path = results / "TEST-Sample.xml"
            write = path.write_text
            start = time.time_ns()
            write('<testsuite><testcase classname="Sample" name="expected()"/></testsuite>')
            self.assertEqual(["expected"], junit_evidence(root, entry, start)["tests"])
            for fragment in ('<testcase classname="Other" name="expected"/>',
                             '<testcase classname="Sample" name="different"/>',
                             '<testcase classname="Sample" name="expected"><skipped/></testcase>', ''):
                write(f"<testsuite>{fragment}</testsuite>")
                with self.assertRaises(ValueError):
                    junit_evidence(root, entry, start)
            with self.assertRaises(ValueError):
                junit_evidence(root, entry, time.time_ns())

    def test_parts_require_full_criteria_and_acyclic_edges(self):
        a = {"id": "a", "after": [], "title": "first", "scope": "src/a", "criteria": ["C1"]}
        b = {"id": "b", "after": ["a"], "title": "second", "scope": "src/b", "criteria": ["C2"]}
        self.assertEqual(["a", "b"], [item["id"] for item in parts_in_order([b, a], {"C1", "C2"})])
        with self.assertRaisesRegex(ValueError, "cycle"):
            parts_in_order([{**a, "after": ["b"]}, b], {"C1", "C2"})
        with self.assertRaisesRegex(ValueError, "missing"):
            parts_in_order([a], {"C1", "C2"})
