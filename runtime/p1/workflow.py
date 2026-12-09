"""Bind a Kanban card to one pinned Workflows run and import its verified result."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from . import bridge, ci, context, planning

ROUTES = {"plan_only": ("planner", "plan-change"), "plan_delivery": ("planner", "plan-change"),
          "observe_ci": ("devops", "observe-delivery"), "review_only": ("reviewer", None)}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}")
RUN_ID = re.compile(r"\d{8}-\d{6}-[a-z0-9_-]{1,40}")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS dev_profiles_p1_routes (
        card TEXT PRIMARY KEY, mode TEXT NOT NULL, checkout TEXT NOT NULL, inputs TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS dev_profiles_p1_runs (
        card TEXT PRIMARY KEY, lane TEXT NOT NULL, location TEXT NOT NULL, template TEXT NOT NULL,
        binding TEXT NOT NULL, run_id TEXT, revision TEXT)""")


def route(conn, task_id):
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='dev_profiles_p1_routes'").fetchone() is None:
        return None
    return conn.execute("SELECT * FROM dev_profiles_p1_routes WHERE card=?", (task_id,)).fetchone()


def admit(conn, task_id, mode, checkout, inputs):
    schema(conn)
    conn.execute("INSERT INTO dev_profiles_p1_routes VALUES (?, ?, ?, ?)",
                 (task_id, mode, checkout, json.dumps(inputs, ensure_ascii=False)))


def normalized_inputs(mode, options):
    allowed = {"design", "paths", "map_id", "scenario"}
    if mode == "observe_ci":
        allowed = {"target", "number", "sha", "proof_card"}
    elif mode == "review_only":
        allowed = {"paths"}
    if not isinstance(options, dict) or set(options) - allowed:
        raise ValueError("Unexpected input for the selected P1 route.")
    if mode in {"plan_only", "plan_delivery", "review_only"}:
        if type(options.get("design", False)) is not bool:
            raise ValueError("Design must be an explicit boolean.")
        paths = options.get("paths", [])
        if not isinstance(paths, list):
            raise ValueError("List the files within the approved read resource.")
        for path in paths:
            context.relative(path)
        if mode == "review_only" and not paths:
            raise ValueError("Select the exact local paths for review.")
        if bool(options.get("map_id")) != bool(options.get("scenario")) or any(
            key in options and (not isinstance(options[key], str) or not ID.fullmatch(options[key]))
            for key in ("map_id", "scenario")
        ):
            raise ValueError("Select valid ALFA map and scenario IDs together.")
    else:
        if not isinstance(options.get("target"), str) or not ID.fullmatch(options["target"]):
            raise ValueError("Use a configured CI target name.")
        if type(options.get("number")) is not int or options["number"] < 1:
            raise ValueError("Use an explicit positive PR, MR or build number.")
        if not isinstance(options.get("sha"), str) or not ci.SHA.fullmatch(options["sha"]):
            raise ValueError("Provide the approved full source SHA.")
        proof = options.get("proof_card")
        if proof is not None and (not isinstance(proof, str) or not re.fullmatch(r"t_[0-9a-f]{8}", proof)):
            raise ValueError("Provide the full linked implementation card ID.")
    return options


def policy_for(home):
    from hermes_cli.config import read_user_config_raw

    return read_user_config_raw(home / "config.yaml").get("dev_profiles_p1", {})


def read_grant(home, root, paths):
    grant = policy_for(home).get("read_resources", {}).get(root)
    if not isinstance(grant, dict):
        raise ValueError("The chosen checkout has no approved planner read resource.")
    if not isinstance(grant.get("read_paths"), list) or not set(paths) <= set(grant["read_paths"]):
        raise ValueError("At least one requested input is outside the approved read resource.")
    return grant


