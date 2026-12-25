"""
One key per file, the same everywhere in a snapshot, whatever the way its path
was given; and what `--rebuild` does with these keys (AUD-012).
"""
import json
import ntpath
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from code_assembler import cli
from code_assembler.core import assemble_codebase, assemble_modules
from code_assembler.paths import (
    file_key, path_on_drive, reason_to_refuse, without_common_climb,
)
from code_assembler.rebuilder import CodebaseRebuilder
from code_assembler.snapshot import find_metadata, metadata_check


class TestFileKey(unittest.TestCase):
    PROJECT = r"C:\Users\x\proj"

    def test_a_windows_key_never_holds_a_drive_or_a_backslash(self):
        for path, key in {
            r"C:\Users\x\proj\src\a.py": "src/a.py",
            r"c:\users\X\proj\src\a.py": "src/a.py",
            r"\\?\C:\Users\x\proj\src\a.py": "src/a.py",
            r"C:\Users\x\shared\a.py": "../shared/a.py",
            r"D:\lib\a.py": "_drives/D/lib/a.py",
            r"d:/lib/a.py": "_drives/D/lib/a.py",
            r"\\?\D:\lib\a.py": "_drives/D/lib/a.py",
            r"\\server\share\lib\a.py": "_drives/UNC/server/share/lib/a.py",
            r"\\?\UNC\server\share\a.py": "_drives/UNC/server/share/a.py",
        }.items():
            with self.subTest(path=path):
                self.assertEqual(file_key(path, self.PROJECT, ntpath), key)
                self.assertIsNone(reason_to_refuse(key.replace("../", "")))

    def test_the_key_of_a_file_on_another_drive_leads_back_to_it(self):
        for path in (r"D:\a.py", r"D:\lib\d\a.py", r"\\server\share\a.py", r"\\server\C$\d\a.py"):
            with self.subTest(path=path):
                key = file_key(path, self.PROJECT, ntpath)
                self.assertEqual(path_on_drive(key, ntpath), path)

    def test_a_relative_key_is_not_on_a_drive(self):
        for key in ("src/a.py", "../_drives/D/a.py", "_drives/a.py", "_drives/lib/a.py", "_drives/UNC/a.py"):
            with self.subTest(key=key):
                self.assertIsNone(path_on_drive(key, ntpath))
        self.assertIsNone(path_on_drive("_drives/D/a.py", posixpath))

    def test_a_backslash_in_a_linux_file_name_is_kept(self):
        self.assertEqual(file_key("/p/a\\b.py", "/p", posixpath), "a\\b.py")

    def test_the_common_climb_is_removed(self):
        for keys, paths in (
            (["../p/a.py", "../q/b.py"], ["p/a.py", "q/b.py"]),
            (["../../a.py"], ["a.py"]),
            (["../p/a.py", "_drives/D/b.py"], ["p/a.py", "_drives/D/b.py"]),
            (["_drives/a.py", "../b.py"], ["_drives/a.py", "../b.py"]),
            (["src/a.py", "../shared/b.py"], ["src/a.py", "../shared/b.py"]),
            (["../a.py", "../../b.py"], ["../a.py", "../../b.py"]),
            (["a/../b.py"], ["a/../b.py"]),
            (["../p/../../b.py"], ["p/../../b.py"]),
        ):
            with self.subTest(keys=keys):
                self.assertEqual(list(without_common_climb(keys).values()), paths)


class ProjectTestCase(unittest.TestCase):
    """w/p/src/{a.py, d/b.py}, w/shared/c.py, and snapshots in w/out/"""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # Not resolved: on macOS and Windows, it goes through a link or a
        # short name, as a path given by a user may
        self.tmp = Path(temporary.name)
        self.addCleanup(os.chdir, os.getcwd())
        self.w = self.tmp / "w"
        self.files = {
            "p/src/a.py": "A = 1\n", "p/src/d/b.py": "B = 1\n", "shared/c.py": "C = 1\n"}
        for path, text in self.files.items():
            (self.w / path).parent.mkdir(parents=True, exist_ok=True)
            (self.w / path).write_text(text, encoding="utf-8", newline="")
        (self.w / "elsewhere").mkdir()
        (self.w / "out").mkdir()
        self.snapshot = self.w / "out" / "snapshot.md"

    def assemble(self, *paths, since=None, output=None):
        output = output or self.snapshot
        with redirect_stderr(StringIO()) as messages:
            assemble_codebase(
                list(map(str, paths)), [".py"], output=str(output), show_progress=False,
                since=str(since) if since else None)
        self.messages = messages.getvalue()
        return output.read_text(encoding="utf-8")

    def delta(self, *paths):
        text = self.assemble(*paths, since=self.snapshot, output=self.w / "out" / "delta.md")
        return [line[2:] for line in text.split("---")[2].splitlines()
                if line.startswith("> ") and "Snapshot" not in line]

    def rebuild(self, name="rebuilt"):
        """What was written, and the messages."""
        output = self.tmp / name
        self.rebuilder = CodebaseRebuilder(str(self.snapshot), str(output))
        count, messages = self.rebuilder.rebuild()
        files = {p.relative_to(output).as_posix(): p.read_text(encoding="utf-8")
                 for p in output.rglob("*") if p.is_file()}
        self.assertEqual(count, len(files))
        return files, messages

    def run_cli(self, *args):
        with patch("sys.argv", ["code-assembler", *map(str, args)]), \
                redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()):
            try:
                cli.main()
                code = 0
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue()


