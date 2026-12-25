"""`code_maps`, and the files and names it is made from. Python only: nothing
more has to be installed."""

import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from code_assembler import code_maps
from code_assembler.config import AssemblerConfig
from code_assembler.paths import markdown_code
from code_assembler.sources import read_sources

MODULE = '''"""Sums.

And more about it."""
LIMIT = 10


def add(a, b=LIMIT):
    """Add them.

    Both."""
    return a + b  # hidden
'''


class ProjectTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name).resolve()
        self.project = self.tmp / "project"
        self.project.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)

    def write(self, name, content=MODULE):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        return path

    @staticmethod
    def quietly(function, *args, **kwargs):
        err = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(err):
            result = function(*args, **kwargs)
        return result, err.getvalue()

    def maps(self, paths=(".",), extensions=(".py",), **kwargs):
        return self.quietly(code_maps, list(paths), list(extensions), **kwargs)


class TestCodeMaps(ProjectTestCase):
    def test_one_map_per_directory_with_code(self):
        self.write("code/a.py")
        self.write("docs/x.md", "# x\n")
        self.write("empty/__init__.py", "")
        self.write("top/sub/b.py", "def g():\n    return 2\n")
        self.write("r.py", "R = 1\n")
        maps, _ = self.maps(extensions=[".py", ".md"])
        self.assertEqual(sorted(maps), [".", "code", "top/sub"])
        self.assertTrue(maps["."].startswith("# Code map of the root\n"))
        self.assertNotIn("x.md", maps["."])

    def test_the_text_of_a_map(self):
        self.write("pkg/a.py")
        self.write("pkg/__init__.py", "")
        self.write("pkg/bad.py", "def (:\n    SECRET\n")
        maps, err = self.maps()
        self.assertEqual(maps["pkg"], (
            "# Code map of `pkg/`\n\n"
            "What each file offers: imports, constants, signatures and docstrings. "
            "The bodies of the functions are left out.\n\n"
            "## `pkg/__init__.py`\n\nEmpty.\n\n"
            '## `pkg/a.py`\n\n```python\n"""Sums.\n\nAnd more about it."""\nLIMIT = 10\n\n\n'
            'def add(a, b=LIMIT):\n    """Add them.\n\n    Both."""\n    ...\n```\n\n'
            "No map for `bad.py`: open the file.\n"))
        self.assertIn("No map, syntax error on line 1: pkg/bad.py.", err)

    def test_the_first_line_of_the_docstrings(self):
        self.write("a.py")
        maps, _ = self.maps(docstrings="first_line")
        self.assertIn('"""Add them. ..."""', maps["."])
        self.assertNotIn("Both.", maps["."])
        with self.assertRaisesRegex(ValueError, "docstrings must be one of"):
            self.maps(docstrings="none")

    def test_a_commit_that_only_changes_bodies_changes_no_map(self):
        source = self.write("pkg/a.py")
        before, _ = self.maps()
        source.write_text(MODULE.replace("return a + b  # hidden", "# other\n    return b"), encoding="utf-8")
        self.assertEqual(self.maps()[0], before)
        source.write_text(MODULE + "\n\ndef more():\n    pass\n", encoding="utf-8")
        self.assertNotEqual(self.maps()[0], before)

    def test_dates_line_endings_and_place_change_nothing(self):
        self.write("pkg/a.py")
        before, _ = self.maps()
        other = self.tmp / "elsewhere"
        (other / "pkg").mkdir(parents=True)
        (other / "pkg/a.py").write_bytes(MODULE.replace("\n", "\r\n").encode())
        os.utime(other / "pkg/a.py", (5, 5))
        os.chdir(other)
        self.assertEqual(self.maps()[0], before)

    def test_nothing_is_written(self):
        self.write("a.py")
        self.maps()
        self.assertEqual([p.name for p in self.project.iterdir()], ["a.py"])

    def test_a_pattern_that_excludes_nothing_is_said(self):
        self.write("a.py")
        _, err = self.maps(exclude_patterns=["secrte"])
        self.assertIn('the exclusion pattern "secrte" excluded nothing.', err)

    def test_a_missing_path_is_said_and_all_missing_is_an_error(self):
        self.write("a.py")
        maps, err = self.maps(paths=["a.py", "nope"])
        self.assertIn('"nope" not found.', err)
        self.assertEqual(list(maps), ["."])
        with self.assertRaisesRegex(ValueError, '"nope" not found'):
            self.maps(paths=["nope"])


