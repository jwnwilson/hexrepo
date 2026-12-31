"""The calls to GitHub's API, answered by a stand-in. Nothing reaches a network."""

import base64
import json
from collections.abc import Iterator

import httpx
import pytest

from sandbox_github.adaptor.github import GitHub
from sandbox_github.domain.models import PullRequest, Refused

TOKEN = "made-up-token"
FULL_NAME = "someone/hexrepo"
REPOSITORY = f"/repos/{FULL_NAME}"
BRANCH = "friends/login-fix"
GITHUBS_WORDS = "words-only-github-says"
PULL = PullRequest(
    number=7,
    node_id="PR_made_up",
    url=f"https://github.com/{FULL_NAME}/pull/7",
    is_draft=True,
)
ANSWERED_PULL = {
    "number": 7,
    "node_id": "PR_made_up",
    "html_url": PULL.url,
    "draft": True,
    "head": {"ref": BRANCH, "repo": {"full_name": FULL_NAME}},
    "base": {"ref": "main"},
}
OTHERS: dict[str, dict[str, object]] = {
    "wrong branch": {"head": {"ref": "release", "repo": {"full_name": FULL_NAME}}},
    "fork": {"head": {"ref": BRANCH, "repo": {"full_name": "other/hexrepo"}}},
    "deleted fork": {"head": {"ref": BRANCH, "repo": None}},
    "wrong base": {"base": {"ref": "release"}},
    "other case": {"head": {"ref": BRANCH.upper(), "repo": {"full_name": FULL_NAME}}},
}
ADDED = {"commit": {"sha": "c" * 40}}


