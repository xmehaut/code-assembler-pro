"""What the assembly and `--rebuild` say of what may be lost on the way back."""

import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from code_assembler import cli
from code_assembler.core import assemble_codebase
from code_assembler.snapshot import find_metadata


class ProjectTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)

    def assemble(self, files):
        """(the snapshot, stderr)"""
        for name, text in files.items():
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_text(text, encoding="utf-8")
        with redirect_stderr(StringIO()) as errors:
            snapshot = assemble_codebase(["src"], [".py"], output="s.md", show_progress=False)
        return snapshot, errors.getvalue()

    def rebuild(self, snapshot, into="back"):
        """(what is on the screen, exit code)"""
        Path("edited.md").write_text(snapshot, encoding="utf-8")
        screen, code = StringIO(), 0
        with patch("sys.argv", ["code-assembler", "--rebuild", "edited.md", "--output-dir", into]), \
                redirect_stdout(screen):
            try:
                cli.main()
            except SystemExit as stop:
                code = stop.code
        return screen.getvalue(), code


class TestFilesThatCantBeReadBack(ProjectTestCase):
    """REP-7."""

    def test_they_are_named_at_the_assembly(self):
        if os.name == "nt":  # no line ending in a name there
            return
        _, errors = self.assemble({"src/a`b.py": "A = 1\n", "src/c\nd.py": "C = 1\n",
                                   "src/é [1].py": "E = 1\n"})
        self.assertIn("a`b.py: --rebuild can't read it back", errors)
        self.assertIn("c\\nd.py: --rebuild can't read it back", errors)
        self.assertEqual(errors.count("can't read it back"), 2)


class TestWhatIsSaidAtTheRebuild(ProjectTestCase):
    def test_a_snapshot_stripped_of_its_checks_is_known_by_its_frontmatter(self):
        """REP-8: without `check`, `hashes`, `formats` and the guide line."""
        snapshot, _ = self.assemble({"src/a.py": "A = 1\n"})
        start, metadata = find_metadata(snapshot)
        for key in ("check", "hashes", "formats"):
            del metadata[key]
        screen, code = self.rebuild(
            f"{snapshot[:start]}<!-- CODE_ASSEMBLER_METADATA\n{json.dumps(metadata)}\n-->")
        self.assertIn("The metadata block was changed", screen)
        self.assertEqual(code, 1)

    def test_a_new_file_that_cant_be_written_is_not_a_missing_one(self):
        """REP-9."""
        snapshot, _ = self.assemble({"src/a.py": "A = 1\n"})
        Path("back/src").mkdir(parents=True)
        Path("back/src/new.py").write_text("mine\n", encoding="utf-8")
        start, _ = find_metadata(snapshot)
        added = "### `src/new.py`\n\n```python\nN = 1\n```\n\n"
        screen, code = self.rebuild(snapshot[:start] + added + snapshot[start:])
        self.assertIn("1 new file(s) not written", screen)
        self.assertIsNone(re.search(r"file\(s\) of the snapshot are missing", screen))
        self.assertEqual(code, 1)
        self.assertEqual(Path("back/src/new.py").read_text(encoding="utf-8"), "mine\n")

    def test_a_block_less_than_at_the_assembly_is_an_error(self):
        """REP-10, the dry run included."""
        app = "def main():\n    return 1\n"
        readme = f"# App\n\n---\n\n### `src/app.py`\n\n```python\n{app}\n```\n\nEnd.\n"
        Path("src").mkdir()
        Path("src/README.md").write_text(readme, encoding="utf-8")
        snapshot, _ = self.assemble({"src/app.py": app})
        self.assertEqual(self.rebuild(snapshot)[1], 0)
        screen, code = self.rebuild(snapshot.replace(readme, "# App\n", 1), into="again")
        self.assertIn("2 blocks with its content, and only 1 left", screen)
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
