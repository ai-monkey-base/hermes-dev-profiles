"""Verify the P2 MCP access boundary on synthetic linked worktrees."""

import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "p2-graph"
P2 = runpy.run_path(str(SCRIPT))
SOURCE = "class PilotSource { int initialSymbol() { return 7; } }\n"


def command(*args, **kwargs):
    return subprocess.check_output(args, **kwargs, text=True, timeout=100)


def confirm_refusal(client, name, **arguments):
    try:
        client.tool(name, **arguments)
    except ValueError as error:
        assert "outside this pilot" in str(error), error
    else:
        raise AssertionError(f"Forbidden request accepted: {name}")


def os_boundary(pilot, first, second):
    if pilot.backend == "native":
        def guarded(*args, executable):
            cmd, settings = pilot.command(*args, executable=executable)
            return subprocess.run(cmd, **settings, capture_output=True, text=True, timeout=10)

        assert guarded(str(first), executable="/bin/cat").stdout == SOURCE
        denied = guarded(str(second), executable="/bin/cat")
        assert denied.returncode and "Operation not permitted" in denied.stderr
        denied = guarded("-c", 'printf blocked >> "$1"', "sh", str(first), executable="/bin/sh")
        assert denied.returncode and "Operation not permitted" in denied.stderr
        for address in ("http://192.0.2.1/", "http://[2001:db8::1]/"):
            denied = guarded("-v", "--noproxy", "*", "--connect-timeout", "2", address,
                             executable="/usr/bin/curl")
            assert denied.returncode == 7 and "Operation not permitted" in denied.stderr, denied
    else:
        script = r"""
set -eu
source=/workspace/checkout/PilotSource.java
grep -q initialSymbol "$source"
test ! -e "$1"
if error=$( (printf blocked >> "$source") 2>&1); then exit 1; fi
printf '%s\n' "$error" | grep -qi 'read-only file system'
# The kernel can expose inactive tunnel interfaces even with Docker network none.
links=$(ip link show up)
set -- $(printf '%s\n' "$links" | awk -F ': ' '/^[0-9]+:/ {print $2}')
test "$#" -eq 1
test "$1" = lo
if ip -4 route get 192.0.2.1 >/dev/null 2>&1 ||
    ip -6 route get 2001:db8::1 >/dev/null 2>&1; then exit 1; fi
command -v nc >/dev/null
for address in 192.0.2.1 2001:db8::1; do
    if nc -w 2 "$address" 80 </dev/null; then exit 1; fi
done
"""
        pilot.check("-c", script, "p2-boundary", str(second), executable="/bin/sh")
    assert first.read_text() == SOURCE


def search(client, name):
    response = client.tool("search_graph", name_pattern=f"^{name}$", format="json")
    assert not response.get("isError"), response
    return json.loads(response["content"][0]["text"])["count"]


def hermes_worker(root, engine, pilot):
    from hermes_yaml import YAML

    fixture = runpy.run_path(str(engine / "tests/fakes/fake_llm_provider.py"))
    home = root / "hermes"
    env = {**os.environ, "PYTHONPATH": str(engine), "HERMES_HOME": str(home),
           "HERMES_INSTALL_STATE_DIR": str(root / "install"), "PYTHONDONTWRITEBYTECODE": "1"}
    home.mkdir()
    role = "developer" if pilot.backend == "native" else "architect"
    hermes = [sys.executable, "-m", "hermes_cli.main"]
    command(*hermes, "profile", "install", str(SCRIPT.parents[1] / "profiles" / role), "--yes",
            cwd=pilot.checkout, env=env)
    profile = home / "profiles" / role
    config_path = profile / "config.yaml"
    fragment = Path("mcp/codebase-memory.json")
    assert (profile / fragment).read_bytes() == (SCRIPT.parents[1] / "profiles" / role / fragment).read_bytes()
    yaml = YAML(typ="safe")
    config = yaml.load(config_path.read_text())
    prefix = "mcp__codebase_memory__"
    names = {prefix + tool for tool in P2["TOOLS"]}

    def respond(request):
        body = request["body"]
        replies = [message for message in body["messages"] if message.get("role") == "tool"]
        if replies:
            assert "PilotSource.java" in replies[-1]["content"], replies[-1]
            return fixture["Text"]("P2 fixture graph observed.")
        functions = {item["function"]["name"]: item["function"] for item in body.get("tools", [])}
        query = {"name_pattern": "^PilotSource$", "format": "json"}
        graph = {name for name in functions if name.startswith(prefix)}
        if graph:
            assert graph == names, graph
            return fixture["ToolCall"](prefix + "search_graph", query)
        catalog = functions["tool_search"]["description"]
        assert all(name in catalog for name in names) and prefix + "index_repository" not in catalog
        return fixture["ToolCall"]("tool_call", {"calls": [{"name": prefix + "search_graph",
                                                             "arguments": query}]})

    with fixture["FakeLLMServer"](respond) as server:
        config.update({"model": {"provider": "custom", "base_url": server.base_url,
                                 "default": fixture["MODEL_ID"], "context_length": 128000},
                       "terminal": {"backend": "local"}, "telemetry": {"shared_metrics": {
                           "enabled": False, "send": False, "offer_version": fixture["OFFER_VERSION"],
                       }}})
        with config_path.open("w") as stream:
            yaml.dump(config, stream)
        (profile / ".env").write_text("OPENAI_API_KEY=sk-fake-e2e\n")
        previous = config_path.read_bytes()
        opt_in = json.loads(command(sys.executable, str(SCRIPT), "--state", str(pilot.state),
                                    "config", "--role", role, env=env))
        config.setdefault("mcp_servers", {}).update(opt_in["mcp_servers"])
        config["platform_toolsets"]["cli"].append(opt_in["cli_toolset"])
        with config_path.open("w") as stream:
            yaml.dump(config, stream)
        try:
            report = json.loads(command(sys.executable, str(SCRIPT), "--state", str(pilot.state),
                                        "doctor", "--role", role, "--profile-config", str(config_path), env=env))
            assert report["profile"]["surface_tools"] == {"cli": P2["TOOLS"]}
            assert report["profile"]["model"] == {"provider": "custom", "name": fixture["MODEL_ID"]}
            cli = [*hermes, "-p", role]
            test = [*cli, "mcp", "test", P2["SERVER"]]
            assert "Tools discovered: 5" in command(*test, cwd=pilot.checkout, env=env)
            reply = command(*cli, "chat", "-Q", "-q", "Find the fixture graph symbol.",
                            cwd=pilot.checkout, env=env)
            assert "P2 fixture graph observed." in reply and server.main_requests()
        finally:
            config_path.write_bytes(previous)
        disabled = subprocess.run(test, cwd=pilot.checkout, env=env, capture_output=True, timeout=30)
        assert disabled.returncode == 3, disabled
    print(f"{role}: five tools, loopback model graph response, opt-in rollback ({pilot.backend})")


