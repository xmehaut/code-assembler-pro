"""What a delta says was added and deleted (REP-15)."""

import os
import random
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from code_assembler.core import assemble_codebase
from code_assembler.snapshot import find_metadata


class TestWhatADeltaSays(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(directory.name)
        Path("src").mkdir()
        Path("src/a.py").write_text("A = 1\n", encoding="utf-8")

    def delta(self):
        """(the delta, the screen)"""
        screen = StringIO()
        with redirect_stdout(screen), redirect_stderr(StringIO()):
            text = assemble_codebase(["src"], [".py"], output="d.md", since="s.md")
        return text, screen.getvalue()

    def snapshot(self):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            assemble_codebase(["src"], [".py"], output="s.md", show_progress=False)

    def test_a_file_that_is_left_out_is_not_added(self):
        Path("src/bin.py").write_bytes(random.Random(1).randbytes(400))
        self.snapshot()
        text, screen = self.delta()
        self.assertIn("src/bin.py`", text)  # still named, under Stats
        self.assertIn("No changes detected since last snapshot", text)
        self.assertNotIn("Added (", text)
        self.assertIn("Delta mode: 0 file(s) changed", screen)

    def test_the_deleted_files_are_all_given_with_their_paths(self):
        names = [f"src/{d}/f{i:02}.py" for d in ("x", "y") for i in range(30)]
        for name in names:
            Path(name).parent.mkdir(exist_ok=True)
            Path(name).write_text(f"# {name}\n", encoding="utf-8")
        self.snapshot()
        for name in names:
            os.remove(name)
        text, _ = self.delta()
        line = next(line for line in text.splitlines() if "Deleted (" in line)
        self.assertIn("Deleted (60): `src/x/f00.py`, `src/x/f01.py`", line)
        self.assertIn("`src/y/f19.py`, ... (+10)", line)
        self.assertNotIn("`src/y/f20.py`", line)
        self.assertEqual(find_metadata(text)[1]["deleted"], sorted(names))

    def test_no_key_when_nothing_is_deleted(self):
        self.snapshot()
        self.assertNotIn("deleted", find_metadata(self.delta()[0])[1])


if __name__ == "__main__":
    unittest.main()
