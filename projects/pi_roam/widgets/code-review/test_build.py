import unittest

from build import parse, render


class ReviewTests(unittest.TestCase):
    def test_line_numbers_and_header_like_content(self):
        files = parse(
            "diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -8,2 +9,2 @@\n ctx\n--- old\n+++ new\n"
        )
        self.assertEqual(
            files[0]["rows"][1:],
            [[" ", 8, 9, "ctx"], ["-", 9, None, "-- old"], ["+", None, 10, "++ new"]],
        )

    def test_embedded_code_cannot_end_script(self):
        self.assertNotIn(
            "</script><img", render("diff --git a/f b/f\n@@ -0,0 +1 @@\n+</script><img")
        )
