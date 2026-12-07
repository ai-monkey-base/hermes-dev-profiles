"""Restricted intake and readback for the local orchestrator profile."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from urllib.parse import urlsplit
from uuid import UUID

PROFILE = "orchestrator"
TOOLSET = "kanban-intake"
ROUTES = {
    "implement": ("developer", ()),
    "diagnose": ("developer", ("diagnose-bug",)),
    "plan_delivery": ("planner", ("plan-delivery",)),
    "plan_only": ("planner", ("plan-delivery",)),
    "review_only": ("reviewer", ("review-candidate",)),
    "observe_ci": ("devops", ("release-readiness",)),
}
RECEIPTS = "dev_profiles_p0_receipts"
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}\Z")


def fingerprint(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=True).encode()).hexdigest()


def settings():
    from hermes_cli.config import load_config_readonly
    from hermes_cli.profiles import get_profile_dir
    from hermes_constants import get_hermes_home
    from hermes_scope import LOCAL_OWNER, current_scope
    from hermes_cli import kanban_db as kb

    scope = current_scope()
    if scope is not None and (not scope.is_local or scope.actor != LOCAL_OWNER):
        raise ValueError("This intake serves the local profile owner.")
    if get_profile_dir(PROFILE).resolve() != get_hermes_home().resolve():
        raise ValueError("Select the orchestrator profile.")
    config = load_config_readonly()["plugins"]["entries"][TOOLSET]
    board = config["board"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", board) or not kb.board_exists(board):
        raise ValueError("Initialize the configured Kanban board.")
    if kb.read_board_metadata(board).get("archived"):
        raise ValueError("The configured Kanban board is archived.")
    return kb, config, board


def read_text(args, key, limit):
    value = args.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Supply a valid {key}.")
    return value


def multica_issue(args, _session_id):
    from agent.redact import redact_sensitive_text

    _, config, _ = settings()
    policy = config.get("multica")
    if not isinstance(policy, dict) or set(policy) != {"cli", "profile", "server_url", "workspace_id", "agent_id"}:
        raise ValueError("Configure the Multica issue reader for the assigned agent.")
    issue_id = str(UUID(read_text(args, "issue_id", 36)))
    workspace_id = str(UUID(policy["workspace_id"]))
    agent_id = str(UUID(policy["agent_id"]))
    cli = Path(policy["cli"])
    server = urlsplit(policy["server_url"])
    if (not cli.is_absolute() or not cli.is_file() or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", policy["profile"])
            or server.scheme not in {"http", "https"} or not server.hostname
            or server.username or server.password or server.path not in {"", "/"} or server.query or server.fragment):
        raise ValueError("Configure the approved Multica CLI and server origin.")
    command = [str(cli), "--profile", policy["profile"], "--server-url", policy["server_url"],
               "--workspace-id", workspace_id, "issue", "get", issue_id, "--output", "json"]
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=15, check=True)
        issue = json.loads(result.stdout)
    except (subprocess.SubprocessError, json.JSONDecodeError) as error:
        raise ValueError("Could not read the assigned Multica issue.") from error
    if (not isinstance(issue, dict) or issue.get("id") != issue_id or issue.get("workspace_id") != workspace_id
            or issue.get("assignee_id") != agent_id or issue.get("assignee_type") != "agent"
            or issue.get("status") not in {"todo", "in_progress", "blocked"}):
        raise ValueError("The issue is outside this agent's active assignment.")
    title = read_text(issue, "title", 300)
    description = issue.get("description") or ""
    if not isinstance(description, str) or len(description) > 16_000:
        raise ValueError("The Multica issue needs a shorter confirmed description.")
    return {"title": redact_sensitive_text(title, force=True),
            "description": redact_sensitive_text(description, force=True),
            "source_marker": f"multica-ref: {workspace_id}/{issue_id}",
            "request_id": f"multica:{workspace_id}:{issue_id}"}


def request_key(args, session_id):
    from approval.context import _approval_turn_id
    from hermes_scope import current_scope

    if "request_id" in args:
        token = args["request_id"]
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise ValueError("Use the original request ID supplied by the source.")
        return "request:" + token
    scope = current_scope()
    turn_id = getattr(scope, "turn_id", None) or _approval_turn_id.get()
    if not session_id or not turn_id:
        raise ValueError("Use a recorded Hermes turn or supply an original request ID.")
    return "turn:" + fingerprint(session_id, turn_id)


def receipt(conn, key=None, card=None):
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (RECEIPTS,)
    ).fetchone() is None:
        return None
    if key is not None:
        return conn.execute(f"SELECT * FROM {RECEIPTS} WHERE request_key=?", (key,)).fetchone()
    return conn.execute(f"SELECT * FROM {RECEIPTS} WHERE card_id=?", (card,)).fetchone()


def describe(kb, conn, binding, board):
    card = kb.get_task(conn, binding["card_id"])
    if card is None or card.workspace_kind != "dir" or card.workspace_path != binding["workspace"]:
        raise ValueError("The recorded card or its workspace differs from the accepted receipt.")
    return {
        "contract_version": binding["contract_version"],
        "board": board,
        "card_id": card.id,
        "mode": binding["mode"],
        "workspace": binding["workspace"],
        "assigned": ROUTES[binding["mode"]][0],
        "assignee": card.assignee,
        "status": card.status,
    }


def submit(args, session_id):
    from agent.redact import redact_sensitive_text
    from dev_profiles_p0 import checked_workspace, require_runtime
    from dev_profiles_p0.p1 import workflow
    from hermes_cli.kanban_db_connect import connect_closing, write_txn
    from hermes_cli.profiles import get_profile_dir

    if set(args) - {"mode", "title", "request", "workspace", "request_id", "criteria", "route_inputs"}:
        raise ValueError("Unexpected intake fields.")
    require_runtime()
    kb, config, board = settings()
    key = request_key(args, session_id)
    mode = read_text(args, "mode", 32)
    if mode not in ROUTES:
        raise ValueError("Choose an available P0 or P1 route.")
    assignee, skills = ROUTES[mode]
    raw_path = read_text(args, "workspace", 4096)
    if not Path(raw_path).is_absolute():
        raise ValueError("Supply the absolute Git checkout path.")
    path = str(Path(raw_path).resolve())
    title = redact_sensitive_text(read_text(args, "title", 300).strip(), force=True)
    request = redact_sensitive_text(read_text(args, "request", 20_000), force=True)
    criteria = args.get("criteria", [])
    if not isinstance(criteria, list) or len(criteria) > 20 or any(
        not isinstance(item, str) or not item.strip() or len(item) > 1000 for item in criteria
    ):
        raise ValueError("Supply the concrete acceptance criteria as a list.")
    if mode == "implement" and not criteria:
        raise ValueError("Implementation requires explicit acceptance criteria.")
    criteria = [redact_sensitive_text(item.strip(), force=True) for item in criteria]
    body = f"Режим: {mode}\n\n{request}"
    if criteria:
        body += "\n\nКритерии\n" + "\n".join(f"- {item}" for item in criteria)
    options = args.get("route_inputs", {})
    if mode in workflow.ROUTES:
        options = workflow.normalized_inputs(mode, options)
    elif options:
        raise ValueError("The selected route takes no P1 inputs.")
    inputs = fingerprint(mode, path, title, request, criteria)
    if options:
        inputs = fingerprint(inputs, options)
    with connect_closing(board=board) as conn, write_txn(conn):
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {RECEIPTS} (
            request_key TEXT PRIMARY KEY, contract_version INTEGER NOT NULL,
            inputs TEXT NOT NULL, card_id TEXT NOT NULL UNIQUE, mode TEXT NOT NULL,
            workspace TEXT NOT NULL)""")
        saved = receipt(conn, key=key)
        if saved is not None:
            if saved["inputs"] != inputs:
                raise ValueError("This request is already bound to different inputs.")
            return {**describe(kb, conn, saved, board), "reused": True}
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='dev_profiles_p3_close_intake'"
        ).fetchone():
            raise ValueError("The orchestrator intake is closed for profile migration.")
        roles = (assignee, "reviewer", "tester") if mode == "implement" else (assignee,)
        if mode in {"plan_only", "plan_delivery"}:
            roles = (*roles, "analyst", *(("architect",) if options.get("design") else ()))
        if mode == "plan_delivery":
            roles = (*roles, "developer", "reviewer", "tester")
        for role in roles:
            if not (get_profile_dir(role) / "config.yaml").is_file():
                raise ValueError(f"Install the {role} profile.")
        checked_workspace(path)
        allowed = config["workspaces"]
        if not isinstance(allowed, list) or not any(
            Path(item).is_absolute() and str(Path(item).resolve()) == path for item in allowed
        ):
            raise ValueError("Use a checkout approved in orchestrator configuration.")
        if mode in workflow.ROUTES:
            options = workflow.validate_entry(get_profile_dir(assignee), mode, path, options)
        task_id = kb.create_task(
            conn, title=title, body=body, assignee=assignee,
            created_by=PROFILE, workspace_kind="dir", workspace_path=path, project_id="",
            idempotency_key="dev-profiles-p0:" + fingerprint(key), skills=skills, board=board,
        )
        task = kb.get_task(conn, task_id)
        if task.assignee != assignee or task.workspace_path != path or task.body != body:
            raise ValueError("The native key is attached to a different card.")
        if mode in workflow.ROUTES:
            workflow.admit(conn, task_id, mode, path, options)
        conn.execute(f"INSERT INTO {RECEIPTS} VALUES (?, 1, ?, ?, ?, ?)",
                     (key, inputs, task_id, mode, path))
        return {**describe(kb, conn, receipt(conn, key=key), board), "reused": False}


