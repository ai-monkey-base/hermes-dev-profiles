"""Verify the criteria, execution checks and write boundaries of a new plan."""

from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path
import re
import shlex
import unicodedata

from . import context


VERSION = 2
SCOPED_VERSION = 3
PLANNED_VERSIONS = {VERSION, SCOPED_VERSION}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}")
CRITERION_FIELDS = ("expected", "negative", "control", "source")
MEASUREMENT_FIELDS = ("command", "signal", "threshold", "negative_control", "cleanup")
MEASUREMENT_EVIDENCE = ("observed", "negative_observed", "cleanup_observed")
STAND_FIELDS = ("environment", "target_version", "observation", "cleanup")


def observed_stand_evidence(output):
    observed = {}
    if not isinstance(output, str):
        return observed
    for line in output.splitlines():
        if not line.startswith("HERMES_STAND_EVIDENCE "):
            continue
        raw = line.removeprefix("HERMES_STAND_EVIDENCE ")
        if len(raw) > 4000 or len(observed) >= 30:
            return {}
        try:
            record = json.loads(raw)
        except ValueError:
            return {}
        if not isinstance(record, dict):
            return {}
        key = record.get("criterion_id")
        if (not isinstance(key, str) or not ID.fullmatch(key) or key in observed
                or record.get("environment") != "stand" or type(record.get("cleanup_exit")) is not int
                or any(not isinstance(record.get(field), str) or not record[field].strip() for field in STAND_FIELDS)):
            return {}
        observed[key] = {field: record[field] for field in (*STAND_FIELDS, "cleanup_exit")}
    return observed


def check_measurement(value, key):
    if not isinstance(value, dict) or set(value) != set(MEASUREMENT_FIELDS) or any(
        not isinstance(value[field], str) or not value[field].strip() for field in MEASUREMENT_FIELDS
    ):
        raise ValueError(f"{key}: measurement requires command, signal, threshold, negative_control and cleanup.")


def criteria_index(criteria):
    if not isinstance(criteria, list) or not criteria:
        raise ValueError("The ready plan lacks sourced, checkable criteria.")
    indexed = {}
    for row in criteria:
        if not isinstance(row, dict):
            raise ValueError("Each criterion must be an object.")
        name = row.get("id")
        if not isinstance(name, str) or not ID.fullmatch(name) or name in indexed:
            raise ValueError("Criterion IDs must be valid and unique.")
        if any(not isinstance(row.get(key), str) or not row[key].strip() for key in CRITERION_FIELDS):
            raise ValueError(f"{name}: expected, negative, control and source are required.")
        indexed[name] = {key: row[key] for key in CRITERION_FIELDS}
        if "measurement" in row:
            check_measurement(row["measurement"], name)
            indexed[name]["measurement"] = row["measurement"]
    return indexed


def owner_amendments(answer, approved):
    if not isinstance(answer, str) or not answer.lstrip().startswith("{"):
        return {}
    try:
        decision = json.loads(answer)
    except ValueError as error:
        raise ValueError("The structured owner answer is not valid JSON.") from error
    edits = decision.get("criteria_amendments", {})
    if not isinstance(edits, dict) or set(edits) - set(approved):
        raise ValueError("Owner amendments must refer to the original criterion IDs.")
    for name, changes in edits.items():
        if (not isinstance(changes, dict) or not changes or set(changes) - {*CRITERION_FIELDS, "measurement"}
                or any(not isinstance(value, str) or not value.strip()
                       for field, value in changes.items() if field != "measurement")):
            raise ValueError(f"{name}: the owner amendment must supply the exact updated criterion fields.")
        if "measurement" in changes:
            check_measurement(changes["measurement"], name)
    return edits


def preserved_draft(nodes):
    approved = criteria_index(nodes["analysis"]["output"]["criteria"])
    draft = criteria_index(nodes["draft"]["output"]["criteria"])
    if approved != draft:
        raise ValueError("The draft must preserve the criteria from analysis until an owner decision.")
    return approved


