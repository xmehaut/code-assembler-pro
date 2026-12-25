"""
Files added or renamed by an LLM in the snapshot it gives back: `--rebuild`
ignored them without a word (AUD-020). Then any other code block that it adds.
"""
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO, TextIOWrapper
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from code_assembler import cli
from code_assembler.core import assemble_codebase
from code_assembler.rebuilder import CodebaseRebuilder
from code_assembler.snapshot import find_metadata

FILES = {"src/a.py": "A = 1\n", "src/z.py": "Z = 1\n"}


def block(path, content="NEW = 1\n", fence="```"):
    return f"### `{path}`\n\n{fence}python\n{content}\n{fence}\n\n"


NEW = block("src/new.py")


class AddedFilesTestCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(os.path.realpath(temporary.name))
        self.addCleanup(os.chdir, os.getcwd())
        (self.root / "p").mkdir()
        os.chdir(self.root / "p")
        self.output = self.root / "rebuilt"

    def assemble(self, files=None, paths=("src",), extensions=(".py",)):
        for name, text in (FILES if files is None else files).items():
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_text(text, encoding="utf-8", newline="")
        with redirect_stderr(StringIO()):
            return assemble_codebase(list(paths), list(extensions), output=str(self.root / "s.md"),
                                     show_progress=False)

    def rebuild(self, snapshot, dry_run=False):
        """(files written, messages)"""
        edited = self.root / "edited.md"
        edited.write_text(snapshot, encoding="utf-8", newline="")
        self.rebuilder = CodebaseRebuilder(str(edited), str(self.output), dry_run)
        with redirect_stdout(StringIO()):
            _, messages = self.rebuilder.rebuild()
        return {p.relative_to(self.output).as_posix(): p.read_text(encoding="utf-8")
                for p in self.output.rglob("*") if p.is_file()}, messages

    def insert(self, snapshot, text, before="### `src/z.py`"):
        """Before the last `before`: the block, not an example of it."""
        i = snapshot.rindex(before)
        return snapshot[:i] + text + snapshot[i:]


class TestAddedFiles(AddedFilesTestCase):
    def test_a_new_file_is_written_and_announced(self):
        snapshot = self.assemble()
        end = snapshot.index("\n\n<!-- CODE_ASSEMBLER_METADATA")
        for name, edited in {
            "between two files": self.insert(snapshot, NEW),
            "before the first": self.insert(snapshot, NEW, before="### `src/a.py`"),
            "after the last": snapshot[:end] + "\n" + NEW + snapshot[end:],
        }.items():
            with self.subTest(position=name):
                files, messages = self.rebuild(edited)
                self.assertEqual(files, {**FILES, "src/new.py": "NEW = 1\n"})
                self.assertEqual((messages, self.rebuilder.missing), ([], 0))
                self.assertEqual((self.rebuilder.new, self.rebuilder.differing), (["src/new.py"], []))

    def test_a_modified_file_does_not_swallow_the_new_one_after_it(self):
        snapshot = self.insert(self.assemble(), NEW).replace("A = 1", "A = 2")
        files, messages = self.rebuild(snapshot)
        self.assertEqual(files, {"src/a.py": "A = 2\n", "src/z.py": "Z = 1\n", "src/new.py": "NEW = 1\n"})
        self.assertEqual((messages, self.rebuilder.differing), ([], ["src/a.py"]))

    def test_several_new_files_and_prose_between_them(self):
        snapshot = self.insert(self.assemble(), (
            "The new helpers:\n\n" + NEW + block("src/d/two.py", "TWO = 2\n") + "\n### `docs/`\n\n"
            + block("docs/new.md", "# New\n\n```bash\nls\n```\n\n### `src/a.py`\n\n```python\nEXAMPLE\n```\n", "````")))
        files, _ = self.rebuild(snapshot)
        self.assertEqual(self.rebuilder.new, ["src/new.py", "src/d/two.py", "docs/new.md"])
        self.assertEqual({k: v for k, v in files.items() if k in FILES}, FILES)
        self.assertTrue(files["docs/new.md"].endswith("EXAMPLE\n```\n"))
        self.assertEqual(self.rebuilder.missing, 0)

    def test_the_command_line(self):
        snapshot = self.root / "edited.md"
        snapshot.write_text(self.insert(self.assemble(), NEW), encoding="utf-8")
        with patch("sys.argv", ["code-assembler", "--rebuild", str(snapshot), "--output-dir", str(self.output)]), \
                redirect_stdout(StringIO()) as out:
            cli.main()  # no SystemExit: exit code 0
        self.assertIn("New file, not in the original snapshot: src/new.py", out.getvalue())
        self.assertIn("3 file(s) reconstructed", out.getvalue())

    def test_the_number_of_files_may_be_updated_or_not(self):
        snapshot = self.insert(self.assemble(), NEW)
        self.assertIn("\nfiles: 2\n", snapshot)
        self.assertEqual(self.rebuild(snapshot.replace("\nfiles: 2\n", "\nfiles: 3\n"))[1], [])
        self.assertEqual(self.rebuilder.missing, 0)

    def test_after_a_renaming_the_old_name_is_missing(self):
        snapshot = self.assemble().replace("### `src/a.py`", "### `src/b.py`")
        files, messages = self.rebuild(snapshot)
        self.assertEqual(files, {"src/b.py": "A = 1\n", "src/z.py": "Z = 1\n"})
        self.assertEqual(messages, ["Content not found for: src/a.py"])
        self.assertEqual((self.rebuilder.new, self.rebuilder.missing), (["src/b.py"], 1))

    def test_the_common_climb_is_removed_from_a_new_path_too(self):
        self.assemble()
        (self.root / "elsewhere").mkdir()
        os.chdir(self.root / "elsewhere")
        snapshot = self.insert(
            self.assemble({}, ["../p/src"]), block("../p/src/new.py") + block("../../evil.py"),
            before="### `../p/src/z.py`")
        files, messages = self.rebuild(snapshot)
        self.assertEqual(set(files), {"p/src/a.py", "p/src/z.py", "p/src/new.py"})
        self.assertEqual(len(messages), 1)
        self.assertIn("../../evil.py", messages[0])

    def test_a_dry_run_writes_nothing(self):
        files, _ = self.rebuild(self.insert(self.assemble(), NEW), dry_run=True)
        self.assertEqual((files, self.rebuilder.new, self.rebuilder.missing), ({}, ["src/new.py"], 0))