def check_planning_profiles(home, design):
    from hermes_cli.config import read_user_config_raw
    from tools.toolsets import enabled_mcp_server_names

    roles = ("planner", "analyst", "architect") if design else ("planner", "analyst")
    for role in roles:
        config = read_user_config_raw(home.parent / role / "config.yaml")
        if (config.get("platform_toolsets", {}).get("cli") != ["todo"]
                or enabled_mcp_server_names(config)):
            raise ValueError(f"{role}: formal planning requires platform_toolsets.cli: [todo] "
                             "and no enabled MCP servers.")


def validate_entry(home, mode, root, inputs):
    if mode == "observe_ci":
        ci.target(policy_for(home), inputs["target"], inputs["number"])
    elif mode in {"plan_only", "plan_delivery"}:
        check_planning_profiles(home, inputs.get("design"))
        paths = inputs.get("paths", [])
        grant = read_grant(home, root, paths)
        resource = context.read_resource(root, paths, grant)
        contract = planning.SCOPED_VERSION if mode == "plan_delivery" else planning.VERSION
        accepted = {**inputs, "plan_contract": contract, "resource_ref": digest(resource)}
        if inputs.get("map_id"):
            accepted["execution_map"] = execution_map(root, inputs, grant)
        else:
            accepted["test_commands"] = verification_commands(root)
            if mode == "plan_delivery" and not accepted["test_commands"]:
                raise ValueError("Configure an approved tester command or select an execution map before planning delivery.")
        return accepted
    elif mode == "review_only":
        for path in inputs["paths"]:
            candidate = context.file_inside(Path(root), path)
            if not candidate.exists():
                raise ValueError(f"Local review input is unavailable: {path}")
    return inputs


def verification_commands(root):
    from agent.redact import redact_sensitive_text
    from hermes_cli.config import read_user_config_raw
    from hermes_cli.profiles import get_profile_dir

    path = get_profile_dir("tester") / "config.yaml"
    if not path.is_file():
        return []
    commands = read_user_config_raw(path).get("dev_profiles_p0", {}).get("test_commands", {}).get(root, [])
    if not isinstance(commands, list) or any(
        not isinstance(command, str) or not command.strip() for command in commands
    ):
        raise ValueError("Configure the approved tester commands for this checkout as a list.")
    return [command for command in commands if redact_sensitive_text(command, force=True) == command]


def execution_map(root, inputs, grant):
    map_root = grant.get("map_checkout", root)
    if not Path(root).is_relative_to(Path(map_root)):
        raise ValueError("The configured map root must contain the admitted Git checkout.")
    _, _, binding = context.resolve(map_root, inputs["map_id"], inputs["scenario"], "local")
    if root not in binding["revisions"]:
        raise ValueError("The admitted Git checkout is not an input of the selected verification map.")
    return binding


def prepare(task, operation, home, conn, kb):
    mode = operation["mode"]
    family = ROUTES[mode][1]
    template = (home / "workflows" / "library" / (family + ".json")).read_bytes()
    graph = json.loads(template)["graph"]
    if graph.get("name") != family:
        raise ValueError("Workflow template name differs from the accepted route.")
    inputs = json.loads(operation["inputs"])
    settings = policy_for(home)
    if mode == "observe_ci":
        proof = release_proof(conn, kb, inputs, settings)
        graph["nodes"][0]["output"] = ci.observe(settings, inputs["target"], inputs["number"],
                                                 inputs["sha"], proof)
        context_map = {}
    else:
        check_planning_profiles(home, inputs.get("design"))
        root = operation["checkout"]
        grant = read_grant(home, root, inputs.get("paths", []))
        data = context.read_resource(root, inputs.get("paths", []), grant)
        if inputs.get("resource_ref") and digest(data) != inputs["resource_ref"]:
            raise ValueError("The admitted repo inputs or trusted rules changed before planning.")
        if inputs.get("test_commands") and not set(inputs["test_commands"]) <= set(verification_commands(root)):
            raise ValueError("An admitted verification command is no longer approved.")
        if inputs.get("map_id"):
            binding = execution_map(root, inputs, grant)
            if inputs.get("execution_map", binding) != binding:
                raise ValueError("The admitted verification map or its Git revisions changed before planning.")
            data["execution_map"] = binding
        data.update(request=task.body, route=mode, test_commands=inputs.get("test_commands", []))
        if inputs.get("design"):
            design = next(node for node in graph["nodes"] if node["id"] == "design")
            design["when"] = "1 == 1"
        else:
            graph["nodes"] = [node for node in graph["nodes"] if node["id"] != "design"]
            for node in graph["nodes"]:
                if "design" in node.get("after", []):
                    node["after"] = [dependency for dependency in node["after"] if dependency != "design"]
        plan_inputs = {key: value for key, value in data.items() if key != "files"}
        plan_inputs["file_paths"] = list(data["files"])
        context_map = {
            "context": json.dumps(data, ensure_ascii=False),
            "plan_inputs": json.dumps(plan_inputs, ensure_ascii=False),
        }
    return graph, context_map, hashlib.sha256(template).hexdigest()