def approved_criteria(nodes, criteria, status):
    approved = preserved_draft(nodes)
    owner = nodes.get("owner", {})
    answer = owner.get("output", {}).get("answer") if owner.get("status") == "done" else None
    edits = owner_amendments(answer, approved)
    expected = {key: {**row, **edits.get(key, {})} for key, row in approved.items()}
    if criteria_index(criteria) != expected:
        raise ValueError("The final plan must preserve all criterion IDs and their approved fields.")
    if not edits:
        return {}
    if not status.get("run_id") or not status.get("graph_revision"):
        raise ValueError("The criterion amendments lack a bound owner decision.")
    reference = {"run_id": status["run_id"], "graph_revision": status["graph_revision"], "gate": "owner"}
    return {key: reference for key in edits}


def check_bindings(result, inputs, require_checks):
    criteria = criteria_index(result["criteria"])
    measurements = {key: row["measurement"] for key, row in criteria.items() if "measurement" in row}
    checks = result.get("checks", [])
    if not isinstance(checks, list):
        raise ValueError("List the verification checks by criterion ID.")
    execution = inputs.get("execution_map")
    if execution is not None:
        if checks:
            raise ValueError("The admitted execution map supplies the checks for this plan.")
        binding = {field: execution[field] for field in ("map_id", "scenario", "environment")}
        bindings = {key: dict(binding) for key in sorted(criteria)}
        if measurements:
            _, entry, _ = context.resolve(execution["checkout"], execution["map_id"],
                                          execution["scenario"], execution["environment"])
            commands = {shlex.join(argv) for argv in entry["commands"]}
            for key, measurement in measurements.items():
                if measurement["command"] not in commands:
                    raise ValueError(f"{key}: measurement.command must match a command in the assigned map.")
                bindings[key]["measurement"] = measurement
        return bindings
    bindings = {}
    for check in checks:
        if not isinstance(check, dict):
            raise ValueError("Each verification check must be an object.")
        key = check.get("criterion_id")
        command = check.get("command")
        if not isinstance(key, str) or key not in criteria or key in bindings:
            raise ValueError("Provide at most one verification check for each approved criterion ID.")
        if not isinstance(command, str) or command not in inputs.get("test_commands", []):
            raise ValueError(f"{key}: use an operator-approved verification command.")
        environment = check.get("environment")
        if environment == "local":
            fields = ("command", "environment")
        elif environment == "stand":
            fields = ("command", *STAND_FIELDS)
        else:
            raise ValueError(f"{key}: use a local or stand verification environment.")
        if any(not isinstance(check.get(field), str) or not check[field].strip() for field in fields):
            raise ValueError(f"{key}: a stand check needs the target version, observation and cleanup.")
        bindings[key] = {field: check[field] for field in fields}
        if key in measurements:
            measurement = measurements[key]
            if command != measurement["command"]:
                raise ValueError(f"{key}: use the approved measurement.command as the check command.")
            bindings[key]["measurement"] = measurement
        if "combined_command" in check:
            alternate = check["combined_command"]
            if not isinstance(alternate, str) or alternate not in inputs.get("test_commands", []):
                raise ValueError(f"{key}: use an operator-approved combined verification command.")
            bindings[key]["combined_command"] = alternate
    if require_checks and bindings.keys() != criteria.keys():
        raise ValueError("Bind every delivery criterion to an execution map or an approved command.")
    return bindings


def verification_scope(conn, kb, part):
    from . import combined

    assembly = combined.assignment(conn, kb, kb.get_task(conn, part))
    if assembly is not None:
        return assembly.get("check_bindings"), True
    receipts = [event.payload for event in kb.list_events(conn, part)
                if event.kind == "dev_profiles_p1_part"
                and (event.payload or {}).get("plan_contract") in PLANNED_VERSIONS]
    if not receipts:
        return None, False
    if len(receipts) != 1:
        raise ValueError("The part must have one approved verification receipt.")
    return receipts[0]["checks"], False


