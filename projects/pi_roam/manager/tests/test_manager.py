"""The whole service, over HTTP, against a stand-in for the Kubernetes API."""

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from cluster import METRICS, PODS, SANDBOX, SETTINGS, TOKEN, FakeCluster, pod

from sandbox_manager.adaptor.kubernetes import Kubernetes
from sandbox_manager.domain.manager import Manager
from sandbox_manager.interactor.server import keep_applying, server

GOOD = {"number": 3, "memoryGb": 6, "cpus": 2}


@pytest.fixture
def cluster() -> Iterator[FakeCluster]:
    fake = FakeCluster()
    yield fake
    fake.close()


@pytest.fixture
def manager(cluster: FakeCluster, tmp_path: Path) -> Manager:
    token = tmp_path / "token"
    token.write_text(TOKEN)
    return Manager(Kubernetes(cluster.url, "pi-roam", token, timeout=2))


@pytest.fixture
def url(manager: Manager) -> Iterator[str]:
    running = server(("127.0.0.1", 0), manager, node_gb=15.6, other_gb=3.5)
    threading.Thread(target=running.serve_forever, args=(0.01,), daemon=True).start()
    yield f"http://127.0.0.1:{running.server_port}"
    running.shutdown()
    running.server_close()


def ask(url: str, verb: str, path: str, body: Any = None) -> tuple[int, Any]:
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    request = urllib.request.Request(
        url + path, data=None if body is None else data, method=verb
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def size_of(cluster: FakeCluster) -> tuple[int, dict[str, str]]:
    spec = cluster.objects[SANDBOX]["spec"]
    (sandbox,) = [
        one
        for one in spec["template"]["spec"]["containers"]
        if one["name"] == "sandbox"
    ]
    return spec["replicas"], sandbox["resources"]["limits"]


def test_tells_what_each_sandbox_uses(cluster: FakeCluster, url: str) -> None:
    def used(name: str, memory: str) -> dict[str, Any]:
        return {"name": name, "usage": {"cpu": "1m", "memory": memory}}

    cluster.objects[f"{METRICS}/sandbox-0"] = {
        "containers": [used("sandbox", "1258292Ki"), used("docker", "50Mi")]
    }
    # Just started, so nothing was measured yet, and with an older size
    cluster.objects[f"{PODS}/sandbox-1"] = pod(memory="6Gi", ready="False")

    status, answer = ask(url, "GET", "/sandboxes")

    assert status == 200
    assert answer == {
        "settings": {"number": 2, "memoryGb": 4, "cpus": 4},
        "nodeMemoryGb": 15.6,
        "otherMemoryGb": 3.5,
        "sandboxes": [
            {
                "name": "sandbox-0",
                "isReady": True,
                "isUpToDate": True,
                "memoryGb": 4,
                "memoryUsedMb": 1229,
                "dockerMemoryUsedMb": 50,
            },
            {
                "name": "sandbox-1",
                "isReady": False,
                "isUpToDate": False,
                "memoryGb": 6,
                "memoryUsedMb": None,
                "dockerMemoryUsedMb": None,
            },
        ],
    }


def test_a_pod_that_is_stopping_or_gone_isnt_ready(
    cluster: FakeCluster, url: str
) -> None:
    cluster.objects[f"{PODS}/sandbox-0"]["metadata"] = {"deletionTimestamp": "now"}
    del cluster.objects[f"{PODS}/sandbox-1"]

    _, answer = ask(url, "GET", "/sandboxes")

    assert [one["isReady"] for one in answer["sandboxes"]] == [False, False]


def test_saves_a_change_before_it_applies_it(cluster: FakeCluster, url: str) -> None:
    status, answer = ask(url, "PUT", "/settings", GOOD)

    assert (status, answer) == (200, {"settings": GOOD})
    assert [path for _, path, _ in cluster.changes] == [SETTINGS, SANDBOX]
    saved = {"number": "3", "memoryGb": "6", "cpus": "2"}
    assert cluster.objects[SETTINGS]["data"] == saved
    assert size_of(cluster) == (3, {"memory": "6Gi", "cpu": "2"})


@pytest.mark.parametrize(
    "change",
    [
        {"number": 1, "memoryGb": 2, "cpus": 1},
        {"number": 5, "memoryGb": 8, "cpus": 6},
    ],
)
def test_allows_the_limits(
    cluster: FakeCluster, url: str, change: dict[str, int]
) -> None:
    assert ask(url, "PUT", "/settings", change)[0] == 200


@pytest.mark.parametrize(
    "body",
    [
        *(GOOD | {"number": one} for one in (0, 6, "3", 2.5, 3.0, True, None)),
        *(GOOD | {"memoryGb": one} for one in (1, 9, "4Gi", -4)),
        *(GOOD | {"cpus": one} for one in (0, 7, 1.5)),
        {"number": 3},
        GOOD | {"image": "other"},
        [3, 6, 2],
        b"not JSON",
        b"[" * 100_000,
        b"",
    ],
    ids=lambda body: str(body)[:60],
)
def test_changes_nothing_for_anything_else(
    cluster: FakeCluster, url: str, body: Any
) -> None:
    status, answer = ask(url, "PUT", "/settings", body)

    assert status == 400
    assert answer["error"]
    assert cluster.changes == []


def test_two_changes_at_once_end_as_one_of_them(cluster: FakeCluster, url: str) -> None:
    changes = [GOOD, {"number": 1, "memoryGb": 2, "cpus": 1}] * 4

    with ThreadPoolExecutor() as pool:
        done = list(pool.map(lambda one: ask(url, "PUT", "/settings", one)[0], changes))

    assert done == [200] * len(changes)
    data = cluster.objects[SETTINGS]["data"]
    size = {"memory": f"{data['memoryGb']}Gi", "cpu": data["cpus"]}
    assert size_of(cluster) == (int(data["number"]), size)


def test_restarts_only_that_sandbox(cluster: FakeCluster, url: str) -> None:
    status, answer = ask(url, "POST", "/sandboxes/sandbox-1/restart")

    assert (status, answer) == (200, {"restarted": "sandbox-1"})
    assert [change[:2] for change in cluster.changes] == [
        ("DELETE", f"{PODS}/sandbox-1")
    ]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("sandbox-2", 400),  # There are two
        ("roam-0", 400),
        ("sandbox-00", 400),
        ("sandbox-0%2F..%2Froam-0", 400),
        ("../roam-0", 404),
    ],
)
def test_restarts_nothing_else(
    cluster: FakeCluster, url: str, name: str, expected: int
) -> None:
    status, _ = ask(url, "POST", f"/sandboxes/{name}/restart")

    assert status == expected
    assert cluster.changes == []