class TestFilesThatCantBeRead(ProjectTestCase):
    REASON = "it is not a text, or its encoding is unknown"

    def test_a_file_of_code_that_is_not_a_text_is_named(self):
        self.write("a.py")
        self.write("null.py", "x = 1\n\x00\n")
        self.write("bin.py", bytes(range(256)) * 4)
        self.write("data.json", b"\x00\x01")
        maps, err = self.maps(extensions=(".py", ".json"))
        self.assertIn("No map for `bin.py`, `null.py`: open the files.", maps["."])
        self.assertIn(f"No map, {self.REASON}: bin.py, null.py.", err)
        self.assertNotIn("data.json", err)

    def test_a_guessed_encoding_is_said(self):
        self.write("latin.py", ("# " + "Déjà réglé, très bien à côté. " * 20 + "\nx = 1\n")
                   .encode("cp1252"))
        maps, err = self.maps()
        self.assertIn("x = 1", maps["."])
        self.assertIn("latin.py: not UTF-8, read as ", err)
        self.assertIn("a guess", err)


class TestNothingToMap(ProjectTestCase):
    def test_the_error_does_not_speak_of_writing(self):
        self.write("a.py")
        with self.assertRaises(ValueError) as raised:
            self.maps(extensions=(".ts",))
        self.assertIn("No file to assemble: no .ts file", str(raised.exception))
        self.assertNotIn("written", str(raised.exception))


class TestSources(ProjectTestCase):
    def config(self, paths, **kwargs):
        return AssemblerConfig(paths=paths, extensions=[".py"], show_progress=False, **kwargs)

    def read(self, configs, outputs=()):
        return self.quietly(read_sources, configs, outputs)

    def test_names_lose_the_climb_to_the_directory_that_holds_them(self):
        self.write("src/a.py")
        (self.project / "docs").mkdir()
        os.chdir(self.project / "docs")
        found, _ = self.read({"": self.config(["../src"])})
        self.assertEqual([s.name for s in found.files], ["src/a.py"])
        self.assertEqual(found.root, os.path.realpath(self.project))
        self.assertEqual(found.name_of("../src"), "src")

    def test_files_that_no_directory_holds_are_refused(self):
        self.write("src/a.py")
        (self.tmp / "outside").mkdir()
        (self.tmp / "outside/k.py").write_text("k = 1\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"\.\./outside/k\.py can't be put with the others"):
            self.read({"": self.config(["src", "../outside"])})

    def test_each_file_once_whole_if_a_module_asks_for_it_whole(self):
        self.write("app/a.py")
        self.write("shared/s.py")
        for order in (("app", "lib"), ("lib", "app")):
            configs = {
                "app": self.config(["app", "shared"]),
                "lib": self.config(["shared"], compress=True, compress_level="summaries")}
            found, _ = self.read({name: configs[name] for name in order})
            self.assertEqual([(s.name, s.level, sorted(s.modules)) for s in found.files],
                             [("app/a.py", None, ["app"]), ("shared/s.py", None, ["app", "lib"])])

    def test_a_module_with_a_missing_path_fails_the_batch(self):
        self.write("app/a.py")
        with self.assertRaisesRegex(ValueError, 'module "lib": path'):
            self.read({"app": self.config(["app"]), "lib": self.config(["app", "nope"])})

    def test_what_is_left_out_is_named(self):
        self.write("a.py")
        self.write("big.py", "#" * 2000)
        self.write(".git/hooks/pre.py")
        self.write("out.py")
        found, err = self.read(
            {"": self.config(["."], max_file_size_mb=0.001, use_default_excludes=False)}, ["out.py"])
        self.assertEqual([s.name for s in found.files], ["a.py"])
        self.assertEqual(list(found.left_out), [".git/hooks/pre.py", "big.py"])
        self.assertIn("refused: it is in the .git directory", found.left_out[".git/hooks/pre.py"])
        self.assertIn("out.py: left out: it is the file being written.", err)

    def test_bytes_as_they_are_and_what_is_not_a_text(self):
        self.write("crlf.py", b"a = 1\r\n")
        self.write("bin.py", b"\x00\x01")
        found, _ = self.read({"": self.config(["."])})
        self.assertEqual([(s.data, s.text) for s in found.files], [(b"\x00\x01", None), (b"a = 1\r\n", "a = 1\n")])


class TestNameInMarkdown(unittest.TestCase):
    def test_backticks_and_control_characters(self):
        self.assertEqual(markdown_code("a.py"), "`a.py`")
        self.assertEqual(markdown_code("a`b.py"), "`` a`b.py ``")
        self.assertEqual(markdown_code("n\nl.py"), "`n\\x0al.py`")


if __name__ == "__main__":
    unittest.main()
