"""Reproducible deployment of the Vigie Jobs from the repository.

A release is an immutable workspace folder ``<area>/<version>/`` holding the wheel, the whole ``config/`` tree and
``release_manifest.json`` (SHA-256 of every file). ``deploy/jobs/<job>.json`` holds the live settings of each Job,
with the workspace user replaced by ``${user_name}`` so that no address is versioned.

    python scripts/deploy_vigie.py check                 # read-only: live Jobs and releases versus the repository
    python scripts/deploy_vigie.py snapshot              # live settings -> deploy/jobs/*.json
    python scripts/deploy_vigie.py release --area vigie_databricks_finance [--apply]
    python scripts/deploy_vigie.py deploy --job vigie-finance-live --version 0.10.22 [--apply]
    python scripts/deploy_vigie.py rollback --file deploy/rollback/<file>.json [--apply]
    python scripts/deploy_vigie.py create --job <name> [--version 0.10.26] [--unpaused] [--apply]
    python scripts/deploy_vigie.py alert [--apply]        # create or update the e-mail alert of deploy/alerts
    python scripts/deploy_vigie.py app-release [--apply]
    python scripts/deploy_vigie.py app-deploy --release <fingerprint> [--apply]

The App follows the same rules: a release is ``vigie_gold_viewer_releases/<fingerprint>/`` (``apps/gold_viewer``
without caches, named after the SHA-256 of its manifest) and ``deploy/app/vigie-gold-viewer.json`` holds its live
settings. ``apps.start`` (Job vigie-app-start) restarts the last active deployment from its source folder, so the
App must always be deployed from an immutable release.

Without ``--apply``, ``release``, ``deploy`` and ``rollback`` only print their plan. ``deploy`` refuses a Job whose
live settings drifted from the repository or that has an active run, and changes only the wheel and config paths;
schedules, parameters values, notifications and tasks are kept as they are.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
JOBS_DIR = ROOT / "deploy" / "jobs"
ROLLBACK_DIR = ROOT / "deploy" / "rollback"
RETIRED_DIR = ROOT / "deploy" / "retired"
USER = "${user_name}"
USER_ROOT = f"/Workspace/Users/{USER}/"
MANIFEST = "release_manifest.json"
WHEEL = "vigie_databricks_foundation-{version}-py3-none-any.whl"
# Keys the deploy step may change; any other difference between the planned and live settings is refused.
DEPLOYABLE_KEYS = ("environments", "parameters", "tasks")
AREAS = ("vigie_databricks_finance", "vigie_pnc")
ALERT_FILE = ROOT / "deploy" / "alerts" / "vigie-nouveautes.json"
APP_NAME = "vigie-gold-viewer"
APP_SOURCE = ROOT / "apps" / "gold_viewer"
APP_FILE = ROOT / "deploy" / "app" / f"{APP_NAME}.json"
# Outside the legacy App folder: apps.start re-snapshots that folder, which must not carry the releases.
APP_RELEASES = "vigie_gold_viewer_releases"


# ---------------------------------------------------------------- pure logic (unit tested, no network)

def normalize(value: Any, user_name: str) -> Any:
    """Replace the workspace user everywhere (paths and notification addresses) by ``${user_name}``."""
    if isinstance(value, dict):
        return {key: normalize(item, user_name) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize(item, user_name) for item in value]
    if isinstance(value, str) and user_name:
        return value.replace(user_name, USER)
    return value


def denormalize(value: Any, user_name: str) -> Any:
    if isinstance(value, dict):
        return {key: denormalize(item, user_name) for key, item in value.items()}
    if isinstance(value, list):
        return [denormalize(item, user_name) for item in value]
    if isinstance(value, str):
        return value.replace(USER, user_name)
    return value


def differences(expected: Any, actual: Any, path: str = "") -> list[str]:
    """JSON paths where two documents differ."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        found = []
        for key in sorted(set(expected) | set(actual)):
            child = f"{path}.{key}" if path else key
            if key not in expected or key not in actual:
                found.append(child)
            else:
                found.extend(differences(expected[key], actual[key], child))
        return found
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [path]
        found = []
        for index, (left, right) in enumerate(zip(expected, actual)):
            found.extend(differences(left, right, f"{path}[{index}]"))
        return found
    return [] if expected == actual else [path]


