"""Files `--rebuild` will refuse, a module without a name, and `null` (REP-17)."""

import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from code_assembler.core import assemble_codebase, assemble_from_config


class TestSmallRefusals(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(directory.name)
        for name in ("p/src/a.py", "p/shared/b.py"):
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_text("A = 1\n", encoding="utf-8")
        os.chdir("p/src")

    def assemble(self, paths):
        """What is said on stderr."""
        with redirect_stderr(StringIO()) as errors, redirect_stdout(StringIO()):
            assemble_codebase(paths, [".py"], output="../s.md", show_progress=False)
        return errors.getvalue()

    def from_config(self, config):
        Path("c.json").write_text(json.dumps(config), encoding="utf-8")
        with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            return assemble_from_config("c.json")

    def test_files_that_will_be_refused_are_announced(self):
        self.assertIn("1 file(s) outside the current directory, such as ../shared/b.py: "
                      "--rebuild refuses them.", self.assemble([".", "../shared"]))

    def test_files_that_will_be_rebuilt_are_not(self):
        self.assertNotIn("--rebuild refuses", self.assemble(["../shared"]))
        self.assertNotIn("--rebuild refuses", self.assemble(["."]))

    def test_a_module_must_have_a_name(self):
        with self.assertRaisesRegex(ValueError, "a module must have a name"):
            self.from_config({"extensions": [".py"], "modules": {"": {"paths": ["."]}}})

    def test_null_exact_filenames_are_accepted_again(self):
        config = {"paths": ["."], "extensions": [".py", "Makefile"], "exact_filenames": None,
                  "output": "../s.md", "show_progress": False}
        self.assertIn("a.py", self.from_config(config))

    def test_the_other_nulls_are_still_refused(self):
        with self.assertRaisesRegex(ValueError, '"recursive" in the config must be'):
            self.from_config({"paths": ["."], "extensions": [".py"], "recursive": None})


if __name__ == "__main__":
    unittest.main()
