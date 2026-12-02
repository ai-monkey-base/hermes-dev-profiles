import argparse
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL = Path("route-workflows/SKILL.md")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the copies of the shared workflow routing skill.")
    parser.add_argument("--write", action="store_true", help="Copy the shared skill into each profile package.")
    args = parser.parse_args()

    source = (ROOT / "shared" / SKILL).read_bytes()
    out_of_sync = []
    for manifest in sorted((ROOT / "profiles").glob("*/distribution.yaml")):
        target = manifest.parent / "skills" / SKILL
        if target.is_file() and target.read_bytes() == source:
            continue
        if args.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source)
        else:
            out_of_sync.append(target.relative_to(ROOT))

    for target in out_of_sync:
        print(f"Out of sync: {target}")
    return int(bool(out_of_sync))


if __name__ == "__main__":
    raise SystemExit(main())