def verify_check_evidence(planned, checks, outcome, receipts, command_digest, assembly=False):
    cited = set()
    for row in checks:
        key = row["criterion_id"]
        binding = planned.get(key)
        command = binding.get("command") if binding else None
        if assembly and binding:
            command = binding.get("combined_command", command)
        if binding is None or (command is not None and row["command"] != command):
            raise ValueError(f"{key}: the QA evidence differs from the planned verification check.")
        if outcome == "passed" and "measurement" in binding:
            observed = row.get("measurement")
            if not isinstance(observed, dict) or any(
                not isinstance(observed.get(field), str) or not observed[field].strip()
                for field in MEASUREMENT_EVIDENCE
            ):
                raise ValueError(f"{key}: passed QA needs the measured signal, negative control and observed cleanup.")
        if outcome == "passed" and command is not None and binding["environment"] == "stand":
            latest = next((receipt for receipt in reversed(receipts)
                           if receipt["command_id"] == command_digest(row["command"])), {})
            observed = latest.get("stand_evidence", {}).get(key, {})
            if (latest.get("exit") != 0 or observed.get("cleanup_exit") != 0
                    or any(observed.get(field) != binding[field] for field in STAND_FIELDS)):
                raise ValueError(f"{key}: stand QA needs observed version, outcome and successful cleanup.")
        cited.add(key)
    if outcome == "passed" and cited != set(planned):
        raise ValueError("Passed QA must cover every planned criterion of this part.")


def write_paths(part, root=None):
    paths = part.get("write_paths")
    if not isinstance(paths, list) or not paths:
        raise ValueError(f"{part['id']}: declare the paths this part may write.")
    normalized = [context.relative(value) for value in paths]
    if any(not path.parts for path in normalized) or len(set(normalized)) != len(normalized):
        raise ValueError(f"{part['id']}: use distinct, explicit write paths inside the checkout.")
    if root is not None:
        for path in normalized:
            scoped_path(root, path)
    return normalized


def path_key(root, path):
    root = Path(root)
    if (root / ".GIT").exists() and (root / ".GIT").samefile(root / ".git"):
        return type(path)(unicodedata.normalize("NFC", path.as_posix()).casefold())
    return path


def scoped_path(root, path):
    path = context.relative(str(path))
    if any(part.casefold() == ".git" for part in path.parts):
        raise ValueError(f"A scoped path cannot include Git metadata: {path}")
    resolved = context.file_inside(Path(root), path.as_posix())
    if resolved.is_file() and resolved.stat().st_nlink > 1:
        raise ValueError(f"A scoped path cannot use a hard link: {path}")
    return resolved


def overlaps(root, left, right):
    for path in left:
        key = path_key(root, path)
        for claim in right:
            other = path_key(root, claim)
            if key.is_relative_to(other) or other.is_relative_to(key):
                return path, claim
    return None


def check_scoped_parts(ordered, root):
    phases, scopes, inputs = {}, {}, {}
    for part in ordered:
        key = part["id"]
        paths = write_paths(part, root)
        declared = part.get("verification_paths")
        if not isinstance(declared, list) or not declared:
            raise ValueError(f"{key}: declare the paths read by this part's verification.")
        files = [context.relative(value) for value in declared]
        for path in files:
            scoped_path(root, path)
        input_keys = [path_key(root, path) for path in files]
        if any(not any(path_key(root, path).is_relative_to(scope) for scope in input_keys) for path in paths):
            raise ValueError(f"{key}: verification_paths must cover the planned writes.")
        for other, claims in scopes.items():
            conflict = overlaps(root, paths, claims)
            if conflict:
                raise ValueError(f"Parts {other} and {key} need one owner for {conflict[0]} / {conflict[1]}.")
        scopes[key], inputs[key] = paths, files
        phases[f"write {key}"] = [f"review {parent}" for parent in part["after"]]
        phases[f"review {key}"] = [f"write {key}"]
    for key, files in inputs.items():
        phases[f"review {key}"].extend(
            f"write {other}" for other, paths in scopes.items()
            if other != key and overlaps(root, paths, files)
        )
    try:
        TopologicalSorter(phases).prepare()
    except CycleError as error:
        route = " -> ".join(error.args[1])
        raise ValueError(f"Cycle in plan writes and reviews: {route}. Reorder or join the affected parts.") from None


def check_parallel_writes(ordered, root):
    ancestry = {}
    scopes = {}
    for part in ordered:
        key = part["id"]
        parents = set(part["after"])
        ancestry[key] = parents.union(*(ancestry[parent] for parent in parents))
        paths = write_paths(part, root)
        for other, claims in scopes.items():
            if other in ancestry[key]:
                continue
            for path in paths:
                for claim in claims:
                    if path.is_relative_to(claim) or claim.is_relative_to(path):
                        raise ValueError(f"Unordered parts {other} and {key} may both write {path} / {claim}.")
        scopes[key] = paths
