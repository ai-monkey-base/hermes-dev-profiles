import importlib.machinery
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check-profile-sources"
LOADER = importlib.machinery.SourceFileLoader("check_profile_sources", str(SCRIPT))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
CHECKER = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(CHECKER)


class SourceSnapshot(unittest.TestCase):
    def test_exact_snapshot_ignores_archive_attributes_git_overrides_and_replacements(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            checkout, snapshot = root / "checkout", root / "snapshot"
            checkout.mkdir()
            snapshot.mkdir()

            def git(*args):
                return subprocess.check_output(["git", "-C", str(checkout), *args], text=True).strip()

            def commit():
                git("add", ".")
                git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "Fixture")
                return git("rev-parse", "HEAD")

            git("init", "-q")
            source = checkout / "test_fixture.py"
            source.write_text("committed test\n")
            (checkout / ".gitattributes").write_text("test_fixture.py export-ignore\n")
            selected = commit()
            source.write_text("replacement test\n")
            replacement = commit()
            git("replace", selected, replacement)
            source.write_text("dirty test\n")
            with (patch.object(CHECKER, "ROOT", checkout),
                  patch.dict(os.environ, {"GIT_DIR": str(root / "wrong-git-dir")})):
                self.assertEqual(CHECKER.git("rev-parse", "HEAD").decode().strip(), replacement)
                CHECKER.extract_source(selected, snapshot)
            self.assertEqual((snapshot / source.name).read_text(), "committed test\n")

    def test_shared_skill_check_reads_copies_from_the_selected_revision(self):
        with TemporaryDirectory() as directory:
            checkout = Path(directory)

            def commit():
                subprocess.run(["git", "add", "."], cwd=checkout, check=True)
                subprocess.run(
                    ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                     "-c", "commit.gpgsign=false", "commit", "-qm", "Fixture"],
                    cwd=checkout, check=True,
                )
                return subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=checkout, text=True,
                ).strip()

            files = {
                "scripts/sync-route-workflows.py": SCRIPT.with_name("sync-route-workflows.py").read_text(),
                "profiles/developer/distribution.yaml": "distribution_owned:\n  - skills/run-verification\n",
                "shared/run-verification/SKILL.md": "Shared procedure\n",
                "profiles/developer/skills/run-verification/SKILL.md": "Stale procedure\n",
                "tests/test_fixture.py": "import unittest\nclass Control(unittest.TestCase):\n"
                                         "    def test_control(self):\n        self.assertTrue(True)\n",
            }
            subprocess.run(["git", "init", "-q"], cwd=checkout, check=True)
            for name, content in files.items():
                path = checkout / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            stale = commit()
            packaged = checkout / "profiles/developer/skills/run-verification/SKILL.md"
            packaged.write_text(files["shared/run-verification/SKILL.md"])
            synced = commit()
            with (patch.object(CHECKER, "ROOT", checkout),
                  patch.object(CHECKER, "check_manifests", return_value=1)):
                with patch.object(sys, "argv", [str(SCRIPT), stale]):
                    self.assertEqual(CHECKER.main(), 1)
                packaged.write_text("Dirty worktree procedure\n")
                with patch.object(sys, "argv", [str(SCRIPT), synced]):
                    self.assertEqual(CHECKER.main(), 0)

    def test_hermes_requirement_must_parse_and_match_pinned_version(self):
        CHECKER.check_hermes_requirement("fixture", ">=" + ".".join(map(str, CHECKER.HERMES_VERSION)))
        with self.assertRaisesRegex(ValueError, "invalid hermes_requires"):
            CHECKER.check_hermes_requirement("fixture", "invalid-version")
        with self.assertRaisesRegex(ValueError, "excludes Hermes"):
            CHECKER.check_hermes_requirement("fixture", ">=99.0.0")
