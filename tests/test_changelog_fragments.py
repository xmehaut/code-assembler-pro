"""
CHANGELOG.md is built by towncrier from the fragments in changelog.d/
(pyproject.toml, [tool.towncrier]). These tests run the real towncrier on a
throwaway copy of the configuration, so a change to the template or to the
fragment types that would alter the shape of the released notes fails here
rather than in the release commit.
"""

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

PREVIOUS_RELEASE = """\
## [1.0.0] - 2026-01-01

### Fixed

- An entry written by hand before towncrier.
"""


class TestChangelogFragments(unittest.TestCase):

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        shutil.copy(REPO_ROOT / "pyproject.toml", self.root / "pyproject.toml")
        fragments = self.root / "changelog.d"
        fragments.mkdir()
        shutil.copy(REPO_ROOT / "changelog.d" / "_template.md", fragments / "_template.md")
        (fragments / ".gitkeep").write_text("", encoding="utf-8")
        (self.root / "CHANGELOG.md").write_text(
            "# Changelog\n\n<!-- towncrier release notes start -->\n\n" + PREVIOUS_RELEASE,
            encoding="utf-8",
        )
        self.fragments = fragments

    def tearDown(self):
        shutil.rmtree(self.root)

    def _build(self, version="9.9.0"):
        result = subprocess.run(
            [sys.executable, "-m", "towncrier", "build", "--yes",
             "--version", version, "--date", "2026-12-22", "--dir", str(self.root)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return (self.root / "CHANGELOG.md").read_text(encoding="utf-8")

    def test_release_has_the_shape_of_the_hand_written_entries(self):
        """
        Up to 4.7.1, CHANGELOG.md was written by hand:
        `## [X.Y.Z] - YYYY-MM-DD`, then `### Section` headings in a fixed
        order, then prose bullets with a two-space continuation indent,
        and one blank line between releases. A towncrier release must
        look the same, and slot in above the previous one.
        """
        (self.fragments / "+b.fixed.md").write_text(
            "Second fix, wrapped\nover two lines.\n", encoding="utf-8")
        (self.fragments / "+a.added.md").write_text("A new option.\n", encoding="utf-8")
        (self.fragments / "12.fixed.md").write_text("A fix with an issue.\n", encoding="utf-8")

        changelog = self._build()

        expected = (
            "# Changelog\n"
            "\n"
            "<!-- towncrier release notes start -->\n"
            "\n"
            "## [9.9.0] - 2026-12-22\n"
            "\n"
            "### Added\n"
            "\n"
            "- A new option.\n"
            "\n"
            "### Fixed\n"
            "\n"
            "- A fix with an issue. "
            "([#12](https://github.com/xmehaut/code-assembler-pro/issues/12))\n"
            "- Second fix, wrapped\n"
            "  over two lines.\n"
            "\n"
        ) + PREVIOUS_RELEASE
        self.assertEqual(changelog, expected)

    def test_internal_fragments_are_left_out_of_the_changelog(self):
        """
        A change with no effect for users (CI, tests) still needs a
        fragment to pass `towncrier check`: it uses the `internal` type,
        which must never show up in the released notes.
        """
        (self.fragments / "+ci.internal.md").write_text("CI matrix.\n", encoding="utf-8")
        (self.fragments / "+x.changed.md").write_text("Visible change.\n", encoding="utf-8")

        changelog = self._build()

        self.assertNotIn("Internal", changelog)
        self.assertNotIn("CI matrix", changelog)
        self.assertIn("### Changed\n\n- Visible change.\n", changelog)

    def test_build_removes_fragments_but_keeps_the_directory(self):
        """
        `towncrier build --yes` deletes the fragments it used. The
        directory must survive the release commit (`.gitkeep`), and the
        template must not be taken for a fragment.
        """
        (self.fragments / "+x.docs.md").write_text("Doc fix.\n", encoding="utf-8")

        self._build()

        self.assertEqual(
            sorted(p.name for p in self.fragments.iterdir()),
            [".gitkeep", "_template.md"],
        )

    def test_misnamed_fragment_is_an_error(self):
        """
        By default `towncrier build` skips a fragment whose type it does
        not know: `+x.fix.md` instead of `+x.fixed.md` would vanish from
        the release notes without a word.
        """
        (self.fragments / "+x.fix.md").write_text("Lost.\n", encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-m", "towncrier", "build", "--draft",
             "--version", "0.0.0", "--dir", str(self.root)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("+x.fix.md", result.stdout + result.stderr)

    def test_section_order_follows_the_historical_headings(self):
        """
        The hand-written entries list sections as Added, Changed, Fixed,
        Docs, Known limitations. The order comes from the
        [[tool.towncrier.type]] array, not from the fragment names.
        """
        for name in ("limitations", "docs", "fixed", "changed", "added"):
            (self.fragments / f"+x.{name}.md").write_text(f"{name}.\n", encoding="utf-8")

        changelog = self._build()

        headings = re.findall(r"^### (.+)$", changelog, re.MULTILINE)
        self.assertEqual(
            headings,
            ["Added", "Changed", "Fixed", "Docs", "Known limitations", "Fixed"],
        )


if __name__ == "__main__":
    unittest.main()
