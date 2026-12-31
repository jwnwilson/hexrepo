"""Adds our changes to OpenHands' own server, before it opens a conversation.

At start, OpenHands imports only a module with this name. So this one loads the
original first, and leaves it in its place.
"""

import importlib.util
import logging
import os
import sys
from pathlib import Path

ORIGINAL = "/opt/agent-canvas/tools/canvas_ui_tool.py"

spec = importlib.util.spec_from_file_location(__name__, ORIGINAL)
if spec is None or spec.loader is None:
    raise ImportError(f"{ORIGINAL} is missing")
original = importlib.util.module_from_spec(spec)
sys.modules[__name__] = original
spec.loader.exec_module(original)


def refuse(*_: object, **__: object) -> None:
    raise ValueError("Forking is off, because OpenHands has changed.")


def separate_forks() -> None:
    from openhands.sdk.conversation.impl.local_conversation import LocalConversation

    # Stays if anything below fails, so that no fork can share a session
    original, LocalConversation.fork = LocalConversation.fork, refuse

    from openhands.sdk import __version__
    from openhands.sdk.context import AgentContext
    from openhands.sdk.errors import Conflict

    from harness.claude_fork import copy_session, guard, wrap

    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    separate = wrap(original, home, copy_session, AgentContext)
    LocalConversation.fork = guard(separate, original, __version__, Conflict)


try:
    separate_forks()
except Exception:
    # An error here would stop OpenHands from starting
    logging.getLogger(__name__).exception("Forking conversations is off")
