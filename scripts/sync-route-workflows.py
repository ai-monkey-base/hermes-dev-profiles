import argparse
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ("route-workflows", "resolve-repo-context", "run-verification", "macos-terminal")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the managed copies of shared profile skills.")
    parser.add_argument("--write", action="store_true", help="Copy the shared skill into each profile package.")
    args = parser.parse_args()

    out_of_sync = []
    for manifest in sorted((ROOT / "profiles").glob("*/distribution.yaml")):
        owned = {line.strip().removeprefix("- ") for line in manifest.read_text().splitlines()
                 if line.startswith("  - skills/")}
        for name in SKILLS:
            if f"skills/{name}" not in owned:
                continue
            relative = Path(name) / "SKILL.md"
            source = (ROOT / "shared" / relative).read_bytes()
            target = manifest.parent / "skills" / relative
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