@pytest.mark.parametrize("answer", [403, 409, 500])
@pytest.mark.parametrize(
    ("refused", "request_"),
    [
        (("GET", SETTINGS), ("GET", "/sandboxes", None)),
        (("GET", f"{PODS}/sandbox-1"), ("GET", "/sandboxes", None)),
        (("PATCH", SETTINGS), ("PUT", "/settings", GOOD)),
        (("PATCH", SANDBOX), ("PUT", "/settings", GOOD)),
        (("DELETE", f"{PODS}/sandbox-0"), ("POST", "/sandboxes/sandbox-0/restart", {})),
    ],
)
def test_a_refusal_is_never_success(
    cluster: FakeCluster,
    url: str,
    answer: int,
    refused: tuple[str, str],
    request_: tuple[str, str, Any],
) -> None:
    cluster.refuses = {refused: answer}

    status, said = ask(url, *request_)

    assert status == 502
    assert said["error"]
    assert "private" not in said["error"]


def test_no_answer_is_never_success(cluster: FakeCluster, url: str) -> None:
    cluster.close()

    assert ask(url, "GET", "/sandboxes")[0] == 502
    assert ask(url, "PUT", "/settings", GOOD)[0] == 502


@pytest.mark.parametrize("data", [None, {"number": "9"}, {"number": "two"}])
def test_wont_guess_settings_it_cant_read(
    cluster: FakeCluster, url: str, data: dict[str, str] | None
) -> None:
    """Otherwise a mistake there could remove sandboxes."""
    cluster.objects[SETTINGS] = {"data": data}

    assert ask(url, "GET", "/sandboxes")[0] == 502
    assert ask(url, "POST", "/sandboxes/sandbox-0/restart")[0] == 502


def test_finishes_a_change_that_stopped_halfway(
    cluster: FakeCluster, url: str, manager: Manager
) -> None:
    cluster.refuses = {("PATCH", SANDBOX): 500}
    assert ask(url, "PUT", "/settings", GOOD)[0] == 502
    stop = threading.Event()
    passes = threading.Thread(target=keep_applying, args=(manager, stop, 0.01))

    passes.start()  # It fails at first, and goes on
    while size_of(cluster)[0] != 3:
        cluster.refuses = {}
        stop.wait(0.01)
    stop.wait(0.1)
    stop.set()
    passes.join()

    assert size_of(cluster) == (3, {"memory": "6Gi", "cpu": "2"})
    # And only once
    assert [path for _, path, _ in cluster.changes] == [SETTINGS, SANDBOX]
