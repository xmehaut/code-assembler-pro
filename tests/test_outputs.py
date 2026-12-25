"""An output that can't be a file is refused before anything is assembled (SEL-8)."""

import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from code_assembler import cli
from code_assembler.core import assemble_codebase
from code_assembler.file_io import write_whole


class ProjectTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)


class TestAnOutputThatCantBeAFile(ProjectTestCase):
    def run_cli(self, *arguments):
        """(what is on the screen, exit code)"""
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        from code_assembler import cli

        screen, code = StringIO(), 0
        with patch("sys.argv", ["code-assembler", *arguments]), \
                redirect_stdout(screen), redirect_stderr(screen):
            try:
                cli.main()
            except SystemExit as stop:
                code = stop.code
        return screen.getvalue(), code

    def setUp(self):
        super().setUp()
        Path("p/src").mkdir(parents=True)
        Path("p/src/a.py").write_text("A = 1\n", encoding="utf-8")
        os.chdir("p")

    def everything(self):
        return sorted(p.relative_to(self.project).as_posix() for p in self.project.rglob("*"))

    def test_it_is_refused_and_nothing_is_written(self):
        before = self.everything()
        for output in ("", "out/", ".", "src", "src/"):
            with self.subTest(output=output):
                screen, code = self.run_cli("src", "--ext", "py", "--output", output)
                self.assertEqual(code, 1)
                self.assertIn(f'the output must be a file, got: "{output}"', screen)
                self.assertNotIn("Starting assembly", screen)
                self.assertEqual(self.everything(), before)

    def test_in_the_last_module_of_a_batch_the_first_one_is_not_written(self):
        for output in ("", "out/", "src"):
            with self.subTest(output=output):
                Path("c.json").write_text(json.dumps({"extensions": [".py"], "modules": {
                    "a": {"paths": ["src"]}, "b": {"paths": ["src"], "output": output}}}),
                    encoding="utf-8")
                before = self.everything()
                screen, code = self.run_cli("--config", "c.json")
                self.assertEqual(code, 1)
                self.assertIn(f'Module "b": the output must be a file, got: "{output}"', screen)
                self.assertEqual(self.everything(), before)

    def test_write_whole_leaves_nothing_beside_a_path_without_a_name(self):
        before = self.everything()
        for path in ("", "out/"):
            with self.subTest(path=path), self.assertRaises(OSError) as raised:
                write_whole(path, "new\n")
            self.assertNotIn(".tmp", str(raised.exception))
        self.assertEqual(self.everything(), before)


class TestOptionsOfRebuild(unittest.TestCase):
    def test_they_are_refused_without_rebuild(self):
        """`--zip --dry-run` wrote the archive without a word (AUD-061)."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(directory.name)
        Path("a.py").write_text("A = 1\n", encoding="utf-8")
        Path("c.json").write_text('{"paths": ["a.py"], "extensions": ["py"]}', encoding="utf-8")
        for option in (["--dry-run"], ["--output-dir", "out"], ["--output-dir", "./rebuilt_project"]):
            for how in (["a.py", "--ext", "py"], ["a.py", "--ext", "py", "--zip"],
                        ["--config", "c.json"], ["--config", "c.json", "--zip"],
                        ["--config", "no such file"]):
                screen = StringIO()
                with self.subTest(option=option, how=how), redirect_stdout(screen), \
                        patch("sys.argv", ["code-assembler", *how, *option]), \
                        self.assertRaises(SystemExit) as stop:
                    cli.main()
                self.assertEqual(stop.exception.code, 1)
                self.assertIn(f"{option[0]} goes with --rebuild", screen.getvalue())
                self.assertEqual(sorted(os.listdir(".")), ["a.py", "c.json"])


class TestADirectoryThatCanNotBeRead(unittest.TestCase):
    def test_it_is_named_on_stderr_too(self):
        """It was only under Stats in Markdown, unlike with --zip (AUD-062)."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(directory.name)
        Path("src/locked").mkdir(parents=True)
        Path("src/a.py").write_text("A = 1\n", encoding="utf-8")
        listed = Path.iterdir

        def iterdir(path):
            if path.name == "locked":
                raise PermissionError(13, "Permission denied")
            return listed(path)

        errors = StringIO()
        with patch.object(Path, "iterdir", iterdir), redirect_stderr(errors), \
                redirect_stdout(StringIO()):
            assemble_codebase(["src"], [".py"], output="s.md", show_progress=False)
        self.assertEqual(errors.getvalue().count("src/locked: left out of the snapshot: permission denied."), 1)


if __name__ == "__main__":
    unittest.main()