class TestWaysToGiveAPath(ProjectTestCase):
    def test_every_way_gives_a_snapshot_that_can_be_rebuilt_and_compared(self):
        """
        With an absolute path, or `./src/a.py`, the header of a file was not
        its key in the metadata: nothing was rebuilt.
        """
        src = {"src/a.py": "A = 1\n", "src/d/b.py": "B = 1\n"}
        # From elsewhere, a link on the way (macOS) would be in the keys
        real = Path(os.path.realpath(self.w))
        for run_from, paths, expected in (
            ("p", ["src"], src),
            ("p", ["./src"], src),
            ("p", ["src/"], src),
            ("p", ["."], src),
            ("p", ["./src/a.py"], {"src/a.py": "A = 1\n"}),
            ("p", [self.w / "p" / "src"], src),
            ("p", [self.w / "p"], src),
            (real / "elsewhere", [real / "p" / "src"], {f"p/{k}": v for k, v in src.items()}),
            ("elsewhere", ["../p/src"], {f"p/{k}": v for k, v in src.items()}),
            (".", ["p", "shared"], self.files),
        ):
            with self.subTest(run_from=run_from, paths=paths):
                os.chdir(self.w / run_from)
                snapshot = self.assemble(*paths)
                self.assertEqual(self.delta(*paths), ["✅ No changes detected since last snapshot"])
                self.assertEqual(self.messages, "")

                files, messages = self.rebuild(f"rebuilt-{len(list(self.tmp.iterdir()))}")
                self.assertEqual((files, messages), (expected, []))
                self.assertEqual((self.rebuilder.missing, self.rebuilder.differing), (0, []))
                for directory in {str(self.tmp), os.path.realpath(self.tmp), Path(self.tmp).as_posix()}:
                    self.assertNotIn(directory, snapshot)

    def test_files_beside_the_project_are_refused_and_counted(self):
        os.chdir(self.w / "p")
        self.assemble("src", "../shared")
        self.assertEqual(
            self.delta("src", "../shared"), ["✅ No changes detected since last snapshot"])

        files, messages = self.rebuild()

        self.assertEqual(files, {"src/a.py": "A = 1\n", "src/d/b.py": "B = 1\n"})
        self.assertEqual(self.rebuilder.missing, 1)
        self.assertEqual(len(messages), 1)
        self.assertIn("../shared/c.py", messages[0])

    def test_a_path_through_a_link_to_the_project_gives_the_same_keys(self):
        """On macOS, /tmp and /var are links: `/tmp/p/src` given from /tmp/p
        had the key `../../../tmp/p/src/a.py`."""
        link = self.tmp / "link"
        make_directory_link(link, self.w)
        os.chdir(self.w / "p")
        snapshot = self.assemble(link / "p" / "src")
        self.assertIn("`src/a.py`", snapshot)
        self.assertEqual(self.delta("src"), ["✅ No changes detected since last snapshot"])
        self.assertEqual(set(self.rebuild()[0]), {"src/a.py", "src/d/b.py"})

    def test_a_link_inside_the_project_is_a_path_of_its_own(self):
        make_directory_link(self.w / "p" / "alias", self.w / "p" / "src")
        os.chdir(self.w / "p")
        for path in ("alias", self.w / "p" / "alias"):
            with self.subTest(path=path):
                self.assertIn("`alias/a.py`", self.assemble(path))

    def test_a_file_given_twice_is_assembled_once(self):
        """
        With two copies, `files:` counts one file too many, and if an LLM edits
        one of them, `--rebuild` takes the other: it is the original.
        """
        os.chdir(self.w / "p")
        for paths in ([".", "src"], ["src", "."], ["src", "src/a.py"], ["src", "./src/"]):
            with self.subTest(paths=paths):
                snapshot = self.assemble(*paths)
                self.assertEqual(snapshot.count("`src/a.py`"), 1)
                self.assertRegex(snapshot, r"(?m)^files: 2$")

    def test_an_absolute_pattern_excludes_from_an_absolute_path(self):
        """The paths were made relative before they were compared with the
        patterns, so the excluded files were in the snapshot."""
        os.chdir(self.w / "p")
        for pattern in (self.w / "p" / "src" / "d", "p/src/d", "src/d"):
            for output, since in (("snapshot.md", None), ("delta.md", self.w / "empty.md")):
                with self.subTest(pattern=pattern, since=since):
                    (self.w / "empty.md").write_text("", encoding="utf-8")
                    with redirect_stderr(StringIO()):
                        text = assemble_codebase(
                            [str(self.w / "p" / "src")], [".py"], [str(pattern)],
                            output=str(self.w / "out" / output), show_progress=False,
                            since=since and str(since))
                    self.assertIn("`src/a.py`", text)
                    self.assertNotIn("b.py", text)

    def test_an_empty_path_is_not_the_current_directory(self):
        """`code-assembler "$SRC"`, with SRC not set."""
        os.chdir(self.w / "p")
        self.assertNotIn("a.py", self.assemble("", "../shared"))

    def test_a_file_deleted_during_the_assembly_is_in_the_metadata(self):
        """It was left out of it, so it could not be rebuilt."""
        from code_assembler.formatters import MarkdownFormatter
        os.chdir(self.w / "p")
        generate_toc = MarkdownFormatter.generate_toc

        def delete_then_generate_toc(formatter, entries):
            os.remove("src/a.py")
            return generate_toc(formatter, entries)

        with patch.object(MarkdownFormatter, "generate_toc", delete_then_generate_toc):
            self.assemble("src")
        files, messages = self.rebuild()
        self.assertEqual((files["src/a.py"], messages), ("A = 1\n", []))


