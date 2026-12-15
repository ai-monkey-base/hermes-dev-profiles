import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[1]
REVIEWER = REPO / "profiles/reviewer/skills/review-candidate/scripts/qa-evidence.py"
TESTER = REPO / "profiles/tester/skills/verify-candidate/scripts/qa-evidence.py"


class LocalQAEvidence(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.git("init", "-q")
        self.name = "src/test script.sh"
        self.path = self.root / self.name
        self.path.parent.mkdir()
        self.path.write_bytes(b"#!/bin/sh\nexit 0\n")
        (self.root / ".gitattributes").write_text("*.sh text eol=lf\n")
        self.git("add", "--all")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "Initial checkout")

    def git(self, *args):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        return subprocess.check_output(["git", "-C", self.root, *args], env=env, text=True).strip()

    def command(self, tool, operation, *paths, proof=None, checkout=None):
        args = [sys.executable, "-B", tool, operation, str(checkout or self.root)]
        if paths:
            args.extend(("--", *paths))
        return subprocess.run(args, input=json.dumps(proof) if proof is not None else None,
                              capture_output=True, text=True, timeout=15, check=False)

    def capture(self, *paths):
        result = self.command(REVIEWER, "capture", *(paths or (self.name,)))
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_role_copies_are_identical(self):
        self.assertEqual(REVIEWER.read_bytes(), TESTER.read_bytes())

    def test_clean_checkout_records_the_commit(self):
        proof = self.capture()
        self.assertEqual(proof["commit_sha"], self.git("rev-parse", "HEAD"))
        self.assertEqual(proof["workspace"], str(self.root))
        self.assertEqual(json.loads(self.command(TESTER, "verify", proof=proof).stdout), proof)
        (self.root / "untracked").write_text("New file in a previously clean checkout.\n")
        self.assertNotEqual(self.command(TESTER, "verify", proof=proof).returncode, 0)

    def test_dirty_review_detects_byte_change_with_same_head(self):
        self.path.write_bytes(b"#!/bin/sh\nexit 1\n")
        proof = self.capture()
        self.assertNotIn("commit_sha", proof)
        (self.root / "unrelated").write_text("Outside the reviewed scope.\n")
        self.assertEqual(self.command(TESTER, "verify", proof=proof).returncode, 0)
        self.path.write_bytes(b"#!/bin/sh\nexit 2\n")
        self.assertEqual(self.git("rev-parse", "HEAD"), proof["head"])
        result = self.command(TESTER, "verify", proof=proof)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(self.name, result.stderr)

    def test_post_test_verification_requires_the_same_live_review_and_bytes(self):
        self.path.write_bytes(b"#!/bin/sh\nexit 1\n")
        proof = self.capture()
        with tempfile.TemporaryDirectory() as external:
            fixture = Path(external) / "card.json"
            cli = Path(external) / "hermes"
            cli.write_text('#!/bin/sh\ncat "$QA_TEST_CARD"\n')
            cli.chmod(0o700)
            task = dict(id="t_approved", status="done", workspace_kind="dir", workspace_path=str(self.root))
            review = dict(id=19, profile="reviewer", outcome="completed", metadata={
                "review_outcome": "approved", "workspace": str(self.root), "qa_candidate": proof
            })
            state = {"task": task, "runs": [review]}
            with patch.dict(os.environ, {"PATH": external + os.pathsep + os.environ["PATH"],
                                         "QA_TEST_CARD": str(fixture)}):
                def verify_review():
                    fixture.write_text(json.dumps(state))
                    return self.command(TESTER, "verify-review", "qa-board", "t_approved", "19", proof=proof)

                self.assertEqual(verify_review().returncode, 0)
                state["runs"].append({**review, "id": 20})
                self.assertIn("current approval", verify_review().stderr)
                state["runs"].pop()
                task["status"] = "review"
                self.assertIn("no current completed review", verify_review().stderr)
                task["status"] = "done"
                self.path.write_bytes(b"#!/bin/sh\nexit 2\n")
                self.assertIn("Reviewed file changed", verify_review().stderr)

    def test_git_clean_does_not_hide_unreviewed_bytes(self):
        proof = self.capture()
        self.git("update-index", "--assume-unchanged", self.name)
        self.path.write_bytes(b"#!/bin/sh\r\nexit 0\r\n")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertNotIn("commit_sha", self.capture())
        self.assertIn(self.name, self.command(TESTER, "verify", proof=proof).stderr)

    def test_deletion_and_file_type_are_checked(self):
        self.path.unlink()
        proof = self.capture()
        self.assertEqual(proof["files"][self.name], ["absent"])
        self.assertEqual(self.command(TESTER, "verify", proof=proof).returncode, 0)
        self.path.mkdir()
        self.assertNotEqual(self.command(TESTER, "verify", proof=proof).returncode, 0)

    def test_link_requires_its_reviewed_target_and_rejects_escape(self):
        link = self.root / "link"
        link.symlink_to(self.name)
        self.assertNotEqual(self.command(REVIEWER, "capture", "link").returncode, 0)
        proof = self.capture("link", self.name)
        self.assertEqual(self.command(TESTER, "verify", proof=proof).returncode, 0)
        link.unlink()
        link.symlink_to(REVIEWER)
        self.assertNotEqual(self.command(REVIEWER, "capture", "link", self.name).returncode, 0)
        self.assertNotEqual(self.command(REVIEWER, "capture", "../outside").returncode, 0)

    def test_change_in_resolved_link_target_invalidates_approval(self):
        (self.root / "other.sh").write_bytes(self.path.read_bytes())
        alias = self.root / "alias"
        alias.symlink_to(self.name)
        (self.root / "link").symlink_to(alias.name)
        proof = self.capture("link", self.name, "other.sh")
        alias.unlink()
        alias.symlink_to("other.sh")
        result = self.command(TESTER, "verify", proof=proof)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Reviewed file changed: link", result.stderr)


    def combined_candidate(self):
        base = self.git("rev-parse", "HEAD")
        self.path.rename(self.root / "renamed script.sh")
        (self.root / "added.txt").write_text("new\n")
        self.git("add", "--all")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "Combined candidate")
        return base, self.git("rev-parse", "HEAD")

    def capture_delivery(self, base, candidate):
        result = self.command(REVIEWER, "capture-delivery", base, candidate, ".gitattributes")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def delivery_states(self, proof, candidate):
        task = {"status": "done", "workspace_kind": "dir", "workspace_path": str(self.root)}
        review = {"id": 19, "profile": "reviewer", "outcome": "completed", "metadata": {
            "review_outcome": "approved", "workspace": str(self.root), "qa_candidate": proof,
        }}
        qa = {"id": 23, "profile": "tester", "outcome": "completed", "metadata": {
            "test_outcome": "passed", "review_run_id": 19, "commit_sha": candidate,
            "qa_candidate": proof,
        }}
        return ({"task": {**task, "id": "t_review"}, "runs": [review]},
                {"task": {**task, "id": "t_qa"}, "runs": [qa], "parents": ["t_review"]})

    def combined_command(self, operation, args, states, proof=None):
        with tempfile.TemporaryDirectory() as external:
            for state in states:
                (Path(external) / f"{state['task']['id']}.json").write_text(json.dumps(state))
            cli = Path(external) / "hermes"
            cli.write_text('#!/bin/sh\ncat "$QA_TEST_CARDS/$5.json"\n')
            cli.chmod(0o700)
            env = {**os.environ, "PATH": external + os.pathsep + os.environ["PATH"],
                   "QA_TEST_CARDS": external}
            return subprocess.run([sys.executable, "-B", TESTER, operation, str(self.root), *args],
                                  input=json.dumps(proof) if proof is not None else None,
                                  env=env, capture_output=True, text=True, timeout=15)

    def verify_delivery(self, base, candidate, states):
        return self.combined_command("verify-delivery", (
            "default", "t_review", "t_qa", base, candidate, "--input", ".gitattributes",
        ), states)

    def test_delivery_captures_the_full_diff_including_the_old_name_and_check_input(self):
        base, candidate = self.combined_candidate()
        proof = self.capture_delivery(base, candidate)
        self.assertEqual(proof["base_sha"], base)
        self.assertEqual(proof["commit_sha"], candidate)
        self.assertEqual(set(proof["files"]), {
            self.name, "renamed script.sh", "added.txt", ".gitattributes",
        })
        self.assertEqual(proof["files"][self.name], ["absent"])

    def test_delivery_requires_a_clean_checkout_at_the_requested_commit(self):
        base, candidate = self.combined_candidate()
        (self.root / "added.txt").write_text("dirty\n")
        result = self.command(REVIEWER, "capture-delivery", base, candidate)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("clean checkout", result.stderr)

    def test_delivery_accepts_current_independent_review_and_qa_on_the_same_commit(self):
        base, candidate = self.combined_candidate()
        proof = self.capture_delivery(base, candidate)
        states = self.delivery_states(proof, candidate)
        preflight = self.combined_command("verify-review", (
            "default", "t_review", "19", "--delivery", base, candidate, "--input", ".gitattributes",
        ), states, proof=proof)
        self.assertEqual(preflight.returncode, 0, preflight.stderr)
        result = self.verify_delivery(base, candidate, states)
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual((receipt["commit_sha"], receipt["review_run_id"], receipt["qa_run_id"]),
                         (candidate, 19, 23))

    def test_delivery_refuses_an_approval_of_only_part_of_the_diff_or_missing_test_inputs(self):
        base, candidate = self.combined_candidate()
        for name in (self.name, ".gitattributes"):
            with self.subTest(path=name):
                proof = self.capture_delivery(base, candidate)
                del proof["files"][name]
                result = self.verify_delivery(base, candidate, self.delivery_states(proof, candidate))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stderr)

    def test_delivery_refuses_wrong_or_missing_verdicts_and_stale_review_run(self):
        base, candidate = self.combined_candidate()
        proof = self.capture_delivery(base, candidate)
        for scenario, expected in (
            ("developer completion", "current approval"), ("archived review", "completed review"),
            ("other SHA", "candidate"), ("failed QA", "passed QA"),
            ("unlinked QA", "parent"), ("new approval", "review run"),
        ):
            with self.subTest(scenario=scenario):
                review, qa = self.delivery_states(proof, candidate)
                if scenario == "developer completion":
                    review["runs"][-1]["profile"] = "developer"
                elif scenario == "archived review":
                    review["task"]["status"] = "archived"
                elif scenario == "other SHA":
                    qa["runs"][-1]["metadata"]["commit_sha"] = base
                elif scenario == "failed QA":
                    qa["runs"][-1]["metadata"]["test_outcome"] = "failed"
                elif scenario == "unlinked QA":
                    qa["parents"] = ["t_other"]
                else:
                    review["runs"].append({**review["runs"][-1], "id": 20})
                result = self.verify_delivery(base, candidate, (review, qa))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)

    def test_pre_test_delivery_review_refuses_a_legacy_partial_proof(self):
        base, candidate = self.combined_candidate()
        proof = self.capture("renamed script.sh")
        result = self.combined_command("verify-review", (
            "default", "t_review", "19", "--delivery", base, candidate,
        ), self.delivery_states(proof, candidate), proof=proof)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("expected delivery range", result.stderr)


if __name__ == "__main__":
    unittest.main()
