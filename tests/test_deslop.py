import hashlib
import importlib.util
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "profiles/developer/skills/deslop-please/scripts/deslop.py"
SPEC = importlib.util.spec_from_file_location("deslop", SCRIPT)
assert SPEC and SPEC.loader
deslop = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(deslop)


def make_archive() -> bytes:
    data = b"test binary"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as release:
        entry = tarfile.TarInfo("deslop-please")
        entry.size = len(data)
        release.addfile(entry, io.BytesIO(data))
    return buffer.getvalue()


class DeslopInstall(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.binary = Path(temporary.name) / "bin" / "deslop-please"
        self.archive = make_archive()
        self.enterContext(patch.object(deslop.platform, "system", return_value="Linux"))
        self.machine = self.enterContext(patch.object(deslop.platform, "machine", return_value="aarch64"))
        self.enterContext(patch.dict(deslop.ARTIFACTS, {
            ("Linux", "aarch64"): ("aarch64-unknown-linux-musl", hashlib.sha256(self.archive).hexdigest()),
        }))

    def test_install_writes_only_the_verified_binary(self):
        with patch.object(deslop, "urlopen", return_value=io.BytesIO(self.archive)) as download:
            deslop.install(self.binary)
        download.assert_called_once_with(
            f"{deslop.RELEASES}/v{deslop.VERSION}/deslop-please-aarch64-unknown-linux-musl-v{deslop.VERSION}.tar.gz",
            timeout=60,
        )
        self.assertEqual(self.binary.read_bytes(), b"test binary")
        self.assertEqual(self.binary.stat().st_mode & 0o777, 0o755)
        self.assertEqual(list(self.binary.parent.iterdir()), [self.binary])

    def test_checksum_mismatch_preserves_existing_binary(self):
        self.binary.parent.mkdir()
        self.binary.write_bytes(b"previous binary")
        with patch.object(deslop, "urlopen", return_value=io.BytesIO(self.archive + b"!")):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                deslop.install(self.binary)
        self.assertEqual(self.binary.read_bytes(), b"previous binary")

    def test_unsupported_platform_does_not_download(self):
        self.machine.return_value = "unsupported"
        with patch.object(deslop, "urlopen") as download:
            with self.assertRaisesRegex(ValueError, "unsupported platform"):
                deslop.install(self.binary)
        download.assert_not_called()
        self.assertFalse(self.binary.parent.exists())