class TestNothingToAssemble(ProjectTestCase):
    """An empty snapshot was written, with exit code 0: after a mistake in a
    path, it replaced a good one."""

    def setUp(self):
        super().setUp()
        os.chdir(self.w / "p")
        self.snapshot.write_text("the previous snapshot", encoding="utf-8")

    def assert_error(self, expected, *args):
        code, output = self.run_cli(*args, "--output", self.snapshot)
        self.assertEqual(code, 1, output)
        self.assertIn("No file to assemble, so nothing was written", output)
        self.assertIn(expected, output)
        self.assertEqual(self.snapshot.read_text(encoding="utf-8"), "the previous snapshot")

    def test_the_error_says_why(self):
        (self.w / "p" / "venv").mkdir()
        (self.w / "p" / "venv" / "a.py").write_text("V = 1\n", encoding="utf-8")
        (self.w / "p" / "src" / "build").mkdir()
        for expected, args in (
            ('"srcc" not found', ["srcc", "--ext", "py"]),
            ('"" not found', ["", "--ext", "py"]),
            ('"venv" excluded by the pattern "venv"', ["venv", "--ext", "py"]),
            ('no .ts, .tsx file in "src" (excluded: build/)', ["src", "--ext", "ts", "tsx"]),
            ('(excluded: a.py, build/, d/)', ["src", "--ext", "py", "--exclude", "a.py", "d"]),
            ('no .py, Makefile file in "src/d"', ["src/d", "--ext", "py", "Makefile", "-x", "b.py"]),
            ('"srcc" not found; "venv" excluded by the pattern "venv"; no .ts file in "src"',
             ["srcc", "venv", "src", "--ext", "ts"]),
        ):
            with self.subTest(args=args):
                self.assert_error(expected, *args)

    def test_every_file_left_out(self):
        config = self.w / "config.json"
        config.write_text(json.dumps({
            "paths": ["src"], "extensions": [".py"], "output": str(self.snapshot),
            "max_file_size_mb": 0.000001, "truncate_large_files": False}), encoding="utf-8")
        self.assert_error("left out: `src/a.py`: too large", "--config", config)

    def test_an_empty_module_fails_and_the_others_are_assembled(self):
        (self.w / "p" / "empty").mkdir()
        result = assemble_modules({
            "extensions": [".py"], "output": str(self.w / "out" / "m.md"), "show_progress": False,
            "modules": {"src": {"paths": ["src"]}, "empty": {"paths": ["empty"]}}})
        self.assertEqual(list(result["succeeded"]), ["src"])
        self.assertIn('no .py file in "empty"', result["failed"]["empty"])
        self.assertFalse((self.w / "out" / "m_empty.md").exists())

    def test_an_empty_delta_is_a_result(self):
        self.assemble("src")
        self.assertEqual(self.delta("src"), ["✅ No changes detected since last snapshot"])
        (self.w / "p" / "src" / "a.py").unlink()
        self.assertEqual(self.delta("src"), ["❌ Deleted (1): `src/a.py`"])
        # Nothing left to tell which directory the snapshot was made from
        (self.w / "p" / "src" / "d" / "b.py").unlink()
        self.assertIn("could not be located", self.delta("src")[0])

    def test_a_delta_of_paths_that_do_not_exist_is_an_error(self):
        self.assemble("src")
        delta = self.w / "out" / "delta.md"
        code, output = self.run_cli(
            "srcc", "--ext", "py", "--since", self.snapshot, "--output", delta)
        self.assertEqual(code, 1)
        self.assertIn('"srcc" not found', output)
        self.assertFalse(delta.exists())

    def test_a_missing_path_among_others_is_reported(self):
        """A config shared by several projects may name a directory that one of
        them doesn't have."""
        for missing in ("docs", str(self.w / "p" / "docs")):
            for since in (None, self.snapshot):
                with self.subTest(missing=missing, since=since):
                    text = self.assemble(
                        "src", missing, since=since, output=since and self.w / "out" / "delta.md")
                    self.assertIn(f'"{missing}" not found', self.messages)
                    self.assertIn("Asked for, but not found: 1 path(s)\n\n- `docs`\n", text)


