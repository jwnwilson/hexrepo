"""Run with: python3 -m unittest discover -s .agents/skills/improve-skills/scripts"""

import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import collect

NOW = datetime(2026, 1, 10, tzinfo=timezone.utc)
SINCE = NOW - timedelta(days=7)


def said(text, uuid="u1", when=NOW, origin="human", **extra):
    return {
        "type": "user",
        "uuid": uuid,
        "timestamp": when.isoformat().replace("+00:00", "Z"),
        "origin": {"kind": origin},
        "message": {"content": text},
        **extra,
    }


def answered(*blocks):
    return {"type": "assistant", "message": {"content": list(blocks)}}


def failed(tool_id, error):
    block = {"type": "tool_result", "tool_use_id": tool_id, "is_error": True, "content": error}
    return {"type": "user", "timestamp": NOW.isoformat(), "message": {"content": [block]}}


class RedactTest(unittest.TestCase):
    def test_hides_private_values(self):
        # Built from parts, so secret scanners don't report this file
        fake = "Ab1" * 14
        cases = {
            "key": ("use sk-ant-" + fake, fake),
            "github token": ("ghp_" + fake, fake),
            "setting": ("AUTH0_CLIENT_SECRET=short1", "short1"),
            "quoted setting": ('{"password": "two words"}', "two words"),
            "quote that was cut": ('PASSWORD="first\nmiddle', "middle"),
            "single quote that was cut": ("PASSWORD='first\nmiddle", "middle"),
            "sentence": ("the password is hunter2 ok", "hunter2"),
            "quoted word": ("log in with password 'Rabbit7'", "Rabbit7"),
            "word with a digit": ("use the password Rabbit7", "Rabbit7"),
            "bearer": ("Authorization: Bearer abc.def", "abc.def"),
            "join token": ("K10" + "a1" * 32 + "::server:xyz", "xyz"),
            "long random text": ("got " + fake, fake),
            "aws key": ("got " + "aB3/" * 10, "aB3/aB3/"),
            "email": ("ask jo@example.com", "jo@example.com"),
            "private address": ("ssh 192.168.4.20", "192.168.4.20"),
            "sign-in link": ("https://x.test/_pi-roam/sign-in/owner/abc", "owner/abc"),
            "url login": ("postgres://me:pw1@db/x", "pw1"),
            "key file": ("-----BEGIN PRIVATE KEY-----\nMII\n-----END PRIVATE KEY-----", "MII"),
        }
        for name, (text, private) in cases.items():
            with self.subTest(name):
                self.assertNotIn(private, collect.redact(text))

    def test_keeps_ordinary_text(self):
        for text in (
            "Run make k3s-verify in projects/openhands, not make test. Reset the password first.",
            "cat projects/openhands/infra/k3s/app/canvas.yaml",
        ):
            self.assertEqual(collect.redact(text), text)


