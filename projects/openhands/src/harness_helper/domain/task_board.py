"""What a task board shows and may change, for every tool.

Its page only draws the answers, so columns, labels and hints are all here.
"""

import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from harness_helper.domain.approval_desk import NotApproved
from harness_helper.domain.errors import (
    BadRequest,
    PageGone,
    ServiceError,
    StateError,
    ViewGone,
)
from harness_helper.domain.interfaces import DefaultProject, Desk, Pages, Progress
from harness_helper.domain.models import (
    MAX_TEXT,
    OWNER,
    SOMEONE,
    WAITING,
    Attribute,
    Message,
    Offer,
    Page,
    PullOffer,
    Status,
)
from harness_helper.domain.projects import MAX_PROJECT, Projects, tidy
from harness_helper.domain.prompts import NO_CLOSED_STATUS
from harness_helper.domain.pulls import clean_link
from harness_helper.domain.rules import MAX_TASKS_PER_DAY, may_start
from harness_helper.domain.view import view_id_in

MAX_TITLE = 200
MAX_PAGE_TEXT = 50_000
MAX_VERSION = 100
MAX_LINK = 2_000
MAY_SET = (Status.BACKLOG, Status.TO_DO, Status.IN_REVIEW, Status.DONE, Status.CLOSED)

NEEDS_YOU = "Needs you"
# Each column's name, its statuses, and what dropping a card there sets
COLUMNS: tuple[tuple[str, tuple[Status, ...], Status | None], ...] = (
    ("Backlog", (Status.BACKLOG,), Status.BACKLOG),
    ("To Do", (Status.TO_DO,), Status.TO_DO),
    ("In Progress", (Status.IN_PROGRESS,), None),
    (NEEDS_YOU, (Status.BLOCKED, Status.IN_REVIEW), None),
    ("Done", (Status.DONE,), Status.DONE),
)
# Only when asked for
CLOSED_COLUMN = ("Closed", (Status.CLOSED,), Status.CLOSED)
SIGNED_FILE = "X-Amz-"  # In the address of a file that Notion stores
SOON = "The agent carries on within a minute, unless it's busy or tasks are paused."
REPLY_HINTS: dict[str, str] = {
    Status.BLOCKED: SOON,
    Status.IN_REVIEW: SOON,
    Status.IN_PROGRESS: "The agent gets this after its current turn.",
    Status.TO_DO: "The agent gets this when it starts.",
}
NO_REPLY = "Set the status to To Do to start the agent."
STATUS_HINTS: dict[str, str] = {
    Status.BACKLOG: "No agent starts on it",
    Status.TO_DO: "An agent starts on it",
    Status.DONE: "Finishes the task",
    Status.CLOSED: "Won't be done. Closes its pull request",
}
NO_DESK = "Approve the pull request on GitHub."
NO_OFFER = "Can't tell right now what can be approved. You can approve on GitHub."
DESK_DOWN = (
    "GitHub or Notion didn't answer in time. The approval may still have worked, so "
    "look at the task again before you retry."
)
NO_PULLS = (
    "GitHub or Notion didn't answer. Try again, or merge the pull request on GitHub."
)
PULL_UNSURE = (
    "GitHub didn't answer in time. The approval may still have worked, so open this "
    "list again before you retry."
)
RELOAD = "The board has changed. Reload the page, then approve again."
RESTORE_TO_REPLY = "Restore the task to reply."
RESTORE_FIRST = "Restore the task before you change its status."
AGENT_WORKING = "An agent is working on this, so it can't be archived yet."
NO_ARCHIVE = "To archive tasks, add a checkbox column called Archived in Notion."
NOT_A_VIEW = (
    "This isn't a link to a Notion view. Open the view in Notion and copy its address."
)
NOT_OUR_VIEW = (
    "This view can't be used. It must list tasks from the same Notion database."
)
NOT_A_PULL_REQUEST = (
    "This isn't a link to a pull request. Open it on GitHub and copy its address."
)
PAUSED = "This server is paused. It won't start any tasks."
LIMIT_REACHED = (
    f"Today's limit of {MAX_TASKS_PER_DAY} new tasks is reached. "
    "The next one starts after midnight UTC."
)
HELD_BACK = "Starts after midnight UTC"

CHANGED = "This task changed in Notion. Your text is still here."
NOT_MOVED = "This task changed in Notion, so it wasn't moved. Try again."
GONE = "This task was deleted, or is no longer in the {tool} view."
REFUSED = "Notion refused this text. Edit it in Notion instead."
UNAVAILABLE = "Notion can't be reached. Try again."
NOT_SET_UP = "Notion isn't set up on this server."
VIEW_UNKNOWN = "The server can't tell which Notion view to use. Choose one again."
VIEW_GONE = (
    "Notion can't open this view. It may have been deleted, or no longer be shared "
    "with the connection. Choose another one."
)