class TestExclusions(ProjectTestCase):
    def keys(self, *paths, exclude=()):
        """The files assembled, after a check that `--since` finds the same."""
        def run(output, since=None):
            with redirect_stderr(StringIO()) as messages:
                text = assemble_codebase(
                    list(map(str, paths)), [".py"], list(map(str, exclude)), output=str(output),
                    show_progress=False, since=since)
            self.messages = messages.getvalue()
            return sorted(find_metadata(text)[1]["files"])

        keys = run(self.snapshot)
        (self.w / "empty.md").write_text("", encoding="utf-8")
        self.assertEqual(run(self.w / "out" / "delta.md", str(self.w / "empty.md")), keys)
        return keys

    def write(self, *names):
        for name in names:
            path = self.w / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("X = 1\n", encoding="utf-8")

    def test_a_directory_above_the_path_given_does_not_exclude_it(self):
        """`build` is excluded by default. Everything was, for a project in a
        directory of that name, and the snapshot was empty."""
        self.write("build/q/src/a.py", "build/q/src/dist/b.py")
        real = Path(os.path.realpath(self.w))
        for run_from, path, key in (
            ("elsewhere", real / "build" / "q" / "src", "../build/q/src/a.py"),
            ("elsewhere", "../build/q/src/", "../build/q/src/a.py"),
            ("build/q", self.w / "build" / "q" / "src", "src/a.py"),
            (".", "build/q", "build/q/src/a.py"),
        ):
            with self.subTest(run_from=run_from, path=path):
                os.chdir(real / run_from)
                self.assertEqual(self.keys(path), [key])
                self.assertEqual(self.messages, "")

    def test_an_excluded_directory_given_among_others_is_named(self):
        """`code-assembler *` must not take venv/."""
        self.write("p/build/a.py", "p/venv/a.py")
        os.chdir(self.w / "p")
        self.assertEqual(self.keys("build", "src", "venv/"), ["src/a.py", "src/d/b.py"])
        self.assertIn('"build" excluded by the pattern "build"', self.messages)
        self.assertIn('"venv/" excluded by the pattern "venv"', self.messages)

    def test_a_file_given_by_its_path_is_never_excluded(self):
        self.write("p/build/a.py")
        os.chdir(self.w / "p")
        self.assertEqual(self.keys("build/a.py"), ["build/a.py"])

    def test_a_pattern_with_a_slash_is_compared_with_the_whole_path(self):
        self.write("p/src/generated/g.py")
        os.chdir(self.w / "p")
        kept = ["src/a.py", "src/d/b.py"]
        absolute = self.w / "p" / "src"
        for path, pattern in (
            ("src", "src/generated"), ("src", "src/generated/"), (".", "src/generated"),
            (absolute, "src/generated"), (absolute, "p/src/generated"),
            (absolute, absolute / "generated"),
        ):
            with self.subTest(path=path, pattern=pattern):
                self.assertEqual(self.keys(path, exclude=[pattern]), kept)

    def test_wildcards_in_a_pattern_with_a_slash(self):
        """
        `src/*/keys.py`, usual in a .gitignore, excluded nothing: wildcards
        were only read in a pattern without "/". The file was in the snapshot,
        and nothing said so (AUD-021).
        """
        self.write("p/src/secret/keys.py", "p/src/[...slug]/page.py")
        os.chdir(self.w / "p")
        a, b, keys, page = "src/a.py", "src/d/b.py", "src/secret/keys.py", "src/[...slug]/page.py"
        self.assertEqual(self.keys("src"), sorted([a, b, keys, page]))
        for pattern, excluded in {
            "src/*/keys.py": [keys], "src/secret/*": [keys], "**/secret/*": [keys], "*/keys.py": [keys],
            "./src/secret": [keys], "SRC/Secret": [keys], "src/**/keys.py": [keys],
            "src/**/secret/**/keys.py": [keys], "**/keys.py": [keys], "src/se?ret": [keys],
            "src\\secret\\*": [keys], "src/*/*.py": [b, keys, page], "src/[...slug]/*": [page],
            # one component for `*`, and one character at least for `?`
            "src/*.py": [a], "src/*/secret/keys.py": [], "src/secret?/keys.py": [], "secret/*/keys.py": [],
        }.items():
            for path in ("src", self.w / "p" / "src"):
                with self.subTest(pattern=pattern, path=path):
                    self.assertEqual(self.keys(path, exclude=[pattern]),
                                     sorted({a, b, keys, page} - set(excluded)))
                    self.assertEqual("excluded nothing" in self.messages, not excluded)

    def test_an_absolute_pattern_applies_however_the_path_is_given(self):
        """`code-assembler src -x "$PWD/src/secret"` excluded nothing (AUD-021)."""
        self.write("p/src/secret/keys.py")
        make_directory_link(self.tmp / "link", self.w)
        for project in (self.w / "p", self.tmp / "link" / "p"):  # $PWD may go through a link
            for pattern in ("src/secret", "src/*/keys.py", "**/secret"):
                for run_from, path in (
                    ("p", "src"), ("p", "./src"), ("p", "."), ("p", self.w / "p" / "src"),
                    ("p", self.tmp / "link" / "p" / "src"),
                ):
                    with self.subTest(project=project, pattern=pattern, path=path):
                        os.chdir(self.w / run_from)
                        self.assertEqual(
                            self.keys(path, exclude=[project / pattern]), ["src/a.py", "src/d/b.py"])
                        self.assertEqual(self.messages, "")

    def test_an_absolute_pattern_does_not_change_what_the_others_match(self):
        os.chdir(self.w / "p" / "src")
        self.assertEqual(self.keys(".", exclude=["src/*", self.w / "elsewhere"]), ["a.py", "d/b.py"])
        self.assertEqual(self.messages.count("excluded nothing"), 2)

    def test_a_pattern_that_excludes_nothing_is_reported(self):
        self.write("p/src/secret/keys.py", "p/build/a.py", "p/notes.txt")
        os.chdir(self.w / "p")
        for patterns, reported in (
            (["src/secrte"], ["src/secrte"]),
            (["secrte", "src/secret"], ["secrte"]),
            (["/src/secret"], ["/src/secret"]),
            (["*.txt"], []),  # not a file to assemble, but it is there
            (["secret", "src/secret", "src/secret/*", "**/keys.py"], ["**/keys.py"]),
            (["src/gone", "./src/gone"], ["./src/gone"]),
            # useless: excluded by default
            (["build/*", "**/build/**", "node_modules/", "*.pyc", "venv"], []),
        ):
            with self.subTest(patterns=patterns):
                self.keys(".", exclude=patterns)
                self.assertEqual(
                    [line.split('"')[1] for line in self.messages.splitlines()], reported)

    def test_a_file_given_by_its_path_leaves_a_pattern_unused(self):
        os.chdir(self.w / "p")
        self.assertEqual(self.keys("src/a.py", exclude=["src/a.py"]), ["src/a.py"])
        self.assertIn('the exclusion pattern "src/a.py" excluded nothing', self.messages)

    def test_a_pattern_common_to_modules_is_reported_if_no_module_needs_it(self):
        self.write("one/secret/a.py", "one/b.py", "two/a.py", "three/a.py")
        os.chdir(self.w)
        with redirect_stderr(StringIO()) as messages:
            result = assemble_modules({
                "extensions": [".py"], "output": str(self.w / "out" / "m.md"), "show_progress": False,
                "exclude_patterns": ["secret", "secrte"],
                "modules": {"one": {"paths": ["one"]}, "two": {"paths": ["two"]},
                            "three": {"paths": ["three"], "exclude_patterns": ["own"]},
                            "gone": {"paths": ["gone"]}}})
        self.assertEqual(list(result["succeeded"]), ["one", "two", "three"])
        self.assertEqual(messages.getvalue().split("[!]")[1:], [
            ' module "three": the exclusion pattern "own" excluded nothing.\n  ',
            ' the exclusion pattern "secrte" excluded nothing.\n'])

    def test_the_current_directory_is_not_a_hidden_one(self):
        """`.` was excluded by the pattern `.*`, and the snapshot was empty."""
        self.write("p/.hidden/a.py")
        os.chdir(self.w / "p")
        self.assertEqual(self.keys(".", exclude=[".*"]), ["src/a.py", "src/d/b.py"])
        self.assertEqual(self.keys("../p", exclude=[".*"]), ["src/a.py", "src/d/b.py"])

    def test_a_readme_follows_the_same_rule(self):
        self.write("build/q/a.py")
        (self.w / "build" / "q" / "README.md").write_text("Shown.\n", encoding="utf-8")
        os.chdir(self.w)
        self.assertIn("Shown.", self.assemble("build/q"))