def release_proof(conn, kb, inputs, settings):
    from dev_profiles_p0 import approval, implementation_status

    card = inputs.get("proof_card")
    allowed = settings.get("release_links", {}).get(inputs["target"], {})
    if not card or not isinstance(allowed, dict):
        return None
    if allowed.get(str(inputs["number"])) != {"card": card, "sha": inputs["sha"]}:
        return None
    task = kb.get_task(conn, card)
    if task is None or implementation_status(conn, card)["delivery"] != "qa_passed":
        return None
    try:
        root = context.exact_root(task.workspace_path)
        handoff, _, _ = approval(conn, kb, task)
        if handoff["head"] != inputs["sha"]:
            return None
        paths = handoff["inputs"]
        mapped = handoff.get("mapped_candidate")
        if mapped is not None:
            if mapped["checkout"] != str(root) or mapped["revisions"] != {str(root): handoff["head"]}:
                return None
            _, entry, _ = context.resolve(root, mapped["map_id"], mapped["scenario"], mapped["environment"])
            paths = [*paths, *entry["inputs"]]
        if not committed_inputs(root, {**handoff, "inputs": paths}):
            return None
    except (OSError, ValueError):
        return None
    return {"sha": inputs["sha"], "review": "approved", "qa": "passed"}


def committed_inputs(root, handoff):
    from dev_profiles_p0 import candidate

    head = context.git(root, "rev-parse", "HEAD").decode()
    if head != handoff["head"] or context.git(root, "status", "--porcelain", "--untracked-files=normal"):
        return False
    expected = {}
    for record in context.git(root, "ls-tree", "-r", "-z", head).split(b"\0"):
        if record:
            attrs, name = record.split(b"\t", 1)
            mode, kind, oid = attrs.decode().split()
            if kind == "blob":
                expected[os.fsdecode(name)] = [mode, oid]
    index, names = candidate.mapping(root, handoff["inputs"])
    for name in names:
        path = root / name
        if path.is_dir() and not path.is_symlink() and name not in index:
            continue
        if name not in index and name not in expected and not path.exists() and not path.is_symlink():
            continue
        if index.get(name) != expected.get(name) or name not in index:
            return False
        mode, digest_expected = index[name]
        if mode == "120000":
            if not path.is_symlink():
                return False
            content = os.fsencode(os.readlink(path))
            algorithm = "sha1" if len(digest_expected) == 40 else "sha256"
            oid = hashlib.new(algorithm, f"blob {len(content)}\0".encode() + content).hexdigest()
        elif path.is_file() and not path.is_symlink():
            executable = bool(path.stat().st_mode & stat.S_IXUSR)
            if mode != ("100755" if executable else "100644"):
                return False
            oid = context.git(root, "hash-object", "--no-filters", "--", name).decode()
        else:
            return False
        if oid != digest_expected:
            return False
    return True


