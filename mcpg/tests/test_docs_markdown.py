"""Тесты cleanup/outline/excerpt порта grafanadocs (D-4, #45)."""
from __future__ import annotations

import unittest

from mcpg.tools._docs_markdown import (
    DEFAULT_EXCERPT_LINES,
    ExcerptResult,
    Heading,
    cleanup,
    excerpt,
    outline,
)

SAMPLE = """---
title: Test
description: Demo
---

{{< docs/shared lookup="x" >}}

<!-- hidden -->

# Title

Some prose.

```yaml
# not a heading
{{< keep >}}
<!-- keep -->
```

## Section

Section text.

### Sub

Sub text.

## Second

Second text.
"""


class CleanupTests(unittest.TestCase):
    def test_frontmatter_shortcodes_comments_and_code(self) -> None:
        out = cleanup(SAMPLE)
        self.assertNotIn("title: Test", out)
        self.assertNotIn("description: Demo", out)
        self.assertNotIn("{{< docs/shared", out)
        self.assertNotIn("hidden", out)
        self.assertIn("{{< keep >}}", out)
        self.assertIn("<!-- keep -->", out)
        self.assertIn("# not a heading", out)
        self.assertIn("# Title", out)
        self.assertTrue(out.endswith("\n"))
        self.assertEqual(cleanup(out), out)

    def test_toml_frontmatter(self) -> None:
        out = cleanup('+++\ntitle = "T"\ndate = 2024-01-01\n+++\n\n# Content\n')
        self.assertNotIn("title =", out)
        self.assertEqual(out, "# Content\n")

    def test_crlf_normalized(self) -> None:
        out = cleanup("# Title\r\n\r\n\r\n\r\n\r\nMore text.\r\n")
        self.assertNotIn("\r", out)
        self.assertNotIn("\n\n\n\n", out)
        self.assertIn("# Title", out)
        self.assertIn("More text.", out)

    def test_blank_lines_inside_code_are_preserved(self) -> None:
        out = cleanup("# T\n\n```\nline1\n\n\n\nline2\n```\n")
        self.assertIn("line1\n\n\n\nline2", out)

    def test_unclosed_fence_preserved(self) -> None:
        out = cleanup("# T\n\n```yaml\nkey: value\n# not a heading\n")
        self.assertIn("```yaml", out)
        self.assertIn("# not a heading", out)

    def test_variable_length_fences(self) -> None:
        out = cleanup(
            "# T\n\n````markdown\n```\n{{< keep-me >}}\n```\n````\n\n{{< strip-me >}}\n")
        self.assertIn("{{< keep-me >}}", out)
        self.assertNotIn("strip-me", out)

    def test_shortcode_with_angle_bracket_in_args(self) -> None:
        out = cleanup('# T\n\n{{< highlight go "linenos=true" >}}\nx\n{{< /highlight >}}\n\nKeep.\n')
        self.assertNotIn("{{<", out)
        self.assertIn("Keep.", out)


class OutlineTests(unittest.TestCase):
    def test_levels_and_lines(self) -> None:
        text = ("# Real\n\n```yaml\n# comment\n```\n\n## Second\n\n"
                "~~~bash\n# comment2\n~~~\n\n### Third\n")
        heads = outline(text)
        self.assertEqual([(h.level, h.text, h.line) for h in heads],
                         [(1, "Real", 1), (2, "Second", 7), (3, "Third", 13)])

    def test_mismatched_fence_markers(self) -> None:
        text = ("# Real\n\n```yaml\n# Inside\n~~~\n# Still inside\n```\n\n## After\n")
        self.assertEqual([h.text for h in outline(text)], ["Real", "After"])

    def test_variable_length_fences(self) -> None:
        text = "# Real\n\n````markdown\n```\n# Inner\n```\n````\n\n## After\n"
        self.assertEqual([h.text for h in outline(text)], ["Real", "After"])

    def test_closing_hashes_and_special_cases(self) -> None:
        cases = {
            "## Storage ##": (2, "Storage"),
            "# Title #": (1, "Title"),
            "### Config #####": (3, "Config"),
            "## C#": (2, "C#"),
            "## foo#": (2, "foo#"),
            "## ###": (0, ""),
            "#NoSpace": (0, ""),
            "    # indented": (0, ""),
            "   # three spaces": (1, "three spaces"),
        }
        for line, expected in cases.items():
            with self.subTest(line=line):
                # parse_heading is internal; проверяем через outline с одной строкой
                heads = outline(line)
                if expected[0] == 0:
                    self.assertEqual(heads, [])
                else:
                    self.assertEqual((heads[0].level, heads[0].text), expected)

    def test_code_fence_comment_not_heading(self) -> None:
        text = "# Real\n\n```\n# Fake\n```\n"
        self.assertEqual([h.text for h in outline(text)], ["Real"])


class ExcerptTests(unittest.TestCase):
    def test_section_and_subsection(self) -> None:
        text = cleanup(SAMPLE)
        section = excerpt(text, section="Section")
        self.assertIn("## Section", section.content)
        self.assertIn("### Sub", section.content)
        self.assertIn("Sub text.", section.content)
        self.assertNotIn("## Second", section.content)
        sub = excerpt(text, section="sub")
        self.assertIn("### Sub", sub.content)
        self.assertNotIn("## Section", sub.content)
        self.assertNotIn("## Second", sub.content)

    def test_missing_section(self) -> None:
        text = cleanup(SAMPLE)
        got = excerpt(text, section="Nope")
        self.assertEqual(got, ExcerptResult("", 0, 0, got.total))
        self.assertGreater(got.total, 0)

    def test_offset_paging_and_range(self) -> None:
        text = cleanup(SAMPLE)
        got = excerpt(text, offset=0, limit=5)
        self.assertEqual(got.start, 1)
        self.assertEqual(got.end, 5)
        self.assertEqual(len(got.content.split("\n")), 5)
        last = excerpt(text, offset=1, limit=2)
        self.assertEqual((last.start, last.end), (2, 3))
        self.assertEqual(len(last.content.split("\n")), 2)
        past = excerpt(text, offset=99999)
        self.assertEqual((past.content, past.start, past.end), ("", 0, 0))
        default = excerpt(text, offset=0)
        self.assertEqual(len(default.content.split("\n")), min(DEFAULT_EXCERPT_LINES,
                                                               default.total))

    def test_code_fence_heading_ignored(self) -> None:
        text = ("## Config\n\nIntro.\n\n```yaml\n# Storage\nbackend: s3\n```\n\n"
                "## Storage\n\nReal storage.\n\n## Other\n")
        got = excerpt(text, section="Storage")
        self.assertIn("## Storage", got.content)
        self.assertIn("Real storage.", got.content)
        self.assertNotIn("backend: s3", got.content)
        self.assertNotIn("## Other", got.content)

    def test_total_and_range_bounds(self) -> None:
        text = cleanup(SAMPLE)
        for result in (excerpt(text, section="Section"), excerpt(text, offset=2, limit=3)):
            if result.content:
                self.assertGreaterEqual(result.start, 1)
                self.assertLessEqual(result.end, result.total)
                self.assertEqual(len(result.content.split("\n")),
                                 result.end - result.start + 1)


if __name__ == "__main__":
    unittest.main()