class TestRefusedPaths(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name).resolve()
        self.output = self.tmp / "a" / "b" / "output"

    def rebuild(self, *paths, formats=True, contents=None):
        """Rebuild a snapshot holding these paths, and return the messages."""
        blocks = "".join(
            f"## `{path}`\n\n```\n{content}\n```\n\n"
            for path, content in zip(paths, contents or ["x = 1"] * len(paths)))
        metadata = {"files": {path: "" for path in paths}}
        if formats:
            metadata.update(hashes={path: "" for path in paths}, formats={})
            metadata["check"] = metadata_check(metadata)
        snapshot = self.tmp / "snapshot.md"
        snapshot.write_text(
            f"{blocks}\n<!-- CODE_ASSEMBLER_METADATA\n{json.dumps(metadata)}\n-->", encoding="utf-8")
        self.rebuilder = CodebaseRebuilder(str(snapshot), str(self.output))
        return self.rebuilder.rebuild()[1]

    def written(self):
        return sorted(p.relative_to(self.tmp).as_posix() for p in self.tmp.rglob("*.*")
                      if p.is_file() and p.name != "snapshot.md")

    def test_a_path_leading_out_of_the_output_directory_is_refused(self):
        for path in (
            "../evil.py", "src/../../evil.py", "src/../evil.py", "..\\evil.py", "src\\..\\..\\evil.py",
            "/evil.py", "\\evil.py", "\\\\server\\share\\evil.py", "//server/share/evil.py",
            "C:/dir/evil.py", "C:\\dir\\evil.py", "C:evil.py", "c:evil.py",
        ):
            for formats in (True, False):
                with self.subTest(path=path, formats=formats):
                    # `ok.py`, so that `../` is not common to all the files
                    messages = self.rebuild("ok.py", path, formats=formats)
                    self.assertEqual(self.written(), ["a/b/output/ok.py"])
                    self.assertEqual(self.rebuilder.missing, 1)
                    self.assertTrue(any("Security skip" in m and path in m for m in messages), messages)

    def test_nothing_is_written_in_a_git_directory(self):
        """A `.git/config` can make Git run a command (AUD-023)."""
        for path in (
            ".git/config", "sub/.git/hooks/pre-commit", ".GIT/config", ".git./config", ".git /config",
            ".git. ./config", "git~1/config", "GIT~1/config", "sub\\.git\\config", ".git",
        ):
            for formats in (True, False):
                with self.subTest(path=path, formats=formats):
                    messages = self.rebuild("ok.py", path, formats=formats)
                    self.assertEqual([p.name for p in self.output.rglob("*")], ["ok.py"])
                    self.assertEqual(self.rebuilder.missing, 1)
                    self.assertTrue(any("Security skip" in m and path in m for m in messages), messages)

    def test_names_that_start_like_a_git_directory_are_accepted(self):
        paths = [".gitignore", ".github/workflows/ci.yml", ".gitattributes", "a.git/x.py", "git/x.py", "git~10.py"]
        self.assertEqual(self.rebuild(*paths), [])
        self.assertEqual({p.relative_to(self.output).as_posix() for p in self.output.rglob("*") if p.is_file()},
                         set(paths))

    def test_what_is_behind_the_common_climb_is_checked_too(self):
        for path in ("../../C:/evil.py", "../..//evil.py", "../a/../../evil.py", "../.git/evil.py"):
            with self.subTest(path=path):
                self.assertIn("Security skip", self.rebuild(path)[0])
                self.assertEqual(self.written(), [])

    def test_the_common_climb_of_a_4_7_snapshot_is_refused(self):
        self.assertIn("Security skip", self.rebuild("../src/a.py", formats=False)[0])
        self.assertEqual(self.rebuild("../src/a.py"), [])

    def test_two_dots_in_a_name_are_accepted(self):
        """`app/[...slug]/page.tsx` is a common name with Next.js."""
        paths = ["app/[...slug]/page.tsx", "a..b.py", "..c/d.py"]
        for formats in (True, False):
            with self.subTest(formats=formats):
                self.assertEqual(self.rebuild(*paths, formats=formats), [])
                self.assertEqual(self.written(), sorted(f"a/b/output/{p}" for p in paths))

    def test_a_link_in_the_output_directory_is_not_followed_out_of_it(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        self.output.mkdir(parents=True)
        make_directory_link(self.output / "src", outside)
        messages = self.rebuild("src/evil.py", "ok.py")
        self.assertIn("Security skip", messages[0])
        self.assertEqual(self.written(), ["a/b/output/ok.py"])

    def test_a_file_does_not_replace_another_one_of_the_snapshot(self):
        """Names that differ by case only are one file on Windows and macOS.
        A link does the same on every system."""
        (self.output / "src").mkdir(parents=True)
        make_directory_link(self.output / "SRC2", self.output / "src")
        messages = self.rebuild("src/a.py", "SRC2/a.py", contents=["x = 1", "x = 2"])
        self.assertEqual(self.rebuilder.missing, 1)
        self.assertIn("SRC2/a.py: it is the same file as src/a.py", messages[0])
        self.assertEqual((self.output / "src" / "a.py").read_text(encoding="utf-8"), "x = 1")

        self.assertEqual(self.rebuild("src/a.py", "SRC2/a.py"), [])

    def test_names_that_differ_by_case_only_are_both_written_or_reported(self):
        self.rebuild("a.py", "A.py", contents=["x = 1", "x = 2"])
        self.assertEqual(self.rebuilder.missing, 2 - len(self.written()))


class TestExitCode(ProjectTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.w / "p")
        self.text = self.assemble("src")

    def rebuild_edited(self, *replacements):
        text = self.text
        for old, new in replacements:
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.snapshot.write_text(text, encoding="utf-8")
        return self.run_cli("--rebuild", self.snapshot, "--output-dir", self.tmp / "rebuilt")

    def test_nothing_missing(self):
        code, output = self.rebuild_edited()
        self.assertEqual(code, 0, output)
        self.assertNotIn("missing", output)

    def test_an_edited_file_is_not_missing(self):
        self.assertEqual(self.rebuild_edited(("A = 1", "A = 2"))[0], 0)

    def test_a_missing_file_is_named_and_the_others_are_written(self):
        code, output = self.rebuild_edited(("### `src/a.py`", "The file src/a.py"))
        self.assertEqual(code, 1)
        self.assertIn("Content not found for: src/a.py", output)
        self.assertIn("1 file(s) of the snapshot are missing", output)
        self.assertTrue((self.tmp / "rebuilt" / "src" / "d" / "b.py").is_file())

    def test_a_file_missing_from_the_metadata_is_noticed(self):
        """4.7 left files on another drive out of the metadata, and `--rebuild`
        didn't mention them."""
        code, output = self.rebuild_edited(("\nfiles: 2\n", "\nfiles: 3\n"))
        self.assertEqual(code, 1)
        self.assertIn("holds 3 file(s), but its metadata lists only 2", output)
        self.assertIn("1 file(s) of the snapshot are missing", output)

    def test_a_number_of_files_in_a_content_is_not_the_one_of_the_snapshot(self):
        frontmatter = re.match(r"---\n.*?\n---\n", self.text, re.DOTALL).group()
        code, output = self.rebuild_edited(
            (frontmatter, ""), ("B = 1", 'B = """\n---\nfiles: 12\n---\n"""'))
        self.assertEqual(code, 0, output)

    def test_no_metadata(self):
        code, output = self.rebuild_edited(("CODE_ASSEMBLER_METADATA", "METADATA"))
        self.assertEqual(code, 1)
        self.assertIn("No valid metadata", output)

    def test_an_empty_delta_misses_nothing(self):
        self.text = self.assemble("src", since=self.snapshot, output=self.w / "out" / "delta.md")
        self.assertRegex(self.text, r"(?m)^files: 0$")
        self.assertEqual(self.rebuild_edited()[0], 0)


def make_directory_link(link: Path, target: Path) -> None:
    """A junction on Windows, where a symlink needs a privilege."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


if sys.platform == "win32":  # not a skip: exactly one is expected, see check_skipped.py

    class TestAnotherDrive(ProjectTestCase):
        def setUp(self):
            super().setUp()
            self.lib = self._directory_on_another_drive()
            (self.lib / "d.py").write_text("D = 1\n", encoding="utf-8", newline="")
            (self.lib / "e.py").write_text("E = 1\n", encoding="utf-8", newline="")
            self.key = "_drives/" + self.lib.as_posix().replace(":", "")

        def _directory_on_another_drive(self) -> Path:
            """In CI, a real drive if there is another one. Else, one made by
            `subst`: a test doesn't write at the root of someone's drives."""
            here = Path(os.path.abspath(self.tmp)).drive.upper()
            letters = [f"{letter}:" for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ" if f"{letter}:" != here]
            for drive in letters if os.environ.get("CI") else ():
                try:
                    temporary = tempfile.TemporaryDirectory(dir=f"{drive}\\")
                except OSError:
                    continue
                self.addCleanup(temporary.cleanup)
                return Path(temporary.name)
            drive = next(d for d in reversed(letters) if not os.path.exists(f"{d}\\"))
            target = self.tmp / "other drive" / "lib"
            target.mkdir(parents=True)
            subprocess.run(["subst", drive, str(target.parent)], check=True)
            self.addCleanup(subprocess.run, ["subst", drive, "/D"], check=True)
            return Path(f"{drive}\\lib")

        def test_an_archive_refuses_a_file_on_another_drive(self):
            """NOM-2: there is no name it could have in the archive."""
            from code_assembler import assemble_zip
            os.chdir(self.w / "p")
            with self.assertRaisesRegex(ValueError, "they are not on one drive"):
                assemble_zip([".", str(self.lib)], [".py"], output="a.zip", show_progress=False)
            self.assertFalse(Path("a.zip").exists())

        def test_a_file_on_another_drive_is_rebuilt(self):
            """It was in the document, but not in the metadata: `--rebuild`
            left it out without a word."""
            os.chdir(self.w / "p")
            snapshot = self.assemble("src", self.lib)
            files, messages = self.rebuild()
            self.assertEqual(messages, [])
            self.assertEqual(files, {
                "src/a.py": "A = 1\n", "src/d/b.py": "B = 1\n",
                f"{self.key}/d.py": "D = 1\n", f"{self.key}/e.py": "E = 1\n"})
            self.assertIn(f"`{self.key}/d.py`", snapshot)
            self.assertNotIn(str(self.lib), snapshot)

        def test_since_compares_the_files_on_another_drive(self):
            for made_from, paths in (
                ("p", ["src", self.lib]),
                ("elsewhere", [self.w / "p" / "src", self.lib]),
                ("p", [self.lib]),
            ):
                with self.subTest(made_from=made_from, paths=paths):
                    os.chdir(self.w / made_from)
                    (self.lib / "d.py").write_text("D = 1\n", encoding="utf-8")
                    self.assemble(*paths)
                    self.assertEqual(
                        self.delta(*paths), ["✅ No changes detected since last snapshot"])
                    (self.lib / "d.py").write_text("D = 2\n", encoding="utf-8")
                    (self.lib / "e.py").rename(self.lib / "f.py")
                    self.assertEqual([line.split(" ", 1)[1].strip() for line in self.delta(*paths)],
                                     ["Modified (1): d.py", "Added (1): f.py",
                                      f"Deleted (1): `{self.key}/e.py`"])
                    (self.lib / "f.py").rename(self.lib / "e.py")


if __name__ == "__main__":
    unittest.main()