logger = logging.getLogger(__name__)

Json = dict[str, object]


class Invalid(Exception):
    """The request can't be carried out. The message is for the owner."""


class TextRefused(Exception):
    pass


@dataclass(frozen=True)
class Opened:
    """A task with its text, or None if the board can't edit that. Then it may still
    be able to show it."""

    page: Page
    text: str | None
    read_only_text: str | None = None

    @property
    def version(self) -> str:
        page = self.page
        content = json.dumps([page.title, page.status, page.pull_request, self.text])
        return hashlib.sha256(content.encode()).hexdigest()


class Changed(Exception):
    def __init__(self, task: Json, message: str = CHANGED) -> None:
        super().__init__(message)
        self.task = task


def handle(
    request: object,
    board: Pages,
    progress: Progress,
    now: datetime,
    tool_name: str,
    save_view: Callable[[str], None],
    email: str | None = None,
    desk: Desk | None = None,
    projects: DefaultProject | None = None,
) -> Json:
    """Answers one request of the board's page. Never raises.

    `email` is of who is logged in, or None if only the owner can use the board.
    `desk` is None where pull requests can't be approved, and `projects` for a tool
    without them."""
    try:
        answer = _answer(
            request, board, progress, now, save_view, email, desk, projects
        )
        return {"ok": _with_offer(answer, desk) if "version" in answer else answer}
    except Invalid as error:
        return problem("invalid", str(error))
    except PageGone:
        return problem("gone", GONE.format(tool=tool_name))
    except TextRefused:
        return problem("refused", REFUSED)
    except Changed as error:
        return {**problem("changed", str(error)), "task": _with_offer(error.task, desk)}
    except ViewGone as error:
        logger.error("The task board failed. %s", error)
        return problem("unavailable", VIEW_GONE)
    except (ServiceError, StateError) as error:
        logger.warning("The task board failed. %s", error)
    except (KeyError, IndexError, TypeError, ValueError, StopIteration) as error:
        logger.warning("Unexpected response: %s", type(error).__name__)
    return problem("unavailable", UNAVAILABLE)


def problem(code: str, message: str) -> Json:
    return {"error": code, "message": message}


def _answer(
    request: object,
    board: Pages,
    progress: Progress,
    now: datetime,
    save_view: Callable[[str], None],
    email: str | None,
    desk: Desk | None,
    projects: DefaultProject | None,
) -> Json:
    if not isinstance(request, dict):
        raise Invalid("The request is not an object.")
    match request.get("do"):
        case "list":
            return _list(board, progress, now, projects, request.get("closed") is True)
        case "read":
            return _show(board, _open(board, _page_id(request)))
        case "save":
            return _save(board, request)
        case "move":
            return _move(board, request)
        case "reply":
            return _reply(board, request, email)
        case "approve":
            return _approve(board, request, email, desk)
        case "pulls":
            return _pulls(desk)
        case "approve-pull":
            return _approve_pull(request, email, desk)
        case "archived":
            return {
                "cards": [_card(page, _note(page, now)) for page in board.archived()]
            }
        case "archive":
            return _archive(board, request)
        case "view":
            return _change_view(board, request, save_view)
        case "project" if projects is not None:
            projects.save(tidy(_words(request, "name", 1, MAX_PROJECT)))
            return {}
    raise Invalid("The board doesn't know this request.")


# Reading requests


def _page_id(request: dict[str, Any]) -> str:
    try:
        return str(UUID(request["id"]))
    except (KeyError, AttributeError, TypeError, ValueError):
        raise Invalid("The task's ID is not valid.") from None


def _words(request: dict[str, Any], name: str, least: int, most: int) -> str:
    value = request.get(name)
    if not isinstance(value, str) or not least <= len(value.strip()) <= most:
        raise Invalid(f"The {name} must have {least} to {most} characters.")
    return value.strip()


def _last_seen(request: dict[str, Any]) -> str | None:
    """The ID of the last message on the page."""
    after = request.get("after")
    if after is not None and not isinstance(after, str):
        raise Invalid("The last message's ID is not valid.")
    return after


def _optional(request: dict[str, Any], name: str, least: int, most: int) -> str | None:
    return None if request.get(name) is None else _words(request, name, least, most)


