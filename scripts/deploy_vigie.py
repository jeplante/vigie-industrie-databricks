"""Reproducible deployment of the Vigie Jobs from the repository.

A release is an immutable workspace folder ``<area>/<version>/`` holding the wheel, the whole ``config/`` tree and
``release_manifest.json`` (SHA-256 of every file). ``deploy/jobs/<job>.json`` holds the live settings of each Job,
with the workspace user replaced by ``${user_name}`` so that no address is versioned.

    python scripts/deploy_vigie.py check                 # read-only: live Jobs and releases versus the repository
    python scripts/deploy_vigie.py snapshot              # live settings -> deploy/jobs/*.json
    python scripts/deploy_vigie.py release --area vigie_databricks_finance [--apply]
    python scripts/deploy_vigie.py deploy --job vigie-finance-live --version 0.10.22 [--apply]
    python scripts/deploy_vigie.py rollback --file deploy/rollback/<file>.json [--apply]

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
USER = "${user_name}"
USER_ROOT = f"/Workspace/Users/{USER}/"
MANIFEST = "release_manifest.json"
WHEEL = "vigie_databricks_foundation-{version}-py3-none-any.whl"
# Keys the deploy step may change; any other difference between the planned and live settings is refused.
DEPLOYABLE_KEYS = ("environments", "parameters", "tasks")
AREAS = ("vigie_databricks_finance", "vigie_pnc")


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

    def update(self, job_id: int, new_settings: dict[str, Any]) -> None:
        self.client.api_client.do("POST", "/api/2.1/jobs/update", body={"job_id": job_id, "new_settings": new_settings})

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
    for problem in problems:
        print("DRIFT " + problem)
    print("check: " + ("no drift" if not problems else f"{len(problems)} problem(s)"))
    return 1 if problems else 0


def command_snapshot(workspace: Workspace) -> int:
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    for name, job in live_normalized(workspace).items():
        job_file(name).write_text(dump(job), encoding="utf-8")
        print(f"wrote {job_file(name).relative_to(ROOT)}")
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
    files = release_files(version, wheel)
    files[MANIFEST] = dump(release_manifest(files)).encode()
    folder = f"/Workspace/Users/{workspace.user_name}/{area}/{version}"
    if workspace.exists(f"{folder}/{MANIFEST}"):
        if json.loads(workspace.read(f"{folder}/{MANIFEST}")) == json.loads(files[MANIFEST]):
            print(f"release {area}/{version} already published and identical")
            return 0
        raise SystemExit(f"release {area}/{version} already exists with different content: bump the version")
    clashes = [name for name in files if workspace.exists(f"{folder}/{name}")]
    if clashes:
        raise SystemExit(f"release folder {area}/{version} already holds {clashes}: refusing to overwrite")
    for name in files:
        print(("upload " if apply else "would upload ") + f"{area}/{version}/{name}")
    if apply:
        for name, content in files.items():
            if name != MANIFEST:
                workspace.write(f"{folder}/{name}", content)
        workspace.write(f"{folder}/{MANIFEST}", files[MANIFEST])  # last: a release without manifest is incomplete
        status = release_status(workspace, normalize(folder, workspace.user_name))
        print(f"release {area}/{version}: {status}")
        return 0 if status == "intact" else 1
    return 0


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
    planned, changes = retarget(live["settings"], version)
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


def command_rollback(workspace: Workspace, file: Path, apply: bool) -> int:
    rollback = json.loads(file.read_text(encoding="utf-8"))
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
    return command_rollback(workspace, args.file, args.apply)


if __name__ == "__main__":
    sys.exit(main())