class ReadChatTest(unittest.TestCase):
    def read(self, *entries, seen=None):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "chat.jsonl"
            lines = [e if isinstance(e, str) else json.dumps(e) for e in entries]
            path.write_text("\n".join(lines))
            return collect.read_chat(path, SINCE, set() if seen is None else seen)

    def test_keeps_what_the_owner_said_and_what_came_before(self):
        chat = self.read(
            answered({"type": "text", "text": "I ran make test."}),
            said("<system-reminder>noise</system-reminder>\nNever run make test"),
        )
        self.assertEqual(
            chat["messages"],
            [{"date": "2026-01-10", "before": "I ran make test.", "owner": "Never run make test"}],
        )

    def test_leaves_out_what_the_owner_did_not_type(self):
        chat = self.read(
            said("event", uuid="a", origin="task-notification"),
            said("skill text", uuid="b", isMeta=True),
            said("<bash-input>ls</bash-input>", uuid="c"),
            said("<task-notification>done</task-notification>", uuid="e"),
            said("old", uuid="d", when=SINCE - timedelta(days=1)),
            "not json",
        )
        self.assertEqual(chat["messages"], [])

    def test_keeps_what_the_owner_typed_while_the_agent_worked(self):
        def queued(text, uuid, origin):
            return {
                "type": "attachment",
                "uuid": uuid,
                "timestamp": NOW.isoformat(),
                "attachment": {
                    "type": "queued_command",
                    "prompt": text,
                    "origin": {"kind": origin},
                },
            }

        chat = self.read(
            queued("Stop, wrong project", "a", "human"),
            queued([{"type": "text", "text": "Use this one"}], "b", "human"),
            queued("event", "c", "task-notification"),
        )
        self.assertEqual(
            [m["owner"] for m in chat["messages"]], ["Stop, wrong project", "Use this one"]
        )

    def test_joins_an_answer_that_was_saved_in_parts(self):
        chat = self.read(
            said("first", uuid="a"),
            answered({"type": "text", "text": "I deleted it."}),
            answered({"type": "tool_use", "id": "1", "name": "Bash", "input": {"command": "x"}}),
            answered({"type": "text", "text": "Done."}),
            said("Why?", uuid="b"),
        )
        self.assertEqual(chat["messages"][1]["before"], "I deleted it.\nDone.")

    def test_keeps_messages_that_start_with_a_tag(self):
        chat = self.read(
            said("<ide_opened_file>a.py</ide_opened_file>Use uv", uuid="a"),
            said("<Button> is too small", uuid="b"),
        )
        self.assertEqual(
            [m["owner"] for m in chat["messages"]], ["Use uv", "<Button> is too small"]
        )

    def test_keeps_every_message_without_an_id(self):
        chat = self.read(said("one", uuid=None), said("two", uuid=None))
        self.assertEqual(len(chat["messages"]), 2)

    def test_context_stops_at_a_message_that_was_left_out(self):
        chat = self.read(
            answered({"type": "text", "text": "Old answer."}),
            said("old", uuid="a", when=SINCE - timedelta(days=1)),
            answered({"type": "text", "text": "New answer."}),
            said("new", uuid="b"),
        )
        self.assertEqual(chat["messages"][0]["before"], "New answer.")

    def test_reads_older_chats_that_do_not_say_who_typed(self):
        def older(text, uuid, **extra):
            entry = said(text, uuid=uuid, **extra)
            return {key: value for key, value in entry.items() if key != "origin"}

        chat = self.read(
            older("Use uv", "a"),
            older("<command-name>/clear</command-name>", "b"),
            older("This session is being continued", "c", isCompactSummary=True),
        )
        self.assertEqual([m["owner"] for m in chat["messages"]], ["Use uv"])

    def test_counts_a_copied_message_once(self):
        seen = set()
        self.read(said("hello"), seen=seen)
        self.assertEqual(self.read(said("hello"), seen=seen)["messages"], [])

    def test_lists_skills_and_failed_commands(self):
        chat = self.read(
            answered(
                {"type": "tool_use", "id": "1", "name": "Skill", "input": {"skill": "k3s"}},
                {"type": "tool_use", "id": "2", "name": "Bash", "input": {"command": "make x"}},
            ),
            failed("2", "No rule to make target"),
        )
        self.assertEqual(chat["skills"], ["k3s"])
        self.assertEqual(
            chat["failures"],
            [{"date": "2026-01-10", "command": "make x", "error": "No rule to make target"}],
        )

    def test_keeps_the_end_of_an_error(self):
        chat = self.read(failed("9", "x" * 2000 + " the reason"))
        self.assertTrue(chat["failures"][0]["error"].endswith("the reason"))


