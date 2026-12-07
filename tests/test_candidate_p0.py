import subprocess
import tempfile
import unittest
from pathlib import Path

from runtime.p0.candidate import observe, review_file


class CandidateInputs(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.git("init", "-q")
        (self.root / ".gitattributes").write_text("*.txt text eol=lf\n")
        (self.root / "source.txt").write_bytes(b"line\n")
        (self.root / "tests").mkdir()
        (self.root / "tests" / "assertions").write_bytes(b"assertion\n")
        (self.root / ".gitignore").write_text("local.input\n")
        self.git("add", ".")
        self.git("-c", "user.name=P0 fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "test fixture")

    def git(self, *arguments):
        return subprocess.check_output(["git", "-C", self.root, *arguments])

    def fingerprint(self):
        return observe(self.root, ["source.txt", "tests", "local.input"])["candidate_id"]

    def test_raw_staged_untracked_deleted_and_named_ignored_inputs(self):
        baseline = self.fingerprint()
        self.git("update-index", "--assume-unchanged", "source.txt")
        (self.root / "source.txt").write_bytes(b"line\r\n")
        self.assertNotEqual(baseline, self.fingerprint())
        (self.root / "source.txt").write_bytes(b"line\n")
        self.assertEqual(baseline, self.fingerprint())

        self.git("update-index", "--no-assume-unchanged", "source.txt")
        (self.root / "source.txt").write_bytes(b"staged\n")
        self.git("add", "source.txt")
        (self.root / "source.txt").write_bytes(b"line\n")
        staged = self.fingerprint()
        self.assertNotEqual(baseline, staged)

        extra = self.root / "tests" / "untracked"
        extra.write_bytes(b"fixture")
        self.assertNotEqual(staged, self.fingerprint())
        extra.unlink()
        self.assertEqual(staged, self.fingerprint())

        local = self.root / "local.input"
        local.write_bytes(b"explicitly selected ignored input")
        self.assertNotEqual(staged, self.fingerprint())
        local.unlink()

        (self.root / "tests" / "assertions").unlink()
        self.assertNotEqual(staged, self.fingerprint())
        self.assertEqual([b"MM source.txt", b" D tests/assertions"],
                         self.git("status", "--short").splitlines())

    def test_symlink_requires_observing_the_regular_target(self):
        (self.root / "test-link").symlink_to("source.txt")
        with self.assertRaisesRegex(ValueError, "target"):
            observe(self.root, ["test-link"])
        first = observe(self.root, ["test-link", "source.txt"])
        (self.root / "source.txt").write_bytes(b"changed")
        self.assertNotEqual(first, observe(self.root, ["test-link", "source.txt"]))

    def test_review_uses_the_captured_files_and_their_bytes(self):
        (self.root / "tests" / "local.input").write_text("ignored")
        (self.root / "tests" / "alias").symlink_to("assertions")
        inputs = ["tests"]
        captured = observe(self.root, inputs, for_review=True)
        files = captured.pop("review_files")
        self.assertEqual(captured, observe(self.root, inputs))
        target = self.root / "tests" / "assertions"
        self.assertEqual(review_file(self.root, files, "tests/alias"), str(target))
        self.assertEqual(review_file(self.root, files, str(target)), str(target))
        (self.root / "tests" / "future").write_text("created during review")
        for path in ("source.txt", "tests", "tests/local.input", "tests/future"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "file covered by the review candidate"):
                review_file(self.root, files, path)
        target.write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed since the start of review"):
            review_file(self.root, files, "tests/alias")