class TestNewFilesNotWritten(AddedFilesTestCase):
    def assert_not_written(self, snapshot, path, reason):
        files, messages = self.rebuild(snapshot)
        self.assertEqual({k: v for k, v in files.items() if k in FILES}, FILES)
        self.assertEqual((self.rebuilder.new, self.rebuilder.missing), ([], 0))
        self.assertEqual(self.rebuilder.new_not_written, 1)
        self.assertEqual(len(messages), 1)
        self.assertIn(path, messages[0])
        self.assertIn(reason, messages[0])
        return files

    def test_a_path_that_is_refused(self):
        snapshot = self.assemble()
        for path in ("../evil.py", "/evil.py", "C:/evil.py"):
            with self.subTest(path=path):
                files = self.assert_not_written(
                    self.insert(snapshot, block(path)), path, "Security skip")
                self.assertEqual(files, FILES)

    def test_a_file_that_already_exists_is_not_replaced(self):
        snapshot = self.insert(self.assemble(), NEW)
        (self.output / "src").mkdir(parents=True)
        (self.output / "src" / "new.py").write_text("MINE = 1\n", encoding="utf-8")
        files = self.assert_not_written(snapshot, "src/new.py", "already has a file of this name")
        self.assertEqual(files["src/new.py"], "MINE = 1\n")

    def test_the_same_rebuild_can_be_run_again(self):
        """The file that exists is the one written the first time."""
        snapshot = self.insert(self.assemble(), NEW)
        for _ in range(2):
            self.assertEqual(self.rebuild(snapshot)[1], [])
            self.assertEqual((self.rebuilder.new, self.rebuilder.missing), (["src/new.py"], 0))

    def test_several_blocks_with_the_same_path(self):
        self.assert_not_written(
            self.insert(self.assemble(), NEW + block("src/new.py", "OTHER = 1\n")),
            "src/new.py", "Several blocks have this path")

    def test_a_block_without_an_end(self):
        snapshot = self.assemble()
        end = snapshot.index("\n\n<!-- CODE_ASSEMBLER_METADATA")
        self.assert_not_written(
            snapshot[:end] + "\n### `src/new.py`\n\n```python\nNEW = 1\n" + snapshot[end:],
            "src/new.py", "Closing fence not found")

    def test_a_new_file_with_a_code_block_and_no_longer_fence(self):
        """The language tells the fences that open a block from the others."""
        text = "# New\n\n```bash\nls\n```\n\nEnd.\n"
        snapshot = self.insert(self.assemble(), block("docs/new.md", text)).replace("A = 1", "A = 2")
        files, messages = self.rebuild(snapshot)
        self.assertEqual(files, {"src/a.py": "A = 2\n", "src/z.py": "Z = 1\n", "docs/new.md": text})
        self.assertEqual(len(messages), 2)  # it asks to check both, all the same
        for path, message in zip(("src/a.py", "docs/new.md"), messages):
            self.assertIn(f"{path}: where it ends is not clear", message)

    def test_a_new_file_taken_for_the_end_of_another_is_named(self):
        """Its own code blocks close its fence, so nothing tells it from an
        example added to the file before it."""
        new = block("docs/new.md", "# New\n\n```\nls\n```\n\nEnd.\n")
        snapshot = self.insert(self.assemble(), new).replace("A = 1", "A = 2")
        _, messages = self.rebuild(snapshot)
        self.assertEqual(len(messages), 1)
        self.assertIn("src/a.py", messages[0])
        self.assertIn("new files: docs/new.md", messages[0])


