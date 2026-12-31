"""Run with: python3 -m unittest discover -s .agents/skills/improve-skills/scripts"""

import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import collect
import roam_chats

NOW = datetime(2026, 1, 10, tzinfo=timezone.utc)
SINCE = NOW - timedelta(days=7)
OWNER = {"kind": "person", "person": "p1", "name": "Pi"}
NOTION = {"kind": "plugin", "plugin": "hexrepo.agent-tasks", "name": "Agent tasks"}
SCHEDULE = {"kind": "plugin", "plugin": "badlogic.automation", "name": "Schedule: Review"}


def record(kind, message, when=NOW, **extra):
    stamp = int(when.timestamp() * 1000)
    return {"kind": kind, "model": [{**message, "timestamp": stamp}], **extra}


def said(text, author=OWNER, when=NOW):
    sender = {"type": "text", "text": f'<sender kind="{author["kind"]}"/>'}
    content = [sender, {"type": "text", "text": text}]
    message = {"role": "user", "content": content}
    return record("pi.harness.input", message, when, data={"author": author})


def answered(*blocks):
    return record("pi.assistant", {"role": "assistant", "content": list(blocks)})


def called(name, call_id="1", **arguments):
    return {"type": "toolCall", "id": call_id, "name": name, "arguments": arguments}


def returned(text, call_id="1", is_error=False, **extra):
    content = [{"type": "text", "text": text}]
    message = {"role": "toolResult", "toolCallId": call_id, "content": content}
    return record("pi.tool-result", {**message, "isError": is_error, **extra})


class RoamChatsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def save(self, *records, chat="chat-1", is_running=True):
        """Each record is one entry of the main conversation, or a pair with another one's number"""
        path = self.home / "default" / "workers" / chat / "store.sqlite"
        path.parent.mkdir(parents=True)
        store = sqlite3.connect(path)
        self.addCleanup(store.close)
        # Like Pi Roam, which leaves recent entries in a second file while it runs
        store.execute("PRAGMA journal_mode=WAL")
        store.execute(
            'CREATE TABLE "pi.harness.durable:entries"'
            " (id INTEGER, conversation_id INTEGER, commit_seq INTEGER, record TEXT)"
        )
        pairs = [r if isinstance(r, tuple) else (1, r) for r in records]
        rows = [(n, number, n, json.dumps(r)) for n, (number, r) in enumerate(pairs)]
        store.executemany('INSERT INTO "pi.harness.durable:entries" VALUES (?, ?, ?, ?)', rows)
        store.commit()
        if not is_running:
            store.close()
            # As on Linux. The SQLite of macOS leaves them
            for side_file in path.parent.glob("store.sqlite-*"):
                side_file.unlink()
        return path

    def read(self, *records):
        return collect.read_chat(self.save(*records), SINCE, set())

    def found(self, repo="hexrepo"):
        return [path.parent.name for path in collect.find_roam_chats(self.home, repo)]

    def test_keeps_what_the_owner_said_in_pi_roam_and_on_a_notion_task(self):
        chat = self.read(
            said("Add emojis", NOTION),
            answered({"type": "thinking", "thinking": "Hm"}, {"type": "text", "text": "Added."}),
            said("Never use emojis"),
            said("old", when=SINCE - timedelta(days=1)),
        )
        self.assertEqual(chat["chat"], "chat-1")
        self.assertEqual(
            chat["messages"],
            [
                {"date": "2026-01-10", "before": "", "owner": "Add emojis"},
                {"date": "2026-01-10", "before": "Added.", "owner": "Never use emojis"},
            ],
        )

    def test_leaves_out_what_schedules_and_other_agents_said(self):
        agent = {"kind": "agent", "session": "s2"}
        self.assertEqual(self.read(said("Run", SCHEDULE), said("Hi", agent))["messages"], [])

    def test_a_helper_does_not_come_between_an_answer_and_the_reply(self):
        chat = self.read(
            answered({"type": "text", "text": "I deleted it."}),
            (2, answered({"type": "text", "text": "Helper here."})),
            said("Why?"),
        )
        self.assertEqual(chat["messages"][0]["before"], "I deleted it.")

    def test_lists_failed_commands_also_inside_a_script(self):
        calls = [
            {"id": 1, "name": "bash", "args": '{"command":"ls"}', "status": "ok"},
            {
                "id": 2,
                "name": "bash",
                "args": '{"command":"make y"}',
                "status": "error",
                "error": "Command exited with code 2",
            },
        ]
        chat = self.read(
            answered(called("bash", "a", command="make x"), called("codemode", "b", code="...")),
            returned("No rule to make target", "a", is_error=True),
            returned("Script completed", "b", details={"calls": calls}),
        )
        self.assertEqual(
            [(f["command"], f["error"]) for f in chat["failures"]],
            [
                ("make x", "No rule to make target"),
                ('bash {"command":"make y"}', "Command exited with code 2"),
            ],
        )

    def test_lists_the_skills_whose_files_were_opened(self):
        chat = self.read(
            answered(called("read", path=".agents/skills/k3s/SKILL.md")),
            answered(called("bash", command="cat /x/.claude/skills/k3s/SKILL.md")),
            answered(called("codemode", code="read('.agents/skills/openhands/SKILL.md')")),
        )
        self.assertEqual(chat["skills"], ["k3s", "openhands"])

    def test_finds_chats_about_the_repo_but_not_its_own_reviews(self):
        self.save(said("Fix the hexrepo README"), chat="named")
        self.save(said("Fix it"), answered(called("bash")), returned("/x/hexrepo"), chat="folder")
        # The plugin that sends every Notion task has the repo's name in its own
        self.save(said("Fix https://github.com/me/other", NOTION), chat="other")
        review = f'Scheduled task "Review".\n\n{collect.REVIEW} In hexrepo'
        self.save(said("In hexrepo"), said(review, SCHEDULE), chat="review")
        self.assertEqual(self.found(), ["folder", "named"])

    def test_reads_a_session_that_has_stopped(self):
        path = self.save(said("In hexrepo"), is_running=False)
        self.assertEqual(self.found(), ["chat-1"])
        self.assertEqual([file.name for file in path.parent.iterdir()], ["store.sqlite"])

    def test_says_which_chat_it_could_not_read(self):
        self.save(said("In hexrepo"), chat="good")
        broken = self.home / "default" / "workers" / "broken" / "store.sqlite"
        broken.parent.mkdir()
        broken.touch()
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.found(), ["good"])
        self.assertIn("broken", errors.getvalue())

    def test_changes_nothing_in_the_chat(self):
        path = self.save(said("In hexrepo"))
        with contextlib.closing(roam_chats.connect(path)) as store:
            with self.assertRaises(sqlite3.OperationalError):
                store.execute('DELETE FROM "pi.harness.durable:entries"')


if __name__ == "__main__":
    unittest.main()
