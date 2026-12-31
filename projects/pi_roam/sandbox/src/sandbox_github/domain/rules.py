"""What an agent may publish. It isn't trusted, so anything else is refused."""

import re
from dataclasses import replace

from sandbox_github.domain.models import MediaRequest, PublishRequest, Refused

FRIENDS = "friends/"
FRIENDS_BRANCH = re.compile(r"friends/[A-Za-z0-9_][A-Za-z0-9._-]{0,79}")
NOTION_BRANCH = re.compile(r"agent/notion-[0-9a-f]{32}")
MEDIA_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}\.(png|jpg|jpeg|gif|webp)")
LEADING_AT = re.compile(r"^[@\s]+")
MAX_TITLE = 200
MAX_BODY = 60_000  # GitHub cuts at 65536, and the name is added after it
MAX_NAME = 100


def check_branch(branch: str) -> str:
    # The last three are names Git itself refuses
    is_friends = FRIENDS_BRANCH.fullmatch(branch) and not (
        ".." in branch or branch.endswith((".", ".lock"))
    )
    if not is_friends and not NOTION_BRANCH.fullmatch(branch):
        raise Refused(
            "Only these branches can be published: friends/<name> "
            "(letters, digits, '.', '_' and '-', at most 80) "
            "and agent/notion-<32 hex digits>."
        )
    return branch


def _check_title(title: str) -> str:
    title = title.strip()
    if len(title.splitlines()) != 1 or len(title) > MAX_TITLE:
        raise Refused(f"The title must be one line of 1 to {MAX_TITLE} characters.")
    return title


def _check_name(requested_by: str) -> str:
    """Without the @, so that the name doesn't notify anybody."""
    name = LEADING_AT.sub("", requested_by).rstrip()
    if len(name.splitlines()) > 1 or len(name) > MAX_NAME:
        raise Refused(f"Give the name on one line, at most {MAX_NAME} characters.")
    return name


def _check_encodable(*texts: str) -> None:
    """JSON can carry half of a character, which can't be sent on to GitHub."""
    try:
        for text in texts:
            text.encode()
    except UnicodeEncodeError:
        raise Refused(
            "The title, description or name holds a broken character that can't "
            "be sent. Write it again."
        ) from None


def check_publish(request: PublishRequest) -> PublishRequest:
    """The request, tidied."""
    _check_encodable(request.title, request.body, request.requested_by)
    branch = check_branch(request.branch)
    title = _check_title(request.title)
    name = _check_name(request.requested_by)
    if branch.startswith(FRIENDS) and not name:
        raise Refused("Say who asked for this work, with --for <person>.")
    if len(request.body) > MAX_BODY:
        raise Refused(f"The description is over {MAX_BODY} characters. Shorten it.")
    return replace(request, title=title, requested_by=name)


def check_media(request: MediaRequest) -> MediaRequest:
    check_branch(request.branch)
    if not MEDIA_NAME.fullmatch(request.name):
        raise Refused(
            "Only pictures can be added: a plain file name of letters, digits, "
            "'.', '_' and '-', ending in .png, .jpg, .jpeg, .gif or .webp."
        )
    return request


def description(request: PublishRequest) -> str:
    """The pull request's text, for a request that check_publish returned."""
    if not request.requested_by:
        return request.body.rstrip()
    footer = f"Requested by {request.requested_by}"
    return f"{request.body.rstrip()}\n\n{footer}".lstrip()