def status(args, session_id):
    from agent.redact import redact_sensitive_text
    from dev_profiles_p0 import implementation_status

    if set(args) - {"card_id", "request_id"} or len(args) > 1:
        raise ValueError("Supply one receipt identifier.")
    kb, _, board = settings()
    card = args.get("card_id")
    if card is not None and not re.fullmatch(r"t_[0-9a-f]{8}", card):
        raise ValueError("Supply the complete ID from the receipt.")
    uri = kb.kanban_db_path(board=board).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        saved = receipt(conn, card=card) if card else receipt(conn, key=request_key(args, session_id))
        if saved is None:
            raise ValueError("There is no matching orchestrator receipt on this board.")
        result = describe(kb, conn, saved, board)
        run = kb.latest_run(conn, saved["card_id"])
        if run and run.summary:
            result["summary"] = redact_sensitive_text(run.summary, force=True)[:4000]
        if saved["mode"] == "implement":
            result.update(implementation_status(conn, saved["card_id"]))
        elif run and isinstance(run.metadata, dict) and "dev_profiles_p1" in run.metadata:
            result["workflow"] = run.metadata["dev_profiles_p1"]
        if saved["mode"] in {"plan_only", "plan_delivery"}:
            from dev_profiles_p0.p1.port import planning_status

            result.update(planning_status(conn, kb, saved["card_id"], saved["mode"], result.get("workflow")))
        return result