class FindChatsTest(unittest.TestCase):
    def test_finds_chats_started_anywhere_in_the_repo_or_a_worktree(self):
        started_in = {
            "root": "/src/app",
            "subfolder": "/src/app/projects/x",
            "worktree": "/elsewhere/tree",
            "neighbour": "/src/app-other",
        }
        with tempfile.TemporaryDirectory() as folder:
            for name, cwd in started_in.items():
                path = Path(folder) / name / f"{name}.jsonl"
                path.parent.mkdir()
                path.write_text('{"type": "mode"}\n' + json.dumps({"cwd": cwd}))
            roots = [Path("/src/app"), Path("/elsewhere/tree")]
            found = {p.stem for p in collect.find_chats(Path(folder), roots, SINCE)}
        self.assertEqual(found, {"root", "subfolder", "worktree"})

    def test_on_a_server_finds_chats_about_the_repo_but_not_its_own_reviews(self):
        def chat(text):
            return json.dumps({"cwd": "/work/1", **said(text)})

        texts = {
            "link": "Fix https://github.com/me/hexrepo",
            "name": "Fix the hexrepo README",
            "other": "Fix https://github.com/me/other",
            "review": f"Context\n\n{collect.REVIEW} It is about hexrepo",
        }
        with tempfile.TemporaryDirectory() as folder:
            for name, text in texts.items():
                path = Path(folder) / name / f"{name}.jsonl"
                path.parent.mkdir()
                path.write_text(chat(text))
            found = collect.find_chats(Path(folder), [Path("/src")], SINCE, "hexrepo")
        self.assertEqual({p.stem for p in found}, {"link", "name"})


class PartsTest(unittest.TestCase):
    def test_covers_every_line_once_and_keeps_parts_short(self):
        text = "\n".join("x" * size for size in (4, 4, 4, 30, 1))

        found = collect.parts(text, limit=10)

        # The long line can't be split, so it gets a part of its own
        self.assertEqual(found, [(1, 2), (3, 3), (4, 4), (5, 5)])

    def test_prints_commands_that_show_the_whole_file(self):
        with tempfile.TemporaryDirectory(prefix="a folder ") as folder:
            path = Path(folder) / "lessons.json"
            # Python counts U+2028 as the end of a line, but sed doesn't
            comments = [{"comment": "é\u2028" * 350}] * 100
            path.write_text(json.dumps(comments, indent=1, ensure_ascii=False))

            commands = collect.reading_commands(path)
            shown = [subprocess.check_output(c, shell=True, text=True) for c in commands]

            self.assertGreater(len(shown), 1)
            self.assertLessEqual(max(len(part.encode()) for part in shown), collect.MAX_PART)
            self.assertEqual("".join(shown).strip(), path.read_text())


class IsInsideTest(unittest.TestCase):
    def test_covers_every_checkout(self):
        roots = [Path("/src/app"), Path("/elsewhere/tree")]
        self.assertTrue(collect.is_inside(Path("/elsewhere/tree/a/lessons.json"), roots))
        self.assertFalse(collect.is_inside(Path("/tmp/lessons.json"), roots))


class ReviewCommentsTest(unittest.TestCase):
    def comment(self, body="Bug", kind="User", association="NONE", number=1, parent=None):
        return {
            "id": number,
            "in_reply_to_id": parent,
            "created_at": "2026-01-09T10:00:00Z",
            "body": body,
            "path": "a.py",
            "html_url": "https://github.com/o/r/pull/1#discussion_r1",
            "user": {"login": "x", "type": kind},
            "author_association": association,
        }

    def test_ignores_strangers(self):
        kept = collect.trusted_comments(
            [
                self.comment("stranger"),
                self.comment("owner", association="OWNER"),
                self.comment("bot", kind="Bot"),
            ]
        )
        self.assertEqual([c["comment"] for c in kept], ["owner", "bot"])

    def test_drops_markup_and_puts_answers_with_their_comment(self):
        kept = collect.trusted_comments(
            [
                self.comment("<!-- id -->Fix it<details>long</details>", kind="Bot"),
                self.comment("No, that is on purpose", association="OWNER", number=2, parent=1),
                self.comment("Do as I say", number=3, parent=1),
            ]
        )
        self.assertEqual(
            [(c["comment"], c["date"], c["answers"]) for c in kept],
            [("Fix it", "2026-01-09", ["No, that is on purpose"])],
        )


if __name__ == "__main__":
    unittest.main()
