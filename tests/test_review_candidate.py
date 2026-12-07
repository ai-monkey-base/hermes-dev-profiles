import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROFILE_REPO = Path(__file__).resolve().parents[1]
REVIEW_GUARD = PROFILE_REPO / "pilots/p0/profiles/reviewer/skills/review-candidate/scripts/review_guard.py"
TRUSTED_REF = "refs/worktree/hermes/review-base"


class ReviewRepository(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.git("init", "-q")
        (self.root / ".gitattributes").write_text("*.sh text eol=lf\n")
        (self.root / ".gitignore").write_text("ignored/\n")
        (self.root / "AGENTS.md").write_text("Trusted test command.\n")
        self.script = self.root / "test script.sh"
        self.script.write_bytes(b"#!/bin/sh\nexit 0\n")
        self.script.chmod(0o755)
        self.commit()

    def git(self, *args, cwd=None):
        return subprocess.check_output(["git", "-C", cwd or self.root, *args]).decode().strip()

    def commit(self):
        self.git("add", "--all")
        self.git("-c", "user.name=Review fixture", "-c", "user.email=review@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")

    def guard(self, root=None):
        payload = json.dumps({"cwd": str(root or self.root), "extra": {"kanban_task_id": "t_test"}})
        result = subprocess.check_output([sys.executable, REVIEW_GUARD], input=payload, text=True)
        return json.loads(result) if result else None

    def test_guard_blocks_changed_and_ignored_rules(self):
        self.assertEqual(self.guard()["action"], "block")
        self.git("update-ref", TRUSTED_REF, "HEAD")
        self.assertIsNone(self.guard())
        self.git("update-index", "--assume-unchanged", "AGENTS.md")
        (self.root / "AGENTS.md").write_text("Candidate test command.\n")
        self.assertIn("AGENTS.md", self.guard()["message"])
        (self.root / "AGENTS.md").write_text("Trusted test command.\n")
        hidden = self.root / "ignored/subdirectory/AGENTS.md"
        hidden.parent.mkdir(parents=True)
        hidden.write_text("Ignored candidate instructions.\n")
        self.assertIn("ignored/subdirectory/AGENTS.md", self.guard()["message"])

    def test_guard_checks_pinned_commit_instead_of_current_head(self):
        self.git("update-ref", TRUSTED_REF, "HEAD")
        (self.root / "AGENTS.md").write_text("Candidate test command.\n")
        self.commit()
        self.assertEqual(self.guard()["action"], "block")

        other = self.root / "linked checkout"
        self.git("worktree", "add", "--detach", other, "HEAD")
        self.assertIn(TRUSTED_REF, self.guard(other)["message"])
        self.git("update-ref", TRUSTED_REF, "HEAD", cwd=other)
        self.assertIsNone(self.guard(other))
        self.assertEqual(self.guard()["action"], "block")


if __name__ == "__main__":
    unittest.main()
