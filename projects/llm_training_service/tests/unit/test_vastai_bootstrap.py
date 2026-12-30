"""Unit tests for the Vast.ai bootstrap script: a crash must never leave the run "pending".

The worker only deletes the rented GPU once status.txt says "done" or "failed".
"""
from __future__ import annotations

import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest


class FakeS3:
    """Keeps status.txt, and serves one wheel."""

    def __init__(self, status: str | None = None, has_wheel: bool = True) -> None:
        self.status = status
        self._has_wheel = has_wheel

    def get_object(self, **_):
        if self.status is None:
            raise KeyError("NoSuchKey")
        return {"Body": MagicMock(read=lambda: self.status.encode())}

    def put_object(self, *, Body: bytes, **_) -> None:
        self.status = Body.decode()

    def get_paginator(self, _):
        keys = [{"Key": "workflow/abc/llm_api-0.1.0-py3-none-any.whl"}] if self._has_wheel else []
        return MagicMock(paginate=lambda **_: [{"Contents": keys}])

    def download_file(self, *_) -> None:
        return None


@pytest.fixture
def run_bootstrap(monkeypatch):
    monkeypatch.setenv("AWS_S3_BUCKET", "test-bucket")
    monkeypatch.setenv("RUN_ID", "workflow/abc")

    def _run(s3: FakeS3, run_command=None) -> list[list[str]]:
        commands: list[list[str]] = []

        def fake_run(cmd, **_):
            commands.append([str(c) for c in cmd])
            if run_command:
                run_command(commands[-1])

        sys.modules.pop("adapters.compute.vastai.bootstrap", None)
        with patch("boto3.client", return_value=s3), patch("subprocess.run", side_effect=fake_run):
            from adapters.compute.vastai import bootstrap
            bootstrap.main()
        return commands

    return _run


@pytest.mark.parametrize("step", ["venv", "pip", "remote_worker"])
def test_crash_in_any_step_is_reported_as_failed(run_bootstrap, step):
    s3 = FakeS3()

    def crash(cmd: list[str]) -> None:
        if step in cmd or f"interactors.cli.training.{step}" in cmd:
            raise subprocess.CalledProcessError(1, cmd)

    with pytest.raises(subprocess.CalledProcessError):
        run_bootstrap(s3, crash)

    assert s3.status == "failed"


def test_missing_wheel_is_reported_as_failed(run_bootstrap):
    s3 = FakeS3(has_wheel=False)

    with pytest.raises(SystemExit):
        run_bootstrap(s3)

    assert s3.status == "failed"


def test_crash_after_the_job_finished_keeps_it_done(run_bootstrap):
    s3 = FakeS3()

    def finish_then_crash(cmd: list[str]) -> None:
        if "interactors.cli.training.remote_worker" in cmd:
            s3.status = "done"
            raise subprocess.CalledProcessError(1, cmd)

    with pytest.raises(subprocess.CalledProcessError):
        run_bootstrap(s3, finish_then_crash)

    assert s3.status == "done"


def test_worker_runs_in_the_environment_the_wheel_was_installed_in(run_bootstrap):
    commands = run_bootstrap(FakeS3())

    install = next(c for c in commands if "install" in c)
    worker = next(c for c in commands if "interactors.cli.training.remote_worker" in c)
    assert install[install.index("--python") + 1] == worker[0]
