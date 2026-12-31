"""What gets published, in what order, with stand-ins for Git and GitHub."""

from dataclasses import dataclass, field, replace

import pytest

from sandbox_github.domain.models import (
    MediaRequest,
    PublishRequest,
    PullRequest,
    Refused,
)
from sandbox_github.domain.publisher import Publisher

FULL_NAME = "someone/hexrepo"
BRANCH = "friends/x"
BUNDLE = "work.bundle"
DRAFT = PullRequest(
    number=7,
    node_id="PR_made_up",
    url=f"https://github.com/{FULL_NAME}/pull/7",
    is_draft=True,
)
READY = replace(DRAFT, is_draft=False)
REQUEST = PublishRequest(
    branch=BRANCH, title="Fix the login", body="It works.", requested_by="@Sam"
)
TEXT = "It works.\n\nRequested by Sam"


@dataclass(frozen=True)
class StandIns:
    """All three of Publisher's parts, recording every call in order."""

    found: PullRequest | None = None
    failures: dict[str, Exception] = field(default_factory=dict)
    calls: list[tuple[object, ...]] = field(default_factory=list)

    def _record(self, *call: object) -> None:
        self.calls.append(call)
        if failure := self.failures.get(str(call[0])):
            raise failure

    def publish(self, branch: str, bundle: str) -> str:
        self._record("publish", branch, bundle)
        return "a" * 40

    def find_open(self, branch: str) -> PullRequest | None:
        self._record("find_open", branch)
        return self.found

    def create(self, branch: str, title: str, body: str, is_draft: bool) -> PullRequest:
        self._record("create", branch, title, body, is_draft)
        return replace(DRAFT, is_draft=is_draft)

    def update(self, pull: PullRequest, title: str, body: str) -> None:
        self._record("update", pull, title, body)

    def mark_ready(self, pull: PullRequest) -> None:
        self._record("mark_ready", pull)

    def add(self, path: str, content: bytes) -> str:
        self._record("add", path, content)
        return "b" * 40

    def done(self) -> list[object]:
        return [call[0] for call in self.calls]

    def publisher(self) -> Publisher:
        return Publisher(self, self, self, FULL_NAME)


def test_opens_a_draft_for_a_new_branch() -> None:
    stand_ins = StandIns()

    url = stand_ins.publisher().publish(REQUEST, BUNDLE)

    assert url == DRAFT.url
    assert stand_ins.calls == [
        ("publish", BRANCH, BUNDLE),
        ("find_open", BRANCH),
        ("create", BRANCH, "Fix the login", TEXT, True),
    ]


def test_opens_a_ready_one_when_asked() -> None:
    stand_ins = StandIns()

    stand_ins.publisher().publish(replace(REQUEST, is_ready=True), BUNDLE)

    assert stand_ins.calls[-1] == ("create", BRANCH, "Fix the login", TEXT, False)
    assert "mark_ready" not in stand_ins.done()


def test_updates_the_open_pull_request_the_second_time() -> None:
    stand_ins = StandIns(found=DRAFT)

    url = stand_ins.publisher().publish(REQUEST, BUNDLE)

    assert url == DRAFT.url
    assert stand_ins.done() == ["publish", "find_open", "update"]
    assert stand_ins.calls[-1] == ("update", DRAFT, "Fix the login", TEXT)


def test_changes_only_the_text_without_commits() -> None:
    stand_ins = StandIns(found=DRAFT)

    stand_ins.publisher().publish(REQUEST, None)

    assert stand_ins.done() == ["find_open", "update"]


def test_needs_commits_for_a_new_pull_request() -> None:
    stand_ins = StandIns()

    with pytest.raises(Refused, match="no commits"):
        stand_ins.publisher().publish(REQUEST, None)

    assert stand_ins.done() == ["find_open"]


@pytest.mark.parametrize(
    ("found", "expected"),
    [
        (DRAFT, ["find_open", "update", "mark_ready"]),
        (READY, ["find_open", "update"]),
    ],
)
def test_marks_a_draft_ready_once(found: PullRequest, expected: list[str]) -> None:
    stand_ins = StandIns(found=found)

    stand_ins.publisher().publish(replace(REQUEST, is_ready=True), None)

    assert stand_ins.done() == expected


def test_never_makes_a_ready_one_a_draft_again() -> None:
    stand_ins = StandIns(found=READY)

    stand_ins.publisher().publish(REQUEST, None)

    assert stand_ins.done() == ["find_open", "update"]


@pytest.mark.parametrize("branch", ["main", "pr-media", "friends/../main"])
def test_checks_before_anything_reaches_github(branch: str) -> None:
    stand_ins = StandIns()
    publisher = stand_ins.publisher()

    with pytest.raises(Refused):
        publisher.publish(replace(REQUEST, branch=branch), BUNDLE)
    with pytest.raises(Refused):
        publisher.add_media(MediaRequest(branch, "a.png"), b"picture")

    assert stand_ins.calls == []


def test_a_name_never_notifies_anybody() -> None:
    stand_ins = StandIns()

    stand_ins.publisher().publish(replace(REQUEST, requested_by="@ @Sam"), BUNDLE)

    assert stand_ins.calls[-1] == ("create", BRANCH, "Fix the login", TEXT, True)


def test_a_refused_push_touches_no_pull_request() -> None:
    stand_ins = StandIns(failures={"publish": Refused("GitHub refused the push.")})

    with pytest.raises(Refused, match="^GitHub refused the push.$"):
        stand_ins.publisher().publish(REQUEST, BUNDLE)

    assert stand_ins.done() == ["publish"]


@pytest.mark.parametrize(
    ("step", "found", "is_ready"),
    [
        ("find_open", None, False),
        ("create", None, False),
        ("update", DRAFT, False),
        ("mark_ready", DRAFT, True),
    ],
)
def test_says_the_commits_arrived_when_the_pull_request_fails(
    step: str, found: PullRequest | None, is_ready: bool
) -> None:
    stand_ins = StandIns(found=found, failures={step: Refused("GitHub said no.")})

    with pytest.raises(Refused) as refused:
        stand_ins.publisher().publish(replace(REQUEST, is_ready=is_ready), BUNDLE)

    assert str(refused.value) == (
        "Your commits are published, but the pull request isn't finished. "
        "GitHub said no."
    )


def test_hides_an_unexpected_failure_after_the_push(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stand_ins = StandIns(failures={"create": RuntimeError("made-up-secret")})

    with pytest.raises(Refused) as refused:
        stand_ins.publisher().publish(REQUEST, BUNDLE)

    assert str(refused.value) == (
        "Your commits are published, but the pull request isn't finished. "
        "Try again, which is safe, and tell the owner if it keeps happening."
    )
    assert "made-up-secret" not in str(refused.value) + caplog.text
    assert "RuntimeError" in caplog.text


def test_does_not_claim_commits_arrived_when_only_the_text_fails() -> None:
    failures: dict[str, Exception] = {"update": Refused("GitHub said no.")}
    stand_ins = StandIns(found=DRAFT, failures=failures)

    with pytest.raises(Refused, match="^GitHub said no.$"):
        stand_ins.publisher().publish(REQUEST, None)


def test_media_goes_in_the_branchs_folder() -> None:
    stand_ins = StandIns()

    markdown = stand_ins.publisher().add_media(
        MediaRequest(BRANCH, "a.png"), b"picture"
    )

    assert stand_ins.calls == [("add", "friends/x/a.png", b"picture")]
    assert markdown == (
        f"![a](https://github.com/{FULL_NAME}/blob/{'b' * 40}/friends/x/a.png?raw=true)"
    )
