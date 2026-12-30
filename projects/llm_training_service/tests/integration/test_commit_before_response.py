"""Requests save to the database before the client hears back."""

from __future__ import annotations

import asyncio
import time
from unittest.mock import MagicMock

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from adapters.database import init_db
from adapters.database.uow import SQLAlchemyUnitOfWork
from domain.models import InferenceInstanceConfig, InferenceStatus, RunConfig, RunStatus, TrainingModelConfig
from interactors.api.app import app
from interactors.api.deps import (
    clear_pod_adapter,
    clear_storage,
    clear_uow,
    configure_pod_adapter,
    configure_storage,
    configure_uow,
)
from tests.integration.conftest import _INTEGRATION_TEST_USER

DATASET = {
    "data": {"name": "d", "dataset_type": "train"},
    "files": {"file": ("d.jsonl", b'{"prompt": "a", "completion": "b"}\n')},
}


@pytest.fixture
def engine(tmp_path):
    # A file, so that each session has its own connection, as on Postgres
    engine = create_engine(f"sqlite:///{tmp_path}/test.db", connect_args={"check_same_thread": False})
    init_db(engine)
    configure_uow(engine)
    configure_storage(MagicMock())
    yield engine
    clear_uow()
    clear_storage()
    clear_pod_adapter()
    engine.dispose()


def _client(asgi_app) -> httpx.AsyncClient:
    transport = ASGITransport(app=asgi_app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest_asyncio.fixture
async def client(engine):
    async with _client(app) as client:
        yield client


def _create_run(engine, status: RunStatus) -> str:
    with SQLAlchemyUnitOfWork(engine).transaction() as uow:
        model = uow.model_store.create(TrainingModelConfig(name="m"))
        run = uow.run_store.create(
            RunConfig(model_id=model.id, workflow_id="w", owner_id=_INTEGRATION_TEST_USER.user_id)
        )
        uow.run_store.update_status(run.id, status)
        return run.id


@pytest.mark.asyncio
async def test_new_dataset_is_visible_when_the_response_starts(engine):
    visible: list[int] = []

    async def watched_app(scope, receive, send):
        async def watched_send(message):
            if message["type"] == "http.response.start":
                with SQLAlchemyUnitOfWork(engine).transaction() as uow:
                    visible.append(uow.dataset_store.count())
            await send(message)

        await app(scope, receive, watched_send)

    async with _client(watched_app) as client:
        response = await client.post("/api/datasets", **DATASET)

    assert response.status_code == 201
    assert visible == [1]


@pytest.mark.asyncio
async def test_failed_save_is_not_reported_as_success(client, monkeypatch):
    def fail(self):
        raise OperationalError("COMMIT", {}, Exception("connection lost"))

    monkeypatch.setattr(Session, "commit", fail)

    response = await client.post("/api/datasets", **DATASET)

    assert response.status_code == 500


@pytest.mark.asyncio
async def test_instance_is_saved_as_failed_when_its_pod_cannot_start(engine, client):
    def fail_slowly(**_):
        time.sleep(0.3)  # Long enough for the request to finish first, as on the cluster
        raise RuntimeError("no room on any node")

    pod_adapter = MagicMock()
    pod_adapter.create_pod.side_effect = fail_slowly
    configure_pod_adapter(pod_adapter)
    with SQLAlchemyUnitOfWork(engine).transaction() as uow:
        instance_id = uow.inference_store.create(InferenceInstanceConfig(model_id="m")).id

    response = await client.post(f"/api/inferences/{instance_id}/start")
    background = asyncio.all_tasks() - {asyncio.current_task()}
    await asyncio.wait_for(asyncio.gather(*background), timeout=10)

    assert response.status_code == 200
    with SQLAlchemyUnitOfWork(engine).transaction() as uow:
        assert uow.inference_store.get(instance_id).status == InferenceStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", ["progress", "logs"])
async def test_stream_gives_its_connection_back(engine, client, stream):
    run_id = _create_run(engine, RunStatus.COMPLETED)

    response = await client.get(f"/api/runs/{run_id}/{stream}/stream")

    assert "event: done" in response.text
    assert engine.pool.checkedout() == 0
