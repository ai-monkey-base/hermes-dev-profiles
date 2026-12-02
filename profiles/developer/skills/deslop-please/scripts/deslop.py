"""Provision and run the pinned deslop-please CLI within the installed profile."""

import hashlib
import io
import os
import platform
import sys
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen


# https://github.com/deterministic-machines/deslop-please/tree/deab9f15b9fb08e815b95a9c43c24220279a2cfe
VERSION = "0.2.0"
RELEASES = "https://github.com/deterministic-machines/deslop-please/releases/download"
ARTIFACTS = {
    ("Linux", "aarch64"): (
        "aarch64-unknown-linux-musl",
        "f53e7c4233e2b785d884ea876ee79a29236f0e95abc13d0d1dca91a190150362",
    ),
    ("Linux", "x86_64"): (
        "x86_64-unknown-linux-musl",
        "af80470b3d7cccb7218e066f8d505d72492d00fc1736c5843955badbeef2ac0d",
    ),
    ("Darwin", "arm64"): (
        "aarch64-apple-darwin",
        "dfac4b54303f24a4133c0022a7cb4e11b2fc851cb10ed99294d3c27b44d951a8",
    ),
}
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024


def install(binary: Path) -> None:
    host = (platform.system(), platform.machine())
    if host not in ARTIFACTS:
        raise ValueError(f"unsupported platform: {' '.join(host)}")
    target, expected = ARTIFACTS[host]
    url = f"{RELEASES}/v{VERSION}/deslop-please-{target}-v{VERSION}.tar.gz"
    with urlopen(url, timeout=60) as response:
        archive = response.read(MAX_ARCHIVE_BYTES + 1)
    if len(archive) > MAX_ARCHIVE_BYTES or hashlib.sha256(archive).hexdigest() != expected:
        raise ValueError("release archive SHA-256 or size does not match the pin")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as release:
        members = release.getmembers()
        if len(members) != 1 or members[0].name != "deslop-please" or not members[0].isfile():
            raise ValueError("expected one regular deslop-please binary in the release archive")
        source = release.extractfile(members[0])
        if source is None:
            raise ValueError("could not read the binary from the release archive")
        with source:
            payload = source.read()
    binary.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=binary.parent) as temporary:
        staged = Path(temporary) / binary.name
        staged.write_bytes(payload)
        staged.chmod(0o755)
        staged.replace(binary)
    print(f"Installed deslop-please {VERSION}: {binary}")


def main(args: list[str]) -> int:
    profile = Path(__file__).resolve().parents[3]
    binary = profile / "bin" / "deslop-please" / VERSION / "deslop-please"
    try:
        if args == ["install"]:
            install(binary)
            return 0
        if args and args[0] == "run":
            if not binary.is_file():
                raise ValueError(f"v{VERSION} is not installed; ask the operator to run this script with install")
            os.execv(binary, [str(binary), *args[1:]])
        print("usage: deslop.py install | run [deslop-please options]", file=sys.stderr)
        return 2
    except (OSError, EOFError, ValueError, tarfile.TarError) as error:
        print(f"deslop-please: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
