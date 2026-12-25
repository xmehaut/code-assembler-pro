"""docs/SNAPSHOT_FORMAT.md says enough to read a snapshot back (REP-5, V-65)."""

import ast
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from code_assembler.core import assemble_codebase

from . import snapread

ROOT = Path(__file__).resolve().parents[1]

# The five formats of .github/scripts/check_roundtrip.py
FORMATS = {
    "lf.py": b"x = 1\ny = 2\n",
    "crlf.py": b"x = 1\r\ny = 2\r\n",
    "cr.py": b"x = 1\ry = 2\r",
    "bom.py": b"\xef\xbb\xbfx = 1\r\n",
    "latin1.py": "# période écoulée depuis le début de l'été\nx = 1\n".encode("latin-1"),
}


class FormatTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())

    def snapshot(self, root, paths, extensions, **options):
        os.chdir(root)
        output = self.work / "snapshot.md"
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            assemble_codebase(paths, extensions, output=str(output), show_progress=False,
                              truncate_large_files=False, **options)
        return snapread.read(output)

    def write(self, files):
        for name, data in files.items():
            (self.work / name).write_bytes(data)


class TestReadFromTheDocumentAlone(FormatTestCase):
    def test_the_code_and_the_tests_of_this_repository(self):
        files, why, meta = self.snapshot(ROOT, ["src", "tests"], [".py", ".j2", ".md"])
        source = {path.relative_to(ROOT).as_posix(): path.read_bytes()
                  for tree in ("src", "tests") for path in (ROOT / tree).rglob("*")
                  if path.suffix in (".py", ".j2", ".md") and "__pycache__" not in path.parts}
        self.assertEqual(why, {})
        self.assertEqual(sorted(files), sorted(source))
        self.assertEqual([key for key in source if files[key] != source[key]], [])
        self.assertTrue(snapread.check_ok(meta))

    def test_the_line_endings_and_encodings(self):
        self.write(FORMATS)
        files, why, _ = self.snapshot(self.work, sorted(FORMATS), [".py"])
        self.assertEqual(why, {})
        self.assertEqual(files, FORMATS)

    def test_the_partial_files_of_a_compressed_snapshot_are_not_given_back(self):
        whole = {"notes.md": b"# Notes\n\nAll of it.\n", "data.py": b"A = 1\n"}
        self.write({**whole, "code.py": b'def f():\n    """Doc."""\n    return 1\n'})
        files, why, meta = self.snapshot(self.work, ["code.py", "data.py", "notes.md"],
                                         [".py", ".md"], compress=True)
        self.assertIn("code.py", meta["partial"])
        self.assertEqual(why, {key: "partial" for key in meta["partial"]})
        self.assertEqual(files, {key: whole[key] for key in meta["files"] if key not in meta["partial"]})
        self.assertIn("notes.md", files)

    def test_the_check_sum_tells_an_altered_block(self):
        self.write({"é.py": b"x = 1\n"})
        _, _, meta = self.snapshot(self.work, ["é.py"], [".py"])
        self.assertTrue(snapread.check_ok(meta))
        meta["files"]["other.py"] = ""
        self.assertFalse(snapread.check_ok(meta))


class TestTheReaderStandsAlone(unittest.TestCase):
    def test_it_imports_nothing_from_code_assembler(self):
        tree = ast.parse(Path(snapread.__file__).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add("." * node.level + (node.module or ""))
        self.assertEqual(imported, {"hashlib", "json", "re", "pathlib"})


if __name__ == "__main__":
    unittest.main()
