"""Which pull request a task is about."""

from dataclasses import replace

import pytest
from helper_world import LINK, OTHER, PULL, World

from harness_helper.domain.models import PullRequest
from harness_helper.domain.pulls import clean_link, find_pull

CLOSED = replace(PULL, is_open=False)
MERGED = replace(OTHER, is_open=False, is_merged=True)


@pytest.mark.parametrize(
    "link",
    [
        LINK,
        f" {LINK}/ ",
        f"{LINK}/files#diff-1",
        f"{LINK}?w=1",
        LINK.replace("https://github", "https://www.github"),
    ],
)
def test_reads_a_link_however_it_was_copied(link: str) -> None:
    assert clean_link(link) == LINK


@pytest.mark.parametrize(
    "link",
    [
        "",
        "85",
        "https://github.com/me/hexrepo",
        "https://github.com/me/hexrepo/issues/9",
        "https://github.com/me/hexrepo/pull/new",
        "https://github.com/me/hexrepo/pull/9x",
        "https://github.com.example.com/me/hexrepo/pull/9",
        "https://example.com/https://github.com/me/hexrepo/pull/9",
        "http://github.com/me/hexrepo/pull/9",
        "javascript:alert(1)//github.com/me/hexrepo/pull/9",
        f"{LINK}\nhttps://example.com",
    ],
)
def test_anything_else_is_not_a_pull_request(link: str) -> None:
    assert clean_link(link) is None


@pytest.mark.parametrize(
    ("own", "other", "link", "expected"),
    [
        (PULL, OTHER, None, PULL),
        (PULL, OTHER, OTHER.url, OTHER),
        (None, OTHER, OTHER.url.replace("me/hexrepo", "Me/HexRepo"), OTHER),
        (None, OTHER, OTHER.url.replace("me/hexrepo", "me/other"), None),
        (PULL, None, OTHER.url, PULL),
        # A task that was started again after its link was merged
        (PULL, MERGED, OTHER.url, PULL),
        # Closed by hand, so the link tells more than an abandoned attempt
        (CLOSED, MERGED, OTHER.url, MERGED),
        (None, MERGED, OTHER.url, MERGED),
        (CLOSED, None, OTHER.url, CLOSED),
    ],
)
def test_the_link_wins_while_it_can_be_used(
    own: PullRequest | None,
    other: PullRequest | None,
    link: str | None,
    expected: PullRequest | None,
) -> None:
    world = World(pull=own, other=other)

    assert find_pull(world, "p1", link) == expected
