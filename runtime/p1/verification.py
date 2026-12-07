"""Execute a map's approved local scenario and validate its new evidence."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
from tempfile import NamedTemporaryFile
import time
from xml.etree import ElementTree

from . import context


def snapshot(execution):
    root, entry, current = context.resolve(execution["checkout"], execution["map_id"],
                                           execution["scenario"], execution["environment"])
    if any(value != current.get(key) for key, value in execution.items() if key != "revisions"):
        raise ValueError("The assigned verification map changed. Obtain a fresh plan.")
    return {**current, "candidate_id": fingerprint(root, entry, current)}


def observed_report(command, output, exit_code, workspace):
    if not isinstance(output, str):
        return None
    try:
        argv = shlex.split(command)
        if argv and Path(argv[0]).name.startswith("python"):
            argv = argv[1:]
        if len(argv) < 2 or Path(argv[0]).parts[-2:] != ("scripts", "p1") or argv[1] != "verify":
            return None
        path = (Path(workspace) / argv[argv.index("--output") + 1]).resolve(strict=True)
        raw = json.loads(output)
        with path.open("rb") as stream:
            artifact = stream.read(128 * 1024 + 1)
        if len(artifact) > 128 * 1024 or json.loads(artifact) != raw:
            return None
    except (OSError, ValueError, IndexError):
        return None
    fields = ("map_id", "map_version", "map_sha256", "scenario", "environment",
              "checkout", "revisions", "candidate_id", "outcome")
    if not isinstance(raw, dict) or not all(key in raw for key in fields):
        return None
    if (exit_code, raw["outcome"]) not in {(0, "passed"), (1, "failed")}:
        return None
    return {**{key: raw[key] for key in fields}, "report": str(path),
            "report_sha256": hashlib.sha256(artifact).hexdigest()}


def fingerprint(root, entry, binding):
    try:
        from dev_profiles_p0.candidate import observe
    except ImportError:
        from runtime.p0.candidate import observe
    scopes = {item: [] for item in binding["revisions"]}
    external = {}
    for name in entry["inputs"]:
        path = context.file_inside(root, name)
        matches = [item for item in scopes if path.is_relative_to(Path(item))]
        if matches:
            repo = max(matches, key=len)
            scopes[repo].append(path.relative_to(repo).as_posix())
        elif path.is_dir():
            for child in sorted(path.rglob("*")):
                if child.is_file():
                    relative = child.relative_to(root).as_posix()
                    content = context.file_inside(root, relative).read_bytes()
                    external[relative] = hashlib.sha256(content).hexdigest()
        elif path.is_file():
            external[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            external[name] = None
    data = [binding, external, {repo: observe(repo, inputs)["candidate_id"] for repo, inputs in scopes.items()}]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def junit_evidence(root, entry, started, evidence_dir=None):
    reports = context.file_inside(root, entry["junit"])
    files = sorted(reports.glob("TEST-*.xml"))
    relevant = [path for path in files if path.stat().st_mtime_ns >= started]
    expected = entry["junit_class"]
    seen = set()
    failures = []
    skipped = []
    artifacts = []
    for path in relevant:
        if path.is_symlink() or path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("JUnit XML is an unapproved link or exceeds the size limit.")
        raw = path.read_bytes()
        suite = ElementTree.fromstring(raw)
        cases = list(suite.iter("testcase"))
        if any(case.get("classname") != expected for case in cases):
            raise ValueError("The fresh JUnit report contains an unexpected test class.")
        for case in cases:
            label = case.get("name", "")
            name = entry.get("display_names", {}).get(label, label.split("(", 1)[0].split("[", 1)[0])
            seen.add(name)
            if case.find("failure") is not None or case.find("error") is not None:
                failures.append(name)
            if case.find("skipped") is not None:
                skipped.append(name)
        artifact = {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}
        if evidence_dir is not None:
            with NamedTemporaryFile(dir=evidence_dir, suffix=".xml", prefix="junit-", delete=False) as copy:
                copy.write(raw)
            artifact.update(original_path=str(path), path=copy.name)
        artifacts.append(artifact)
    missing = sorted(set(entry["expected_tests"]) - seen)
    if not seen or missing or skipped:
        raise ValueError(f"JUnit evidence is incomplete. Missing: {missing}. Skipped: {skipped}.")
    return {"class": expected, "tests": sorted(seen), "failures": failures, "artifacts": artifacts}


def execute(checkout, map_id, scenario, environment, output, timeout=360):
    report = {"outcome": "not_run", "started_at": datetime.now(timezone.utc).isoformat(),
              "commands": [], "map_id": map_id, "scenario": scenario, "environment": environment}
    output = Path(output).resolve()
    root = Path(checkout).resolve()
    if output.is_relative_to(root):
        raise ValueError("Write pilot evidence outside the tested checkout.")
    try:
        root, entry, binding = context.resolve(checkout, map_id, scenario, environment)
        report.update(binding)
        report["candidate_id"] = fingerprint(root, entry, binding)
        version = subprocess.run(["java", "-version"], cwd=root, capture_output=True, text=True, timeout=5)
        report["java"] = (version.stderr or version.stdout).splitlines()
        for argv in entry["commands"]:
            started = time.time_ns()
            with NamedTemporaryFile(dir=output.parent, suffix=".log", prefix=f"{scenario}-",
                                    delete=False) as log:
                try:
                    code = subprocess.run(argv, cwd=root, stdout=log, stderr=subprocess.STDOUT,
                                          timeout=timeout, check=False).returncode
                except subprocess.TimeoutExpired:
                    code = None
            path = Path(log.name)
            with path.open("rb") as stream:
                stream.seek(max(0, path.stat().st_size - 512 * 1024))
                lines = stream.read().decode("utf-8", errors="replace").splitlines()
            report["commands"].append({"argv": argv, "cwd": str(root), "exit": code, "log": str(path)})
            if code != 0:
                if code is not None and "junit" not in entry:
                    report["outcome"] = "failed"
                elif code is not None and any(line.endswith(":test FAILED") for line in lines):
                    report["junit"] = junit_evidence(root, entry, started, output.parent)
                    if report["junit"]["failures"]:
                        report["outcome"] = "failed"
                report["reason"] = "The mapped command failed or did not finish."
                break
        else:
            if "junit" in entry:
                task = f":{entry['root']}:test" if entry["root"] != "." else ":test"
                if not any(line.strip() == f"> Task {task}" for line in lines):
                    raise ValueError("No executed Gradle Test task was observed.")
                report["junit"] = junit_evidence(root, entry, started, output.parent)
                report["outcome"] = "failed" if report["junit"]["failures"] else "passed"
            elif all(line in lines for line in entry["expected_lines"]):
                report["comparisons"] = entry["expected_lines"]
                report["outcome"] = "passed"
            else:
                raise ValueError("The harness did not report all expected comparisons.")
        _, _, final = context.resolve(checkout, map_id, scenario, environment)
        if fingerprint(root, entry, final) != report["candidate_id"]:
            raise ValueError("Inputs changed during verification.")
    except (OSError, ValueError, ElementTree.ParseError, subprocess.SubprocessError) as error:
        report.update(outcome="not_run", reason=str(error))
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    with NamedTemporaryFile(dir=output.parent, mode="w", encoding="utf-8", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.close()
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
    return report