def handler(action):
    def call(args, session_id=None, **_):
        try:
            result = action(args, session_id)
        except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
            result = {"error": str(error)}
        except (ImportError, sqlite3.Error):
            result = {"error": "P0 runtime or board unavailable. Read the original receipt before retrying."}
        return json.dumps(result, ensure_ascii=False)

    return call


def register(ctx):
    from hermes_cli.config import load_config_readonly

    schemas = (
        ("orchestrator_submit", submit, "Assign an agreed local request exactly once.",
         {"mode": {"type": "string", "enum": list(ROUTES)},
          "title": {"type": "string"}, "request": {"type": "string"},
          "workspace": {"type": "string"}, "request_id": {"type": "string"},
          "criteria": {"type": "array", "items": {"type": "string"}},
          "route_inputs": {"type": "object", "description": "Approved P1 mode-specific inputs.",
                           "properties": {"design": {"type": "boolean"},
                                          "paths": {"type": "array", "items": {"type": "string"}},
                                          "map_id": {"type": "string"}, "scenario": {"type": "string"},
                                          "target": {"type": "string"}, "number": {"type": "integer"},
                                          "sha": {"type": "string"}, "proof_card": {"type": "string"}},
                           "additionalProperties": False}},
         ["mode", "title", "request", "workspace"]),
        ("orchestrator_status", status, "Read an existing receipt and its Kanban progress.",
         {"request_id": {"type": "string"}, "card_id": {"type": "string"}}, []),
    )
    if load_config_readonly().get("plugins", {}).get("entries", {}).get(TOOLSET, {}).get("multica"):
        schemas += (("orchestrator_multica_issue", multica_issue,
                     "Read the exact Multica issue assigned to the configured agent.",
                     {"issue_id": {"type": "string", "description": "Full UUID of the assigned issue."}},
                     ["issue_id"]),)
    for name, action, description, properties, required in schemas:
        ctx.register_tool(
            name=name, toolset=TOOLSET, handler=handler(action),
            schema={"name": name, "description": description,
                    "parameters": {"type": "object", "properties": properties,
                                   "required": required, "additionalProperties": False}},
        )