@contextmanager
def lock(location, lane):
    locks = location / ".dev-profiles-p1"
    locks.mkdir(parents=True, exist_ok=True)
    with (locks / (lane + ".lock")).open("a+b") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def require_live_claim(conn, kb, task):
    current = kb.get_task(conn, task.id)
    if (task.current_run_id is None or current is None or current.status != "running"
            or current.current_run_id != task.current_run_id or current.assignee != task.assignee
            or current.workspace_kind != task.workspace_kind or current.workspace_path != task.workspace_path):
        raise ValueError("This worker no longer owns the live Kanban claim.")


def current_run(conn, kb, task, row, home):
    rid = row["run_id"]
    if rid is None:
        lane = bridge.invoke(home, "status", {"lane_key": row["lane"]})
        rid = lane.get("run_id")
        if not rid or lane.get("state") == "orphaned":
            raise ValueError("Workflows admission outcome is unknown. The saved lane cannot prove a run.")
    if not isinstance(rid, str) or not RUN_ID.fullmatch(rid):
        raise ValueError("The saved Workflows run ID is invalid.")
    directory = Path(row["location"]) / rid
    if directory.resolve() != directory:
        raise ValueError("The saved Workflows run points outside its owning root.")
    try:
        meta = json.loads((directory / "run.json").read_text())
    except (OSError, ValueError):
        raise ValueError("The saved Workflows run has no binding evidence.") from None
    graph_name = {"planner": "plan-change", "devops": "observe-delivery"}[home.name]
    if (meta.get("dispatched_by"), meta.get("launch_root"), meta.get("lane_key"), meta.get("name")) != (
        home.name, row["location"], row["lane"], graph_name
    ) or meta.get("run_context_binding", {}).get("p1_binding") != row["binding"]:
        raise ValueError("The Workflows run has a different owner, location, lane or binding.")
    status = bridge.invoke(home, "status", {"run_id": rid, "detail": "full"})
    revision = status.get("graph_revision")
    if status.get("run_id", rid) != rid or not revision or (row["revision"] and row["revision"] != revision):
        raise ValueError("The Workflows graph changed after its receipt was accepted.")
    if row["run_id"] is None:
        with kb.write_txn(conn):
            conn.execute("UPDATE dev_profiles_p1_runs SET run_id=?, revision=? WHERE card=?",
                         (rid, revision, task.id))
    return rid, {**status, "run_id": rid}


def start_or_read(conn, kb, task, operation, home, *, launch=True):
    if task.workspace_kind != "dir" or task.workspace_path != operation["checkout"]:
        raise ValueError("The task workspace differs from its accepted route.")
    mode = operation["mode"]
    if home.name != ROUTES[mode][0] or ROUTES[mode][1] is None:
        raise ValueError("The assigned profile is not the owner of the saved graph.")
    info = bridge.invoke(home, "info")
    if info["owner"] != home.name:
        raise ValueError("The effective Workflows owner differs from the assigned profile.")
    location = Path(info["root"])
    board_path = conn.execute("PRAGMA database_list").fetchone()[2]
    lane = "p1-" + digest([board_path, task.id, mode])
    with lock(location, lane):
        row = conn.execute("SELECT * FROM dev_profiles_p1_runs WHERE card=?", (task.id,)).fetchone()
        if row is None:
            if not launch:
                raise ValueError("There is no accepted Workflows operation for this card.")
            graph, inputs, template = prepare(task, operation, home, conn, kb)
            binding = digest([lane, template, operation["inputs"], graph, inputs])
            with kb.write_txn(conn):
                require_live_claim(conn, kb, task)
                conn.execute("INSERT INTO dev_profiles_p1_runs VALUES (?, ?, ?, ?, ?, NULL, NULL)",
                             (task.id, lane, str(location), template, binding))
            # The receipt is durable before dispatch. Recovery consults the lane, never starts a replacement.
            try:
                bridge.invoke(home, "launch", {"graph": graph, "lane_key": lane,
                                               "run_context": {**inputs, "p1_binding": binding}})
            except (ValueError, subprocess.SubprocessError) as error:
                raise ValueError(f"Workflows launch needs readback on the saved lane: {error}") from error
            row = conn.execute("SELECT * FROM dev_profiles_p1_runs WHERE card=?", (task.id,)).fetchone()
        if row["lane"] != lane or row["location"] != str(location):
            raise ValueError("The current board or Workflows root differs from the saved binding.")
        return current_run(conn, kb, task, row, home)


