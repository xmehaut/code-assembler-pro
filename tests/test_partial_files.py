"""A file of which the snapshot only holds a part is not rebuilt (REP-16)."""

import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from code_assembler import cli
from code_assembler.core import assemble_codebase
from code_assembler.snapshot import find_metadata

SOURCE = "def f():\n    return 1\n"


class TestFilesThatAreNotWholeInTheSnapshot(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(directory.name)
        Path("src").mkdir()

    def assemble(self, **options):
        with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            return assemble_codebase(["src"], [".py"], output="s.md", show_progress=False, **options)

    def rebuild_over_the_project(self):
        """(what is on the screen, exit code)"""
        screen, code = StringIO(), 0
        with patch("sys.argv", ["code-assembler", "--rebuild", "s.md", "--output-dir", "."]), \
                redirect_stdout(screen):
            try:
                cli.main()
            except SystemExit as stop:
                code = stop.code
        return screen.getvalue(), code

    def test_a_map_does_not_replace_its_file(self):
        Path("src/a.py").write_text(SOURCE, encoding="utf-8")
        Path("src/constants.py").write_text("A = 1\n", encoding="utf-8")
        snapshot = self.assemble(compress=True)
        self.assertIn("> **Compressed:** 1 file(s) without the bodies", snapshot)
        self.assertEqual(find_metadata(snapshot)[1]["partial"], {"src/a.py": "map"})
        os.remove("src/constants.py")

        screen, code = self.rebuild_over_the_project()
        self.assertEqual(code, 1)
        self.assertIn("1 file(s) not written, the snapshot holds only their map (--compress): "
                      "src/a.py", screen)
        self.assertNotIn("are missing", screen)
        self.assertEqual(Path("src/a.py").read_text(encoding="utf-8"), SOURCE)
        self.assertEqual(Path("src/constants.py").read_text(encoding="utf-8"), "A = 1\n")

    def test_a_cut_file_is_not_written_either(self):
        big = "".join(f"A{i} = {i}\n" for i in range(3000))
        Path("src/big.py").write_text(big, encoding="utf-8")
        snapshot = self.assemble(max_file_size_mb=0.001, truncation_limit_lines=3)
        self.assertEqual(find_metadata(snapshot)[1]["partial"], {"src/big.py": "cut"})
        self.assertNotIn("**Compressed:**", snapshot)

        screen, code = self.rebuild_over_the_project()
        self.assertEqual(code, 1)
        self.assertIn("holds only their first lines: src/big.py", screen)
        self.assertEqual(Path("src/big.py").read_text(encoding="utf-8"), big)

    def test_ten_names_are_given(self):
        for i in range(12):
            Path(f"src/f{i:02}.py").write_text(SOURCE, encoding="utf-8")
        self.assemble(compress=True)
        screen, _ = self.rebuild_over_the_project()
        self.assertIn("src/f09.py and 2 more", screen)

    def test_nothing_is_said_of_a_whole_snapshot(self):
        Path("src/a.py").write_text(SOURCE, encoding="utf-8")
        self.assertNotIn("partial", find_metadata(self.assemble())[1])
        self.assertEqual(self.rebuild_over_the_project()[1], 0)


if __name__ == "__main__":
    unittest.main()
