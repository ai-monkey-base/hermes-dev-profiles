"""A read-only observation of one approved CI object and exact revision."""

import base64
from datetime import datetime, timezone
import json
import os
import re
from urllib.error import URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

SHA = re.compile(r"[a-f0-9]{40}|[a-f0-9]{64}")


class Unavailable(ValueError):
    """The source cannot substantiate the requested observation."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def target(settings, name, number):
    hosts = settings.get("targets", {})
    config = hosts.get(name) if isinstance(hosts, dict) else None
    if not isinstance(config, dict):
        raise ValueError("Select an operator-configured CI target.")
    if type(number) is not int or number < 1:
        raise ValueError("Select an exact positive PR, MR or build number.")
    kind = config.get("kind")
    if kind not in {"github", "gitlab", "jenkins"}:
        raise ValueError("Unrecognised CI target kind.")
    origin = urlsplit(config.get("api_root", ""))
    local = origin.scheme == "http" and origin.hostname in ("127.0.0.1", "::1")
    if (origin.scheme != "https" and not local) or not origin.hostname or origin.username or (
        origin.query or origin.fragment or origin.password or ".." in origin.path.split("/")
    ):
        raise ValueError("Use the configured HTTPS CI API root.")
    project = config.get("project")
    segments = project.split("/") if isinstance(project, str) else []
    if not segments or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) or part in (".", "..") for part in segments):
        raise ValueError("Configure the exact CI project or Jenkins job.")
    if kind == "github" and len(segments) != 2:
        raise ValueError("GitHub project must identify owner and repository.")
    return config


class Client:
    def __init__(self, config):
        self.base = config["api_root"].rstrip("/")
        self.headers = {"Accept": "application/json"}
        var = config.get("token_env")
        token = os.environ.get(var) if var else None
        if var and not token:
            raise Unavailable("The configured read-only CI credential is unavailable.")
        if token:
            if config["kind"] == "gitlab":
                self.headers["PRIVATE-TOKEN"] = token
            elif config["kind"] == "jenkins":
                user = config.get("user")
                if not user:
                    raise Unavailable("A Jenkins read-only credential needs its configured user.")
                encoded = base64.b64encode(f"{user}:{token}".encode()).decode("ascii")
                self.headers["Authorization"] = "Basic " + encoded
            else:
                self.headers["Authorization"] = "Bearer " + token
        self.opener = build_opener(NoRedirect())

    def get(self, path, **params):
        query = "?" + urlencode(params) if params else ""
        request = Request(self.base + "/" + path + query, headers=self.headers, method="GET")
        try:
            with self.opener.open(request, timeout=10) as response:
                raw = response.read(2 * 1024 * 1024 + 1)
        except (URLError, OSError, ValueError) as error:
            code = getattr(error, "code", "unavailable")
            raise Unavailable(f"CI read unavailable ({code}).") from error
        if len(raw) > 2 * 1024 * 1024:
            raise Unavailable("CI response exceeds the observation limit.")
        try:
            return json.loads(raw)
        except (UnicodeError, ValueError) as error:
            raise Unavailable("CI source returned invalid JSON.") from error

    def pages(self, path, key=None, **params):
        result = []
        for page in range(1, 11):
            response = self.get(path, page=page, per_page=100, **params)
            items = response[key] if key else response
            if not isinstance(items, list):
                raise Unavailable("CI source returned an invalid list.")
            result.extend(items)
            if len(items) < 100:
                return result
        raise Unavailable("CI evidence exceeded the allowed number of pages.")


def github(client, config, number):
    project = config["project"]
    repo = f"repos/{project}"
    pr = client.get(f"{repo}/pulls/{number}")
    source, base = pr["head"]["sha"], pr["base"]["sha"]
    ref = quote(pr["base"]["ref"], safe="")
    check_sha = config.get("checked_sha", source)
    kind = config.get("candidate_kind", "head")
    if kind == "test_merge" and (pr.get("merge_commit_sha") != check_sha
                                 or pr.get("state") != "open" or pr.get("merged")):
        raise Unavailable("Could not verify the current GitHub test merge commit.")
    if kind not in {"head", "test_merge"} or (kind == "head" and check_sha != source):
        raise Unavailable("The GitHub candidate needs a verified head or test merge commit.")
    if not SHA.fullmatch(check_sha):
        raise Unavailable("GitHub did not return an exact checked commit.")
    try:
        protected = client.get(f"{repo}/branches/{ref}/protection")
        rules = client.pages(f"{repo}/rules/branches/{ref}")
        checks = protected["required_status_checks"]
        required = {(entry["context"], entry.get("app_id") or -1) for entry in checks.get("checks", [])}
        for context in checks.get("contexts", []):
            if all(name != context for name, _ in required):
                required.add((context, -1))
        for rule in rules:
            if rule.get("type") == "merge_queue":
                raise Unavailable("A GitHub merge queue needs proof from the current merge group.")
            if rule.get("type") == "required_status_checks":
                required.update((entry["context"], entry.get("integration_id") or -1)
                                for entry in rule["parameters"]["required_status_checks"])
        policy = {"source": "branch_protection+rulesets", "rulesets": rules,
                  "required": sorted(required)}
    except (Unavailable, KeyError, TypeError):
        policy = None
    runs = client.pages(f"{repo}/commits/{check_sha}/check-runs", "check_runs", filter="latest")
    statuses = client.pages(f"{repo}/commits/{check_sha}/statuses")
    observations = []
    for run in runs:
        if run.get("head_sha") == check_sha:
            observations.append({"name": run["name"], "id": run["id"], "source": "check_run",
                                 "app": (run.get("app") or {}).get("id"),
                                 "state": run.get("conclusion") or run["status"],
                                 "suite": run.get("check_suite", {}).get("id")})
    seen = set()
    for commit_status in statuses:
        name = commit_status["context"]
        if name not in seen:
            observations.append({"name": name, "id": commit_status["id"], "source": "commit_status",
                                 "app": None, "state": commit_status["state"]})
            seen.add(name)
    return {"source_sha": source, "target_sha": base, "checked_sha": check_sha,
            "candidate_kind": kind, "object_id": pr["id"], "draft": pr["draft"],
            "open": pr["state"] == "open", "policy": policy, "signals": observations}


def gitlab(client, config, number):
    path = "projects/" + quote(config["project"], safe="")
    mr_path = f"{path}/merge_requests/{number}"
    mr = client.get(mr_path)
    source = mr["sha"]
    target_project = mr["target_project_id"]
    branch = quote(mr["target_branch"], safe="")
    target_sha = client.get(f"projects/{target_project}/repository/branches/{branch}")["commit"]["id"]
    linked = client.pages(f"{mr_path}/pipelines")
    pipeline = mr.get("head_pipeline") or {}
    pipeline_id = pipeline.get("id")
    if not pipeline_id or not any(item["id"] == pipeline_id for item in linked):
        raise Unavailable("GitLab has no current pipeline linked to this MR.")
    pipeline_project = pipeline.get("project_id")
    if pipeline_project not in config.get("pipeline_projects", []):
        raise Unavailable("GitLab pipeline project is outside the configured access map.")
    ppath = f"projects/{pipeline_project}/pipelines/{pipeline_id}"
    row = client.get(ppath)
    ref = row.get("ref", "")
    kind = config.get("candidate_kind", "detached_mr")
    checked = row["sha"]
    if kind != "detached_mr" or row.get("source") != "merge_request_event" or (
        ref not in (f"refs/merge-requests/{number}/head", f"merge-requests/{number}/head")
        or checked != source
    ):
        raise Unavailable("GitLab lacks the current detached MR pipeline and checked source SHA.")
    jobs = client.pages(f"{ppath}/jobs", include_retried="false")
    signals = [{"name": job["name"], "id": job["id"], "source": "job",
                "state": job["status"], "allow_failure": job.get("allow_failure", False)}
               for job in jobs if (job.get("pipeline") or {}).get("id") == pipeline_id]
    policy = config.get("policy")
    if not isinstance(policy, dict) or policy.get("pipeline_id") != pipeline_id or not policy.get("source"):
        policy = None
    else:
        approval = client.get(f"{mr_path}/approval_state")
        policy = {**policy, "approval_rules": [{"id": rule["id"], "approved": rule["approved"]}
                                              for rule in approval["rules"]]}
    return {"source_sha": source, "target_sha": target_sha, "checked_sha": checked,
            "candidate_kind": kind, "object_id": mr["id"], "pipeline_id": pipeline_id,
            "pipeline_project": pipeline_project, "draft": mr.get("draft", True),
            "open": mr["state"] == "opened", "policy": policy, "signals": signals}


def jenkins(client, config, number):
    job = "/".join("job/" + quote(part, safe="") for part in config["project"].split("/"))
    row = client.get(f"{job}/{number}/api/json",
                     tree="number,building,result,queueId,actions[_class,lastBuiltRevision[SHA1]]")
    if row["number"] != number:
        raise Unavailable("Jenkins returned a different build number.")
    trusted = config.get("policy")
    if not isinstance(trusted, dict) or trusted.get("scm") != "single-git-build-data" or not trusted.get("source"):
        raise Unavailable("Jenkins checkout evidence requires a configured SCM policy for this job.")
    revisions = [item["lastBuiltRevision"]["SHA1"] for item in row["actions"]
                 if item.get("_class") == "hudson.plugins.git.util.BuildData"
                 and (item.get("lastBuiltRevision") or {}).get("SHA1")]
    if len(revisions) != 1 or not SHA.fullmatch(revisions[0]):
        raise Unavailable("The Jenkins build lacks one proven SCM checkout.")
    return {"source_sha": revisions[0], "checked_sha": revisions[0], "target_sha": None,
            "candidate_kind": "jenkins_single_scm", "object_id": number,
            "queue_id": row["queueId"], "draft": False, "open": True,
            "policy": {"source": trusted["source"], "required": [["build", -1]]},
            "signals": [{"name": "build", "id": number, "source": "build",
                         "state": "running" if row["building"] else (row["result"] or "unknown").lower()}]}


def verdict(observation, expected_sha, review_qa):
    if observation["source_sha"] != expected_sha or not observation["open"] or observation["draft"]:
        return "blocked", "The requested candidate is stale, draft or closed."
    policy = observation["policy"]
    if not policy or not policy.get("required"):
        return "pending", "Required CI policy is unavailable or provides no test evidence."
    if policy.get("approval_rules") and not all(item["approved"] for item in policy["approval_rules"]):
        return "blocked", "The current GitLab approval rules are unmet."
    for name, app in policy["required"]:
        same_name = [signal for signal in observation["signals"] if signal["name"] == name]
        matching = [signal for signal in same_name
                    if app == -1 or signal.get("app") == app or signal["source"] == "commit_status"]
        if not matching or (app != -1 and not any(signal.get("app") == app for signal in matching)):
            return "pending", f"The required CI signal is unavailable: {name}."
        for signal in matching:
            state = signal["state"]
            if state in {"failure", "failed", "error", "cancelled", "canceled", "timed_out", "unstable",
                         "aborted", "action_required"}:
                return "blocked", f"The required CI signal failed: {name}."
            if state not in {"success", "passed"}:
                return "pending", f"The required CI signal does not prove execution: {name}."
    if review_qa != {"sha": expected_sha, "review": "approved", "qa": "passed"}:
        return "pending", "Candidate-bound review and QA for the exact source SHA are required."
    return "ready_for_owner", "Review, QA and observed required CI checks match the candidate."


def observe(config, name, number, expected_sha, review_qa=None, client_factory=Client):
    result = {"target": name, "number": number, "expected_sha": expected_sha,
              "started_at": datetime.now(timezone.utc).isoformat()}
    try:
        if not isinstance(expected_sha, str) or not SHA.fullmatch(expected_sha):
            raise Unavailable("Supply the approved full source SHA.")
        selected = target(config, name, number)
        result.update(kind=selected["kind"], project=selected["project"])
        reader = {"github": github, "gitlab": gitlab, "jenkins": jenkins}[selected["kind"]]
        client = client_factory(selected)
        first = reader(client, selected, number)
        second = reader(client, selected, number)
        if first != second:
            raise Unavailable("The CI object, policy or attempt changed during observation.")
        result["observation"] = second
        result["readiness"], result["reason"] = verdict(second, expected_sha, review_qa)
    except (Unavailable, KeyError, TypeError, IndexError) as error:
        result.update(readiness="pending", reason=str(error) if isinstance(error, Unavailable)
                      else "CI source lacked required evidence fields.")
    return {**result, "observed_at": datetime.now(timezone.utc).isoformat()}