def _strings(value: Any):
    if isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str):
        yield value


def workspace_paths(settings: dict[str, Any]) -> list[str]:
    """Every workspace path a Job references (wheels, config folders and files), normalized."""
    return sorted({value for value in _strings(settings) if value.startswith(USER_ROOT)})


def area_of(settings: dict[str, Any]) -> str:
    areas = {path[len(USER_ROOT):].split("/", 1)[0] for path in workspace_paths(settings)}
    if len(areas) != 1 or not areas <= set(AREAS):
        raise ValueError(f"Job must reference exactly one known area, found {sorted(areas)}")
    return areas.pop()


def _retarget_path(path: str, area: str, version: str) -> str:
    prefix = f"{USER_ROOT}{area}/"
    if not path.startswith(prefix):
        raise ValueError(f"unsupported workspace path outside {area}: {path}")
    if path.endswith(".whl"):
        return f"{prefix}{version}/{WHEEL.format(version=version)}"
    parts = path[len(prefix):].split("/")
    if "config" not in parts:
        raise ValueError(f"unsupported workspace path (neither wheel nor config): {path}")
    rest = parts[parts.index("config") + 1:]
    return "/".join([f"{prefix}{version}", "config", *rest])


def retarget_or_exit(settings: dict[str, Any], version: str) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    try:
        return retarget(settings, version)
    except ValueError as error:
        raise SystemExit(f"cannot move this Job to a release: {error}") from None


def retarget(settings: dict[str, Any], version: str) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    """Point the Job's wheel and config paths at release ``version``; nothing else changes."""
    area = area_of(settings)
    changes: list[tuple[str, str]] = []

    def visit(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: visit(item) for key, item in value.items()}
        if isinstance(value, list):
            return [visit(item) for item in value]
        if isinstance(value, str) and value.startswith(USER_ROOT):
            target = _retarget_path(value, area, version)
            if target != value:
                changes.append((value, target))
            return target
        return value

    planned = visit(copy.deepcopy(settings))
    outside = [path for path in differences(settings, planned) if path.split(".")[0].split("[")[0] not in DEPLOYABLE_KEYS]
    if outside:
        raise ValueError(f"retarget would change non-deployable settings: {outside}")
    return planned, sorted(set(changes))


def release_manifest(files: dict[str, bytes]) -> dict[str, str]:
    return {name: hashlib.sha256(content).hexdigest() for name, content in sorted(files.items())}


