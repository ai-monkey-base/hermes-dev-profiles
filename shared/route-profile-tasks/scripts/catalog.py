import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError


WORKFLOWS = "hermes-workflows"
YAML_READER = YAML(typ="safe")


def read_mapping(path: Path, read):
    try:
        value = read(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, YAMLError):
        return {}
    return value if isinstance(value, dict) else {}


def strings(value):
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def workflow_entries(home: Path, profile: Path, config: dict):
    plugins = config.get("plugins") or {}
    toolsets = config.get("platform_toolsets") or {}
    if not isinstance(plugins, dict) or not isinstance(toolsets, dict):
        return []
    cli = toolsets.get("cli")
    if WORKFLOWS not in strings(plugins.get("enabled")) or WORKFLOWS in strings(plugins.get("disabled")):
        return []
    if cli is not None and "workflows" not in strings(cli):
        return []
    plugin = next((path for root in (profile, home)
                   if (path := root / "plugins" / WORKFLOWS / "__init__.py").is_file()), None)
    if plugin is None:
        return []

    # Workflows resolves its library from HERMES_HOME and validates its own
    # stored formats. Use a separate process to preserve each profile's scope.
    env = {**os.environ, "HERMES_HOME": str(profile), "HERMES_PROFILE_NAME": profile.name,
           "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        result = subprocess.run([sys.executable, __file__, "--read-library", str(plugin)],
                                env=env, capture_output=True, check=True, timeout=15, text=True)
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def read_library(plugin: Path):
    spec = importlib.util.spec_from_file_location("hermes_route_workflows", plugin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = json.loads(module.handle({"action": "library"}))
    return [{
        "name": row["name"],
        "description": row.get("description", ""),
        "tags": row.get("tags", []),
        "params": {
            key: {"required": "default" not in value, "description": value.get("desc", "")}
            for key, value in (row.get("params") or {}).items()
        },
    } for row in result["library"]]


def catalog(home: Path):
    from hermes_cli.profiles import list_profiles

    profiles = list_profiles(lazy_skill_count=True)
    default = next((profile for profile in profiles if profile.is_default), None)
    fallback = None
    if default and default.model and default.provider and default.provider != "auto":
        fallback = {"model": default.model, "provider": default.provider}

    root = home / "profiles"
    entries = []
    for installed in profiles:
        profile = installed.path.resolve()
        if installed.is_default or not profile.is_relative_to(root):
            continue
        config = read_mapping(profile / "config.yaml", YAML_READER.load)
        manifest = read_mapping(profile / "distribution.yaml", YAML_READER.load)
        description = installed.description or manifest.get("description")
        entries.append({
            "profile": installed.name,
            "description": description if isinstance(description, str) else "",
            "route_workflows_skill": (profile / "skills/route-workflows/SKILL.md").is_file(),
            "card_model_fallback": fallback if not (installed.model or installed.provider) else None,
            "workflows": workflow_entries(home, profile, config),
        })
    return entries


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--read-library":
        entries = read_library(Path(sys.argv[2]))
    else:
        home = Path(os.environ["HERMES_HOME"]).expanduser().resolve()
        entries = catalog(home)
    print(json.dumps(entries, ensure_ascii=False, indent=2))
