"""Hermes v0.23.6 managed-worker and Kanban admission for the local P0 pilot."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from . import candidate

checked_workspace = candidate.workspace
ROLES = {"developer", "reviewer", "tester"}
P1_OWNERS = {"planner", "devops"}
CONTRACT = "dev_profiles_p0"
QA_KEY = "dev-profiles-p0:qa:"


def require_runtime():
    from agent import managed_worker
    from tools import calls, kanban_tools

    if not all(getattr(module, "DEV_PROFILES_P0", None) == 1
               for module in (managed_worker, kanban_tools, calls)):
        raise ValueError("Install and verify the v1 P0 runtime overlay.")


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def review_handoff(conn, kb, task):
    from .p1 import combined

    runs = kb.list_runs(conn, task.id, state_type="outcome", state_name="review_requested")
    need(runs, "There is no implementation handoff for review.")
    run = max(runs, key=lambda item: item.id)
    data = (run.metadata or {}).get(CONTRACT)
    events = {event.kind: event for event in kb.list_events(conn, task.id) if event.run_id == run.id}
    event = events.get("review_requested")
    payload = (event.payload or {}) if event else {}
    need(run.profile == "developer" and payload.get("reviewer") == "reviewer"
         and "owner_admitted" in events and isinstance(data, dict)
         and data.get("contract_version") == candidate.VERSION and data.get("handoff_run_id") == run.id,
         "The latest developer handoff lacks managed candidate provenance.")
    need(not data.get("pending_review"), "Review waits for the planned verification inputs to stabilize.")
    need(task.workspace_kind == "dir" and data["workspace_ref"]["path"] == task.workspace_path,
         "The handoff workspace differs from the card workspace.")
    assembly = combined.assignment(conn, kb, task)
    if assembly is not None:
        need(data.get("combined_receipt") == combined.key(assembly),
             "The review handoff refers to a different assembly receipt.")
        combined.current(conn, kb, task, assembly)
    return data


def approval(conn, kb, parent):
    need(parent is not None and parent.status == "done",
         "The implementation card must have a current completed review.")
    handoff = review_handoff(conn, kb, parent)
    run = kb.latest_run(conn, parent.id)
    data = (run.metadata or {}).get(CONTRACT) if run else None
    need(run and run.outcome == "completed" and run.profile == "reviewer"
         and run.id > handoff["handoff_run_id"] and isinstance(data, dict),
         "The card has no candidate-bound review approval.")
    events = {event.kind: event for event in kb.list_events(conn, parent.id) if event.run_id == run.id}
    launch = events.get("dev_profiles_p0_started")
    auto = data.get("approval") == "managed" and "owner_admitted" in events and launch and (
        (launch.payload or {}).get("candidate_id") == data.get("candidate_id")
        and (launch.payload or {}).get("rules_ref") == data.get("rules_ref")
    )
    manual_event = events.get("dev_profiles_p0_manual_approval")
    manual = data.get("approval") == "manual" and manual_event and (
        (manual_event.payload or {}).get(CONTRACT) == data
    )
    need((auto or manual) and "completed" in events and data.get("review_run_id", run.id) == run.id
         and all(data.get(field) == handoff.get(field) for field in handoff),
         "Review does not approve the latest candidate with verified provenance.")
    return handoff, data, run


def unchanged(root, expected, *, for_review=False):
    fresh = candidate.observe(root, expected["inputs"], for_review=for_review)
    review_files = fresh.pop("review_files", None)
    need(all(expected.get(key) == value for key, value in fresh.items()),
         "Candidate changed in the approved checkout. Obtain a fresh handoff and review.")
    if "mapped_candidate" in expected:
        from .p1.verification import snapshot

        mapped = expected["mapped_candidate"]
        binding = {key: value for key, value in mapped.items() if key != "candidate_id"}
        need(snapshot(binding) == mapped, "Inputs of the assigned verification map changed. Obtain a fresh review.")
    return review_files


def qa_admission(conn, kb, task):
    parents = kb.parent_ids(conn, task.id)
    need(len(parents) == 1, "QA requires one approved implementation card.")
    parent = kb.get_task(conn, parents[0])
    handoff, review, run = approval(conn, kb, parent)
    need(task.workspace_kind == "dir" and task.workspace_path == parent.workspace_path,
         "QA must use the exact approved Git checkout.")
    binding = qa_binding(parent.id, run.id, handoff)
    need(task.idempotency_key == qa_key(parent.id, run.id, handoff)
         and task.created_by == "operator"
         and any(event.kind == "dev_profiles_p0_qa_assigned" and event.payload == binding
                 for event in kb.list_events(conn, task.id)),
         "QA must be assigned through the checked operator entry.")
    unchanged(task.workspace_path, handoff)
    ref, _ = candidate.rules(task.workspace_path, operator_review_config())
    need(ref == review["rules_ref"], "The approved review used a different rules baseline.")
    return {**review, "review_run_id": run.id, "parent_id": parent.id}


def qa_binding(parent, review_run, handoff):
    return {"contract_version": candidate.VERSION, "parent_id": parent,
            "review_run_id": review_run, "candidate_id": handoff["candidate_id"]}


def qa_key(parent, review_run, handoff):
    return QA_KEY + candidate.digest(qa_binding(parent, review_run, handoff))


def qa_create(board, parent_id, title):
    from hermes_cli import kanban_db as kb
    from hermes_cli.kanban_db_connect import connect_closing, write_txn
    from hermes_cli.profiles import get_profile_dir

    require_runtime()
    need(kb.board_exists(board), "Initialize the operator's Kanban board.")
    need((get_profile_dir("tester") / "config.yaml").is_file(), "Install the tester profile.")
    with connect_closing(board=board) as conn, write_txn(conn):
        parent = kb.get_task(conn, parent_id)
        handoff, _, run = approval(conn, kb, parent)
        key = qa_key(parent_id, run.id, handoff)
        binding = qa_binding(parent_id, run.id, handoff)
        existing = conn.execute("SELECT id FROM tasks WHERE idempotency_key=?", (key,)).fetchall()
        need(len(existing) < 2, "Several QA cards share the same receipt.")
        if existing:
            saved = kb.get_task(conn, existing[0]["id"])
            need(saved.workspace_kind == "dir" and saved.workspace_path == parent.workspace_path
                 and saved.created_by == "operator" and kb.parent_ids(conn, saved.id) == [parent_id]
                 and any(event.kind == "dev_profiles_p0_qa_assigned" and event.payload == binding
                         for event in kb.list_events(conn, saved.id)), "The saved QA card differs from its receipt.")
            return {"board": board, "card_id": saved.id, "candidate_id": handoff["candidate_id"], "reused": True}
        unchanged(parent.workspace_path, handoff)
        task_id = kb.create_task(conn, title=title, body="Проверь критерии родительской карточки.",
                                 assignee="tester", created_by="operator", parents=[parent_id],
                                 workspace_kind="dir", workspace_path=parent.workspace_path,
                                 idempotency_key=key, skills=["verify-candidate"], project_id="", board=board)
        kb._append_event(conn, task_id, "dev_profiles_p0_qa_assigned", binding)
        return {"board": board, "card_id": task_id, "candidate_id": handoff["candidate_id"], "reused": False}


def implementation_status(conn, card_id):
    from hermes_cli import kanban_db as kb

    task = kb.get_task(conn, card_id)
    if task.status != "done":
        return {"delivery": "in_progress" if task.status != "archived" else "archived"}
    try:
        handoff, _, review = approval(conn, kb, task)
        unchanged(task.workspace_path, handoff)
    except (ValueError, OSError, RuntimeError) as error:
        return {"delivery": "review_required", "reason": str(error)}
    key = qa_key(task.id, review.id, handoff)
    qa = conn.execute("SELECT id FROM tasks WHERE idempotency_key=?", (key,)).fetchall()
    if not qa:
        return {"delivery": "awaiting_qa_assignment"}
    if len(qa) != 1:
        return {"delivery": "qa_receipt_conflict"}
    task_id = qa[0]["id"]
    task = kb.get_task(conn, task_id)
    run = kb.latest_run(conn, task_id)
    verdict = (run.metadata or {}).get(CONTRACT, {}) if run else {}
    if task.status == "done" and run and run.profile == "tester" and run.outcome == "completed" and (
        verdict.get("review_run_id") == review.id and verdict.get("candidate_id") == handoff["candidate_id"]
        and verdict.get("qa_run_id") == run.id and verdict.get("parent_id") == card_id
        and any(event.kind == "dev_profiles_p0_started" and event.run_id == run.id
                for event in kb.list_events(conn, task_id))
    ):
        if handoff.get("combined_receipt"):
            from .p1 import combined

            try:
                official = qa_admission(conn, kb, task)
                metadata = run.metadata
                need(all(verdict.get(key) == value for key, value in official.items()),
                     "The combined QA does not match the approved review.")
                need(verdict["test_outcome"] in {"passed", "failed"} and isinstance(metadata.get("evidence"), list)
                     and metadata["evidence"], "The combined QA lacks recorded checks.")
                if verdict["test_outcome"] == "passed":
                    combined.require_criteria(combined.assignment(conn, kb, kb.get_task(conn, card_id)),
                                              metadata["evidence"])
                report = terminal_evidence(conn, kb, task, run.id, {
                    "test_outcome": verdict["test_outcome"], "evidence": metadata["evidence"],
                }, handoff.get("mapped_candidate"))
                need(combined.report_at_receipt(report, verdict), "The combined QA artifact changed.")
            except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
                return {"delivery": "qa_receipt_unconfirmed", "qa_card_id": task_id, "reason": str(error)}
        return {"delivery": "qa_" + verdict["test_outcome"], "qa_card_id": task_id}
    return {"delivery": "awaiting_qa", "qa_card_id": task_id, "qa_status": task.status}


def operator_review_config():
    from hermes_cli.config import read_user_config_raw
    from hermes_cli.profiles import get_profile_dir

    return read_user_config_raw(get_profile_dir("reviewer") / "config.yaml")


def manual_metadata(conn, kb, task, handoff_run, candidate_id, operator):
    need(task is not None and task.status == "review", "Manual approval requires a waiting review card.")
    data = review_handoff(conn, kb, task)
    need(data["handoff_run_id"] == handoff_run and data["candidate_id"] == candidate_id,
         "Manual approval points to a different candidate.")
    unchanged(task.workspace_path, data)
    rules_ref, _ = candidate.rules(task.workspace_path, operator_review_config())
    need(data["rules_ref"] == rules_ref, "Review baseline changed after the developer handoff.")
    return {CONTRACT: {**data, "approval": "manual", "operator": operator, "rules_ref": rules_ref}}


def _launch(frame, policy, context):
    from hermes_cli import kanban_db as kb
    from tools.toolsets import TOOLSETS
    from .p1 import combined, parallel, planning, workflow

    role = context["profile"]
    root = context["workspace"]
    terminal = json.loads(policy.terminal_json)
    need(str(terminal.get("TERMINAL_ENV") or "local").lower() == "local"
         and terminal.get("TERMINAL_CWD") == root and policy.cwd == root,
         "P0 requires the local terminal in the exact workspace on the card.")
    checked_workspace(root)
    uri = Path(context["db"]).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        task = kb.get_task(conn, context["task_id"])
        need(task and task.workspace_kind == "dir" and task.workspace_path == root,
             "The claimed card has a different workspace.")
        operation = workflow.route(conn, task.id)
        assembly = combined.assignment(conn, kb, task)
        need(assembly is None or role in {"developer", "reviewer"},
             "The combined card belongs to developer and reviewer.")
        data = {}
        instructions = ""
        toolsets = list(policy.toolsets)
        if assembly is not None and role == "developer":
            combined.current(conn, kb, task, assembly)
            data = assembly["candidate"]
            instructions = (
                "Сборка проверена адаптером. Не меняй файлы. Передай эту карточку профилю reviewer "
                "вызовом kanban_request_review с reviewer=reviewer и кратким итогом. Адаптер сам "
                "запишет входы и идентификатор общего кандидата.\n\n"
                + json.dumps({"candidate_id": data["candidate_id"],
                              "validated_parts": [item["card_id"] for item in assembly["parts"]]},
                             ensure_ascii=False)
            )
            TOOLSETS["dev-profiles-assemble"] = {"tools": sorted(ASSEMBLY_TOOLS)}
            toolsets = ["dev-profiles-assemble"]
        elif role in P1_OWNERS and operation is not None:
            toolsets = ["p1-delivery", "kanban"]
        elif role == "developer" and (scope := parallel.part_scope(conn, kb, task.id)):
            TOOLSETS["dev-profiles-scoped-edit"] = {"tools": sorted(SCOPED_EDIT_TOOLS)}
            toolsets = ["dev-profiles-scoped-edit"]
            instructions = ("Правь только write_paths из утверждённой области. Передай кандидата на ревью "
                            "с кандидатными входами внутри verification_paths. Если другие части ещё меняют "
                            "эти входы, карточка подождёт в очереди ревью.\n\n"
                            + json.dumps({key: scope[key] for key in ("write_paths", "verification_paths")},
                                         ensure_ascii=False))
        elif role == "reviewer":
            ref, rules = candidate.rules(root, policy.config())
            need(any((Path(frame["home"]) / "skills").glob("**/sdlc-review/SKILL.md")),
                 "Restore the bundled sdlc-review skill before reviewing.")
            if kb._retry_status_for_run(conn, task.id, context["run_id"]) == "review":
                data = review_handoff(conn, kb, task)
                need(data["rules_ref"] == ref, "Review baseline changed after the developer handoff.")
                review_files = unchanged(root, data, for_review=True)
            elif operation is not None and operation["mode"] == "review_only":
                inputs = json.loads(operation["inputs"])["paths"]
                standalone = candidate.observe(root, inputs, for_review=True)
                review_files = standalone.pop("review_files")
                data = {"standalone_candidate": standalone}
            else:
                raise ValueError("Review requires a developer handoff or an admitted standalone review.")
            data = {**data, "rules_ref": ref, "review_files": review_files}
            instructions = "\n\n".join(f"Доверенные правила {path} из {ref['commit']}\n{text}"
                                         for path, text in rules)
            TOOLSETS["dev-profiles-review"] = {"tools": ["read_file", "search_files", "skill_view"]}
            toolsets = ["dev-profiles-review", "kanban"]
        elif role == "tester":
            data = qa_admission(conn, kb, task)
            toolsets = ["terminal", "kanban"]
            checks, _ = planning.verification_scope(conn, kb, data["parent_id"])
            measured = {key: check for key, check in (checks or {}).items() if "measurement" in check}
            if measured:
                instructions = "Утверждённые параметры замера по ID критерия:\n" + json.dumps(
                    measured, ensure_ascii=False
                )
    return data, instructions, toolsets, (role == "reviewer" or (role == "developer" and assembly is not None)
                                         or (role in P1_OWNERS and operation is not None))


_review_files = None


def managed_launch(frame, policy):
    from gateway.session_kanban import record_start_failure
    from hermes_cli import kanban_db as kb
    from hermes_cli.kanban_db_connect import connect_closing

    context = json.loads(policy.kanban_json or "null")
    if context is None or context["profile"] not in ROLES | P1_OWNERS:
        return False, "", list(policy.toolsets)
    if context["profile"] in P1_OWNERS:
        from .p1 import combined, workflow

        with connect_closing(Path(context["db"])) as conn:
            operation = workflow.route(conn, context["task_id"])
            task = kb.get_task(conn, context["task_id"])
            assembly = task and (task.idempotency_key or "").startswith(combined.PREFIX)
        if operation is None and not assembly:
            legacy_tools = ["skills", "terminal"] if context["profile"] == "devops" else ["skills", "kanban"]
            return False, "", list(dict.fromkeys([*policy.toolsets, *legacy_tools]))
    try:
        data, instructions, toolsets, suppress_project = _launch(frame, policy, context)
    except (ValueError, OSError, RuntimeError) as error:
        attempt = context["run_id"]
        with connect_closing(Path(context["db"])) as conn:
            kb.block_task(conn, context["task_id"], reason=f"P0 admission: {error}",
                          expected_run_id=attempt)
        record_start_failure(frame, error)
        raise
    if context["profile"] == "reviewer":
        global _review_files
        _review_files = (context["task_id"], str(context["run_id"]), data["review_files"])
    saved = {key: data[key] for key in ("candidate_id", "rules_ref", "review_run_id", "standalone_candidate") if key in data}
    with connect_closing(Path(context["db"])) as conn, kb.write_txn(conn):
        kb._append_event(conn, context["task_id"], "dev_profiles_p0_started", saved,
                         run_id=context["run_id"])
    return suppress_project, instructions, toolsets


def metadata_for_transition(conn, kb, task, run_id, operation, metadata, reviewer=None):
    from .p1 import combined, parallel, planning

    if run_id is None:
        return metadata
    run = kb.get_run(conn, run_id)
    if not run or run.profile not in ROLES:
        return metadata
    need(task.current_run_id == run.id and task.workspace_kind == "dir",
         "The current claim has no local P0 checkout.")
    events = {event.kind: event for event in kb.list_events(conn, task.id) if event.run_id == run.id}
    launch = events.get("dev_profiles_p0_started")
    need(launch and "owner_admitted" in events, "The mandatory P0 launch guard did not run.")
    root = task.workspace_path
    supplied = dict(metadata or {})
    supplied.pop(CONTRACT, None)
    if run.profile == "developer":
        assembly = combined.assignment(conn, kb, task)
        if assembly is not None:
            need(operation == "review" and reviewer == "reviewer",
                 "Assign the installed reviewer to this combined candidate.")
            combined.current(conn, kb, task, assembly)
            data = assembly["candidate"]
            need((launch.payload or {}).get("candidate_id") == data["candidate_id"],
                 "The assembler started with a different combined candidate.")
            return {"workspace": root,
                    "changed_files": assembly["changed_files"],
                    "candidate_inputs": data["inputs"],
                    CONTRACT: {**data, "handoff_run_id": run.id, "combined_receipt": combined.key(assembly)}}
        if operation == "complete":
            need("diagnose-bug" in (task.skills or ()), "Implementation must go to review.")
            return supplied
        need(reviewer == "reviewer", "Assign the installed reviewer explicitly.")
        inputs = supplied.get("candidate_inputs")
        changed = supplied.get("changed_files")
        need(isinstance(changed, list) and changed and all(
            candidate.in_scope(candidate.relative(path), candidate.input_paths(inputs)) for path in changed
        ), "Declare the changed files and cover all of them in candidate_inputs.")
        ref, _ = candidate.rules(root, operator_review_config())
        parts = [event for event in kb.list_events(conn, task.id) if event.kind == "dev_profiles_p1_part"]
        part = parallel.part_scope(conn, kb, task.id) if parts else None
        if part is not None:
            scope = [path.as_posix() for path in planning.write_paths({"id": task.id, **part}, root)]
            for path in changed:
                planning.scoped_path(root, candidate.relative(path))
                need(candidate.in_scope(path, scope), f"Declared change is outside the planned write paths: {path}")
            declared = part["verification_paths"]
            actual_inputs = candidate.input_paths(inputs)
            need(all(candidate.in_scope(path, declared) for path in actual_inputs),
                 "Candidate inputs exceed the planned verification paths. Update the plan first.")
            return {**supplied, "workspace": root, CONTRACT: {
                "contract_version": candidate.VERSION, "workspace_ref": candidate.workspace(root),
                "handoff_run_id": run.id, "rules_ref": ref, "pending_review": True,
                "inputs": candidate.input_paths([*declared, *actual_inputs]),
                "write_snapshot": candidate.observe(root, [*scope, *changed]),
            }}
        data = {**candidate.observe(root, inputs), "handoff_run_id": run.id, "rules_ref": ref}
        if parts:
            from .p1 import context
            from .p1.verification import snapshot

            need(len(parts) == 1, "Several verification map assignments exist for this part.")
            part = parts[0].payload
            if part.get("plan_contract") == planning.VERSION:
                scope = [path.as_posix() for path in planning.write_paths({"id": task.id, **part}, root)]
                for path in changed:
                    context.file_inside(Path(root), candidate.relative(path))
                    need(candidate.in_scope(path, scope), f"Declared change is outside the planned write paths: {path}")
            execution = part["execution_map"]
            if execution is not None:
                need(root in execution["revisions"], "The implementation checkout is outside the assigned map.")
                data["mapped_candidate"] = snapshot(execution)
    elif run.profile == "reviewer":
        standalone = (launch.payload or {}).get("standalone_candidate")
        if standalone is not None:
            need(operation == "complete" and supplied.get("review_outcome") in {"approved", "findings"},
                 "Record approved or findings for the standalone review.")
            unchanged(root, standalone)
            ref, _ = candidate.rules(root, operator_review_config())
            need(ref == launch.payload["rules_ref"], "The trusted base changed during standalone review.")
            return {**supplied, "dev_profiles_p1": {**standalone, "mode": "review_only",
                    "outcome": supplied["review_outcome"], "rules_ref": ref, "run_id": run.id}}
        need(operation == "complete" and supplied.get("review_outcome") == "approved",
             "Use the review verdict or return changes on the same card.")
        handoff = review_handoff(conn, kb, task)
        unchanged(root, handoff)
        ref, _ = candidate.rules(root, operator_review_config())
        need((launch.payload or {}) == {"candidate_id": handoff["candidate_id"], "rules_ref": ref},
             "The worker started with a different candidate or trusted review base.")
        data = {**handoff, "rules_ref": ref, "approval": "managed", "review_run_id": run.id}
    else:
        need(operation == "complete" and supplied.get("test_outcome") in {"passed", "failed"}
             and isinstance(supplied.get("evidence"), list) and supplied["evidence"],
             "Record the QA outcome and actual verification evidence.")
        data = qa_admission(conn, kb, task)
        need((launch.payload or {}).get("review_run_id") == data["review_run_id"],
             "QA started with a different approved review.")
        report = terminal_evidence(conn, kb, task, run.id, supplied, data.get("mapped_candidate"))
        if data.get("combined_receipt") and supplied["test_outcome"] == "passed":
            combined.require_criteria(combined.assignment(conn, kb, kb.get_task(conn, data["parent_id"])),
                                      supplied["evidence"])
        data = {**data, "test_outcome": supplied["test_outcome"], "qa_run_id": run.id}
        if report is not None:
            data["mapped_report"] = report
    return {**supplied, "workspace": root, CONTRACT: data}


WORKER_KANBAN_TOOLS = {"kanban_show", "kanban_complete", "kanban_block", "kanban_heartbeat"}
ASSEMBLY_TOOLS = {"kanban_show", "kanban_request_review", "kanban_block", "kanban_heartbeat"}
SCOPED_EDIT_TOOLS = ASSEMBLY_TOOLS | {"read_file", "search_files", "skill_view", "write_file", "patch", "terminal"}


def check_tool(name, arguments):
    from hermes_constants import get_hermes_home, profile_name_for_home
    from hermes_cli.config import load_config_readonly

    role = profile_name_for_home(get_hermes_home())
    if role == "orchestrator":
        need(name in {"orchestrator_submit", "orchestrator_status", "orchestrator_multica_issue"},
             "Tool is outside orchestrator intake.")
    card = os.environ.get("HERMES_KANBAN_TASK")
    if card and role == "developer":
        from .p1 import combined, parallel
        from hermes_cli import kanban_db as kb
        from hermes_cli.kanban_db_connect import connect_closing

        with connect_closing(Path(os.environ["HERMES_KANBAN_DB"])) as conn:
            task = kb.get_task(conn, card)
            if task and combined.assignment(conn, kb, task) is not None:
                need(name in ASSEMBLY_TOOLS, "Only the review handoff and read-only card tools are allowed in assembly.")
            elif task and (scope := parallel.part_scope(conn, kb, card)):
                need(task.status == "running" and task.current_run_id
                     and str(task.current_run_id) == os.environ.get("HERMES_KANBAN_RUN_ID"),
                     "Only the live scoped developer may use these tools.")
                parallel.guard_edit(task.workspace_path, {"id": task.id, **scope}, name, arguments)
    if card and role in P1_OWNERS:
        from .p1 import workflow
        from hermes_cli.kanban_db_connect import connect_closing

        with connect_closing(Path(os.environ["HERMES_KANBAN_DB"])) as conn:
            operation = workflow.route(conn, card)
        if operation is not None:
            need(name in {"run_p1_workflow", "kanban_show", "kanban_block", "kanban_heartbeat"},
                 "This card can transition only through its bound P1 workflow.")
    if not card or role not in {"reviewer", "tester"}:
        return
    root = os.environ["HERMES_KANBAN_WORKSPACE"]
    if role == "reviewer":
        need(name in WORKER_KANBAN_TOOLS | {"read_file", "search_files", "skill_view", "kanban_request_changes"},
             "Tool is outside local review.")
        if name in {"read_file", "search_files"}:
            from hermes_cli import kanban_db as kb
            from hermes_cli.kanban_db_connect import connect_closing

            run = os.environ.get("HERMES_KANBAN_RUN_ID")
            need(_review_files is not None and _review_files[:2] == (card, run),
                 "Read files through the admitted reviewer of the current candidate.")
            with connect_closing(Path(os.environ["HERMES_KANBAN_DB"])) as conn:
                task = kb.get_task(conn, card)
                need(task and task.status == "running" and task.assignee == "reviewer"
                     and task.workspace_kind == "dir" and task.workspace_path == root
                     and str(task.current_run_id) == run,
                     "Only the live reviewer may read the admitted candidate.")
            arguments["path"] = candidate.review_file(root, _review_files[2], arguments.get("path", "."))
    else:
        need(name in WORKER_KANBAN_TOOLS | {"terminal"}, "Tool is outside local QA.")
        if name == "terminal":
            config = load_config_readonly()
            commands = config.get(CONTRACT, {}).get("test_commands", {}).get(root, [])
            need(isinstance(commands, list) and arguments.get("command") in ["pwd -P", *commands]
                 and not arguments.get("background")
                 and arguments.get("workdir") in (None, ".", root),
                 "Use an operator-approved foreground test in the exact QA checkout.")


def observe_tool(name, arguments, result):
    if name != "terminal" or os.environ.get("HERMES_PROFILE") != "tester":
        return
    task_id = os.environ.get("HERMES_KANBAN_TASK")
    if not task_id or arguments.get("command") == "pwd -P":
        return
    if isinstance(result, str):
        result = json.loads(result)
    if type(result.get("exit_code")) is not int or result.get("error"):
        return
    from hermes_cli import kanban_db as kb
    from hermes_cli.kanban_db_connect import connect_closing
    from .p1.planning import observed_stand_evidence
    from .p1.verification import observed_report

    run = int(os.environ["HERMES_KANBAN_RUN_ID"])
    with connect_closing(Path(os.environ["HERMES_KANBAN_DB"])) as conn, kb.write_txn(conn):
        task = kb.get_task(conn, task_id)
        if task and task.current_run_id == run and task.status == "running":
            receipt = {"command_id": candidate.digest(arguments["command"]), "exit": result["exit_code"]}
            report = observed_report(arguments["command"], result.get("output"),
                                     result["exit_code"], task.workspace_path)
            if report is not None:
                receipt["mapped_report"] = report
            stand = observed_stand_evidence(result.get("output"))
            if stand:
                from agent.redact import redact_sensitive_text

                receipt["stand_evidence"] = {
                    key: {field: redact_sensitive_text(value, force=True) if isinstance(value, str) else value
                          for field, value in item.items()} for key, item in stand.items()
                }
            kb._append_event(conn, task.id, "dev_profiles_p0_terminal", receipt, run_id=run)


def terminal_evidence(conn, kb, task, run, supplied, mapped=None):
    from .p1 import planning

    receipts = [event.payload for event in kb.list_events(conn, task.id)
                if event.kind == "dev_profiles_p0_terminal" and event.run_id == run and event.payload]
    executed = {(receipt["command_id"], receipt["exit"]) for receipt in receipts}
    evidence = supplied["evidence"]
    cited = set()
    for item in evidence:
        need(isinstance(item, dict) and isinstance(item.get("criterion_id"), str)
             and isinstance(item.get("command"), str) and item.get("cwd") == task.workspace_path
             and type(item.get("exit")) is int
             and (candidate.digest(item["command"]), item["exit"]) in executed,
             "QA evidence must match an observed command, exit code and workspace in this attempt.")
        cited.add((candidate.digest(item["command"]), item["exit"]))
    need((supplied["test_outcome"] == "passed") == all(item["exit"] == 0 for item in evidence),
         "QA verdict must agree with the recorded test exit codes.")
    parents = kb.parent_ids(conn, task.id)
    planned = None
    if len(parents) == 1:
        planned, assembly = planning.verification_scope(conn, kb, parents[0])
        if planned is not None:
            planning.verify_check_evidence(planned, evidence, supplied["test_outcome"],
                                           receipts, candidate.digest, assembly)
    if mapped is None:
        return None
    reports = {(receipt["command_id"], receipt["exit"]): report for receipt in receipts
               if (report := receipt.get("mapped_report")) is not None
               and report["outcome"] == supplied["test_outcome"]
               and all(report.get(key) == value for key, value in mapped.items())}
    matching = cited & reports.keys()
    need(matching, "QA needs the observed result of the assigned verification map for this candidate.")
    if planned is not None:
        need(matching == cited, "Each planned criterion must cite the assigned verification map.")
    return next(reports[key] for key in reversed(reports) if key in matching)
