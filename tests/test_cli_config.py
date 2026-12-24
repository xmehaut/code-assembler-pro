"""
Options of the command line given with `--config`: most of them were ignored
without a word, `--exclude` included (AUD-025).
"""
import json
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
from code_assembler.snapshot import find_metadata

# Those that have nothing to do with a config: they choose another mode, or
# only matter in one
UNRELATED = {"help", "version", "config", "interactive", "show_excludes", "rebuild", "output_dir",
             "dry_run"}


class TestOptionsWithConfig(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temporary.name)
        for name in ("src/a.py", "src/secret/keys.py", "src/private/p.py", "src/build/b.py",
                     "src/b.ts", "other/o.py"):
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_text('def f():\n    """Doc."""\n    return 1\n', encoding="utf-8")
        Path("src/README.md").write_text("Shown for context.\n", encoding="utf-8")
        self.config = {"paths": ["src"], "extensions": [".py"], "output": "s.md",
                       "exclude_patterns": ["private"]}

    def run_cli(self, *args, config=None):
        """(exit code, output)"""
        Path("c.json").write_text(json.dumps(config or self.config), encoding="utf-8")
        with patch("sys.argv", ["code-assembler", *args]), redirect_stdout(StringIO()) as out, \
                redirect_stderr(out):
            try:
                cli.main()
                code = 0
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue()

    def assemble(self, *args, output="s.md", config=None):
        """The text of the snapshot."""
        code, message = self.run_cli("--config", "c.json", *args, config=config)
        self.assertEqual(code, 0, message)
        return Path(output).read_text(encoding="utf-8")

    def keys(self, *args, **options):
        return list(find_metadata(self.assemble(*args, **options))[1]["files"])

    def test_every_option_is_forwarded_or_refused(self):
        for action in cli.build_parser()._actions:
            if action.dest in UNRELATED:
                continue
            option = [action.option_strings[0]] if action.option_strings else []
            value = [] if action.nargs == 0 else [action.choices[-1] if action.choices else "7"]
            with self.subTest(option=action.dest):
                with patch.object(cli, "assemble_from_config", return_value="text") as assemble, \
                        patch("code_assembler.utils.copy_to_clipboard", return_value=True) as clip:
                    # A path right after `--ext` would be taken for an extension
                    code, message = self.run_cli(*option, *value, "--config", "c.json")
                if action.dest == "save_config":
                    self.assertEqual(code, 1)
                    self.assertIn("--save-config can't be used with --config", message)
                    assemble.assert_not_called()
                    continue
                self.assertEqual(code, 0, message)
                assemble.assert_called_once()
                options = assemble.call_args.kwargs
                since = options.pop("since")
                if action.dest == "since":
                    self.assertEqual((options, since), ({}, "7"))
                elif action.dest == "clip":
                    self.assertEqual(options, {})
                    clip.assert_called_once()
                else:
                    # What was typed, and nothing else
                    self.assertEqual(len(options), 1, options)
                    [typed] = options.values()
                    self.assertNotEqual(typed, action.default)
                    self.assertIsNone(since)

    def test_only_what_is_typed_counts(self):
        """The parser's own default values are not those of the user: the
        output would be `codebase.md`."""
        self.config.update(output="mine.md", recursive=False, include_readmes=False, compress=True)
        text = self.assemble(output="mine.md")
        self.assertEqual(list(find_metadata(text)[1]["files"]), ["src/a.py"])
        self.assertNotIn("Shown for context", text)
        self.assertNotIn("return 1", text)
        self.assertFalse(Path("codebase.md").exists())

    def test_exclude_adds_to_the_patterns_of_the_config(self):
        self.assertEqual(self.keys(), ["src/a.py", "src/secret/keys.py"])
        self.assertEqual(self.keys("-x", "secret"), ["src/a.py"])
        del self.config["exclude_patterns"]
        self.assertEqual(self.keys("-x", "secret"), ["src/a.py", "src/private/p.py"])

    def test_the_other_options_replace_the_value_of_the_config(self):
        self.assertEqual(self.keys("--ext", "ts"), ["src/b.ts"])
        self.assertEqual(self.keys("other"), ["other/o.py"])
        self.assertEqual(self.keys("--no-recursive"), ["src/a.py"])
        self.assertIn("src/build/b.py", self.keys("--no-default-excludes"))
        self.assertEqual(self.keys("--output", "other.md", output="other.md"),
                         ["src/a.py", "src/secret/keys.py"])
        self.assertNotIn("Shown for context", self.assemble("--no-readmes"))
        self.assertIn("[TRUNCATED]", self.assemble("--max-size", "0.00001"))
        self.assertIn('description: "Mine"', self.assemble(
            "--description", "Mine", config={**self.config, "description": "Theirs"}))
        self.assertNotIn("return 1", self.assemble("--compress"))

    def test_a_module_that_fails_gives_the_exit_code_1(self):
        """A script or a nightly task only reads the exit code: it was 0 even
        when every module had failed (AUD-029)."""
        good, bad = {"paths": ["src"]}, {"paths": ["gone"]}
        for modules, expected, count in (
            ({"a": good, "b": good}, 0, "2/2"), ({"a": good, "b": bad}, 1, "1/2"), ({"b": bad}, 1, "0/1"),
        ):
            with self.subTest(modules=modules):
                code, message = self.run_cli("--config", "c.json", config={
                    "extensions": [".py"], "output": "m.md", "modules": modules})
                self.assertEqual(code, expected)
                self.assertIn(f"{count} module(s) assembled", message)
                self.assertEqual(Path("m_a.md").exists(), "a" in modules)
                Path("m_a.md").unlink(missing_ok=True)

    def test_a_modules_config_refuses_them_all(self):
        config = {"extensions": [".py"], "output": "m.md", "modules": {"a": {"paths": ["src"]}}}
        for args in (
            ["-x", "secret"], ["--ext", "ts"], ["--output", "o.md"], ["other"], ["--no-recursive"],
            ["--no-readmes"], ["--no-default-excludes"], ["--max-size", "1"], ["--compress"],
            ["--compress-level", "signatures"], ["--description", "x"],
        ):
            with self.subTest(args=args):
                code, message = self.run_cli("--config", "c.json", *args, config=config)
                self.assertEqual(code, 1)
                self.assertIn('not supported with a "modules" config', message)
                self.assertFalse(Path("m_a.md").exists())


if __name__ == "__main__":
    unittest.main()
