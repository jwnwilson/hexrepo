"""What a sandbox's agent may ask to have published."""

from dataclasses import replace

import pytest

from sandbox_github.domain.models import MediaRequest, PublishRequest, Refused
from sandbox_github.domain.rules import check_media, check_publish, description

NOTION_BRANCH = "agent/notion-" + "a1" * 16
REQUEST = PublishRequest(
    branch="friends/login-fix", title="Fix login", body="Text", requested_by="Sam"
)


@pytest.mark.parametrize(
    "branch",
    [
        "main",
        "feat/x",
        "friends/",
        "friends/a/b",
        "friends/a..b",
        "friends/a.lock",
        "friends/a.",
        "friends/-a",
        "friends/.a",
        "friends/a b",
        "friends/a\n",
        "friends/a:main",
        "+friends/a",
        "refs/tags/friends/a",
        "agent/notion-123",
        "agent/notion-" + "A1" * 16,
        NOTION_BRANCH + "a",
        "agent/other",
        "friends/" + "a" * 81,
    ],
)
def test_refuses_other_branches(branch: str) -> None:
    with pytest.raises(Refused) as refused:
        check_publish(replace(REQUEST, branch=branch))

    assert "friends/<name>" in str(refused.value)
    assert "agent/notion-<32 hex" in str(refused.value)


@pytest.mark.parametrize(
    "branch", ["friends/login-fix", "friends/" + "a" * 80, NOTION_BRANCH]
)
def test_accepts_work_branches(branch: str) -> None:
    assert check_publish(replace(REQUEST, branch=branch)).branch == branch


@pytest.mark.parametrize("requested_by", ["", "  ", "@", "@\n"])
def test_friends_work_names_who_asked(requested_by: str) -> None:
    with pytest.raises(Refused, match="who asked"):
        check_publish(replace(REQUEST, requested_by=requested_by))


def test_a_notion_task_needs_no_name() -> None:
    request = PublishRequest(branch=NOTION_BRANCH, title="Task", body="Text\n")

    assert description(request) == "Text"


@pytest.mark.parametrize("requested_by", ["Sam\nCloses #1", "a" * 101])
def test_refuses_a_name_that_is_more_than_a_name(requested_by: str) -> None:
    with pytest.raises(Refused, match="name"):
        check_publish(replace(REQUEST, requested_by=requested_by))


def test_description_ends_with_who_asked() -> None:
    request = replace(REQUEST, body="Text\n", requested_by="@Sam\n")

    assert description(request) == "Text\n\nRequested by Sam"


def test_an_empty_body_still_names_who_asked() -> None:
    assert description(replace(REQUEST, body="")) == "Requested by Sam"


def test_the_checked_request_is_tidied_and_the_original_kept() -> None:
    request = replace(REQUEST, title=" Fix login\n", requested_by="@Sam")

    checked = check_publish(request)

    assert (checked.title, checked.requested_by) == ("Fix login", "Sam")
    assert request.requested_by == "@Sam"


@pytest.mark.parametrize("title", ["", "  ", "one\ntwo", "one\u2028two", "a" * 201])
def test_refuses_a_title_that_is_empty_or_has_lines(title: str) -> None:
    with pytest.raises(Refused, match="title"):
        check_publish(replace(REQUEST, title=title))


def test_refuses_a_body_github_would_cut() -> None:
    check_publish(replace(REQUEST, body="a" * 60_000))

    with pytest.raises(Refused, match="60000"):
        check_publish(replace(REQUEST, body="a" * 60_001))


# Half of a character, which JSON can carry and UTF-8 can't
BROKEN = "a \ud800 b"


@pytest.mark.parametrize(
    "request_",
    [
        replace(REQUEST, title=BROKEN),
        replace(REQUEST, body=BROKEN),
        replace(REQUEST, requested_by=BROKEN),
    ],
    ids=["title", "body", "requested_by"],
)
def test_refuses_text_that_cannot_be_sent(request_: PublishRequest) -> None:
    with pytest.raises(Refused, match="can't be sent"):
        check_publish(request_)


def test_description_checks_the_request() -> None:
    with pytest.raises(Refused):
        description(replace(REQUEST, branch="main"))


@pytest.mark.parametrize(
    "name", ["a.png", "a.jpg", "a.jpeg", "a.gif", "shot-1_b.final.webp"]
)
def test_accepts_pictures(name: str) -> None:
    request = MediaRequest(branch=REQUEST.branch, name=name)

    assert check_media(request) == request


@pytest.mark.parametrize(
    "name",
    [
        "../x.png",
        "a/b.png",
        "x.svg",
        "x.html",
        ".png",
        "x",
        "x.png\n",
        "x.png.html",
        "a b.png",
        "a" * 101 + ".png",
    ],
)
def test_refuses_other_media(name: str) -> None:
    with pytest.raises(Refused, match="png"):
        check_media(MediaRequest(branch=REQUEST.branch, name=name))


def test_media_goes_with_a_work_branch() -> None:
    with pytest.raises(Refused, match="friends/<name>"):
        check_media(MediaRequest(branch="main", name="x.png"))
