"""Invoke the pinned Hermes Workflows port inside the owning profile process."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

PLUGIN_PIN = "9d84714f00b7afd7fb69fdecc96139b956a6f37f"
OWNERS = {"planner", "devops"}


def verified_plugin(home):
    path = home / "plugins" / "hermes-workflows"
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        version = subprocess.check_output(["git", "-C", path, "rev-parse", "HEAD"], env=env,
                                          text=True, timeout=5).strip()
        tracked = subprocess.check_output(["git", "-C", path, "status", "--porcelain",
                                           "--untracked-files=no"], env=env, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("Install the pinned hermes-workflows plugin in the owning profile.") from error
    if version != PLUGIN_PIN or tracked:
        raise ValueError("The Workflows installation does not match the pinned tracked source.")
    if not (path / "__init__.py").is_file() or path.resolve() != path:
        raise ValueError("Workflows plugin must be installed in its owning profile.")
    return path


def invoke(home, action, arguments=None):
    if home.name not in OWNERS or home.parent.name != "profiles":
        raise ValueError("Choose the owning Workflows profile.")
    env = {key: value for key, value in os.environ.items() if not key.startswith("WF_")
           and not key.startswith("HERMES_KANBAN_") and key not in {
               "HERMES_PROFILE", "HERMES_PROFILE_NAME", "HERMES_SESSION_ID", "TERMINAL_CWD",
           }}
    env["HERMES_HOME"] = str(home)
    env["WF_OWNER_SESSION"] = ""
    engine = str(Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (engine, env.get("PYTHONPATH"))))
    package = __package__ + ".bridge"
    proc = subprocess.run([sys.executable, "-m", package], input=json.dumps([action, arguments or {}]),
                          text=True, capture_output=True, env=env, cwd=home,
                          timeout=140 if action == "watch" else 35)
    if proc.returncode:
        raise ValueError("The Workflows port did not return a usable response.")
    response = json.loads(proc.stdout)
    if "error" in response:
        raise ValueError(str(response["error"]))
    return response


def main():
    home = Path(os.environ["HERMES_HOME"]).resolve()
    try:
        action, arguments = json.load(sys.stdin)
        plugin = verified_plugin(home)
        from hermes_cli.config import load_config_readonly
        config = load_config_readonly()
        if "hermes-workflows" not in config.get("plugins", {}).get("enabled", []):
            raise ValueError("Enable hermes-workflows in the owning profile.")
        spec = importlib.util.spec_from_file_location("p1_workflows", plugin / "__init__.py")
        workflow = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(workflow)
        if action == "info":
            result = {"root": str(workflow.runs_root().resolve()),
                      "owner": workflow._common.launcher_profile(), "plugin_commit": PLUGIN_PIN}
        elif action == "watch":
            deadline = time.monotonic() + 120
            while True:
                result = workflow.act_status(arguments)
                if result.get("status") not in {"running", "pending"} or time.monotonic() >= deadline:
                    break
                time.sleep(1)
        else:
            handler = {"launch": workflow.act_run, "status": workflow.act_status,
                       "release": workflow.act_release, "resume": workflow.act_wait}[action]
            result = handler(arguments)
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
