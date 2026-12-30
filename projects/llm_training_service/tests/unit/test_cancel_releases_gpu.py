"""Cancelling a run must delete the GPU it rented. Restarting the worker must not."""
from __future__ import annotations

import asyncio
import threading
from datetime import timedelta
from unittest.mock import MagicMock

import pytest
from temporalio import activity
from temporalio.client import WorkflowFailureError
from temporalio.testing import ActivityEnvironment, WorkflowEnvironment
from temporalio.worker import Worker

import interactors.temporal.activities as acts
from domain.ports import SubmitRetryConfig
from interactors.temporal.activities import EvalConfig, TrainConfig, evaluate_activity, train_activity
from interactors.temporal.workflows import EvaluateWorkflow, EvaluateWorkflowConfig, ExperimentConfig, TrainingPipelineWorkflow

USER_CANCEL = activity.ActivityCancellationDetails(cancel_requested=True)
WORKER_RESTART = activity.ActivityCancellationDetails(worker_shutdown=True)


class RentedGpu:
    """A remote backend whose job never finishes by itself."""

    def __init__(self) -> None:
        self.polled = threading.Event()
        self.submitting = threading.Event()
        self.may_submit = threading.Event()
        self.may_submit.set()
        self.released: list[str] = []

    def submit(self, _spec) -> str:
        self.submitting.set()
        self.may_submit.wait(10)
        return "workflow/gpu-1"

    def submit_retry_config(self) -> SubmitRetryConfig:
        return SubmitRetryConfig()

    def status(self, _run_id: str) -> str:
        self.polled.set()
        return "running"

    def logs(self, _run_id: str) -> str:
        return ""

    def progress(self, _run_id: str) -> tuple[float, str]:
        return 0.0, ""

    def cancel(self, run_id: str) -> None:
        self.released.append(run_id)


@pytest.fixture
def gpu(monkeypatch) -> RentedGpu:
    rented = RentedGpu()
    real_sleep = asyncio.sleep
    monkeypatch.setattr(acts, "_make_remote_adapter", lambda _: rented)
    monkeypatch.setattr(acts, "_get_storage", MagicMock())
    monkeypatch.setattr(acts, "_create_uow", MagicMock())
    monkeypatch.setattr(acts.asyncio, "sleep", lambda s: real_sleep(min(s, 0.1)))
    return rented


def _start(env: ActivityEnvironment, stage: str) -> asyncio.Future:
    if stage == "train":
        return asyncio.ensure_future(env.run(train_activity, TrainConfig(remote_backend="vastai", run_id="r1")))
    return asyncio.ensure_future(env.run(evaluate_activity, EvalConfig(remote_backend="vastai", run_id="r1")))


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["train", "evaluate"])
@pytest.mark.parametrize(
    ("reason", "released"),
    [(USER_CANCEL, ["workflow/gpu-1"]), (WORKER_RESTART, [])],
    ids=["user cancels", "worker restarts"],
)
async def test_only_a_user_cancel_releases_the_gpu(gpu, stage, reason, released):
    env = ActivityEnvironment()
    running = _start(env, stage)
    await asyncio.to_thread(gpu.polled.wait, 10)

    env.cancel(reason)

    with pytest.raises(asyncio.CancelledError):
        await running
    assert gpu.released == released


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["train", "evaluate"])
async def test_cancel_while_renting_releases_the_gpu_once_it_exists(gpu, stage):
    gpu.may_submit.clear()
    env = ActivityEnvironment()
    running = _start(env, stage)
    await asyncio.to_thread(gpu.submitting.wait, 10)

    env.cancel(USER_CANCEL)
    await asyncio.sleep(0.1)
    gpu.may_submit.set()

    with pytest.raises(asyncio.CancelledError):
        await running
    assert gpu.released == ["workflow/gpu-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("workflow", "config"),
    [
        (TrainingPipelineWorkflow, ExperimentConfig(run_id="r1", remote_backend="vastai", skip_generate=True, train_data="t.jsonl", eval_data="e.jsonl")),
        (EvaluateWorkflow, EvaluateWorkflowConfig(run_id="r1", remote_backend="vastai")),
    ],
    ids=["train", "evaluate"],
)
async def test_cancelling_the_workflow_reaches_the_gpu(gpu, workflow, config):
    """The workflow must wait for the activity, or it ends before the activity hears of it."""
    second = timedelta(seconds=1)
    async with await WorkflowEnvironment.start_local() as env, Worker(
        env.client,
        task_queue="cancel",
        workflows=[workflow],
        activities=[train_activity, evaluate_activity, acts.update_run_status_activity, acts.fail_run_activity],
        max_heartbeat_throttle_interval=second,
        default_heartbeat_throttle_interval=second,
    ):
        handle = await env.client.start_workflow(workflow.run, config, id="cancel", task_queue="cancel")
        await asyncio.to_thread(gpu.polled.wait, 15)

        await handle.cancel()
        with pytest.raises(WorkflowFailureError):
            await handle.result()

    assert gpu.released == ["workflow/gpu-1"]