def _new_status(request: dict[str, Any], name: str) -> Status:
    for status in MAY_SET:
        if request.get(name) == status:
            return status
    raise Invalid("Only the service sets this status.")


def _new_link(request: dict[str, Any]) -> str | None:
    """An empty one removes it."""
    typed = _optional(request, "pullRequest", 0, MAX_LINK)
    link = clean_link(typed) if typed else typed
    if typed and link is None:
        raise Invalid(NOT_A_PULL_REQUEST)
    return link


# The requests


def _held_back(
    pages: tuple[Page, ...], progress: Progress, now: datetime
) -> frozenset[str]:
    """The tasks that the daily limit keeps waiting."""
    waiting = frozenset(page.page_id for page in pages if page.status == Status.TO_DO)
    if not waiting or not progress.is_switched_on():
        return frozenset()
    try:
        state = progress.load()
    except StateError as error:
        # The tasks matter more than this hint
        logger.warning("Can't tell whether the daily limit is reached. %s", error)
        return frozenset()
    if may_start(state.starts, now):
        return frozenset()
    # Counted already, but Notion may not say In Progress yet
    return waiting - {state.current.page_id} if state.current else waiting


def _list(
    board: Pages,
    progress: Progress,
    now: datetime,
    projects: DefaultProject | None,
    with_closed: bool,
) -> Json:
    pages = board.pages(with_closed=with_closed)
    shown_columns = (*COLUMNS, CLOSED_COLUMN) if with_closed else COLUMNS
    known_projects = (
        Projects((page.project for page in pages), projects.default())
        if projects
        else None
    )
    is_on = progress.is_switched_on()
    held_back = _held_back(pages, progress, now)

    def card(page: Page) -> Json:
        is_held_back = page.page_id in held_back
        shown = _card(page, HELD_BACK if is_held_back else _note(page, now))
        if known_projects is None:
            return shown
        return {**shown, "project": known_projects.of(page.project)}

    known = {status for _, statuses, _ in shown_columns for status in statuses}
    return {
        "isOn": is_on,
        "notice": LIMIT_REACHED if held_back else "" if is_on else PAUSED,
        "view": {"name": board.view.name, "url": board.view.link},
        **(_projects(known_projects) if known_projects else {}),
        "columns": [
            {
                "title": name,
                "drop": drop,
                "cards": [
                    card(page)
                    for page in _in_order(pages, statuses)
                    + (_others(pages, known) if name == NEEDS_YOU else ())
                ],
            }
            for name, statuses, drop in shown_columns
        ],
    }


def _projects(projects: Projects) -> Json:
    names = {"default": projects.default, "names": list(projects.names)}
    return {"projects": names}


def _in_order(
    pages: tuple[Page, ...], statuses: tuple[Status, ...]
) -> tuple[Page, ...]:
    return tuple(
        page
        for status in statuses
        for page in sorted(
            (page for page in pages if page.status == status),
            key=lambda page: page.edited_at,
            reverse=status in (Status.DONE, Status.CLOSED),
        )
    )


def _others(pages: tuple[Page, ...], known: set[Status]) -> tuple[Page, ...]:
    """Someone added a status to Notion. Better in a wrong column than in none."""
    return tuple(page for page in pages if page.status not in known)


def _card(page: Page, note: str) -> Json:
    return {
        "id": page.page_id,
        "taskId": page.task_id,
        "title": page.title or "(no title)",
        "status": page.status,
        "note": note,
        "tags": list(page.tags),
        "canArchive": _archive_hint(page) == "",
    }


