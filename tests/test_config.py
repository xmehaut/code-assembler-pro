"""A config is checked as a whole before anything is read or written."""

import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import fields
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from code_assembler import cli
from code_assembler.config import CONFIG_TYPES, NOT_KEYS, AssemblerConfig, check_config
from code_assembler.core import assemble_from_config, assemble_modules


class ProjectTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)
        for name in ("core", "api"):
            (self.project / name).mkdir()
            (self.project / name / "main.py").write_text("x = 1\n", encoding="utf-8")

    def config(self, data, name="config.json"):
        (self.project / name).write_text(json.dumps(data), encoding="utf-8")
        return name

    def batch(self, last=None, **root):
        """Two modules; `last` changes the second one."""
        return {"extensions": [".py"], "show_progress": False, **root,
                "modules": {"core": {"paths": ["core"]}, "api": {"paths": ["api"], **(last or {})}}}

    def snapshots(self):
        return sorted(p.name for p in self.project.glob("*.md"))

    @staticmethod
    def quietly(function, *args, **kwargs):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = function(*args, **kwargs)
        return result, out.getvalue() + err.getvalue()


class TestCheckedBeforeAnythingIsWritten(ProjectTestCase):
    def test_a_wrong_module_stops_the_whole_batch(self):
        for case, last, message in (
            ("unknown key", {"recursiv": True}, 'unknown key "recursiv" in module "api": did you mean "recursive"?'),
            ("misspelled", {"extentions": [".py"]}, 'did you mean "extensions"?'),
            ("invalid value", {"compress_level": "max"}, 'Module "api": compress_level must be one of'),
            ("no path", {"paths": []}, 'Module "api": At least one path'),
            ("paths as a text", {"paths": "api"}, '"paths" in module "api" must be a list of texts'),
            ("extensions as a text", {"extensions": ".py"}, '"extensions" in module "api" must be a list'),
            ("false as a text", {"recursive": "false"}, '"recursive" in module "api" must be true or false'),
            ("since", {"since": "old.md"}, '"since" is an option of the command line'),
            ("negative size", {"max_file_size_mb": -1}, 'Module "api": max_file_size_mb must be positive'),
            ("zip in a module", {"zip": True}, '"zip" goes at the root of the config'),
        ):
            with self.subTest(case=case):
                with self.assertRaises(ValueError) as raised:
                    self.quietly(assemble_modules, self.batch(last))
                self.assertIn(message, str(raised.exception))
                self.assertEqual(self.snapshots(), [])

    def test_an_unknown_key_at_the_root(self):
        for data in (self.batch(extentions=[".py"]), {"paths": ["core"], "extentions": [".py"]}):
            with self.assertRaisesRegex(ValueError, 'unknown key "extentions" in the config'):
                self.quietly(assemble_from_config, self.config(data))
        self.assertEqual(self.snapshots(), [])

    def test_what_was_accepted_still_is(self):
        data = {"paths": ["core"], "extensions": ["py"], "exclude_patterns": None, "description": None,
                "recursive": 1, "include_readmes": 0, "depends_on": ["x"], "show_progress": False,
                "truncation_limit_lines": 10, "max_file_size_mb": 2, "exact_filenames": []}
        content, _ = self.quietly(assemble_from_config, self.config(data))
        self.assertIn("main.py", content)

    def test_every_field_has_a_type(self):
        names = {field.name for field in fields(AssemblerConfig)}
        self.assertEqual(names - set(CONFIG_TYPES) - NOT_KEYS, set())

    def test_the_class_refuses_a_text_for_a_list_or_a_yes_or_no(self):
        for wrong in ({"paths": "api"}, {"extensions": ".py"}, {"exclude_patterns": "x"},
                      {"recursive": "false"}):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, "must be"):
                AssemblerConfig(**{"paths": ["."], "extensions": [".py"], **wrong})

    def test_clip_is_refused_before_a_batch_is_assembled(self):
        name = self.config(self.batch())
        with patch("sys.argv", ["code-assembler", "--config", name, "--clip"]):
            with self.assertRaises(SystemExit):
                self.quietly(cli.main)
        self.assertEqual(self.snapshots(), [])

    def test_the_config_is_not_changed(self):
        data = self.batch({"output_file": "a.md"})
        before = json.dumps(data)
        check_config(data)
        self.assertEqual(json.dumps(data), before)


class TestOutputFile(ProjectTestCase):
    """`output_file` means `output` everywhere."""

    def test_in_a_module(self):
        result, _ = self.quietly(assemble_modules, self.batch({"output_file": "my_api.md"}))
        self.assertEqual(result["failed"], {})
        self.assertEqual(result["succeeded"]["api"], "my_api.md")
        self.assertIn("my_api.md", (self.project / "codebase_core.md").read_text(encoding="utf-8"))
        self.assertIn('module: "api"', (self.project / "my_api.md").read_text(encoding="utf-8"))

    def test_at_the_root(self):
        for function, argument in ((assemble_modules, self.batch(output_file="all.md")),
                                   (assemble_from_config, self.config(self.batch(output_file="all.md")))):
            result, _ = self.quietly(function, argument)
            self.assertEqual(result["succeeded"], {"core": "all_core.md", "api": "all_api.md"})

    def test_output_wins(self):
        self.quietly(assemble_from_config, self.config(
            {"paths": ["core"], "extensions": [".py"], "output": "a.md", "output_file": "b.md"}))
        self.assertEqual(self.snapshots(), ["a.md"])


class TestSaveConfig(ProjectTestCase):
    def test_every_option_that_has_a_key_is_saved(self):
        argv = ["code-assembler", "core", "-e", ".py", "-o", "out.zip", "--zip", "-x", "secret",
                "--no-recursive", "--no-readmes", "--no-default-excludes", "--max-size", "3",
                "--compress", "--compress-level", "summaries", "--description", "My project",
                "--save-config", "saved.json"]
        with patch("sys.argv", argv):
            self.quietly(cli.main)
        saved = json.loads((self.project / "saved.json").read_text(encoding="utf-8"))
        self.assertEqual(set(saved), set(cli._CONFIG_KEYS.values()))
        self.assertEqual(saved["description"], "My project")
        check_config(saved)


if __name__ == "__main__":
    unittest.main()
