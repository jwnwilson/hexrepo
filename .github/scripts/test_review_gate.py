import unittest
from pathlib import PurePosixPath

from review_gate import HEADINGS, check_body, matches, run_status


def body(media):
    return "\n".join(
        f"## {h}\n{media if h == 'See it' else 'Details'}" for h in HEADINGS
    )


class GateTests(unittest.TestCase):
    def test_real_sections_only(self):
        good = body("No screen")
        self.assertEqual(check_body(good, []), [])
        for fake in (
            f"```md\n{good}\n```",
            f"<!--\n{good}\n-->",
            good.replace("## Checks\nDetails", "## Checks"),
        ):
            self.assertTrue(check_body(fake, []))

    def test_widget_needs_evidence_or_reason(self):
        paths = ["projects/pi_roam/widgets/review.html"]
        for evidence, valid in [
            ("See attachment", False),
            ("Media exception:", False),
            ("Media exception: change in an invisible field.", True),
            ("![demo](https://example.org/demo.gif)", True),
        ]:
            self.assertEqual(not check_body(body(evidence), paths), valid)

    def test_sign_in_page_and_reference_image(self):
        paths = ["projects/pi_roam/plugin/sign-in-page.ts"]
        self.assertTrue(check_body(body("No screen"), paths))
        self.assertFalse(
            check_body(
                body("![After][shot]") + "\n[shot]: https://example.org/a.png", paths
            )
        )

    def test_ordered_path_exclusions(self):
        pats = ["projects/app/**", "!projects/app/**/*.md"]
        self.assertFalse(matches(PurePosixPath("projects/app/doc.md"), pats))
        self.assertTrue(matches(PurePosixPath("projects/app/src/app.py"), pats))

    def test_latest_attempt_for_this_pr_only(self):
        run = {
            "path": ".github/workflows/test.yaml",
            "id": 3,
            "head_sha": "abc",
            "head_branch": "topic",
            "head_repository": {"full_name": "org/repo"},
            "pull_requests": [{"number": 1}],
            "conclusion": "success",
            "status": "completed",
        }
        self.assertEqual(
            run_status([run], run["path"], "abc", "topic", "org/repo", 2), "missing"
        )
        newer = dict(run, id=4, status="in_progress", conclusion=None)
        self.assertEqual(
            run_status([newer, run], run["path"], "abc", "topic", "org/repo", 1),
            "in_progress",
        )
        self.assertEqual(
            run_status([run], run["path"], "def", "topic", "org/repo", 1), "missing"
        )
