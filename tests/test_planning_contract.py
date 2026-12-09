import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from runtime.p1 import planning, workflow


def criterion(name):
    return {"id": name, "expected": "Accept the input.", "negative": "Refuse an invalid input.",
            "control": "Keep the existing case.", "source": "Owner brief"}


def part(name, criterion_id, path, *after):
    return {"id": name, "title": name, "scope": f"Edit {path}.",
            "write_paths": [path], "verification_paths": [path], "criteria": [criterion_id], "after": list(after)}


class PlanningContract(unittest.TestCase):
    def test_conflicting_unordered_write_paths(self):
        parts = [part("source", "C1", "src"), part("cache", "C2", "src/cache.java")]
        with self.assertRaisesRegex(ValueError, "Unordered parts"):
            workflow.parts_in_order(parts, {"C1", "C2"}, planning.VERSION)
        parts[1]["write_paths"] = ["src-test/cache.java"]
        self.assertEqual(len(workflow.parts_in_order(parts, {"C1", "C2"}, planning.VERSION)), 2)

    def test_only_legacy_plans_allow_transitive_write_overlap(self):
        parts = [part("last", "C3", "build.gradle.kts", "middle"),
                 part("middle", "C2", "src/middle.java", "first"),
                 part("first", "C1", "build.gradle.kts")]
        ordered = workflow.parts_in_order(parts, {"C1", "C2", "C3"}, planning.VERSION)
        self.assertEqual([row["id"] for row in ordered], ["first", "middle", "last"])
        with TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, "need one owner"):
                workflow.parts_in_order(parts, {"C1", "C2", "C3"}, planning.SCOPED_VERSION, Path(root).resolve())

    def test_scoped_plan_rejects_case_alias_and_review_dependency_cycle(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / ".git").mkdir()
            parts = [part("A", "A", "Build.gradle"), part("B", "B", "build.gradle")]
            if (root / ".GIT").exists():
                with self.assertRaisesRegex(ValueError, "need one owner"):
                    workflow.parts_in_order(parts, {"A", "B"}, planning.SCOPED_VERSION, str(root))
            parts = [part("A", "A", "source.java"), part("B", "B", "build.gradle", "A")]
            parts[0]["verification_paths"].append("build.gradle")
            with self.assertRaisesRegex(ValueError, "Cycle in plan writes and reviews"):
                workflow.parts_in_order(parts, {"A", "B"}, planning.SCOPED_VERSION, str(root))

    def test_scoped_plan_rejects_crossed_review_cycle_and_allows_parallel_readers(self):
        a = part("A", "A", "a.txt")
        b = part("B", "B", "b.txt", "A")
        c = part("C", "C", "c.txt")
        d = part("D", "D", "d.txt", "C")
        a["verification_paths"].append("d.txt")
        c["verification_paths"].append("b.txt")
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with self.assertRaisesRegex(ValueError, "Cycle in plan writes and reviews") as failure:
                workflow.parts_in_order([a, b, c, d], set("ABCD"), planning.SCOPED_VERSION, root)
            for step in ("review A", "write B", "review C", "write D"):
                self.assertIn(step, str(failure.exception))

            c["verification_paths"] = ["c.txt", "a.txt"]
            a["verification_paths"] = ["a.txt", "c.txt"]
            accepted = workflow.parts_in_order([a, b, c, d], set("ABCD"), planning.SCOPED_VERSION, root)
            self.assertEqual([row["id"] for row in accepted], ["A", "C", "B", "D"])

    def test_old_parts_remain_readable_and_new_parts_need_scope(self):
        row = part("first", "C1", "a.txt")
        del row["write_paths"]
        self.assertEqual(len(workflow.parts_in_order([row], {"C1"})), 1)
        with self.assertRaisesRegex(ValueError, "declare the paths"):
            workflow.parts_in_order([row], {"C1"}, planning.VERSION)
        row["write_paths"] = ["../outside.txt"]
        with self.assertRaisesRegex(ValueError, "leaves its checkout"):
            workflow.parts_in_order([row], {"C1"}, planning.VERSION)

    def status(self, result, draft=None, answer=None):
        original = [criterion("C1"), criterion("C2")]
        return {
            "status": "done", "run_id": "20261207-120000-plan-change", "graph_revision": "0:abcd",
            "nodes": {
                "analysis": {"status": "done", "output": {"criteria": original}},
                "draft": {"status": "done", "output": {"criteria": draft if draft is not None else original,
                                                      "question": "Adjust C2?" if answer else ""}},
                "owner": {"status": "done", "output": {"answer": answer}} if answer else {"status": "skipped"},
                "result": {"status": "done", "output": {"status": "ready", "criteria": result, "parts": []}},
            },
        }

    def result(self, status, **inputs):
        return workflow.checked_result("plan_only", {"inputs": json.dumps({"plan_contract": 2, **inputs})}, status)

    def test_loss_of_criterion_in_draft_or_result(self):
        with self.assertRaisesRegex(ValueError, "draft must preserve"):
            self.result(self.status([criterion("C1")], draft=[criterion("C1")]))
        with self.assertRaisesRegex(ValueError, "final plan must preserve"):
            self.result(self.status([criterion("C1")]))

    def test_owner_amends_exact_fields_on_the_bound_gate(self):
        revised = [criterion("C1"), {**criterion("C2"), "expected": "Require 42."}]
        with self.assertRaisesRegex(ValueError, "approved fields"):
            self.result(self.status(revised, answer="Yes"))
        signed = self.status(revised, answer='{"criteria_amendments":{"C2":{"expected":"Require 42."}}}')
        result = self.result(signed)
        self.assertEqual(result["approved_criterion_ids"], ["C1", "C2"])
        self.assertEqual(result["criterion_decisions"], {"C2": {
            "run_id": signed["run_id"], "graph_revision": signed["graph_revision"], "gate": "owner",
        }})
        signed["nodes"]["result"]["output"]["criteria"].pop()
        with self.assertRaisesRegex(ValueError, "final plan must preserve"):
            self.result(signed)

    def test_measurement_remains_bound_from_analysis_to_qa(self):
        measurement = {"command": "./approved-check", "signal": "Elapsed time from the test log",
                       "threshold": "At most 100 ms", "negative_control": "Slow fixture exceeds the limit",
                       "cleanup": "No temporary files remain"}
        original = {**criterion("C1"), "measurement": measurement}
        edited = {**original, "measurement": {**measurement, "threshold": "At most 80 ms"}}
        status = self.status([edited])
        status["nodes"]["analysis"]["output"]["criteria"] = [original]
        status["nodes"]["draft"]["output"]["criteria"] = [original]
        status["nodes"]["result"]["output"]["checks"] = [
            {"criterion_id": "C1", "command": "./approved-check", "environment": "local"}
        ]
        with self.assertRaisesRegex(ValueError, "final plan must preserve"):
            self.result(status, test_commands=["./approved-check"])
        status["nodes"]["owner"] = {"status": "done", "output": {"answer": json.dumps(
            {"criteria_amendments": {"C1": {"measurement": edited["measurement"]}}}
        )}}
        result = self.result(status, test_commands=["./approved-check"])
        self.assertEqual(result["check_bindings"]["C1"]["measurement"], edited["measurement"])
        part = dict(id="part-1", scope="Check", criteria=["C1"], write_paths=["value"])
        result["decision"] = "Keep the approved timing."
        _, receipt = workflow.part_payload("t_plan", status["run_id"], result, part, None)
        self.assertEqual(receipt["checks"]["C1"]["measurement"], edited["measurement"])
        evidence = {"criterion_id": "C1", "command": "./approved-check"}
        with self.assertRaisesRegex(ValueError, "measured signal"):
            planning.verify_check_evidence(receipt["checks"], [evidence], "passed", [], str)
        observed = {**evidence, "measurement": {"observed": "76 ms",
                    "negative_observed": "120 ms in the slow fixture", "cleanup_observed": "Empty directory"}}
        planning.verify_check_evidence(receipt["checks"], [observed], "passed", [], str)

    def test_measurement_must_match_the_authorized_command(self):
        measurement = {"command": "./measurement", "signal": "Result", "threshold": "At most 100 ms",
                       "negative_control": "Slow fixture", "cleanup": "Fixture removed"}
        criterion_data = {**criterion("C1"), "measurement": measurement}
        result = {"criteria": [criterion_data], "checks": [
            {"criterion_id": "C1", "command": "./unrelated", "environment": "local"}
        ]}
        with self.assertRaisesRegex(ValueError, "measurement.command"):
            planning.check_bindings(result, {"test_commands": ["./unrelated"]}, True)
        map_binding = {"checkout": "/approved", "map_id": "named", "scenario": "sample", "environment": "local"}
        with patch.object(planning.context, "resolve", return_value=(None, {"commands": [["./measurement"]]}, {})):
            bindings = planning.check_bindings({"criteria": [criterion_data]}, {"execution_map": map_binding}, True)
            self.assertEqual(bindings["C1"]["measurement"], measurement)
            self.assertEqual(bindings["C1"]["scenario"], "sample")
            with self.assertRaisesRegex(ValueError, "assigned map"):
                altered = {**criterion_data, "measurement": {**measurement, "command": "./unrelated"}}
                planning.check_bindings({"criteria": [altered]}, {"execution_map": map_binding}, True)
        measurement.pop("cleanup")
        with self.assertRaisesRegex(ValueError, "measurement requires"):
            planning.criteria_index([criterion_data])

    def test_stand_check_requires_observation_version_and_cleanup(self):
        result = {"criteria": [criterion("C1")], "checks": [
            {"criterion_id": "C1", "command": "./approved-check", "environment": "stand"},
        ]}
        inputs = {"test_commands": ["./approved-check"]}
        with self.assertRaisesRegex(ValueError, "target version"):
            planning.check_bindings(result, inputs, True)
        result["checks"][0].update(target_version="release-42", observation="Ledger row committed",
                                   cleanup="Remove the fixture row and verify its absence.")
        binding = planning.check_bindings(result, inputs, True)["C1"]
        self.assertEqual(binding["target_version"], "release-42")
        with self.assertRaisesRegex(ValueError, "operator-approved"):
            planning.check_bindings(result, {"test_commands": []}, True)

    def test_delivery_needs_a_check_per_criterion_and_map_binds_all(self):
        result = {"criteria": [criterion("C1"), criterion("C2")]}
        with self.assertRaisesRegex(ValueError, "Bind every delivery criterion"):
            planning.check_bindings(result, {}, True)
        inputs = {"execution_map": {"map_id": "taksa", "scenario": "unit", "environment": "local"}}
        self.assertEqual(planning.check_bindings(result, inputs, True),
                         {"C1": inputs["execution_map"], "C2": inputs["execution_map"]})

    def test_part_qa_uses_its_planned_checks(self):
        bindings = {"C1": {"command": "./approved", "environment": "local"},
                    "C2": {"map_id": "unit", "environment": "local"}}
        correct = {"criterion_id": "C1", "command": "./approved"}
        mapped = {"criterion_id": "C2", "command": "scripts/p1 verify"}
        planning.verify_check_evidence(bindings, [correct, mapped], "passed", [], str)
        with self.assertRaisesRegex(ValueError, "differs from the planned"):
            planning.verify_check_evidence(bindings, [{**correct, "command": "./unrelated"}, mapped], "passed", [], str)
        with self.assertRaisesRegex(ValueError, "cover every planned criterion"):
            planning.verify_check_evidence(bindings, [correct], "passed", [], str)

    def test_stand_pass_needs_observed_version_outcome_and_cleanup(self):
        planned = {"environment": "stand", "target_version": "release-42",
                   "observation": "Ledger committed", "cleanup": "Fixture removed"}
        bindings = {"C1": {"command": "./check", **planned}}
        checks = [{"criterion_id": "C1", "command": "./check"}]
        observation = {"criterion_id": "C1", **planned, "cleanup_exit": 0}
        receipt = {"command_id": "./check", "exit": 0}
        for observed in ({}, {**observation, "target_version": "other"},
                         {**observation, "observation": "unconfirmed"},
                         {**observation, "cleanup_exit": 1}):
            proof = planning.observed_stand_evidence("HERMES_STAND_EVIDENCE " + json.dumps(observed))
            with self.assertRaisesRegex(ValueError, "stand QA needs"):
                planning.verify_check_evidence(bindings, checks, "passed",
                                               [{**receipt, "stand_evidence": proof}], str)
        proof = planning.observed_stand_evidence("HERMES_STAND_EVIDENCE " + json.dumps(observation))
        planning.verify_check_evidence(bindings, checks, "passed", [{**receipt, "stand_evidence": proof}], str)
        with self.assertRaisesRegex(ValueError, "stand QA needs"):
            planning.verify_check_evidence(bindings, checks, "passed",
                                           [{**receipt, "stand_evidence": proof}, receipt], str)