class TestQuotesAreNotNewFiles(AddedFilesTestCase):
    """A README is shown for context as plain text, headings and code blocks
    included. The assembly records those that look like a file."""

    README = (
        "# App\n\n### `src/example.py`\n\n```python\nEXAMPLE\n```\n\n---\n\n"
        "### `src/after_a_rule.py`\n\n```python\nEXAMPLE\n```\n\n"
        "### `src/never_closed.py`\n\n```python\n### `src/nested.py`\n\n```python\nEXAMPLE\n")

    def test_the_examples_of_a_readme_are_recorded(self):
        snapshot = self.assemble({**FILES, "src/README.md": self.README})
        quoted = find_metadata(snapshot)[1]["quoted"]
        self.assertEqual(quoted, ["src/example.py", "src/after_a_rule.py", "src/never_closed.py",
                                  "src/nested.py"])
        self.assertEqual(self.rebuild(snapshot), (FILES, []))
        self.assertEqual(self.rebuilder.new, [])

        files, messages = self.rebuild(self.insert(snapshot, NEW))
        self.assertEqual((files, messages), ({**FILES, "src/new.py": "NEW = 1\n"}, []))

    def test_nothing_is_recorded_without_an_example(self):
        """The examples of a file that is assembled are inside its block."""
        for files, extensions in ((FILES, (".py",)), ({**FILES, "src/guide.md": self.README}, (".py", ".md"))):
            with self.subTest(extensions=extensions):
                snapshot = self.assemble(files, extensions=extensions)
                self.assertNotIn("quoted", find_metadata(snapshot)[1])
                self.assertEqual(self.rebuild(snapshot), (files, []))

    def test_a_new_file_with_the_path_of_an_example_is_reported(self):
        """An LLM creates the file that the README describes."""
        snapshot = self.insert(
            self.assemble({**FILES, "src/README.md": self.README}), block("src/example.py"))
        files, messages = self.rebuild(snapshot)
        self.assertEqual((files, self.rebuilder.missing, self.rebuilder.new_not_written), (FILES, 0, 1))
        self.assertIn("src/example.py", messages[0])
        self.assertIn("example that a README", messages[0])

    def test_a_file_left_out_is_not_replaced_by_the_example_of_a_readme(self):
        """The example comes after a rule, so it doesn't look like a part of
        the README."""
        readme = "# App\n\n---\n\n### `src/a.py`\n\n```python\nEXAMPLE\n```\n"
        snapshot = self.assemble({**FILES, "src/README.md": readme})
        self.assertEqual(self.rebuild(snapshot), (FILES, []))
        self.output = self.root / "rebuilt2"
        start, end = snapshot.rindex("### `src/a.py`"), snapshot.rindex("### `src/z.py`")
        files, messages = self.rebuild(snapshot[:start] + snapshot[end:])
        self.assertEqual((files, messages), ({"src/z.py": "Z = 1\n"}, ["Content not found for: src/a.py"]))


LOST = "```python\nLOST = 1\n```\n"


