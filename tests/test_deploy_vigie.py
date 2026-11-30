"""Reproducible deployment: normalization, drift refusal, path-only retargeting, immutable releases, rollback."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import zipfile

import pytest

import scripts.deploy_vigie as deploy

USER = "someone@example.com"
ROOT = f"/Workspace/Users/{USER}/"


def live_job(wheel_path="vigie_databricks_finance/vigie_databricks_foundation-0.10.19-py3-none-any.whl",
             config="vigie_databricks_finance/config"):
    return {"job_id": 7, "settings": {
        "name": "vigie-finance-live",
        "email_notifications": {"on_failure": [USER]},
        "schedule": {"quartz_cron_expression": "0 15 6 * * ?", "timezone_id": "America/Toronto", "pause_status": "UNPAUSED"},
        "parameters": [{"name": "config_directory", "default": ROOT + config}, {"name": "dry_run", "default": "false"}],
        "environments": [{"environment_key": "Default", "spec": {"client": "5", "dependencies": [ROOT + wheel_path]}}],
        "tasks": [{"task_key": "finance_live", "environment_key": "Default", "python_wheel_task": {
            "package_name": "vigie_databricks_foundation", "entry_point": "finance_live",
            "parameters": ["--config-directory", "{{job.parameters.config_directory}}",
                           "--sources", ROOT + config + "/editorial_news_sources.json"]}}],
    }}


class FakeWorkspace:
    def __init__(self, jobs, files=None, active=0):
        self.user_name = USER
        self._jobs = jobs
        self.files = dict(files or {})
        self.active = active
        self.updates = []

    def jobs(self):
        return {job["settings"]["name"]: copy.deepcopy(job) for job in self._jobs}

    def job(self, job_id):
        return next(copy.deepcopy(job) for job in self._jobs if job["job_id"] == job_id)

    def active_runs(self, job_id):
        return self.active

    def update(self, job_id, new_settings):
        self.updates.append((job_id, copy.deepcopy(new_settings)))
        job = next(job for job in self._jobs if job["job_id"] == job_id)
        job["settings"].update(copy.deepcopy(new_settings))

    def exists(self, path):
        return path in self.files or any(name.startswith(path + "/") for name in self.files)

    def read(self, path):
        return self.files[path]

    def write(self, path, content):
        assert path not in self.files, "releases are never overwritten"
        self.files[path] = content


def publish_release(workspace, area, version, files=None):
    folder = f"{ROOT}{area}/{version}"
    content = files or {f"vigie_databricks_foundation-{version}-py3-none-any.whl": b"wheel",
                        "config/sources.yaml": b"sources", "config/editorial_news_sources.json": b"{}"}
    for name, data in content.items():
        workspace.files[f"{folder}/{name}"] = data
    workspace.files[f"{folder}/{deploy.MANIFEST}"] = json.dumps(deploy.release_manifest(content)).encode()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(deploy, "JOBS_DIR", tmp_path / "deploy" / "jobs")
    monkeypatch.setattr(deploy, "ROLLBACK_DIR", tmp_path / "deploy" / "rollback")
    monkeypatch.setattr(deploy, "ROOT", tmp_path)
    return tmp_path


def test_normalize_hides_the_user_everywhere_and_round_trips():
    job = live_job()
    normalized = deploy.normalize(job, USER)
    assert USER not in json.dumps(normalized)
    assert normalized["settings"]["email_notifications"]["on_failure"] == ["${user_name}"]
    assert deploy.denormalize(normalized, USER) == job


def test_differences_names_each_changed_path():
    left = {"a": 1, "b": [1, {"c": 2}], "d": 1}
    right = {"a": 1, "b": [1, {"c": 3}], "e": 1}
    assert deploy.differences(left, right) == ["b[1].c", "d", "e"]


def test_retarget_moves_wheel_and_config_paths_only():
    settings = deploy.normalize(live_job(), USER)["settings"]
    planned, changes = deploy.retarget(settings, "0.10.22")
    base = "/Workspace/Users/${user_name}/vigie_databricks_finance/0.10.22"
    assert planned["environments"][0]["spec"]["dependencies"] == [f"{base}/vigie_databricks_foundation-0.10.22-py3-none-any.whl"]
    assert planned["parameters"][0]["default"] == f"{base}/config"
    assert planned["tasks"][0]["python_wheel_task"]["parameters"][3] == f"{base}/config/editorial_news_sources.json"
    assert {key for key in planned if planned[key] != settings[key]} == {"environments", "parameters", "tasks"}
    assert planned["schedule"] == settings["schedule"] and planned["email_notifications"] == settings["email_notifications"]
    assert len(changes) == 3


def test_retarget_keeps_a_pnc_config_subfolder():
    settings = deploy.normalize(live_job("vigie_pnc/0.10.20/vigie_databricks_foundation-0.10.20-py3-none-any.whl",
                                         "vigie_pnc/0.10.20/config/pnc"), USER)["settings"]
    planned, _ = deploy.retarget(settings, "0.10.23")
    assert planned["parameters"][0]["default"].endswith("/vigie_pnc/0.10.23/config/pnc")


def test_retarget_refuses_paths_it_does_not_understand():
    settings = deploy.normalize(live_job(), USER)["settings"]
    settings["tasks"][0]["python_wheel_task"]["parameters"].append(ROOT.replace(USER, "${user_name}") + "vigie_databricks_finance/manifest.yaml")
    with pytest.raises(ValueError, match="neither wheel nor config"):
        deploy.retarget(settings, "0.10.22")


def test_retarget_refuses_a_job_spanning_two_areas():
    settings = deploy.normalize(live_job(config="vigie_pnc/0.10.20/config/pnc"), USER)["settings"]
    with pytest.raises(ValueError, match="exactly one known area"):
        deploy.retarget(settings, "0.10.22")


def test_release_files_hold_the_whole_config_tree(tmp_path):
    (tmp_path / "config" / "pnc").mkdir(parents=True)
    (tmp_path / "config" / "sources.yaml").write_bytes(b"a\r\n")
    (tmp_path / "config" / "pnc" / "metrics.yaml").write_bytes(b"b")
    files = deploy.release_files("1.0.0", b"wheel", tmp_path)
    assert files == {"vigie_databricks_foundation-1.0.0-py3-none-any.whl": b"wheel",
                     "config/pnc/metrics.yaml": b"b", "config/sources.yaml": b"a\r\n"}
    assert deploy.release_manifest(files)["config/sources.yaml"] == hashlib.sha256(b"a\r\n").hexdigest()


def test_wheel_must_match_sources(tmp_path):
    (tmp_path / "src" / "vigie_databricks").mkdir(parents=True)
    (tmp_path / "src" / "vigie_databricks" / "a.py").write_bytes(b"x = 1\n")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("vigie_databricks/a.py", b"x = 2\n")
        archive.writestr("vigie_databricks/old.py", b"")
    assert deploy.wheel_matches_sources(buffer.getvalue(), tmp_path) == ["vigie_databricks/a.py", "vigie_databricks/old.py"]


def test_snapshot_then_check_reports_no_drift(repo, capsys):
    workspace = FakeWorkspace([live_job()], {ROOT + "vigie_databricks_finance/config": b"",
                                             ROOT + "vigie_databricks_finance/config/editorial_news_sources.json": b"",
                                             ROOT + "vigie_databricks_finance/vigie_databricks_foundation-0.10.19-py3-none-any.whl": b""})
    deploy.command_snapshot(workspace)
    assert USER not in (repo / "deploy" / "jobs" / "vigie-finance-live.json").read_text()
    assert deploy.command_check(workspace) == 0
    output = capsys.readouterr().out
    assert "no drift" in output and "legacy" in output


def test_check_reports_a_live_change(repo, capsys):
    workspace = FakeWorkspace([live_job()], {ROOT + "vigie_databricks_finance/config": b"",
                                             ROOT + "vigie_databricks_finance/config/editorial_news_sources.json": b"",
                                             ROOT + "vigie_databricks_finance/vigie_databricks_foundation-0.10.19-py3-none-any.whl": b""})
    deploy.command_snapshot(workspace)
    workspace._jobs[0]["settings"]["schedule"]["pause_status"] = "PAUSED"
    assert deploy.command_check(workspace) == 1
    assert "settings.schedule.pause_status" in capsys.readouterr().out


def test_check_detects_an_altered_release(repo, capsys):
    workspace = FakeWorkspace([live_job("vigie_databricks_finance/0.10.22/vigie_databricks_foundation-0.10.22-py3-none-any.whl",
                                        "vigie_databricks_finance/0.10.22/config")])
    publish_release(workspace, "vigie_databricks_finance", "0.10.22")
    deploy.command_snapshot(workspace)
    workspace.files[ROOT + "vigie_databricks_finance/0.10.22/config/sources.yaml"] = b"edited by hand"
    assert deploy.command_check(workspace) == 1
    assert "altered: config/sources.yaml" in capsys.readouterr().out


def test_deploy_plan_then_apply_changes_paths_and_writes_rollback(repo):
    workspace = FakeWorkspace([live_job()])
    deploy.command_snapshot(workspace)
    publish_release(workspace, "vigie_databricks_finance", "0.10.22")

    assert deploy.command_deploy(workspace, "vigie-finance-live", "0.10.22", apply=False) == 0
    assert workspace.updates == []

    assert deploy.command_deploy(workspace, "vigie-finance-live", "0.10.22", apply=True) == 0
    (job_id, sent), = workspace.updates
    assert job_id == 7 and set(sent) == {"environments", "parameters", "tasks"}
    assert all("0.10.22" in path for path in deploy.workspace_paths(deploy.normalize(sent, USER)))
    saved = json.loads((repo / "deploy" / "jobs" / "vigie-finance-live.json").read_text())
    assert "0.10.22/config" in saved["settings"]["parameters"][0]["default"]
    rollback, = (repo / "deploy" / "rollback").glob("vigie-finance-live-*.json")
    assert "0.10.19" in rollback.read_text() and USER not in rollback.read_text()

    assert deploy.command_rollback(workspace, rollback, apply=True) == 0
    assert workspace.jobs()["vigie-finance-live"] == live_job()


def test_deploy_refuses_a_drifted_job(repo):
    workspace = FakeWorkspace([live_job()])
    deploy.command_snapshot(workspace)
    publish_release(workspace, "vigie_databricks_finance", "0.10.22")
    workspace._jobs[0]["settings"]["parameters"][1]["default"] = "true"
    with pytest.raises(SystemExit, match="drifted"):
        deploy.command_deploy(workspace, "vigie-finance-live", "0.10.22", apply=True)
    assert workspace.updates == []


def test_deploy_refuses_a_missing_release_and_an_active_run(repo):
    workspace = FakeWorkspace([live_job()], active=1)
    deploy.command_snapshot(workspace)
    with pytest.raises(SystemExit, match="release first"):
        deploy.command_deploy(workspace, "vigie-finance-live", "0.10.22", apply=True)
    publish_release(workspace, "vigie_databricks_finance", "0.10.22")
    with pytest.raises(SystemExit, match="active run"):
        deploy.command_deploy(workspace, "vigie-finance-live", "0.10.22", apply=True)
    assert workspace.updates == []


def test_release_status_flags_missing_and_changed_files():
    workspace = FakeWorkspace([])
    publish_release(workspace, "vigie_pnc", "1.0.0")
    folder = "/Workspace/Users/${user_name}/vigie_pnc/1.0.0"
    assert deploy.release_status(workspace, folder) == "intact"
    del workspace.files[ROOT + "vigie_pnc/1.0.0/config/sources.yaml"]
    assert deploy.release_status(workspace, folder) == "altered: config/sources.yaml"
    assert deploy.release_status(workspace, "/Workspace/Users/${user_name}/vigie_pnc/0.9") == "absent"
    workspace.files[ROOT + "vigie_pnc/0.10.20/vigie_databricks_foundation-0.10.20-py3-none-any.whl"] = b"w"
    assert deploy.release_status(workspace, "/Workspace/Users/${user_name}/vigie_pnc/0.10.20") == "legacy"
