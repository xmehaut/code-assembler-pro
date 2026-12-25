"""
The content of a file must never be taken for the structure of the snapshot.

Up to 4.7.1, a Markdown file with a code block, then a heading like
"### `src/app.py`" and its code, came back cut at the first block, with an
"[OK]". Worse, if the project did have a src/app.py, it was replaced by the
example the guide gave of it. And a project documenting this tool's own
metadata marker, this one for instance, could not be rebuilt at all.
"""

import io
import json
import os
import random
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

# Add src to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from code_assembler.config import AssemblerConfig
from code_assembler.core import CodebaseAssembler
from code_assembler.delta import get_delta
from code_assembler.rebuilder import CodebaseRebuilder
from code_assembler.snapshot import GUARD, fence_for, find_metadata

APP = "def main():\n    return 'the real one'\n"

GUIDE = """\
# Guide

```bash
pip install app
```

Then edit this file:

### `p/src/app.py`

```python
print("an example")
```

And run it.
"""


class SnapshotTestCase(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.cwd = os.getcwd()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self.cwd)
        shutil.rmtree(self.tmp)

    def _assemble(self, files, extensions=(".py", ".md"), **options):
        """Snapshot of {path in p/: text}."""
        shutil.rmtree("p", ignore_errors=True)
        for name, text in files.items():
            path = Path("p", name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        with redirect_stderr(io.StringIO()):
            return CodebaseAssembler(AssemblerConfig(
                paths=["p"], extensions=list(extensions), output_file="s.md",
                show_progress=False, **options)).assemble()

    def _rebuild(self, snapshot):
        """({path in p/: text}, messages, files that differ)"""
        Path("s.md").write_text(snapshot, encoding="utf-8")
        shutil.rmtree("out", ignore_errors=True)
        rebuilder = CodebaseRebuilder("s.md", "out")
        _, messages = rebuilder.rebuild()
        root = Path("out", "p")
        files = {path.relative_to(root).as_posix(): path.read_bytes().decode("utf-8")
                 for path in root.rglob("*") if path.is_file()}
        return files, messages, rebuilder.differing

    def _assert_round_trip(self, files, **options):
        rebuilt, messages, differing = self._rebuild(self._assemble(files, **options))
        self.assertEqual(rebuilt, files)
        self.assertEqual((messages, differing), ([], []))


class TestUnmodifiedDocuments(SnapshotTestCase):

    def test_a_guide_quoting_a_file_is_not_cut(self):
        """13 lines came back as 3, with an "[OK]"."""
        self._assert_round_trip({"guide.md": GUIDE})

    def test_a_file_is_not_replaced_by_the_example_a_guide_gives_of_it(self):
        self._assert_round_trip({"guide.md": GUIDE, "src/app.py": APP})

    def test_a_file_is_not_replaced_by_the_example_a_readme_gives_of_it(self):
        """The README is only shown for context (.py files are assembled):
        it is plain text, without a fence around it."""
        files = {"README.md": GUIDE, "src/app.py": APP}
        rebuilt, messages, differing = self._rebuild(self._assemble(files, extensions=[".py"]))
        self.assertEqual(rebuilt, {"src/app.py": APP})
        self.assertEqual((messages, differing), ([], []))

    def test_a_readme_with_an_open_fence_does_not_hide_the_next_file(self):
        readme = "# App\n\n### `p/src/app.py`\n\n```python\nnever closed\n"
        files = {"README.md": readme, "a.py": "A = 1\n", "src/app.py": APP}
        rebuilt, messages, _ = self._rebuild(self._assemble(files, extensions=[".py"]))
        self.assertEqual(rebuilt, {"a.py": "A = 1\n", "src/app.py": APP})
        self.assertEqual(messages, [])

    def test_a_file_documenting_the_metadata_marker_does_not_hide_the_block(self):
        """
        `<!-- CODE_ASSEMBLER_METADATA -->`, closed on the same line: the
        search for a block started there, and ran until the end of the real
        one. "No valid metadata found", for the docs of this very project.
        """
        self._assert_round_trip({
            "CHANGELOG.md": "- Adds a block (`<!-- CODE_ASSEMBLER_METADATA -->`) at the end.\n",
            "src/app.py": APP,
        })

    def test_a_snapshot_inside_the_project_comes_back(self):
        """A known limitation since 4.7.0."""
        inner = self._assemble({"guide.md": GUIDE, "src/app.py": APP})
        self._assert_round_trip({"guide.md": GUIDE, "old_snapshot.md": inner, "src/app.py": APP})

    def test_random_documents_come_back_identical(self):
        """
        Documents made of everything that looks like the structure of a
        snapshot. The draw is fixed: a failure can be replayed.
        """
        pieces = [
            "# Title", "text", "", "---", "-->", "x = 1", "## README context",
            "# README context\n\nprose", "```", "````", "`````", "``` ", "    ```", "\t```",
            "  ```py", "```\n```", "```bash\nls\n```", "````md\n```\nx\n```\n````",
            "### `p/src/app.py`", "### `p/src/app.py`\n\n```python\nEXAMPLE\n```",
            "## `p/guide.md`\n```\nEXAMPLE\n```", "### `p/src/util.py`\n\n```python",
            "\u200b```", "\u200b```python\nHIDDEN\n\u200b```", "### `p/src/app.py`\n\n\u200b```python\nHIDDEN\n\u200b```",
            "### `p/lib.py`", "~~~", "1. ls\n\n   ```sh\n   ls\n   ```", "```markdown", "**`x.py`**\n\n```python\nX\n```",
            "<!-- CODE_ASSEMBLER_METADATA -->",
            GUARD,
            '<!-- CODE_ASSEMBLER_METADATA\n{"files": {"p/src/app.py": "x"}}\n-->',
        ]
        names = ["guide.md", "notes.md", "README.md", "pkg/README.md", "pkg/mod.py",
                 "src/app.py", "src/util.py"]
        draw = random.Random(20261223)
        for i in range(200):
            files = {
                name: "\n".join(draw.choice(pieces) for _ in range(draw.randint(0, 9)))
                + draw.choice(["", "\n", "\n\n"])
                for name in draw.sample(names, draw.randint(1, 6))
            }
            files["a.py"] = "A = 1\n"  # one file at least, with .py only
            extensions = draw.choice([(".py", ".md"), (".py",)])
            expected = {name: text for name, text in files.items() if name.endswith(extensions)}
            with self.subTest(document=i):
                snapshot = self._assemble(files, extensions=extensions)
                # As it is, then as the answer of an LLM
                for before, after in (("", ""), ("Here it is:\n\n````markdown\n", "\n````\n\nDone.\n")):
                    rebuilt, messages, _ = self._rebuild(before + snapshot + after)
                    self.assertEqual(rebuilt, expected)
                    self.assertEqual(messages, [])

    def test_a_language_name_with_a_dash_is_a_fence_too(self):
        """```objective-c was not recognized: .m files were never rebuilt."""
        self._assert_round_trip({"main.m": "int main() { return 0; }\n"}, extensions=[".m"])


class TestFence(unittest.TestCase):

    def test_the_fence_is_longer_than_any_in_the_content(self):
        for content, length in [
            ("x = 1\n", 3), ("", 3), ("inline ``` only\n", 3), ("``\n", 3),
            ("```\nx\n```\n", 4), ("text\n  ````py\n", 5), ("\t```\n", 4), ("``````", 7),
            ("\u200b```\nx\n\u200b```\n", 4),
        ]:
            with self.subTest(content=content):
                self.assertEqual(fence_for(content), "`" * length)


class TestEditedSnapshots(SnapshotTestCase):
    """What an LLM does to a snapshot. No hash helps for the file it edited:
    its content must be right, or the message must say that it may not be."""

    def _edit(self, snapshot, old, new):
        self.assertEqual(snapshot.count(old), 1, old)
        return snapshot.replace(old, new)

    def test_only_the_edit_shows_in_a_guide_quoting_a_file(self):
        snapshot = self._assemble({"guide.md": GUIDE, "src/app.py": APP})
        rebuilt, messages, differing = self._rebuild(
            self._edit(snapshot, "And run it.", "And run it twice."))
        self.assertEqual(rebuilt, {
            "guide.md": GUIDE.replace("And run it.", "And run it twice."), "src/app.py": APP})
        self.assertEqual((messages, differing), ([], ["p/guide.md"]))

    def test_an_edited_file_quoted_elsewhere_is_told_from_the_example(self):
        """By a guide, which has a longer fence, or by a README, which ends
        with a "---" line."""
        for extensions in ((".py", ".md"), (".py",)):
            with self.subTest(extensions=extensions):
                snapshot = self._assemble(
                    {"README.md": GUIDE, "src/app.py": APP}, extensions=extensions)
                rebuilt, messages, differing = self._rebuild(
                    self._edit(snapshot, "'the real one'", "'edited'"))
                self.assertEqual(rebuilt["src/app.py"], APP.replace("'the real one'", "'edited'"))
                self.assertEqual((messages, differing), ([], ["p/src/app.py"]))

    def test_an_edit_is_not_lost_when_the_original_content_is_quoted_elsewhere(self):
        """
        An LLM fills an empty `__init__.py`, and a guide shows an empty one.
        The hash of the original was found in the guide, so the original was
        written instead of the edit, without a word. 4.7.1 kept the edit.
        """
        quote = "### `p/src/__init__.py`\n\n```python\n```\n\nEnd.\n"
        for quoting, title, extensions in (
            ("zguide.md", "# Doc\n\n", [".py", ".md"]),
            ("guide.md", "# Doc\n\n", [".py", ".md"]),
            ("README.md", "# Doc\n\n", [".py"]),
            ("README.md", "# Doc\n\n", [".py", ".md"]),
            ("README.md", "# Doc\n\n---\n\n", [".py"]),  # out of the README, it seems
        ):
            with self.subTest(quoting=quoting, title=title, extensions=extensions):
                files = {quoting: title + quote, "src/__init__.py": "", "src/app.py": APP}
                snapshot = self._assemble(files, extensions=extensions)
                self.assertEqual(self._rebuild(snapshot)[1:], ([], []))

                start = snapshot.rindex("#### `p/src/__init__.py`\n\n```python\n")
                start = snapshot.index("```python\n", start) + len("```python\n")
                rebuilt, messages, differing = self._rebuild(
                    snapshot[:start] + "from .app import main\n" + snapshot[start:])
                self.assertEqual(rebuilt["src/__init__.py"], "from .app import main\n")
                self.assertEqual((messages, differing), ([], ["p/src/__init__.py"]))

    def test_a_file_quoted_word_for_word_survives_an_edit_of_the_readme(self):
        readme = f"# App\n\n---\n\n### `p/src/app.py`\n\n```python\n{APP}\n```\n\nEnd.\n"
        files = {"README.md": readme, "src/app.py": APP}
        snapshot = self._assemble(files, extensions=[".py"])
        # Taking the example out of the README looks like removing the file:
        # the block that is left may be its example. It is written, and said
        for edited, warned in ((snapshot, False), (snapshot.replace(readme, "# App\n", 1), True),
                               (snapshot.replace("End.", "The end.", 1), False)):
            rebuilt, messages, differing = self._rebuild(edited)
            self.assertEqual((rebuilt, differing), ({"src/app.py": APP}, []))
            self.assertEqual(messages, [
                "Warning: p/src/app.py: the snapshot had 2 blocks with its content, and only 1 "
                "left. Delete the file if it was removed on purpose."] if warned else [])

    def test_a_file_left_out_by_the_llm_is_not_replaced_by_an_example(self):
        """The guide is edited too, so its hash no longer says that what it
        quotes is its content. src/app.py is missing, and reported."""
        for extensions in ((".py", ".md"), (".py",)):
            with self.subTest(extensions=extensions):
                snapshot = self._assemble(
                    {"README.md": GUIDE, "src/app.py": APP}, extensions=extensions)
                start = snapshot.index(f"```python\n{APP}")
                start = snapshot.rindex("#### `p/src/app.py`", 0, start)
                end = snapshot.index("```\n", snapshot.index(APP)) + 4
                # Twice in the first case: a README is a context and a file
                rebuilt, messages, _ = self._rebuild(
                    (snapshot[:start] + snapshot[end:]).replace("And run it.", "And run it twice."))
                self.assertNotIn("src/app.py", rebuilt)
                self.assertEqual(messages, ["Content not found for: p/src/app.py"])

    def test_two_possible_places_for_an_edited_file_is_an_error(self):
        """The LLM explains its change with a header and a code block of its
        own. Better a missing file than the wrong one."""
        snapshot = self._assemble({"a.py": "A = 1\n", "src/app.py": APP})
        snapshot = self._edit(snapshot, "'the real one'", "'edited'")
        snapshot = snapshot.replace(
            "source files follow below.",
            "source files follow below.\n\n### `p/src/app.py`\n\n```python\nchanged\n```\n", 1)
        rebuilt, messages, _ = self._rebuild(snapshot)
        self.assertEqual(rebuilt, {"a.py": "A = 1\n"})
        self.assertEqual(len(messages), 1)
        self.assertIn("Not written: p/src/app.py", messages[0])

    def test_a_code_block_added_without_a_longer_fence_is_kept_and_reported(self):
        """The first fence no longer closes the file. Cutting there would
        lose the end of it without a word."""
        docs = "# Notes\n\nNothing yet.\n"
        added = "# Notes\n\n```bash\nls\n```\n\nThat is all.\n"
        snapshot = self._assemble({"notes.md": docs, "z.py": "Z = 1\n"})
        rebuilt, messages, _ = self._rebuild(self._edit(snapshot, docs, added))
        self.assertEqual(rebuilt, {"notes.md": added, "z.py": "Z = 1\n"})
        self.assertEqual(len(messages), 1)
        self.assertIn("p/notes.md", messages[0])
        self.assertIn("where it ends is not clear", messages[0])

    def test_an_unmodified_file_survives_shortened_fences(self):
        """An LLM writing ``` where there was ````."""
        docs = "# Notes\n\n```bash\nls\n```\n\nThat is all.\n"
        snapshot = self._assemble({"notes.md": docs, "z.py": "Z = 1\n"})
        self.assertEqual(snapshot.count("````"), 2)
        rebuilt, messages, differing = self._rebuild(snapshot.replace("````", "```"))
        self.assertEqual(rebuilt, {"notes.md": docs, "z.py": "Z = 1\n"})
        self.assertEqual((messages, differing), ([], []))

    def test_a_lost_closing_fence_does_not_swallow_the_next_file(self):
        snapshot = self._assemble({"a.py": "A = 1\n", "src/app.py": APP})
        snapshot = self._edit(snapshot, "A = 1\n\n```\n", "A = 2\n")
        rebuilt, messages, _ = self._rebuild(snapshot)
        self.assertEqual(rebuilt, {"src/app.py": APP})
        self.assertEqual(messages, ["Not written: p/a.py. Closing fence not found."])

    def test_the_marker_quoted_after_the_real_block_is_ignored(self):
        """An LLM ends its answer by mentioning the block it kept."""
        snapshot = self._assemble({"src/app.py": APP})
        for comment in ("I kept `<!-- CODE_ASSEMBLER_METADATA -->` as it was.",
                        "<!-- CODE_ASSEMBLER_METADATA\n{...}\n-->",
                        '<!-- CODE_ASSEMBLER_METADATA\n{"version": "4.8"}\n-->'):
            with self.subTest(comment=comment):
                edited = f"{snapshot}\n\n{comment}\n"
                self.assertEqual(self._rebuild(edited), ({"src/app.py": APP}, [], []))
                Path("s.md").write_text(edited, encoding="utf-8")
                files = {str(Path("p/src/app.py").resolve())}
                self.assertEqual(get_delta("s.md", files), (set(), set(), set()))

    def test_the_command_line_lists_the_files_that_differ(self):
        """Not an error, but the user must see a file they didn't edit."""
        from code_assembler.cli import main
        snapshot = self._assemble({"a.py": "A = 1\n", "b.py": "B = 1\n"})
        Path("s.md").write_text(self._edit(snapshot, "B = 1", "B = 2"), encoding="utf-8")
        out = io.StringIO()
        with patch.object(sys, "argv", ["code-assembler", "--rebuild", "s.md", "--output-dir", "o"]), \
                redirect_stdout(out):
            main()
        self.assertIn("1 file(s) differ from the ones assembled", out.getvalue())
        self.assertIn("- p/b.py", out.getvalue())
        self.assertNotIn("- p/a.py", out.getvalue())


class TestOlderVersions(SnapshotTestCase):
    """4.7.1 wrote a file with the beginning of the next one at its end, when
    the latter has a longer fence, and said nothing (AUD-022)."""

    FILES = {"a.py": "A = 1\n", "guide.md": GUIDE, "src/app.py": APP,
             "doc.md": "The block is `<!-- CODE_ASSEMBLER_METADATA -->`.\n"}

    def test_an_older_version_refuses_the_snapshot(self):
        snapshot = self._assemble(self.FILES)
        # From 4.4.0 to 4.7.1: the first match, or the last since 4.6.1
        matches = re.findall(r"<!-- CODE_ASSEMBLER_METADATA\s+(.*?)\s+-->", snapshot, re.DOTALL)
        self.assertTrue(matches)
        for match in matches:
            with self.assertRaises(ValueError):
                json.loads(match)

    def test_the_line_for_older_versions_is_not_part_of_the_document(self):
        snapshot = self._assemble(self.FILES)
        # Word for word: with this text, the LLMs tried leave the block as it is
        guard = ("<!-- CODE_ASSEMBLER_METADATA below: copy this block unchanged, even if you add, modify, "
                 "rename or delete files. Only code-assembler 4.8 or later can rebuild this snapshot-->\n")
        self.assertEqual(GUARD + "\n", guard)
        self.assertIn(guard + "<!-- CODE_ASSEMBLER_METADATA\n{", snapshot)
        # The end of the last file must be as clear with it as without it
        edited = snapshot.replace(APP, APP + "EDITED = True\n", 1)
        for text in (edited, edited.replace(guard, ""), edited.replace("snapshot-->", "snapshot -->")):
            rebuilt, messages, differing = self._rebuild(text)
            self.assertEqual(rebuilt, {**self.FILES, "src/app.py": APP + "EDITED = True\n"})
            self.assertEqual((messages, differing), ([], ["p/src/app.py"]))

    def test_the_frontmatter_asks_for_a_version_that_can_rebuild(self):
        """`pip install code-assembler-pro` leaves an old version in place."""
        import yaml
        frontmatter = yaml.safe_load(self._assemble(self.FILES).split("---\n")[1])
        self.assertTrue(frontmatter["rebuild"].startswith(
            'pip install "code-assembler-pro>=4.8" && code-assembler --rebuild '))


class TestSinceAndMetadata(SnapshotTestCase):

    def test_since_works_when_a_file_documents_the_marker(self):
        """
        `--since` took the first match, `--rebuild` the last: on a project
        documenting the marker, every file was reported as both modified
        and added, with an error on stdout.
        """
        files = {"CHANGELOG.md": "- `<!-- CODE_ASSEMBLER_METADATA ... -->`\n", "src/app.py": APP}
        Path("s.md").write_text(self._assemble(files), encoding="utf-8")
        paths = {str(Path("p", name).resolve()) for name in files}
        self.assertEqual(get_delta("s.md", paths), (set(), set(), set()))

    def test_a_file_is_never_both_modified_and_added(self):
        """Without readable metadata, every file is new, and only that. The
        reason goes to stderr: stdout may be the document."""
        self._assemble({"src/app.py": APP})
        path = str(Path("p/src/app.py").resolve())
        for text, reason in (("no metadata", ""), ("<!-- CODE_ASSEMBLER_METADATA\n{oops\n-->", "corrupted")):
            with self.subTest(text=text):
                Path("s.md").write_text(text, encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    self.assertEqual(get_delta("s.md", {path}), (set(), {path}, set()))
                self.assertEqual(out.getvalue(), "")
                self.assertIn(reason, err.getvalue())

    def test_a_4_7_snapshot_only_benefits_from_the_metadata_search(self):
        """Its fences can't be trusted: read as before, but the block is
        found even if a file documents the marker."""
        snapshot = self._assemble({
            "CHANGELOG.md": "- `<!-- CODE_ASSEMBLER_METADATA -->`\n", "src/app.py": APP})
        start, metadata = find_metadata(snapshot)
        del metadata["formats"], metadata["hashes"], metadata["check"]
        document = re.sub(r'(?m)^generator_version: ".*"$', 'generator_version: "4.7.1"',
                          snapshot[:start], count=1)
        rebuilt, messages, differing = self._rebuild(
            f"{document}<!-- CODE_ASSEMBLER_METADATA\n{json.dumps(metadata)}\n-->")
        self.assertEqual(set(rebuilt), {"CHANGELOG.md", "src/app.py"})
        self.assertEqual(rebuilt["src/app.py"].replace("\r\n", "\n"), APP)
        self.assertEqual((messages, differing), ([], []))


if __name__ == "__main__":
    unittest.main()