class TestNoCodeBlockIsLost(AddedFilesTestCase):
    """
    An LLM doesn't always write the heading of a new file as asked, nor at the
    right place. The block was ignored, with exit code 0.
    """

    README = (
        "# App\n\n```bash\nls\n```\n\n1. Then:\n\n   ```bash\n   pwd\n   ```\n\n---\n\n"
        "~~~\ntildes\n~~~\n\n**`src/shown.py`**\n\n```python\nSHOWN = 1\n```\n\n```\nnever closed\n")

    EXACT = {"as asked": "### `src/new.py`\n\n", "no blank line": "### `src/new.py`\n",
             "another level": "##### `src/new.py`\n\n"}
    OTHERS = {
        "a suffix": "### `src/new.py` (new file)\n\n", "no backticks": "### src/new.py\n\n",
        "bold": "**src/new.py**\n\n", "bold and backticks": "**`src/new.py`**\n\n",
        "a colon": "### `src/new.py`:\n\n", "a prefix": "### File: `src/new.py`\n\n",
        "an emoji": "### \U0001f195 `src/new.py`\n\n", "no heading": "`src/new.py`\n\n",
        "prose in between": "### `src/new.py`\n\nA helper.\n\n",
        "two blank lines": "### `src/new.py`\n\n\n", "nothing": "",
    }

    def places(self, snapshot, text):
        """`text` everywhere an LLM may put it, in what it gives back."""
        end = snapshot.index("\n\n<!-- CODE_ASSEMBLER_METADATA")
        inside = self.insert(snapshot, text + "\n")
        return {
            "before the frontmatter": "Here:\n\n" + text + "\n" + snapshot,
            "between two files": inside,
            "after the last": snapshot[:end] + "\n\n" + text + snapshot[end:],
            "after the metadata": snapshot + "\n\n" + text,
            "after the metadata, then prose": snapshot + "\n\nHere:\n\n" + text + "\nRun it.\n",
            "in a block": "Here:\n\n```markdown\n" + inside + "\n```\n\nDone.\n",
            "at the end of a block": "````markdown\n" + snapshot + "\n\n" + text + "````\n",
            "in its own block": snapshot + "\n\nHere:\n\n````markdown\n" + text + "````\n\nDone.\n",
        }

    def assert_reported(self, snapshot, expected=FILES, line="```python\nLOST = 1"):
        """A single code block, by the number of its first line."""
        files, messages = self.rebuild(snapshot)
        self.assertEqual(files, expected)
        self.assertEqual((self.rebuilder.missing, len(self.rebuilder.unused)), (0, 1), messages)
        number = snapshot[:snapshot.index(line)].count("\n") + 1
        self.assertIn(f"Line {number}: ", messages[-1])
        return messages

    def test_a_file_as_asked_is_read_wherever_it_is(self):
        snapshot = self.assemble({**FILES, "src/README.md": self.README})
        for title, heading in self.EXACT.items():
            for place, edited in self.places(snapshot, heading + "```python\nNEW = 1\n\n```\n").items():
                with self.subTest(title=title, place=place):
                    self.assertEqual(self.rebuild(edited), ({**FILES, "src/new.py": "NEW = 1\n"}, []))
                    self.assertEqual(self.rebuilder.new, ["src/new.py"])
                    self.assertEqual((self.rebuilder.missing, self.rebuilder.unused), (0, []))
                    (self.output / "src" / "new.py").unlink()

    def test_any_other_code_block_is_reported(self):
        snapshot = self.assemble({**FILES, "src/README.md": self.README})
        for title, heading in self.OTHERS.items():
            for place, edited in self.places(snapshot, heading + LOST).items():
                with self.subTest(title=title, place=place):
                    alone = place != "in its own block"
                    message = self.assert_reported(edited, line=LOST if alone else "````markdown")[0]
                    self.assertIn("### `path/to/file`", message)
                    if heading and alone:
                        self.assertIn(heading.split("\n")[0], message)
        for name, text in {
            "tildes": "~~~python\nLOST = 1\n~~~\n", "in a list": "1. New:\n\n   ```python\n   LOST = 1\n   ```\n",
            "an empty file": "**src/__init__.py**\n\n```python\n```\n",
            "never closed": "**src/new.py**\n\n```python\nLOST = 1\n",
            "path after the fence": "```python src/new.py\nLOST = 1\n```\n",
        }.items():
            with self.subTest(text=name):
                line = next(x for x in text.split("\n") if x.strip().startswith(("```", "~~~")))
                edited = self.insert(snapshot, text + "\n")
                self.assert_reported(edited, line=line + text.split(line)[1][:5])

    def test_the_command_line(self):
        snapshot = self.root / "edited.md"
        snapshot.write_text(self.assemble() + "\n\n**src/new.py**\n\n" + LOST, encoding="utf-8")
        with patch("sys.argv", ["code-assembler", "--rebuild", str(snapshot), "--output-dir", str(self.output)]), \
                redirect_stdout(StringIO()) as out, self.assertRaises(SystemExit) as stop:
            cli.main()
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("**src/new.py**", out.getvalue())
        self.assertIn("1 code block(s) or heading(s) not used", out.getvalue())

    def test_a_title_that_the_console_cannot_print(self):
        """An emoji in a heading stopped everything, on a Windows console."""
        snapshot = self.root / "edited.md"
        snapshot.write_text(self.assemble() + "\n\n" + self.OTHERS["an emoji"] + LOST, encoding="utf-8")
        console = TextIOWrapper(BytesIO(), encoding="cp1252")
        with patch("sys.argv", ["code-assembler", "--rebuild", str(snapshot), "--output-dir", str(self.output)]), \
                patch.dict(cli.EMOJI, {name: "[x]" for name in cli.EMOJI}), \
                redirect_stdout(console), self.assertRaises(SystemExit):
            cli.main()
        console.flush()
        self.assertIn(b"code block(s) or heading(s) not used", console.buffer.getvalue())

    def test_an_unmodified_snapshot_reports_nothing(self):
        snapshot = self.assemble({**FILES, "src/README.md": self.README})
        self.assertEqual(len(find_metadata(snapshot)[1]["blocks"].split()), 5)
        comment = "Here is the project.\n\n", "\n\nNothing was changed.\n"
        for name, edited in {
            "as it is": snapshot, "between two comments": comment[0] + snapshot + comment[1],
            **{fence: f"{comment[0]}{fence}\n{snapshot}\n{fence.rstrip('markdown')}{comment[1]}"
               for fence in ("```markdown", "````markdown", "```", "~~~")},
        }.items():
            with self.subTest(answer=name):
                self.assertEqual(self.rebuild(edited), (FILES, []))
                self.assertEqual((self.rebuilder.unused, self.rebuilder.new), ([], []))

    def test_a_readme_that_shows_a_file_word_for_word_after_an_open_fence(self):
        """The fence just before the header seemed to be around the file, or
        not, depending on the one around the whole answer."""
        readme = "# App\n\n---\n\n```\n```\n```\n### `src/a.py`\n\n```python\nA = 1\n\n```\n```\n```\n"
        snapshot = self.assemble({**FILES, "src/README.md": readme})
        for edited in (snapshot, f"Here:\n\n~~~markdown\n{snapshot}\n~~~\n\nDone.\n"):
            self.assertEqual(self.rebuild(edited), (FILES, []))

    def test_a_comment_without_code_changes_nothing(self):
        """Claude adds one after the metadata block, each time."""
        comment = (
            "\n\n---\n\n## What I changed\n\n1. **`src/a.py`**: `remove(name)` *added*.\n\n"
            "### `src/z.py`\n\nNothing here.\n\n### `z.py`\n\n### `Cart.remove(name)`\n\n"
            "### `GET /api/items`\n\n    pytest -q\n\n| File | Change |\n|---|---|\n"
            "| `src/a.py` | ```inline``` |\n\nThe `CODE_ASSEMBLER_METADATA` block is up to date.\n")
        snapshot = self.assemble({**FILES, "src/README.md": self.README})
        for edited in (snapshot + comment, comment + snapshot, f"````markdown\n{snapshot}\n````{comment}"):
            self.assertEqual(self.rebuild(edited), (FILES, []))
            modified = edited.replace("Z = 1\n", "Z = 2\n")  # the last file, just before
            self.assertEqual(self.rebuild(modified), ({**FILES, "src/z.py": "Z = 2\n"}, []))
            self.assertEqual((self.rebuilder.missing, self.rebuilder.unused), (0, []))

    def test_a_heading_without_a_known_sort_of_block_is_reported(self):
        readme = self.README.replace("never closed\n", "closed\n```\n\n### `src/shown.py`\n\nIt shows.\n")
        snapshot = self.assemble({**FILES, "src/README.md": readme})
        self.assertEqual(self.rebuild(snapshot), (FILES, []))
        heading = "### `src/new.py`"
        for name, text in {
            "nothing": "", "indented": "\n    NEW = 1\n", "html": "\n<pre>\nNEW = 1\n</pre>\n",
            "a fence of quotes": "\n'''python\nNEW = 1\n'''\n",
        }.items():
            for place, edited in self.places(snapshot, f"{heading}\n{text}\n").items():
                if place == "in its own block" or name == "nothing" and place == "at the end of a block":
                    continue  # the next fence is not the one of a block: another message
                with self.subTest(text=name, place=place):
                    message = self.assert_reported(edited, line=heading)[0]
                    self.assertIn("no code block is recognized after this heading: '### `src/new.py`'", message)
        # A single message when there is a block after all
        self.assert_reported(self.insert(snapshot, f"{heading}\n\n~~~python\nLOST = 1\n~~~\n\n"),
                             line="~~~python\nLOST = 1")

    def test_nothing_is_recorded_without_a_block_out_of_the_files(self):
        snapshot = self.assemble({**FILES, "src/guide.md": self.README}, extensions=(".py", ".md"))
        self.assertNotIn("blocks", find_metadata(snapshot)[1])

    def test_an_example_modified_in_a_readme_is_reported(self):
        """The README is only there for context: nothing is written from it."""
        snapshot = self.assemble({**FILES, "src/README.md": self.README})
        self.assert_reported(snapshot.replace("SHOWN = 1", "SHOWN = 2"), line="```python\nSHOWN = 2")

    def test_a_new_file_followed_by_how_to_run_it(self):
        for place, edited in self.places(
                self.assemble(), NEW + "To run it:\n\n```bash\npytest\n```\n").items():
            if place != "in its own block":
                with self.subTest(place=place):
                    self.assert_reported(edited, {**FILES, "src/new.py": "NEW = 1\n"}, "```bash\npytest")

    def test_a_modified_file_does_not_swallow_the_block_after_it(self):
        snapshot = self.insert(self.assemble(), "**src/new.py**\n\n" + LOST + "\n").replace("A = 1", "A = 2")
        self.assert_reported(snapshot, {**FILES, "src/a.py": "A = 2\n"})

    def test_the_last_file_ends_before_the_metadata(self):
        snapshot = self.assemble().replace("Z = 1", "Z = 2")
        self.assertEqual(self.rebuild(snapshot + "\n\nDone.\n"), ({**FILES, "src/z.py": "Z = 2\n"}, []))
        self.assert_reported(snapshot + "\n\n" + LOST, {**FILES, "src/z.py": "Z = 2\n"})

    def test_a_lost_block_then_a_new_file_on_each_side_of_the_metadata(self):
        """The first one was taken for the fence around the second: it crashed,
        and no file was written."""
        snapshot = self.assemble()
        end = snapshot.index("\n\n<!-- CODE_ASSEMBLER_METADATA")
        snapshot = snapshot[:end] + "\n\n**src/lost.py**\n\n" + LOST + snapshot[end:]
        for between in ("\n", "\n\n", "\n\nHere:\n\n"):
            with self.subTest(between=between):
                self.assert_reported(snapshot + between + NEW, {**FILES, "src/new.py": "NEW = 1\n"})

    def test_the_original_shown_in_a_comment_does_not_replace_the_file(self):
        """An LLM shows the file as it was, then as it is. The file is the one
        of the document, wherever the comment is."""
        old, new = (block("src/a.py", f"A = {n}\n") for n in (1, 2))
        readme = f"# App\n\n---\n\n{old}"  # it shows the original content too
        for name, files in {"no README": FILES, "README": {**FILES, "src/README.md": readme}}.items():
            snapshot = self.assemble(files)
            start = snapshot.rindex("### `src/a.py`")
            for version in ("A = 1", "A = 2"):
                document = snapshot[:start] + snapshot[start:].replace("A = 1", version)
                for shown in ([old], [new], [old, new], [new, old]):
                    comment = "".join(f"Version {i}:\n\n{text}\n" for i, text in enumerate(shown))
                    for place, edited in {
                        "before": f"{comment}\n{document}", "after": f"{document}\n\n{comment}",
                        "before, in a block": f"{comment}\n```markdown\n{document}\n```\n",
                    }.items():
                        with self.subTest(files=name, document=version, comment=comment, place=place):
                            written, messages = self.rebuild(edited)
                            self.assertEqual(written, {**FILES, "src/a.py": version + "\n"})
                            if name == "no README":  # otherwise it was there already
                                self.assertEqual(len(messages), len(shown), messages)
                            for message in messages:
                                self.assertIn("another block for src/a.py, not used", message)

    def test_a_file_moved_out_of_the_document_is_still_found(self):
        """Its examples, in the files and the READMEs, are not blocks for it."""
        example = block("src/a.py", "EXAMPLE\n")
        files = {**FILES, "src/guide.md": example}
        with_guide = self.assemble({**files, "src/README.md": f"# App\n\n---\n\n{example}"}, extensions=(".py", ".md"))
        only_shown = self.assemble({**FILES, "src/README.md": f"# App\n\n---\n\n{example}"})
        for snapshot in (with_guide, only_shown):
            start = snapshot.index("### `src/a.py`\n\n```python\nA = 1")
            end = snapshot.index("### `src/", start + 1)
            for place, edited in {
                "after": snapshot[:start] + snapshot[end:] + "\n\n" + snapshot[start:end],
                "before": snapshot[start:end] + "\n" + snapshot[:start] + snapshot[end:],
            }.items():
                with self.subTest(place=place, guide=snapshot is with_guide):
                    written, messages = self.rebuild(edited)
                    self.assertEqual(written["src/a.py"], "A = 1\n")
                    self.assert_found_outside(edited, messages, "A = 1")

    def test_a_known_file_after_the_metadata(self):
        """The one of the document is used, if there is one."""
        snapshot = self.assemble()
        start, end = snapshot.rindex("### `src/a.py`"), snapshot.rindex("### `src/z.py`")
        again = "\n\n" + block("src/a.py", "A = 3\n")
        for name, text in {"intact": "A = 1", "modified": "A = 2"}.items():
            with self.subTest(document=name):
                messages = self.assert_reported(
                    snapshot.replace("A = 1", text) + again, {**FILES, "src/a.py": text + "\n"},
                    "```python\nA = 3")
                self.assertIn("another block for src/a.py", messages[0])
        moved = snapshot[:start] + snapshot[end:] + again
        written, messages = self.rebuild(moved)
        self.assertEqual(written, {**FILES, "src/a.py": "A = 3\n"})
        self.assert_found_outside(moved, messages, "A = 3")
        self.assertEqual(self.rebuilder.unused, [])

    def assert_found_outside(self, snapshot, messages, content):
        """The only message is about src/a.py, with the line of this block."""
        line = snapshot[:snapshot.index(f"### `src/a.py`\n\n```python\n{content}")].count("\n") + 1
        self.assertEqual(len(messages), 1, messages)
        self.assertIn("src/a.py: the snapshot has no block for it any more", messages[0])
        self.assertIn(f"on line {line}, outside", messages[0])
        self.assertEqual(self.rebuilder.outside, ["src/a.py"])