def checked_result(mode, operation, status):
    nodes = status.get("nodes", {})
    name = "observation" if mode == "observe_ci" else "result"
    if status.get("status") != "done" or nodes.get(name, {}).get("status") != "done":
        raise ValueError("The bound run lacks a completed result node.")
    result = nodes[name]["output"]
    if mode == "observe_ci":
        if result.get("readiness") not in {"ready_for_owner", "pending", "blocked"} or not result.get("reason"):
            raise ValueError("The CI run lacks a valid readiness result.")
        return result
    result = {key: value for key, value in result.items()
              if key not in {"plan_contract", "criterion_decisions", "approved_criterion_ids",
                             "check_bindings", "unbound_criteria"}}
    inputs = json.loads(operation["inputs"])
    expected = ["analysis", "draft", "result"]
    if inputs.get("design"):
        expected.append("design")
    if any(nodes.get(item, {}).get("status") != "done" for item in expected):
        raise ValueError("A mandatory planning node did not produce evidence.")
    if nodes["draft"]["output"].get("question") and not nodes.get("owner", {}).get("output", {}).get("answer"):
        raise ValueError("The owner question has no accepted answer.")
    if result.get("status") not in {"ready", "blocked"} or not isinstance(result.get("parts"), list):
        raise ValueError("The planning run lacks a valid result.")
    if result["status"] == "blocked":
        if not result.get("reason"):
            raise ValueError("Record a reason for the blocked plan.")
        return result
    criteria = result["criteria"]
    required = set(planning.criteria_index(criteria))
    contract = inputs.get("plan_contract")
    if contract in planning.PLANNED_VERSIONS:
        checks = planning.check_bindings(result, inputs, mode == "plan_delivery")
        result = {**result, "plan_contract": contract,
                  "approved_criterion_ids": sorted(required),
                  "criterion_decisions": planning.approved_criteria(nodes, criteria, status),
                  "check_bindings": checks, "unbound_criteria": sorted(required - set(checks))}
    if mode == "plan_only" and result["parts"]:
        raise ValueError("An analysis-only route cannot create implementation cards.")
    if mode == "plan_delivery":
        if contract == planning.SCOPED_VERSION and inputs.get("execution_map"):
            execution = inputs["execution_map"]
            root, entry, _ = context.resolve(execution["checkout"], execution["map_id"], execution["scenario"],
                                              execution["environment"])
            checkout = Path(operation["checkout"])
            mapped = [path.relative_to(checkout).as_posix() for name in entry["inputs"]
                      if (path := context.file_inside(root, name)).is_relative_to(checkout)]
            normalized = []
            for part in result["parts"]:
                extra = part.get("verification_paths", [])
                if not isinstance(extra, list):
                    raise ValueError(f"{part['id']}: verification_paths must be a list.")
                paths = sorted(set([*(context.relative(item).as_posix() for item in extra),
                                    *part.get("write_paths", []), *mapped]))
                normalized.append({**part, "verification_paths": paths})
            result["parts"] = normalized
        parts_in_order(result["parts"], required, result.get("plan_contract"), operation["checkout"])
    return result


