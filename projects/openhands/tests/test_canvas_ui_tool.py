"""OpenHands' server stops if this module fails, so it must always load."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from harness.claude_fork import TESTED_VERSION

LOADER = Path(__file__).parents[1] / "infra/agent/canvas_ui_tool.py"
SDK = "openhands.sdk"
LOCAL = f"{SDK}.conversation.impl.local_conversation"


class Conflict(Exception): ...


class Conversation:
    agent = None

    def __init__(self) -> None:
        self._state: Any = None

    def fork(self) -> str:
        return "shares its session"


def stand_in(monkeypatch: pytest.MonkeyPatch, name: str, **content: Any) -> None:
    module = ModuleType(name)
    module.__dict__.update(content)
    monkeypatch.setitem(sys.modules, name, module)


def load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Loads it as OpenHands does, next to a made-up original."""
    name = "canvas_ui_tool"
    (tmp_path / "original.py").write_text("LOADED = True")
    ours = tmp_path / f"{name}.py"
    code = LOADER.read_text()
    path = "/opt/agent-canvas/tools/canvas_ui_tool.py"
    assert path in code
    ours.write_text(code.replace(path, str(tmp_path / "original.py")))
    monkeypatch.setitem(sys.modules, name, ModuleType(name))
    spec = importlib.util.spec_from_file_location(name, ours)
    assert spec and spec.loader
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
    return sys.modules[name]


@pytest.fixture
def conversation(monkeypatch: pytest.MonkeyPatch) -> type[Conversation]:
    class Fresh(Conversation): ...

    Fresh.fork = Conversation.fork  # type: ignore[method-assign]
    stand_in(monkeypatch, SDK, __version__=TESTED_VERSION)
    stand_in(monkeypatch, f"{SDK}.context", AgentContext=object)
    stand_in(monkeypatch, f"{SDK}.errors", Conflict=Conflict)
    stand_in(monkeypatch, LOCAL, LocalConversation=Fresh)
    return Fresh


def test_leaves_the_original_in_its_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, conversation: type[Conversation]
) -> None:
    assert load(tmp_path, monkeypatch).LOADED
    assert conversation.fork.__name__ == "fork"
    assert conversation.fork is not Conversation.fork


def test_a_changed_openhands_starts_but_does_not_fork(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, conversation: type[Conversation]
) -> None:
    stand_in(monkeypatch, f"{SDK}.errors")

    assert load(tmp_path, monkeypatch).LOADED
    with pytest.raises(ValueError, match="Forking is off"):
        conversation().fork()


def test_an_openhands_without_conversations_like_these_still_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, conversation: type[Conversation]
) -> None:
    stand_in(monkeypatch, LOCAL)

    assert load(tmp_path, monkeypatch).LOADED