class TestFilesShownInAnother(AddedFilesTestCase):
    """
    An LLM adds or modifies a document that shows a file as it was, under its
    exact heading. It took the place of the file that the LLM modified, and the
    document was not written (AUD-040).
    """
    FILES = {**FILES, "docs/guide.md": "# Guide\n\n```bash\nls\n```\n", "docs/z.md": "# Last\n"}
    OLD = block("src/a.py", "A = 1\n")
    MIGRATION = f"# Migration\n\nBefore:\n\n{OLD}End.\n"

    def snapshot(self, change=lambda old: old, files=None):
        """With another block for src/a.py, or none."""
        snapshot = self.assemble(files or self.FILES, ("docs", "src"), (".py", ".md"))
        start = snapshot.rindex("### `src/a.py`\n\n```python\nA = 1")
        end = snapshot.index("### `src/z.py`", start)
        return snapshot[:start] + change(snapshot[start:end]) + snapshot[end:]

    def added(self, snapshot, document=MIGRATION, before="### `src/z.py`", path="docs/new.md"):
        text = block(path, document, "````")
        if before != "the end":
            return self.insert(snapshot, text, before)
        end = snapshot.index("\n\n<!-- CODE_ASSEMBLER_METADATA")
        return snapshot[:end] + "\n\n" + text + snapshot[end:]

    def check(self, snapshot, expected, missing=()):
        shutil.rmtree(self.output, ignore_errors=True)
        written, messages = self.rebuild(snapshot)
        self.assertEqual(written, {k: v for k, v in {**self.FILES, **expected}.items() if v is not None})
        self.assertEqual(messages, [f"Content not found for: {path}" for path in missing])

    PLACES = ("### `docs/guide.md`", "### `docs/z.md`", "### `src/a.py`", "### `src/z.py`", "the end")

    def test_a_document_added_shows_a_file_that_was_modified(self):
        snapshot = self.snapshot(lambda old: old.replace("A = 1", "A = 2"))
        for place in self.PLACES:
            with self.subTest(before=place):
                self.check(self.added(snapshot, before=place), {"src/a.py": "A = 2\n", "docs/new.md": self.MIGRATION})
        for place, edited in {"before": block("docs/new.md", self.MIGRATION, "````") + snapshot,
                              "after": snapshot + "\n\n" + block("docs/new.md", self.MIGRATION, "````")}.items():
            with self.subTest(snapshot=place):
                self.check(edited, {"src/a.py": "A = 2\n", "docs/new.md": self.MIGRATION})

    def test_a_document_added_shows_a_file_that_was_removed(self):
        snapshot = self.snapshot(lambda old: "")
        for place in self.PLACES:
            if place != "### `src/a.py`":
                with self.subTest(before=place):
                    self.check(self.added(snapshot, before=place),
                               {"src/a.py": None, "docs/new.md": self.MIGRATION}, missing=["src/a.py"])

    def test_a_document_added_shows_a_file_that_was_not_modified(self):
        for place in self.PLACES:
            with self.subTest(before=place):
                self.check(self.added(self.snapshot(), before=place), {"docs/new.md": self.MIGRATION})

    def test_a_document_of_the_project_shows_it(self):
        guide = self.FILES["docs/guide.md"] + "\n" + self.MIGRATION
        for name, code, missing in (("modified", "A = 2\n", []), ("intact", "A = 1\n", []),
                                    ("removed", None, ["src/a.py"])):
            with self.subTest(file=name):
                snapshot = self.snapshot(lambda old: old.replace("A = 1\n", code) if code else "")
                old = block("docs/guide.md", self.FILES["docs/guide.md"], "````").replace("python", "markdown")
                self.assertIn(old, snapshot)
                self.check(snapshot.replace(old, block("docs/guide.md", guide, "````")),
                           {"src/a.py": code, "docs/guide.md": guide}, missing)

    def test_a_document_shows_several_files_that_were_modified(self):
        document = self.MIGRATION + "\n" + block("src/z.py", "Z = 1\n")
        snapshot = self.snapshot(lambda old: old.replace("A = 1", "A = 2")).replace("Z = 1", "Z = 2")
        expected = {"src/a.py": "A = 2\n", "src/z.py": "Z = 2\n", "docs/new.md": document}
        self.check(self.added(snapshot, document, "### `docs/z.md`"), expected)
        # And another one, that shows the first
        again = block("docs/new.md", document, "````")
        self.check(self.insert(self.added(snapshot, document), block("docs/again.md", again, "`````"),
                               "### `docs/z.md`"), {**expected, "docs/again.md": again})

    def test_a_document_without_its_end_does_not_hold_the_files_after_it(self):
        """The next long fence is the one of another file."""
        files = {**self.FILES, "src/zz.md": self.FILES["docs/guide.md"]}
        for end in ("", "```\n\n"):
            with self.subTest(end=end):
                document = block("docs/new.md", self.MIGRATION, "````").removesuffix("````\n\n") + end
                written, messages = self.rebuild(
                    self.insert(self.snapshot(files=files), document, "### `src/a.py`"))
                self.assertEqual(written, files)
                self.assertIn("Not written: docs/new.md. Closing fence not found.", messages)

    def test_a_readme_shows_the_file_too(self):
        """
        One example more in the document than in the README. It was taken for the
        file, and what the README shows was written in its place, without a word.
        """
        files = {**self.FILES, "docs/README.md": f"# App\n\n{block('src/a.py', 'EXAMPLE')}"}
        snapshot = self.added(self.snapshot(lambda old: "", files))
        written, messages = self.rebuild(snapshot)
        self.assertEqual(written, {k: v for k, v in {**files, "docs/new.md": self.MIGRATION}.items() if k != "src/a.py"})
        self.assertEqual(messages, ["Content not found for: src/a.py"])

    def test_a_readme_shows_the_file_twice(self):
        """Both were taken for the file in turn, so that it was never found to be modified."""
        files = {**self.FILES, "docs/README.md": f"# App\n\n{self.OLD}Again:\n\n{self.OLD}"}
        snapshot = self.snapshot(lambda old: old.replace("A = 1", "A = 2"), files)
        self.assertEqual(self.rebuild(snapshot), ({**files, "src/a.py": "A = 2\n"}, []))

    def test_the_whole_snapshot_under_the_name_of_a_file(self):
        """It is not a document that shows files."""
        snapshot = self.snapshot(lambda old: old.replace("A = 1", "A = 2"))
        end = snapshot.index("\n\n<!-- CODE_ASSEMBLER_METADATA")
        written, _ = self.rebuild(block("snapshot.md", snapshot[:end], "`````") + snapshot[end:])
        self.assertEqual({k: written.get(k) for k in self.FILES}, {**self.FILES, "src/a.py": "A = 2\n"})