def parts_in_order(parts, criteria, plan_contract=None, checkout=None):
    if not parts or len(parts) > 30:
        raise ValueError("A ready delivery plan must contain 1–30 necessary parts.")
    remaining = {part["id"]: part for part in parts}
    if len(remaining) != len(parts) or any(
        not ID.fullmatch(part["id"]) or not part["title"].strip() or not part["scope"].strip()
        or not part["criteria"] or not set(part["criteria"]) <= criteria
        or not set(part["after"]) <= set(remaining)
        for part in parts
    ):
        raise ValueError("Plan parts have missing, conflicting or unknown IDs.")
    emitted = {}
    while remaining:
        ready = [key for key, part in remaining.items() if set(part["after"]) <= set(emitted)]
        if not ready:
            raise ValueError("Plan part dependencies contain a cycle.")
        for key in ready:
            emitted[key] = remaining.pop(key)
    if set().union(*(set(part["criteria"]) for part in parts)) != criteria:
        raise ValueError("At least one criterion is missing from the implementation parts.")
    if plan_contract == planning.SCOPED_VERSION:
        planning.check_scoped_parts(emitted.values(), checkout)
    elif plan_contract == planning.VERSION:
        planning.check_parallel_writes(emitted.values(), checkout)
    return emitted.values()


def part_key(task, run_id, part):
    return "p1-part:" + digest([task, run_id, part])


def part_payload(plan_id, run_id, result, part, execution):
    criteria = {item["id"]: item for item in result["criteria"]}
    instructions = {"scope": part["scope"], "decision": result["decision"],
                    "criteria": [criteria[item] for item in part["criteria"]],
                    "source_plan": plan_id, "workflow_run": run_id}
    receipt = {"source_plan": plan_id, "workflow_run": run_id, "execution_map": execution}
    if execution is not None:
        instructions["execution_map"] = execution
    contract = result.get("plan_contract")
    if contract in planning.PLANNED_VERSIONS:
        checks = {key: result["check_bindings"][key] for key in part["criteria"]}
        decisions = {key: result["criterion_decisions"][key] for key in part["criteria"]
                     if key in result["criterion_decisions"]}
        receipt.update(write_paths=part["write_paths"], checks=checks, criterion_decisions=decisions,
                       plan_contract=contract)
        instructions.update(write_paths=part["write_paths"], checks=checks, criterion_decisions=decisions)
        if contract == planning.SCOPED_VERSION:
            receipt["verification_paths"] = instructions["verification_paths"] = part["verification_paths"]
    return json.dumps(instructions, ensure_ascii=False), receipt


def has_part_receipt(conn, kb, card, receipt):
    return any(event.kind == "dev_profiles_p1_part" and event.payload == receipt
               for event in kb.list_events(conn, card))


def bound_parts(conn, kb, plan, accepted):
    result = accepted["result"]
    assigned = {}
    parts = []
    contract = result.get("plan_contract")
    for part in parts_in_order(result["parts"], set(planning.criteria_index(result["criteria"])),
                               contract, plan.workspace_path):
        key = part_key(plan.id, accepted["run_id"], part["id"])
        rows = conn.execute("SELECT id FROM tasks WHERE idempotency_key=?", (key,)).fetchall()
        if len(rows) != 1:
            raise ValueError(f"{part['id']}: expected one card from the accepted plan.")
        child = kb.get_task(conn, rows[0]["id"])
        parents = {plan.id, *(assigned[item] for item in part["after"])}
        if (child is None or child.created_by != "planner" or child.workspace_kind != "dir"
                or child.workspace_path != plan.workspace_path
                or set(kb.parent_ids(conn, child.id)) != parents):
            raise ValueError(f"{part['id']}: the implementation card differs from its plan binding.")
        if contract in planning.PLANNED_VERSIONS:
            body, receipt = part_payload(plan.id, accepted["run_id"], result, part, accepted.get("execution_map"))
            if child.body != body or not has_part_receipt(conn, kb, child.id, receipt):
                raise ValueError(f"{part['id']}: the implementation card differs from its planned scope or checks.")
        parts.append((part, child))
        assigned[part["id"]] = child.id
    return parts