def smoke(root, backend, binary, engine):
    first, second = root / "first", root / "second"
    first.mkdir()
    command("git", "init", "-q", cwd=first)
    file = first / "PilotSource.java"
    file.write_text(SOURCE)
    command("git", "add", "PilotSource.java", cwd=first)
    command("git", "-c", "user.name=P2", "-c", "user.email=p2@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", "P2 fixture", cwd=first)
    command("git", "worktree", "add", "--detach", "-q", str(second), cwd=first)
    worktrees = []
    for role, checkout in (("primary", first), ("neighbor", second)):
        state = root / role
        command(sys.executable, str(SCRIPT), "--state", str(state), "prepare", "--backend", backend,
                "--binary", str(binary), "--checkout", str(checkout))
        worktrees.append(P2["Pilot"](state, json.loads((state / "binding.json").read_text())))
    primary, neighbor = worktrees
    binding_path = primary.state / "binding.json"
    original_binding = binding_path.read_bytes()
    original_project = primary.project()
    prepare = [sys.executable, str(SCRIPT), "--state", str(primary.state), "prepare",
               "--backend", backend, "--binary", str(binary), "--checkout"]
    retried = json.loads(command(*prepare, str(first)))
    assert retried["project"] == primary.project() == original_project
    rebound = subprocess.run([*prepare, str(second)], text=True, capture_output=True, timeout=30)
    assert rebound.returncode and "different binding" in rebound.stderr
    assert binding_path.read_bytes() == original_binding
    os_boundary(primary, file, second / file.name)
    with P2["MCP"](primary) as one, P2["MCP"](neighbor) as two:
        advertised = {tool["name"] for tool in one.call("tools/list", {})["tools"]}
        assert advertised == set(P2["TOOLS"]), advertised
        confirm_refusal(one, "search_graph", project=str(second), name_pattern="initialSymbol")
        for name in ("index_repository", "delete_project", "manage_adr", "query_graph"):
            confirm_refusal(one, name)
        assert search(one, "initialSymbol") == search(two, "initialSymbol") == 1
        assert search(one, "mcpDirtyProbe") == search(two, "mcpDirtyProbe") == 0
        start = time.monotonic()
        try:
            file.write_text(SOURCE.replace("initialSymbol", "mcpDirtyProbe"))
            while time.monotonic() - start < 40:
                if search(one, "mcpDirtyProbe"):
                    break
                time.sleep(0.25)
            else:
                raise AssertionError("The live session did not refresh its index.")
            assert search(two, "mcpDirtyProbe") == 0
            print(f"{backend}: scoped MCP, OS controls and live refresh ({time.monotonic()-start:.2f}s)")
        finally:
            file.write_text(SOURCE)
    if engine:
        hermes_worker(root, engine, primary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", choices=P2["DIGESTS"])
    parser.add_argument("binary", type=Path)
    parser.add_argument("--engine", type=Path)
    parser.add_argument("--scratch-dir", type=Path, default=Path("/tmp"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="p2-", dir=args.scratch_dir.resolve(strict=True)) as tmp:
        engine = args.engine.resolve(strict=True) if args.engine else None
        smoke(Path(tmp).resolve(), args.backend, args.binary.resolve(strict=True), engine)
