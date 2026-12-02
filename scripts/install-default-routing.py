import argparse
import os
import stat
import tempfile
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / "shared/route-profile-tasks"
SKILL_FILES = (Path("SKILL.md"), Path("scripts/catalog.py"))
BEGIN = "<!-- hermes-dev-profiles:default-routing:start -->"
END = "<!-- hermes-dev-profiles:default-routing:end -->"
BLOCK = f"""{BEGIN}
## Входящие рабочие задачи

При новой задаче со специализированным исполнителем применяй `route-profile-tasks` перед началом работы. После передачи ответь квитанцией, результат готовит исполнитель. Для уже переданной задачи используй её карточку Kanban. Общие вопросы веди в этом чате.
{END}"""


def with_routing(soul: str) -> str:
    if BEGIN not in soul and END not in soul:
        separator = "\n" if soul.endswith("\n") else "\n\n"
        return f"{soul + separator if soul else ''}{BLOCK}\n"
    if soul.count(BEGIN) != 1 or soul.count(END) != 1 or soul.index(BEGIN) > soul.index(END):
        raise ValueError("Invalid routing markers in SOUL.md")
    return soul[:soul.index(BEGIN)] + BLOCK + soul[soul.index(END) + len(END):]


def write(path: Path, content: bytes) -> None:
    if path.is_file() and path.read_bytes() == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(content)
            temporary.flush()
            temporary_path.chmod(mode)
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Install workflow routing in the default Hermes profile.")
    parser.add_argument("--home", type=Path, default=os.environ.get("HERMES_HOME"),
                        required="HERMES_HOME" not in os.environ)
    args = parser.parse_args()
    home = args.home.expanduser().resolve()
    if home.parent.name == "profiles" or not (home / "config.yaml").is_file():
        parser.error("--home must point to the default Hermes home with its config.yaml")

    soul = home / "SOUL.md"
    skill = home / "skills" / SOURCE.name
    files = {skill / file: (SOURCE / file).read_bytes() for file in SKILL_FILES}
    for path in [soul, *files]:
        if path.is_symlink() or not path.resolve().is_relative_to(home):
            parser.error(f"Cannot write outside the Hermes home: {path}")
    files[soul] = with_routing(soul.read_bytes().decode("utf-8") if soul.exists() else "").encode("utf-8")
    for path, content in files.items():
        write(path, content)
    print(f"Installed {SOURCE.name} in {home}")


if __name__ == "__main__":
    main()