class TestFilesRemovedThenShown(AddedFilesTestCase):
    """
    In a comment, an LLM shows a file that it removed. Nothing tells it from a
    file that it moved there, so it is written: this was not said (AUD-041).
    """

    def test_the_message_and_the_exit_code(self):
        snapshot = self.assemble()
        start, end = snapshot.rindex("### `src/a.py`"), snapshot.rindex("### `src/z.py`")
        removed = snapshot[:start] + snapshot[end:]
        comment = "I removed this file:\n\n" + block("src/a.py", "A = 1\n")
        for place, edited in {"after": f"{removed}\n\n{comment}", "before": f"{comment}\n{removed}"}.items():
            line = edited[:edited.index("### `src/a.py`")].count("\n") + 1
            for option in ([], ["--dry-run"]):
                with self.subTest(place=place, option=option):
                    path = self.root / "edited.md"
                    path.write_text(edited, encoding="utf-8")
                    with patch("sys.argv", ["code-assembler", "--rebuild", str(path), "--output-dir",
                                            str(self.output), *option]), \
                            redirect_stdout(StringIO()) as out, self.assertRaises(SystemExit) as stop:
                        cli.main()
                    self.assertEqual(stop.exception.code, 1)
                    self.assertIn(f"src/a.py: the snapshot has no block for it any more. This one is on line {line}, ",
                                  out.getvalue())
                    self.assertIn("1 file(s) found outside the snapshot", out.getvalue())

    def test_a_snapshot_without_its_beginning(self):
        """The frontmatter of a file is not the beginning of the snapshot."""
        files = {**FILES, "src/z.md": "---\ntitle: Z\n---\n"}
        snapshot = self.assemble(files, extensions=(".py", ".md"))
        self.assertEqual(self.rebuild(snapshot[snapshot.index("# `src/`"):]), (files, []))


if __name__ == "__main__":
    unittest.main()