def _note(page: Page, now: datetime) -> str:
    match page.status:
        case Status.BLOCKED:
            return "Question"
        case Status.IN_REVIEW:
            number = re.search(r"/pull/(\d+)", page.pull_request or "")
            return f"PR ready #{number[1]}" if number else "Ready"
        case Status.IN_PROGRESS:
            minutes = max(0, int((now - page.edited_at).total_seconds() // 60))
            return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h"
        case Status.TO_DO | Status.BACKLOG | Status.DONE | Status.CLOSED:
            return ""
    return page.status or "No status"


def _archive_hint(page: Page) -> str:
    """Why it can't be archived, or nothing if it can."""
    if page.is_archived is None:
        return NO_ARCHIVE
    return AGENT_WORKING if page.status == Status.IN_PROGRESS else ""


def _opened(board: Pages, page: Page) -> Opened:
    """The text can't be edited if it holds a file that Notion stores. The file's
    address changes each time, and would soon stop working if the board wrote it
    back."""
    text = board.read(page.page_id)
    if text is None or SIGNED_FILE in text:
        return Opened(page, None, text)
    return Opened(page, text)


def _open(board: Pages, page_id: str) -> Opened:
    return _opened(board, board.page(page_id))


def _show(board: Pages, opened: Opened) -> Json:
    page = opened.page
    hint = None if page.is_archived else REPLY_HINTS.get(page.status)
    closed = RESTORE_TO_REPLY if page.is_archived else NO_REPLY
    others = [status for status in MAY_SET if status != page.status]
    return {
        "id": page.page_id,
        "title": page.title,
        "status": page.status,
        "statuses": [page.status, *others],
        "statusHints": STATUS_HINTS,
        "text": opened.text,
        "readOnlyText": opened.read_only_text,
        "version": opened.version,
        "pullRequest": page.pull_request,
        "conversation": page.conversation,
        "notionUrl": page.link,
        "attributes": [_attribute(each) for each in page.attributes],
        "isArchived": bool(page.is_archived),
        "canArchive": _archive_hint(page) == "",
        "archiveHint": _archive_hint(page),
        "messages": [_message(each) for each in board.messages(page.page_id)],
        "reply": {"isOpen": hint is not None, "hint": hint or closed},
    }


def _attribute(attribute: Attribute) -> Json:
    return {
        "name": attribute.name,
        "values": [
            {"text": value.text, "link": value.link, "isTag": value.is_tag}
            for value in attribute.values
        ],
    }


def _message(message: Message) -> Json:
    return {
        "id": message.id,
        "author": message.author,
        "isAgent": message.is_ours,
        "writtenAt": message.written_at.isoformat(),
        "text": message.markdown,
        "parts": [{"text": part.text, "link": part.link} for part in message.parts],
    }


def _save(board: Pages, request: dict[str, Any]) -> Json:
    page_id = _page_id(request)
    version = _words(request, "version", 1, MAX_VERSION)
    title = _optional(request, "title", 1, MAX_TITLE)
    text = _optional(request, "text", 0, MAX_PAGE_TEXT)
    is_moving = request.get("status") is not None
    status = _new_status(request, "status") if is_moving else None
    link = _new_link(request)
    old = _open(board, page_id)
    if old.version != version:
        raise Changed(_show(board, old))
    if is_moving and old.page.is_archived:
        raise Invalid(RESTORE_FIRST)
    new = old
    # Only if needed, because Notion may lose formatting. And first, so that To Do
    # never starts an agent on the old text
    if text is not None and text != old.text:
        new = _replace_text(board, old, text)
    try:
        board.edit(page_id, title=title, status=status, pull_request=link)
    except BadRequest:
        _explain_refusal(status)
        raise
    # Not from the view again, because the task may just have left it
    page = replace(
        old.page,
        title=title or old.page.title,
        status=status or old.page.status,
        pull_request=old.page.pull_request if link is None else link or None,
    )
    return _show(board, replace(new, page=page))


def _replace_text(board: Pages, old: Opened, text: str) -> Opened:
    if old.text is None:
        raise Invalid("This text can't be edited here. Edit it in Notion.")
    try:
        board.replace_text(old.page.page_id, text)
    except BadRequest:
        raise TextRefused from None
    return _opened(board, old.page)  # Notion may write it differently


def _move(board: Pages, request: dict[str, Any]) -> Json:
    page_id, status = _page_id(request), _new_status(request, "to")
    expected = _words(request, "from", 0, MAX_TITLE)
    page = board.page(page_id)
    if page.status != expected:
        raise Changed(_show(board, _opened(board, page)), NOT_MOVED)
    if page.is_archived:
        raise Invalid(RESTORE_FIRST)
    try:
        board.edit(page_id, status=status)
    except BadRequest:
        _explain_refusal(status)
        raise
    return {}


def _explain_refusal(status: Status | None) -> None:
    """An older database may not have this status yet."""
    if status == Status.CLOSED:
        raise Invalid(NO_CLOSED_STATUS) from None


def _reply(board: Pages, request: dict[str, Any], email: str | None) -> Json:
    page_id = _page_id(request)
    text = _words(request, "text", 1, MAX_TEXT)
    after = _last_seen(request)
    opened = _open(board, page_id)
    if opened.page.is_archived:
        raise Invalid(RESTORE_TO_REPLY)
    if opened.page.status not in REPLY_HINTS:
        raise Invalid(NO_REPLY)
    author = _author(board, email)
    if not _has_arrived(board.messages(page_id), text, after, author):
        board.reply_from_board(page_id, text, author)
    return _show(board, opened)


def _approve(
    board: Pages, request: dict[str, Any], email: str | None, desk: Desk | None
) -> Json:
    page_id = _page_id(request)
    if "commit" not in request:
        raise Invalid(RELOAD)  # A page from before the board could do this
    commit = _words(request, "commit", 1, MAX_VERSION)
    page = board.page(page_id)
    if desk is None:
        raise Invalid(NO_DESK)
    try:
        desk.approve(page.page_id, commit, email)
    except NotApproved as error:
        raise Changed(_show(board, _open(board, page_id)), str(error)) from None
    except ServiceError as error:
        logger.warning("Could not approve. %s", error)
        task = _show(board, _open(board, page_id))
        # Not asked again now, because it would be just as slow
        raise Changed(_offering(task, Offer(False, NO_OFFER)), DESK_DOWN) from None
    return _show(board, _open(board, page_id))


def _pulls(desk: Desk | None) -> Json:
    if desk is None:
        raise Invalid(NO_DESK)
    try:
        return {"pulls": [_pull(pull) for pull in desk.pulls()]}
    except NotApproved as error:
        raise Invalid(str(error)) from None
    except ServiceError as error:
        logger.warning("Could not list the pull requests. %s", error)
        raise Invalid(NO_PULLS) from None


def _approve_pull(
    request: dict[str, Any], email: str | None, desk: Desk | None
) -> Json:
    number, commit = request.get("number"), _words(request, "commit", 1, MAX_VERSION)
    if type(number) is not int or number < 1:
        raise Invalid("The pull request's number is not valid.")
    if desk is None:
        raise Invalid(NO_DESK)
    try:
        return {"pull": _pull(desk.approve_pull(number, commit, email))}
    except NotApproved as error:
        raise Invalid(str(error)) from None
    except ServiceError as error:
        logger.warning("Could not approve. %s", error)
        raise Invalid(PULL_UNSURE) from None


def _pull(pull: PullOffer) -> Json:
    about: Json = {"number": pull.number, "title": pull.title, "url": pull.url}
    return {**about, "approve": _offered(pull.offer)}


def _with_offer(task: Json, desk: Desk | None) -> Json:
    """Asks each time, so that the button always fits what is on GitHub."""
    if "approve" in task:
        return task
    if task["status"] not in WAITING or task["isArchived"]:
        offer = Offer(is_open=False)
    elif desk is None:
        offer = Offer(False, NO_DESK)
    else:
        try:
            offer = desk.look(str(task["id"]))
        except ServiceError as error:
            logger.warning("Could not ask what can be approved. %s", error)
            offer = Offer(False, NO_OFFER)
    return _offering(task, offer)


def _offering(task: Json, offer: Offer) -> Json:
    return {**task, "approve": _offered(offer)}


def _offered(offer: Offer) -> Json:
    return {"isOpen": offer.is_open, "hint": offer.hint, "commit": offer.commit}


def _author(board: Pages, email: str | None) -> str:
    if email is None:
        return OWNER
    name = board.name_of_email(email)
    return SOMEONE if name == OWNER else name  # Not to be taken for the owner


def _archive(board: Pages, request: dict[str, Any]) -> Json:
    page_id, is_archived = _page_id(request), request.get("isArchived")
    if not isinstance(is_archived, bool):
        raise Invalid("Say whether to archive or restore the task.")
    page = board.page(page_id)
    if page.is_archived is None:
        raise Invalid(NO_ARCHIVE)
    if is_archived and (hint := _archive_hint(page)):
        raise Invalid(hint)
    if page.is_archived != is_archived:
        board.set_archived(page_id, is_archived)
    return {}


def _change_view(
    board: Pages, request: dict[str, Any], save_view: Callable[[str], None]
) -> Json:
    view_id = view_id_in(_words(request, "link", 1, MAX_LINK))
    if view_id is None:
        raise Invalid(NOT_A_VIEW)
    # Agents take tasks from it, so never from another database
    if not board.offers(view_id):
        raise Invalid(NOT_OUR_VIEW)
    save_view(view_id)
    return {}


def _has_arrived(
    messages: tuple[Message, ...], text: str, after: str | None, author: str
) -> bool:
    """Whether an earlier try got through, though its answer was lost. The name may
    have been missing in only one of the two."""
    ids = [message.id for message in messages]
    newer = messages[ids.index(after) + 1 :] if after in ids else messages
    return any(
        "".join(part.text for part in message.parts).strip() == text
        for message in newer
        if not message.is_ours
        and (message.author == author or SOMEONE in (message.author, author))
    )
