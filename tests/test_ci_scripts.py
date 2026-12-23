"""The scripts of .github/scripts/ that decide whether CI passes."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / ".github" / "scripts"


class ScriptTestCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, **files):
        for name, text in files.items():
            (self.root / name.replace("__", ".")).write_text(text, encoding="utf-8")

    def run_in_root(self, *command):
        return subprocess.run(
            command, cwd=self.root, capture_output=True, text=True, encoding="utf-8")

    def run_script(self, name, *args):
        result = self.run_in_root(sys.executable, str(SCRIPTS / name), *args)
        self.assertEqual(result.stderr, "")
        return result.returncode, result.stdout


class TestCheckChangelog(ScriptTestCase):
    """`towncrier check` skips a branch that edits CHANGELOG.md: one that
    edited it by hand, without a fragment, passed (AUD-016)."""

    def git(self, *args):
        result = self.run_in_root(
            "git", "-c", "user.name=t", "-c", "user.email=t@example.org",
            "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args)
        self.assertEqual(result.returncode, 0, result.stderr)

    def commit(self, version, changelog, code):
        self.write(pyproject__toml=f'[project]\nversion = "{version}"\n', CHANGELOG__md=changelog,
                   code__py=code)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "commit")

    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")
        self.commit("1.0.0", "1.0.0\n", "x = 1\n")
        self.git("checkout", "-q", "-b", "branch")

    def check(self):
        return self.run_script("check_changelog.py", "main")

    def test_an_edit_by_hand_is_refused(self):
        self.commit("1.0.0", "1.0.0, edited\n", "x = 2\n")
        code, output = self.check()
        self.assertEqual(code, 1)
        self.assertIn("changelog.d/", output)

    def test_a_release_is_accepted(self):
        self.commit("1.1.0", "1.1.0\n1.0.0\n", "x = 1\n")
        self.assertEqual(self.check()[0], 0)

    def test_a_branch_that_leaves_it_alone_is_accepted(self):
        self.commit("1.0.0", "1.0.0\n", "x = 2\n")
        self.assertEqual(self.check()[0], 0)

    def test_a_release_made_on_main_since_does_not_count(self):
        self.commit("1.0.0", "1.0.0\n", "x = 2\n")
        self.git("checkout", "-q", "main")
        self.commit("1.1.0", "1.1.0\n1.0.0\n", "x = 1\n")
        self.git("checkout", "-q", "branch")
        self.assertEqual(self.check()[0], 0)


class TestCheckSkipped(ScriptTestCase):
    def test_an_expected_failure_is_not_a_skipped_test(self):
        """An `xfail` test was counted as skipped, though it does run (AUD-016)."""
        self.write(test_them__py='''
import unittest
import pytest

@pytest.mark.xfail
def test_expected_failure():
    assert False

@pytest.mark.skip(reason="one")
def test_skipped():
    pass

class TestCase(unittest.TestCase):
    def test_skipped_too(self):
        self.skipTest("two")

    @unittest.expectedFailure
    def test_expected_failure(self):
        self.fail()
''')
        result = self.run_in_root(
            sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml=report.xml")
        self.assertIn("2 skipped, 2 xfailed", result.stdout)

        self.assertEqual(self.run_script("check_skipped.py", "report.xml", "2")[0], 0)
        for wrong in ("1", "3", "4"):
            self.assertEqual(self.run_script("check_skipped.py", "report.xml", wrong)[0], 1)


if __name__ == "__main__":
    unittest.main()