class Api:
    """Gives the next answer to each request, and keeps the requests."""

    def __init__(self, *answers: httpx.Response | Exception) -> None:
        self.answers: Iterator[httpx.Response | Exception] = iter(answers)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = next(self.answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def github(self) -> GitHub:
        client = httpx.Client(transport=httpx.MockTransport(self))
        return GitHub(client, FULL_NAME, lambda: TOKEN)

    def sent(self, number: int = 0) -> tuple[str, str, object]:
        request = self.requests[number]
        body = json.loads(request.content) if request.content else None
        return request.method, request.url.path, body


def answer(status: int = 200, body: object = None) -> httpx.Response:
    return httpx.Response(status, json=body)


def test_finds_only_our_own_open_pull_request_to_main() -> None:
    api = Api(answer(body=[ANSWERED_PULL]))

    assert api.github().find_open(BRANCH) == PULL

    request = api.requests[0]
    assert (request.method, request.url.path) == ("GET", f"{REPOSITORY}/pulls")
    assert request.url.host == "api.github.com"
    assert dict(request.url.params) == {
        "head": f"someone:{BRANCH}",
        "base": "main",
        "state": "open",
    }
    assert request.headers["authorization"] == f"Bearer {TOKEN}"


def test_finds_none() -> None:
    assert Api(answer(body=[])).github().find_open(BRANCH) is None


@pytest.mark.parametrize("other", OTHERS.values(), ids=OTHERS)
def test_never_takes_another_pull_request_for_ours(other: dict[str, object]) -> None:
    api = Api(answer(body=[ANSWERED_PULL | {"number": 99} | other]))

    # Not "none", which would try to open a second one
    with pytest.raises(Refused, match="look for the pull request"):
        api.github().find_open(BRANCH)


def test_picks_ours_out_of_the_answer() -> None:
    other = ANSWERED_PULL | {"number": 99} | OTHERS["wrong branch"]

    assert Api(answer(body=[other, ANSWERED_PULL])).github().find_open(BRANCH) == PULL


def test_the_case_of_the_repositorys_name_does_not_matter() -> None:
    """GitHub ignores it, and answers with its own."""
    home = {"head": {"ref": BRANCH, "repo": {"full_name": "SomeOne/HexRepo"}}}

    assert Api(answer(body=[ANSWERED_PULL | home])).github().find_open(BRANCH) == PULL


def test_creates_a_pull_request_to_main() -> None:
    api = Api(answer(201, ANSWERED_PULL))

    assert api.github().create(BRANCH, "Title", "Text", is_draft=True) == PULL

    body = {
        "head": BRANCH,
        "base": "main",
        "title": "Title",
        "body": "Text",
        "draft": True,
    }
    assert api.sent() == ("POST", f"{REPOSITORY}/pulls", body)


def test_refuses_to_open_one_from_another_branch() -> None:
    api = Api()

    with pytest.raises(Refused):
        api.github().create("release", "Title", "Text", is_draft=True)

    assert api.requests == []


def test_updates_only_the_title_and_text() -> None:
    api = Api(answer(body=ANSWERED_PULL))

    api.github().update(PULL, "Title", "Text")

    body = {"title": "Title", "body": "Text"}
    assert api.sent() == ("PATCH", f"{REPOSITORY}/pulls/7", body)


def test_marks_ready_through_graphql() -> None:
    marked = {"markPullRequestReadyForReview": {"clientMutationId": None}}
    api = Api(answer(body={"data": marked}))

    api.github().mark_ready(PULL)

    request = api.requests[0]
    assert (request.method, str(request.url)) == (
        "POST",
        "https://api.github.com/graphql",
    )
    sent = json.loads(request.content)
    assert "markPullRequestReadyForReview" in sent["query"]
    assert sent["variables"] == {"id": "PR_made_up"}


@pytest.mark.parametrize(
    "body",
    [
        {"data": {"markPullRequestReadyForReview": None}, "errors": [GITHUBS_WORDS]},
        {"errors": [{"message": GITHUBS_WORDS}]},
        {"data": {"markPullRequestReadyForReview": None}},
        {"message": GITHUBS_WORDS},
    ],
)
def test_a_graphql_error_with_status_200_is_a_failure(
    body: object, caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(Refused, match="mark the pull request ready") as refused:
        Api(answer(body=body)).github().mark_ready(PULL)

    assert GITHUBS_WORDS not in str(refused.value) + caplog.text
    assert str(refused.value).endswith("Tell the owner.")
    assert "mark the pull request ready" in caplog.text


def test_adds_an_image_to_pr_media() -> None:
    api = Api(answer(404), answer(201, ADDED))

    commit = api.github().add("friends/x/a.png", b"picture")

    assert commit == "c" * 40
    path = f"{REPOSITORY}/contents/friends/x/a.png"
    assert api.requests[0].url.params["ref"] == "pr-media"
    assert api.sent(0) == ("GET", path, None)
    body = {
        "message": "chore: add images for friends/x",
        "content": base64.b64encode(b"picture").decode(),
        "branch": "pr-media",
    }
    assert api.sent(1) == ("PUT", path, body)


def test_replaces_an_image_that_exists() -> None:
    api = Api(answer(body={"type": "file", "sha": "old"}), answer(body=ADDED))

    api.github().add("friends/x/a.png", b"picture")

    # The only type that gives the sha of a file over 1 MB
    assert api.requests[0].headers["accept"] == "application/vnd.github.object+json"
    _, _, body = api.sent(1)
    assert isinstance(body, dict)
    assert (body["sha"], body["branch"]) == ("old", "pr-media")


def test_keeps_the_slashes_and_quotes_the_rest_of_a_path() -> None:
    api = Api(answer(404), answer(201, ADDED))

    api.github().add("friends/x/a b?#.png", b"picture")

    assert api.requests[1].url.raw_path.decode() == (
        f"{REPOSITORY}/contents/friends/x/a%20b%3F%23.png"
    )


def test_tries_again_when_another_image_got_there_first() -> None:
    api = Api(
        answer(404),
        answer(409),
        answer(body={"sha": "newer"}),
        answer(409),
        answer(body={"sha": "newest"}),
        answer(201, ADDED),
    )

    assert api.github().add("friends/x/a.png", b"picture") == "c" * 40

    puts = [n for n, r in enumerate(api.requests) if r.method == "PUT"]
    shas = [json.loads(api.requests[n].content).get("sha") for n in puts]
    assert shas == [None, "newer", "newest"]


def test_gives_up_after_the_third_conflict(caplog: pytest.LogCaptureFixture) -> None:
    api = Api(*[answer(404), answer(409, GITHUBS_WORDS)] * 3)

    with pytest.raises(Refused, match="Try again"):
        api.github().add("friends/x/a.png", b"picture")

    assert [r.method for r in api.requests] == ["GET", "PUT"] * 3
    assert "409" in caplog.text and GITHUBS_WORDS not in caplog.text


FAILURES = [
    answer(401, {"message": f"{GITHUBS_WORDS} {TOKEN}"}),
    answer(403, {"message": GITHUBS_WORDS}),
    answer(422, {"message": GITHUBS_WORDS}),
    answer(500, {"message": GITHUBS_WORDS}),
    httpx.ReadTimeout(f"{GITHUBS_WORDS} {TOKEN}"),
]
CALLS = {
    "look for the pull request": lambda github: github.find_open(BRANCH),
    "open the pull request": lambda github: github.create(BRANCH, "T", "B", True),
    "update the pull request": lambda github: github.update(PULL, "T", "B"),
    "mark the pull request ready": lambda github: github.mark_ready(PULL),
    "add the image": lambda github: github.add("friends/x/a.png", b"picture"),
}


@pytest.mark.parametrize("what", CALLS)
@pytest.mark.parametrize(
    "failure", FAILURES, ids=["401", "403", "422", "500", "timeout"]
)
def test_an_error_says_what_failed_without_githubs_words_or_the_token(
    what: str,
    failure: httpx.Response | Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with pytest.raises(Refused) as refused:
        CALLS[what](Api(failure).github())

    said = str(refused.value)
    assert what in said
    if isinstance(failure, httpx.Response):
        assert str(failure.status_code) in said
        assert str(failure.status_code) in caplog.text
    assert what in caplog.text
    for text in (said, caplog.text):
        assert GITHUBS_WORDS not in text and TOKEN not in text
    assert refused.value.__suppress_context__ or refused.value.__context__ is None


def test_logs_githubs_number_for_a_failed_request(
    caplog: pytest.LogCaptureFixture,
) -> None:
    headers = {"x-github-request-id": "ABCD:1234", "x-other": GITHUBS_WORDS}

    with pytest.raises(Refused):
        Api(httpx.Response(422, headers=headers)).github().update(PULL, "T", "B")

    assert "422" in caplog.text and "ABCD:1234" in caplog.text
    assert GITHUBS_WORDS not in caplog.text


@pytest.mark.parametrize(
    ("status", "can_help"),
    [
        *((status, True) for status in (401, 403, 409, 429, 500, 503)),
        *((status, False) for status in (301, 400, 404, 410, 422)),
        (None, True),
    ],
)
def test_only_says_to_try_again_when_that_can_help(
    status: int | None, can_help: bool
) -> None:
    failure = answer(status) if status else httpx.ConnectError("no answer")

    with pytest.raises(Refused) as refused:
        Api(failure).github().update(PULL, "T", "B")

    said = str(refused.value)
    assert ("Try again" in said) == can_help
    assert said.endswith("Tell the owner.") != can_help


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text=GITHUBS_WORDS),
        answer(body={"message": GITHUBS_WORDS}),
        answer(body=[{}]),
    ],
)
def test_an_answer_that_makes_no_sense_is_a_failure(
    response: httpx.Response, caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(Refused, match="look for the pull request") as refused:
        Api(response).github().find_open(BRANCH)

    assert GITHUBS_WORDS not in str(refused.value) + caplog.text
    assert str(refused.value).endswith("Tell the owner.")


def test_a_redirect_is_not_an_answer() -> None:
    api = Api(httpx.Response(301, headers={"location": "https://example.invalid"}))

    with pytest.raises(Refused, match="301"):
        api.github().update(PULL, "T", "B")


def test_does_not_follow_a_redirect_even_if_the_client_would() -> None:
    api = Api(
        httpx.Response(307, headers={"location": "https://example.invalid/elsewhere"}),
        answer(body=ANSWERED_PULL),
    )
    client = httpx.Client(transport=httpx.MockTransport(api), follow_redirects=True)

    with pytest.raises(Refused, match="307"):
        GitHub(client, FULL_NAME, lambda: TOKEN).update(PULL, "T", "B")

    assert [request.url.host for request in api.requests] == ["api.github.com"]


@pytest.mark.parametrize("value", [None, "", 5])
@pytest.mark.parametrize("key", ["node_id", "html_url"])
def test_a_pull_request_needs_its_id_and_address(key: str, value: object) -> None:
    api = Api(answer(201, ANSWERED_PULL | {key: value}))

    with pytest.raises(Refused, match="made no sense"):
        api.github().create(BRANCH, "T", "B", is_draft=True)


@pytest.mark.parametrize("value", [None, "", 5])
def test_an_image_needs_its_commit(value: object) -> None:
    api = Api(answer(404), answer(201, {"commit": {"sha": value}}))

    with pytest.raises(Refused, match="made no sense"):
        api.github().add("friends/x/a.png", b"picture")


@pytest.mark.parametrize("value", [None, "", 5])
def test_replacing_an_image_needs_its_sha(value: object) -> None:
    api = Api(answer(body={"sha": value}))

    with pytest.raises(Refused, match="made no sense"):
        api.github().add("friends/x/a.png", b"picture")

    assert [request.method for request in api.requests] == ["GET"]


def test_can_only_do_these_things() -> None:
    public = {name for name in vars(GitHub) if not name.startswith("_")}

    assert public == {"find_open", "create", "update", "mark_ready", "add"}
    assert TOKEN not in repr(Api().github())
