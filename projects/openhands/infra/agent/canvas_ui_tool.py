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

from openhands.sdk import __version__
from openhands.sdk.context import AgentContext
from openhands.sdk.conversation.impl.local_conversation import (
    LocalConversation,
)
from openhands.sdk.errors import Conflict

from harness import claude_fork

home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
separate = claude_fork.wrap(
    LocalConversation.fork, home, claude_fork.copy_session, AgentContext
)
LocalConversation.fork = claude_fork.guard(
    separate, LocalConversation.fork, __version__, Conflict
)
logging.getLogger(__name__).info("Forks get their own Claude session")
