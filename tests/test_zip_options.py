"""`--zip`, from the command line, a config and a "modules" config."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from code_assembler import cli
from code_assembler.archive import ZipResult, assemble_zip
from code_assembler.core import assemble_from_config, assemble_modules

PY = "def f():\n    return 1\n"


class ZipTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(directory.name)
        self.write("src/a.py", PY)
        self.write("lib/b.py", PY)

    def write(self, name, content):
        path = Path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))

    def config(self, **keys):
        self.write("c.json", json.dumps(keys))
        return "c.json"

    def run_cli(self, *arguments):
        """(exit code, stdout, stderr)"""
        out, errors, code = StringIO(), StringIO(), 0
        with patch("sys.argv", ["code-assembler", *arguments]), \
                redirect_stdout(out), redirect_stderr(errors):
            try:
                cli.main()
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), errors.getvalue()

    def quietly(self, function, *args, **kwargs):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors:
            result = function(*args, **kwargs)
        self.errors = errors.getvalue()
        return result

    def names(self, archive):
        with zipfile.ZipFile(archive) as made:
            return [name for name in made.namelist() if not name.startswith("_")]

    def manifest(self, archive):
        with zipfile.ZipFile(archive) as made:
            return json.loads(made.read("_context/MANIFEST.json"))

    def files(self):
        return sorted(str(path) for path in Path(".").rglob("*") if path.is_file())


class TestCommandLine(ZipTestCase):
    def assert_refused(self, message, *arguments):
        before = self.files()
        code, out, _ = self.run_cli(*arguments)
        self.assertEqual(code, 1, out)
        self.assertIn(message, out)
        self.assertEqual(self.files(), before)

    def test_the_default_output(self):
        code, out, _ = self.run_cli("src", "--ext", "py", "--zip")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.names("codebase.zip"), ["src/a.py"])
        self.assertFalse(Path("codebase.md").exists())

    def test_the_refusals(self):
        self.write("x.md", "old\n")
        base = ("src", "--ext", "py", "--zip")
        for message, arguments in (
                ("--zip writes a .zip file: --output x.md", ("-o", "x.md")),
                ("the output must be a file", ("-o", "")),
                ("the output must be a file", ("-o", "src")),
                ("--compress-level goes with --compress", ("--compress-level", "summaries")),
                ("--zip can't be used with --since", ("--since", "x.md")),
                ("--zip can't be used with --clip", ("--clip",)),
                ("--zip can't be used with --rebuild", ("--rebuild", "x.md")),
                ("--zip can't be used with --interactive", ("--interactive",))):
            with self.subTest(arguments):
                self.assert_refused(message, *base, *arguments, "--save-config", "s.json")

    def test_zip_twice_gives_the_same_archive(self):
        arguments = (".", "--ext", "py", "zip", "--zip")
        self.run_cli(*arguments)
        first = Path("codebase.zip").read_bytes()
        self.run_cli(*arguments)
        self.assertEqual(Path("codebase.zip").read_bytes(), first)

    def test_an_archive_is_not_a_snapshot(self):
        self.run_cli("src", "--ext", "py", "--zip", "-o", "a.zip")
        Path("renamed.md").write_bytes(Path("a.zip").read_bytes())
        for name in ("a.zip", "renamed.md"):
            self.assert_refused(f"{name} is an archive made by --zip: unzip it", "--rebuild", name)
            self.assert_refused("--since needs a Markdown snapshot", "src", "--ext", "py",
                                "--since", name)

    def test_a_saved_config_gives_the_same_archive(self):
        code, out, _ = self.run_cli(
            "src", "--ext", "py", "--zip", "--compress", "--compress-level", "summaries",
            "--description", "Mine", "--save-config", "s.json")
        self.assertEqual(code, 0, out)
        saved = json.loads(Path("s.json").read_text(encoding="utf-8"))
        self.assertTrue(saved["zip"])
        self.assertNotIn("output", saved)
        first = Path("codebase.zip").read_bytes()
        os.remove("codebase.zip")
        code, out, _ = self.run_cli("--config", "s.json")
        self.assertEqual(code, 0, out)
        self.assertEqual(Path("codebase.zip").read_bytes(), first)

    def test_a_config_saved_without_zip_does_not_speak_of_it(self):
        self.run_cli("src", "--ext", "py", "--save-config", "s.json")
        self.assertNotIn("zip", json.loads(Path("s.json").read_text(encoding="utf-8")))

    def test_the_same_bytes_in_the_three_ways(self):
        self.run_cli("src", "--ext", "py", "--zip", "-o", "cli.zip")
        self.quietly(assemble_zip, ["src"], [".py"], "api.zip")
        config = self.config(paths=["src"], extensions=[".py"], output="config.md")
        result = self.quietly(assemble_from_config, config, zip=True)
        self.assertIsInstance(result, ZipResult)
        self.assertEqual(result.output, "config.zip")
        self.assertEqual(Path("api.zip").read_bytes(), Path("cli.zip").read_bytes())
        self.assertEqual(Path("config.zip").read_bytes(), Path("cli.zip").read_bytes())
        self.assertIsInstance(self.quietly(assemble_from_config, config), str)


class TestAnOutputThatCanNotWriteEveryName(ZipTestCase):
    def test_the_command_does_not_fail_after_writing(self):
        """Redirected on Windows, the output is in cp1252: printing the name of
        a file without a map raised, once the archive was written."""
        self.write("日本/名.zig", "const a = 1;\n")
        source = str(Path(cli.__file__).parent.parent)
        environment = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0",
                       "PYTHONPATH": os.pathsep.join(
                           filter(None, [source, os.environ.get("PYTHONPATH")]))}
        for options in (["--zip", "--compress"], ["--compress"]):
            with self.subTest(options):
                done = subprocess.run(
                    [sys.executable, "-m", "code_assembler.cli", ".", "--ext", "zig", *options],
                    env=environment, capture_output=True)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn(rb"\u65e5", done.stdout + done.stderr)
                self.assertNotIn(b"An error occurred", done.stdout)


class TestConfig(ZipTestCase):
    def test_a_config_made_for_markdown(self):
        config = self.config(paths=["src"], extensions=[".py"], output="snapshots/x.md",
                             compress=True, truncate_large_files=True, truncation_limit_lines=3)
        self.write("snapshots/x.md", "old\n")
        code, out, errors = self.run_cli("--config", config, "--zip")
        self.assertEqual(code, 0, out)
        self.assertIn("snapshots/x.zip", out)
        self.assertEqual(list(self.manifest("snapshots/x.zip")["maps_only"]), ["src/a.py"])
        self.assertIn('"truncate_large_files" and "truncation_limit_lines": no effect with zip',
                      errors)
        self.assertEqual(Path("snapshots/x.md").read_text(encoding="utf-8"), "old\n")

    def test_the_refusals(self):
        keys = {"paths": ["src"], "extensions": [".py"]}
        for message, config, options in (
                ('"output" must end with .zip or .md', {"output": "a.txt"}, {}),
                ("--zip writes a .zip file: --output x.md", {}, {"output": "x.md"}),
                ("--compress-level goes with --compress", {}, {"compress_level": "summaries"}),
                ("--zip can't be used with --since", {}, {"since": "x.md"})):
            with self.subTest(message):
                self.config(**keys, **config)
                with self.assertRaisesRegex(ValueError, message):
                    self.quietly(assemble_from_config, "c.json", zip=True, **options)
                self.assertEqual(self.files(), ["c.json", os.path.join("lib", "b.py"),
                                                os.path.join("src", "a.py")])

    def test_compress_level_with_the_compress_of_the_config(self):
        config = self.config(paths=["src"], extensions=[".py"], compress=True, zip=True)
        code, out, _ = self.run_cli("--config", config, "--compress-level", "summaries")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.manifest("codebase.zip")["options"]["compress_level"], "summaries")

    def test_clip_is_refused_before_anything_is_written(self):
        config = self.config(paths=["src"], extensions=[".py"], zip=True)
        code, out, _ = self.run_cli("--config", config, "--clip")
        self.assertEqual(code, 1)
        self.assertIn('--clip is not supported with "zip": true', out)
        self.assertFalse(Path("codebase.zip").exists())


class TestModules(ZipTestCase):
    def modules(self, **more):
        self.write("shared.py", PY)
        keys = {"extensions": [".py"], "description": "All.", "zip": True, "modules": {
            "app": {"paths": ["src", "shared.py"], "output": "app.md", "description": "The app.",
                    "depends_on": ["lib"]},
            "lib": {"paths": ["lib", "shared.py"], "compress": True}}}
        keys.update(more)
        return self.config(**keys)

    def test_one_archive(self):
        config = self.modules()
        code, out, errors = self.run_cli("--config", config)
        self.assertEqual(code, 0, out)
        self.assertIn('module "app": "output" has no effect with zip', errors)
        self.assertFalse(Path("app.md").exists())
        self.assertEqual(self.names("codebase.zip"), ["shared.py", "src/a.py"])
        manifest = self.manifest("codebase.zip")
        self.assertEqual(manifest["files"]["shared.py"]["modules"], ["app", "lib"])
        self.assertEqual(manifest["modules"]["app"]["description"], "The app.")
        self.assertNotIn("description", manifest["modules"]["lib"])
        with zipfile.ZipFile("codebase.zip") as made:
            index = made.read("_context/INDEX.md").decode("utf-8")
        self.assertIn("# Index\n\nAll.\n", index)

    def test_two_modules_may_name_the_same_output(self):
        modules = {name: {"paths": [path], "output": "same.md"}
                   for name, path in (("a", "src"), ("b", "lib"))}
        result = self.quietly(assemble_from_config, self.modules(modules=modules))
        self.assertEqual(result.files, 2)

    def test_the_refusals(self):
        config = self.modules()
        code, out, _ = self.run_cli("--config", config, "-x", "lib")
        self.assertEqual((code, Path("codebase.zip").exists()), (1, False))
        self.assertIn("exclude_patterns", out)
        for message, modules in (
                ('module "b": path', {"a": {"paths": ["src"]}, "b": {"paths": ["nowhere"]}}),
                ('"zip" goes at the root of the config', {"a": {"paths": ["src"], "zip": True}})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.quietly(assemble_from_config, self.modules(modules=modules))
            self.assertFalse(Path("codebase.zip").exists())

    def test_assemble_modules_writes_markdown(self):
        config = json.loads(Path(self.modules()).read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError, "use assemble_from_config"):
            assemble_modules(config)

    def test_a_pattern_of_the_root_that_excluded_nothing(self):
        for used_by_one in (False, True):
            if used_by_one:
                self.write("lib/secret.py", PY)
            self.quietly(assemble_from_config, self.modules(exclude_patterns=["secret.py"]))
            self.assertEqual('excluded nothing' in self.errors, not used_by_one)


if __name__ == "__main__":
    unittest.main()