def release_files(version: str, wheel: bytes, root: Path = ROOT) -> dict[str, bytes]:
    """The exact content of release ``version``: wheel plus the whole config tree, line endings untouched."""
    files = {WHEEL.format(version=version): wheel}
    for path in sorted((root / "config").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            files["config/" + path.relative_to(root / "config").as_posix()] = path.read_bytes()
    return files


def wheel_matches_sources(wheel: bytes, root: Path = ROOT) -> list[str]:
    """Modules whose wheel copy differs from ``src/`` (empty list = identical)."""
    mismatches = []
    with zipfile.ZipFile(__import__("io").BytesIO(wheel)) as archive:
        packaged = {name for name in archive.namelist() if name.startswith("vigie_databricks/") and name.endswith(".py")}
        for source in sorted((root / "src").rglob("*.py")):
            name = source.relative_to(root / "src").as_posix()
            if name not in packaged or archive.read(name) != source.read_bytes():
                mismatches.append(name)
        sources = {p.relative_to(root / "src").as_posix() for p in (root / "src").rglob("*.py")}
        mismatches.extend(sorted(packaged - sources))
    return mismatches


def app_files(source: Path | None = None) -> dict[str, bytes]:
    """The App source exactly as deployed: every file of ``apps/gold_viewer`` except Python caches."""
    source = source or APP_SOURCE
    return {path.relative_to(source).as_posix(): path.read_bytes() for path in sorted(source.rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"}


def app_fingerprint(files: dict[str, bytes]) -> str:
    return hashlib.sha256(dump(release_manifest(files)).encode()).hexdigest()[:12]


def app_state(app: dict[str, Any], user_name: str) -> dict[str, Any]:
    """The App settings the repository owns; status and timestamps are reported by ``check`` instead."""
    return normalize({"name": app["name"], "description": app.get("description", ""),
                      "resources": app.get("resources", []),
                      "source_code_path": app.get("default_source_code_path")}, user_name)


def job_file(name: str) -> Path:
    return JOBS_DIR / f"{name}.json"


def repository_jobs() -> dict[str, dict[str, Any]]:
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in sorted(JOBS_DIR.glob("*.json"))}


def dump(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- workspace access

class Workspace:
    """Thin REST access through databricks-sdk: the raw Jobs JSON is kept exactly as the API returns it."""

    def __init__(self, profile: str | None):
        from databricks.sdk import WorkspaceClient
        host = os.environ.get("DATABRICKS_HOST")
        if profile:
            self.client = WorkspaceClient(profile=profile)
        elif host and not os.environ.get("DATABRICKS_TOKEN"):
            # Claude Code cloud sessions: the egress proxy authenticates; the SDK only needs a token-shaped value.
            self.client = WorkspaceClient(host=host, token="proxy-injected")
        else:
            self.client = WorkspaceClient()
        self.user_name = self.client.current_user.me().user_name

    def jobs(self) -> dict[str, dict[str, Any]]:
        found = {}
        for job in self.client.jobs.list():
            name = job.settings.name if job.settings else None
            if name and name.startswith("vigie-"):
                if name in found:
                    raise RuntimeError(f"two Jobs are named {name}")
                found[name] = self.job(job.job_id)
        return found

    def job(self, job_id: int) -> dict[str, Any]:
        return self.client.api_client.do("GET", "/api/2.1/jobs/get", query={"job_id": job_id})

    def active_runs(self, job_id: int) -> int:
        return len(list(self.client.jobs.list_runs(job_id=job_id, active_only=True)))

    def create(self, settings: dict[str, Any]) -> int:
        return int(self.client.api_client.do("POST", "/api/2.1/jobs/create", body=settings)["job_id"])

    def update(self, job_id: int, new_settings: dict[str, Any]) -> None:
        self.client.api_client.do("POST", "/api/2.1/jobs/update", body={"job_id": job_id, "new_settings": new_settings})

    def alerts(self, name: str) -> list[dict[str, Any]]:
        listed, token = [], None
        while True:
            page = self.client.api_client.do("GET", "/api/2.0/alerts", query={"page_token": token} if token else {})
            listed += page.get("alerts") or page.get("results") or []
            token = page.get("next_page_token")
            if not token:
                break
        return [self.client.api_client.do("GET", f"/api/2.0/alerts/{item['id']}") for item in listed
                if item.get("display_name") == name and item.get("lifecycle_state") != "DELETED"]

    def save_alert(self, alert_id: str | None, settings: dict[str, Any]) -> dict[str, Any]:
        if alert_id is None:
            return self.client.api_client.do("POST", "/api/2.0/alerts", body=settings)
        return self.client.api_client.do("PATCH", f"/api/2.0/alerts/{alert_id}", query={"update_mask": ",".join(sorted(settings))}, body=settings)

    def exists(self, path: str) -> bool:
        from databricks.sdk.errors import NotFound
        try:
            self.client.workspace.get_status(path)
            return True
        except NotFound:
            return False

    def read(self, path: str) -> bytes:
        with self.client.workspace.download(path) as stream:
            return stream.read()

    def app(self, name: str) -> dict[str, Any]:
        return self.client.api_client.do("GET", f"/api/2.0/apps/{name}")

    def app_deploy(self, name: str, source_code_path: str) -> dict[str, Any]:
        return self.client.api_client.do("POST", f"/api/2.0/apps/{name}/deployments",
                                         body={"source_code_path": source_code_path, "mode": "SNAPSHOT"})

    def app_deployment(self, name: str, deployment_id: str) -> dict[str, Any]:
        return self.client.api_client.do("GET", f"/api/2.0/apps/{name}/deployments/{deployment_id}")

    def wait(self, seconds: float) -> None:
        __import__("time").sleep(seconds)

    def write(self, path: str, content: bytes) -> None:
        from databricks.sdk.service.workspace import ImportFormat
        self.client.workspace.mkdirs(path.rsplit("/", 1)[0])
        self.client.workspace.upload(path, content, format=ImportFormat.AUTO, overwrite=False)


# ---------------------------------------------------------------- commands

def live_normalized(workspace: Workspace) -> dict[str, dict[str, Any]]:
    return {name: {"job_id": job["job_id"], "settings": normalize(job["settings"], workspace.user_name)}
            for name, job in workspace.jobs().items()}


def release_status(workspace: Workspace, folder: str) -> str:
    """``intact``, ``absent``, ``legacy`` (no manifest: before this tool) or a description of the damage."""
    real = denormalize(folder, workspace.user_name)
    if not workspace.exists(real):
        return "absent"
    if not workspace.exists(f"{real}/{MANIFEST}"):
        return "legacy"
    manifest = json.loads(workspace.read(f"{real}/{MANIFEST}"))
    damaged = [name for name, digest in manifest.items()
               if not workspace.exists(f"{real}/{name}")
               or hashlib.sha256(workspace.read(f"{real}/{name}")).hexdigest() != digest]
    return "intact" if not damaged else "altered: " + ", ".join(damaged)


def alert_drift(workspace: Workspace) -> tuple[dict[str, Any], str | None, list[str]]:
    """(repository settings, live alert id, fields of the repository that differ live). Server-side fields are ignored."""
    settings = json.loads(ALERT_FILE.read_text(encoding="utf-8"))
    live = workspace.alerts(settings["display_name"])
    if len(live) > 1:
        raise SystemExit(f"{len(live)} alerts are named {settings['display_name']}: keep one")
    if not live:
        return settings, None, ["absent"]
    found = normalize(live[0], workspace.user_name)

    def missing(expected: Any, actual: Any, path: str) -> list[str]:
        if isinstance(expected, dict):
            return [item for key, value in expected.items() for item in missing(value, (actual or {}).get(key), f"{path}.{key}".strip("."))]
        return [] if expected == actual else [path]
    return settings, live[0]["id"], missing(settings, found, "")


def command_alert(workspace: Workspace, apply: bool) -> int:
    settings, alert_id, drift = alert_drift(workspace)
    if not drift:
        print(f"alert {settings['display_name']}: up to date")
        return 0
    print(f"{'create' if alert_id is None else 'update'} alert {settings['display_name']}: {drift}")
    if not apply:
        print("plan only: rerun with --apply")
        return 0
    workspace.save_alert(alert_id, denormalize(settings, workspace.user_name))
    _, alert_id, drift = alert_drift(workspace)
    print(f"alert {alert_id}: {'matches the repository' if not drift else f'WARNING differs at {drift}'}")
    return 1 if drift else 0


def command_check(workspace: Workspace) -> int:
    live, repository = live_normalized(workspace), repository_jobs()
    problems = []
    for name in sorted(set(live) | set(repository)):
        if name not in repository:
            problems.append(f"{name}: live Job missing from deploy/jobs (run snapshot)")
            continue
        if name not in live:
            problems.append(f"{name}: in deploy/jobs but absent from the workspace")
            continue
        drift = differences(repository[name], live[name])
        if drift:
            problems.append(f"{name}: live settings differ from the repository at {drift}")
        for path in workspace_paths(live[name]["settings"]):
            if not workspace.exists(denormalize(path, workspace.user_name)):
                problems.append(f"{name}: missing workspace path {path}")
    folders = sorted({path.split("/config")[0] for job in live.values()
                      for path in workspace_paths(job["settings"]) if "/config" in path})
    for folder in folders:
        status = release_status(workspace, folder)
        print(f"release {folder}: {status}")
        if status.startswith("altered"):
            problems.append(f"{folder}: {status}")
        elif status == "legacy":
            print(f"  warning: no {MANIFEST}, content cannot be verified"
                  + ("; several Jobs share this unversioned config" if not folder.rsplit("/", 1)[-1][:1].isdigit() else ""))
    for name, job in sorted(live.items()):
        wheels = [p.rsplit("/", 1)[-1] for p in workspace_paths(job["settings"]) if p.endswith(".whl")]
        print(f"{name}: {', '.join(wheels)}")
    problems.extend(check_app(workspace))
    if ALERT_FILE.exists():
        settings, _alert_id, drift = alert_drift(workspace)
        if drift:
            problems.append(f"alert {settings['display_name']}: differs from the repository at {drift}")
    for problem in problems:
        print("DRIFT " + problem)
    print("check: " + ("no drift" if not problems else f"{len(problems)} problem(s)"))
    return 1 if problems else 0


def check_app(workspace: Workspace) -> list[str]:
    app = workspace.app(APP_NAME)
    live = app_state(app, workspace.user_name)
    problems = []
    status = (app.get("app_status") or {}).get("state"), (app.get("compute_status") or {}).get("state")
    print(f"app {APP_NAME}: app={status[0]}, compute={status[1]}")
    if not APP_FILE.exists():
        return [f"{APP_NAME}: missing from deploy/app (run snapshot)"]
    drift = differences(json.loads(APP_FILE.read_text(encoding="utf-8")), live)
    if drift:
        problems.append(f"{APP_NAME}: live settings differ from the repository at {drift}")
    source = live["source_code_path"] or ""
    release = release_status(workspace, source) if source else "absent"
    print(f"app source {source}: {release}")
    if release.startswith("altered") or release == "absent":
        problems.append(f"{APP_NAME}: source {release}")
    elif release == "legacy":
        print("  warning: mutable App folder; vigie-app-start redeploys whatever it holds each morning")
    current = app_fingerprint(app_files())
    if not source.endswith(f"/{current}"):
        print(f"  info: apps/gold_viewer of this checkout is release {current}, not the deployed source")
    return problems


def command_snapshot(workspace: Workspace) -> int:
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    for name, job in live_normalized(workspace).items():
        job_file(name).write_text(dump(job), encoding="utf-8")
        print(f"wrote {job_file(name).relative_to(ROOT)}")
    APP_FILE.parent.mkdir(parents=True, exist_ok=True)
    APP_FILE.write_text(dump(app_state(workspace.app(APP_NAME), workspace.user_name)), encoding="utf-8")
    print(f"wrote {APP_FILE.relative_to(ROOT)}")
    return 0


def build_wheel(version: str) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "-q", "-w", folder, str(ROOT)], check=True)
        return (Path(folder) / WHEEL.format(version=version)).read_bytes()


def command_release(workspace: Workspace, area: str, apply: bool) -> int:
    if area not in AREAS:
        raise SystemExit(f"unknown area {area}")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    wheel = build_wheel(version)
    mismatches = wheel_matches_sources(wheel)
    if mismatches:
        raise SystemExit(f"wheel differs from src/: {mismatches}")
    return publish(workspace, f"{area}/{version}", release_files(version, wheel), apply)


def publish(workspace: Workspace, label: str, files: dict[str, bytes], apply: bool) -> int:
    """Upload an immutable release folder; the manifest goes last, so a release without it is incomplete."""
    files = {**files, MANIFEST: dump(release_manifest(files)).encode()}
    folder = f"/Workspace/Users/{workspace.user_name}/{label}"
    if workspace.exists(f"{folder}/{MANIFEST}"):
        if json.loads(workspace.read(f"{folder}/{MANIFEST}")) == json.loads(files[MANIFEST]):
            print(f"release {label} already published and identical")
            return 0
        raise SystemExit(f"release {label} already exists with different content: bump the version")
    clashes = [name for name in files if workspace.exists(f"{folder}/{name}")]
    if clashes:
        raise SystemExit(f"release folder {label} already holds {clashes}: refusing to overwrite")
    for name in files:
        print(("upload " if apply else "would upload ") + f"{label}/{name}")
    if apply:
        for name, content in files.items():
            if name != MANIFEST:
                workspace.write(f"{folder}/{name}", content)
        workspace.write(f"{folder}/{MANIFEST}", files[MANIFEST])
        status = release_status(workspace, normalize(folder, workspace.user_name))
        print(f"release {label}: {status}")
        return 0 if status == "intact" else 1
    return 0


def command_app_release(workspace: Workspace, apply: bool) -> int:
    files = app_files()
    fingerprint = app_fingerprint(files)
    print(f"App release {fingerprint} ({len(files)} files)")
    return publish(workspace, f"{APP_RELEASES}/{fingerprint}", files, apply)


def _wait_deployment(workspace: Workspace, deployment_id: str, timeout: float = 900, poll: float = 15) -> str:
    waited = 0.0
    while True:
        state = workspace.app_deployment(APP_NAME, deployment_id)["status"]["state"]
        if state not in {"PENDING", "IN_PROGRESS"} or waited >= timeout:
            return state
        workspace.wait(poll)
        waited += poll


def _deploy_app_source(workspace: Workspace, source: str, rollback: dict[str, Any] | None) -> int:
    """Deploy ``source`` (normalized path), wait for it, verify the App and record the new repository state."""
    if rollback is not None:
        ROLLBACK_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        path = ROLLBACK_DIR / f"{APP_NAME}-{stamp}.json"
        path.write_text(dump(rollback), encoding="utf-8")
        print(f"rollback file: {path.relative_to(ROOT)}")
    deployment = workspace.app_deploy(APP_NAME, denormalize(source, workspace.user_name))
    state = _wait_deployment(workspace, deployment["deployment_id"])
    app = workspace.app(APP_NAME)
    status = (app.get("app_status") or {}).get("state"), (app.get("compute_status") or {}).get("state")
    APP_FILE.parent.mkdir(parents=True, exist_ok=True)
    APP_FILE.write_text(dump(app_state(app, workspace.user_name)), encoding="utf-8")
    print(f"deployment {deployment['deployment_id']}: {state}; app={status[0]}, compute={status[1]}")
    print(f"updated {APP_FILE.relative_to(ROOT)}; commit it")
    return 0 if state == "SUCCEEDED" and status == ("RUNNING", "ACTIVE") else 1


def command_app_deploy(workspace: Workspace, fingerprint: str, apply: bool) -> int:
    if not APP_FILE.exists():
        raise SystemExit(f"{APP_NAME} is not in deploy/app (run snapshot)")
    app = workspace.app(APP_NAME)
    live = app_state(app, workspace.user_name)
    drift = differences(json.loads(APP_FILE.read_text(encoding="utf-8")), live)
    if drift:
        raise SystemExit(f"{APP_NAME} drifted from the repository at {drift}: reconcile before deploying")
    target = f"{USER_ROOT}{APP_RELEASES}/{fingerprint}"
    print(f"{live['source_code_path']}\n  -> {target}")
    if live["source_code_path"] == target:
        print(f"{APP_NAME} already runs release {fingerprint}")
        return 0
    release = release_status(workspace, target)
    if release != "intact":
        message = f"App release {fingerprint} is {release}: run app-release first"
        if apply:
            raise SystemExit(message)
        print("BLOCKED " + message)
        return 1
    compute = (app.get("compute_status") or {}).get("state")
    if compute != "ACTIVE":
        message = f"App compute is {compute}: start it (Job vigie-app-start) before deploying"
        if apply:
            raise SystemExit(message)
        print("BLOCKED " + message)
        return 1
    if not apply:
        print("plan only: rerun with --apply")
        return 0
    return _deploy_app_source(workspace, target, {"kind": "app", "name": APP_NAME,
                                                  "source_code_path": live["source_code_path"]})


def command_deploy(workspace: Workspace, name: str, version: str, apply: bool) -> int:
    repository = repository_jobs()
    if name not in repository:
        raise SystemExit(f"{name} is not in deploy/jobs (run snapshot)")
    live = live_normalized(workspace).get(name)
    if live is None:
        raise SystemExit(f"{name} does not exist in the workspace")
    drift = differences(repository[name], live)
    if drift:
        raise SystemExit(f"{name} drifted from the repository at {drift}: reconcile before deploying")
    planned, changes = retarget_or_exit(live["settings"], version)
    area = area_of(live["settings"])
    for before, after in changes:
        print(f"{before}\n  -> {after}")
    if not changes:
        print(f"{name} already runs release {version}")
        return 0
    release = release_status(workspace, f"{USER_ROOT}{area}/{version}")
    missing = [path for path in workspace_paths(planned) if not workspace.exists(denormalize(path, workspace.user_name))]
    if release != "intact" or missing:
        message = f"release {area}/{version} is {release}; missing paths: {missing}: run release first"
        if apply:
            raise SystemExit(message)
        print("BLOCKED " + message)
        return 1
    if not apply:
        print("plan only: rerun with --apply")
        return 0
    if workspace.active_runs(live["job_id"]):
        raise SystemExit(f"{name} has an active run: retry after it ends")
    keys = [key for key in DEPLOYABLE_KEYS if planned.get(key) != live["settings"].get(key)]
    ROLLBACK_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    rollback = ROLLBACK_DIR / f"{name}-{stamp}.json"
    rollback.write_text(dump({"job_id": live["job_id"], "name": name,
                              "new_settings": {key: live["settings"][key] for key in keys}}), encoding="utf-8")
    workspace.update(live["job_id"], denormalize({key: planned[key] for key in keys}, workspace.user_name))
    after = live_normalized(workspace)[name]
    unexpected = differences({"job_id": live["job_id"], "settings": planned}, after)
    job_file(name).write_text(dump(after), encoding="utf-8")
    print(f"rollback file: {rollback.relative_to(ROOT)}")
    print(f"updated {job_file(name).relative_to(ROOT)}; commit it with the release")
    if unexpected:
        print(f"WARNING: live settings differ from the plan at {unexpected}")
        return 1
    return 0


def command_create(workspace: Workspace, name: str, version: str | None, unpaused: bool, apply: bool) -> int:
    """Recreate a Job from deploy/jobs or deploy/retired; paused unless ``unpaused``. Never replaces a live Job."""
    source = job_file(name) if job_file(name).exists() else RETIRED_DIR / f"{name}.json"
    if not source.exists():
        raise SystemExit(f"{name} is neither in deploy/jobs nor in deploy/retired")
    if name in workspace.jobs():
        raise SystemExit(f"a Job named {name} already exists: use deploy, not create")
    settings = json.loads(source.read_text(encoding="utf-8"))["settings"]
    if version:
        settings, changes = retarget_or_exit(settings, version)
        for before, after in changes:
            print(f"{before}\n  -> {after}")
        release = release_status(workspace, f"{USER_ROOT}{area_of(settings)}/{version}")
        if release != "intact":
            message = f"release {area_of(settings)}/{version} is {release}: run release first"
            if apply:
                raise SystemExit(message)
            print("BLOCKED " + message)
            return 1
    missing = [path for path in workspace_paths(settings) if not workspace.exists(denormalize(path, workspace.user_name))]
    if missing:
        message = f"missing workspace paths {missing}"
        if apply:
            raise SystemExit(message)
        print("BLOCKED " + message)
        return 1
    schedule = settings.get("schedule")
    if schedule and not unpaused:
        settings = {**settings, "schedule": {**schedule, "pause_status": "PAUSED"}}
    print(f"create {name} from {source.relative_to(ROOT)}; schedule: "
          + (settings["schedule"]["pause_status"] if schedule else "none"))
    if not apply:
        print("plan only: rerun with --apply")
        return 0
    job_id = workspace.create(denormalize(settings, workspace.user_name))
    created = live_normalized(workspace)[name]
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    job_file(name).write_text(dump(created), encoding="utf-8")
    if source.parent == RETIRED_DIR:
        source.unlink()
    unexpected = differences(settings, created["settings"])
    print(f"created {name} (job_id {job_id}); wrote {job_file(name).relative_to(ROOT)}; commit it")
    if unexpected:
        print(f"WARNING: created settings differ from the plan at {unexpected}")
        return 1
    return 0


def command_rollback(workspace: Workspace, file: Path, apply: bool) -> int:
    rollback = json.loads(file.read_text(encoding="utf-8"))
    if rollback.get("kind") == "app":
        live = app_state(workspace.app(APP_NAME), workspace.user_name)
        print(f"{live['source_code_path']}\n  -> {rollback['source_code_path']} (reverts)")
        if not apply:
            print("plan only: rerun with --apply")
            return 0
        return _deploy_app_source(workspace, rollback["source_code_path"], None)
    live = live_normalized(workspace).get(rollback["name"])
    if live is None or live["job_id"] != rollback["job_id"]:
        raise SystemExit("rollback file does not match a live Job")
    for key, value in rollback["new_settings"].items():
        for path in differences(live["settings"].get(key), value, key):
            print(f"{rollback['name']}: {path} reverts")
    if not apply:
        print("plan only: rerun with --apply")
        return 0
    if workspace.active_runs(rollback["job_id"]):
        raise SystemExit("the Job has an active run: retry after it ends")
    workspace.update(rollback["job_id"], denormalize(rollback["new_settings"], workspace.user_name))
    job_file(rollback["name"]).write_text(dump(live_normalized(workspace)[rollback["name"]]), encoding="utf-8")
    print(f"reverted; updated {job_file(rollback['name']).relative_to(ROOT)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", help="Databricks CLI profile (default: environment or ~/.databrickscfg DEFAULT)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("snapshot")
    release = commands.add_parser("release")
    release.add_argument("--area", required=True, choices=AREAS)
    release.add_argument("--apply", action="store_true")
    deploy = commands.add_parser("deploy")
    deploy.add_argument("--job", required=True)
    deploy.add_argument("--version", required=True)
    deploy.add_argument("--apply", action="store_true")
    rollback = commands.add_parser("rollback")
    rollback.add_argument("--file", required=True, type=Path)
    rollback.add_argument("--apply", action="store_true")
    create = commands.add_parser("create")
    create.add_argument("--job", required=True)
    create.add_argument("--version")
    create.add_argument("--unpaused", action="store_true", help="keep an UNPAUSED schedule (default: create paused)")
    create.add_argument("--apply", action="store_true")
    alert = commands.add_parser("alert")
    alert.add_argument("--apply", action="store_true")
    app_release = commands.add_parser("app-release")
    app_release.add_argument("--apply", action="store_true")
    app_deploy = commands.add_parser("app-deploy")
    app_deploy.add_argument("--release", required=True)
    app_deploy.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    workspace = Workspace(args.profile)
    if args.command == "check":
        return command_check(workspace)
    if args.command == "snapshot":
        return command_snapshot(workspace)
    if args.command == "release":
        return command_release(workspace, args.area, args.apply)
    if args.command == "deploy":
        return command_deploy(workspace, args.job, args.version, args.apply)
    if args.command == "create":
        return command_create(workspace, args.job, args.version, args.unpaused, args.apply)
    if args.command == "alert":
        return command_alert(workspace, args.apply)
    if args.command == "app-release":
        return command_app_release(workspace, args.apply)
    if args.command == "app-deploy":
        return command_app_deploy(workspace, args.release, args.apply)
    return command_rollback(workspace, args.file, args.apply)


if __name__ == "__main__":
    sys.exit(main())