def assign_parts(conn, kb, task, run_id, result, execution=None):
    assigned = {}
    with kb.write_txn(conn):
        require_live_claim(conn, kb, task)
        criteria = set(planning.criteria_index(result["criteria"]))
        contract = json.loads(route(conn, task.id)["inputs"]).get("plan_contract")
        if contract in planning.PLANNED_VERSIONS and (
            result.get("plan_contract") != contract
            or set(result.get("approved_criterion_ids", [])) != criteria
            or set(result.get("check_bindings", {})) != criteria
        ):
            raise ValueError("The part assignment must preserve all approved criteria and their checks.")
        for part in parts_in_order(result["parts"], criteria, contract, task.workspace_path):
            key = part_key(task.id, run_id, part["id"])
            parents = [task.id, *(assigned[item] for item in part["after"])]
            body, receipt = part_payload(task.id, run_id, result, part, execution)
            require_receipt = execution is not None or contract in planning.PLANNED_VERSIONS
            rows = conn.execute("SELECT id FROM tasks WHERE idempotency_key=?", (key,)).fetchall()
            if len(rows) > 1:
                raise ValueError("Multiple cards share one plan part receipt.")
            if rows:
                child = kb.get_task(conn, rows[0]["id"])
                if child.workspace_path != task.workspace_path or child.body != body or (
                    set(kb.parent_ids(conn, child.id)) != set(parents)
                ) or require_receipt and not has_part_receipt(conn, kb, child.id, receipt):
                    raise ValueError("A previously admitted part differs from the bound plan.")
                assigned[part["id"]] = child.id
                continue
            child = kb.create_task(conn, title=part["title"], body=body,
                                   assignee="developer", created_by="planner", parents=parents,
                                   workspace_kind="dir", workspace_path=task.workspace_path,
                                   project_id="", idempotency_key=key, creator_task_id=task.id)
            if require_receipt:
                kb._append_event(conn, child, "dev_profiles_p1_part", receipt)
            assigned[part["id"]] = child
    return list(assigned.values())


def delivery_progress(conn, kb, task, accepted):
    from dev_profiles_p0 import implementation_status
    from . import combined

    if not isinstance(accepted, dict):
        return {"delivery": "awaiting_plan"}
    result = accepted.get("result") or {}
    if result.get("status") != "ready":
        return {"delivery": "plan_blocked", "reason": result.get("reason")}
    try:
        parts = [{"card_id": child.id, **implementation_status(conn, child.id)}
                 for _, child in bound_parts(conn, kb, kb.get_task(conn, task), accepted)]
    except (ValueError, KeyError, TypeError) as error:
        return {"delivery": "implementation_binding_missing", "reason": str(error)}
    if len(parts) == 1:
        return {"delivery": parts[0]["delivery"], "parts": parts}
    if not parts or any(part["delivery"] != "qa_passed" for part in parts):
        return {"delivery": "awaiting_parts_qa", "parts": parts}
    try:
        binding = combined.capture(conn, kb, task)
        card = combined.locate(conn, kb, binding)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        return {"delivery": "combined_blocked", "parts": parts, "reason": str(error)}
    if card is None:
        return {"delivery": "awaiting_combined_candidate", "parts": parts}
    progress = implementation_status(conn, card.id)
    details = {"card_id": card.id, "status": card.status,
               "candidate_id": binding["candidate"]["candidate_id"],
               "workflow_run_id": binding["workflow_run_id"]}
    if progress.get("qa_card_id"):
        qa_run = kb.latest_run(conn, progress["qa_card_id"])
        if qa_run and progress["delivery"] in {"qa_passed", "qa_failed"}:
            report = qa_run.metadata or {}
            verified = report["dev_profiles_p0"]
            details.update(review_run_id=verified["review_run_id"], qa_run_id=qa_run.id,
                           test_outcome=verified["test_outcome"], evidence=report["evidence"])
            if verified.get("mapped_report"):
                details["mapped_report"] = verified["mapped_report"]
    return {**progress, "parts": parts, "combined_card_id": card.id, "combined": details}
