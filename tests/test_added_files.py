"""
Files added or renamed by an LLM in the snapshot it gives back: `--rebuild`
ignored them without a word (AUD-020).
"""
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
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
        self.assertEqual((self.rebuilder.new, self.rebuilder.missing), ([], 1))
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

    def test_a_new_file_taken_for_the_end_of_another_is_named(self):
        """Its own code blocks close its fence, so nothing tells it from an
        example added to the file before it."""
        new = block("docs/new.md", "# New\n\n```bash\nls\n```\n\nEnd.\n")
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
        self.assertEqual((files, self.rebuilder.missing), (FILES, 1))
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


if __name__ == "__main__":
    unittest.main()
