"""The archive of `--zip` and `assemble_zip`."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from code_assembler import archive, assemble_zip, code_maps
from code_assembler.archive import Module, write_archive
from code_assembler.config import AssemblerConfig
from code_assembler.utils import estimate_tokens

PY = 'def f(x):\n    """Twice.\n\n    More.\n    """\n    return x * 2\n'


class ArchiveTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(os.path.realpath(directory.name))
        self.addCleanup(os.chdir, os.getcwd())
        self.project = self.tmp / "proj"
        self.project.mkdir()
        os.chdir(self.project)

    def write(self, name, content="X = 1\n"):
        path = Path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    def make(self, paths=(".",), extensions=(".py",), output="../a.zip", **options):
        self.screen, self.errors = StringIO(), StringIO()
        with redirect_stdout(self.screen), redirect_stderr(self.errors):
            self.result = assemble_zip(list(paths), list(extensions), output=output, **options)
        return self.read(output)

    def read(self, output):
        with zipfile.ZipFile(output) as made:
            return {info.filename: made.read(info) for info in made.infolist()}

    def manifest(self, entries):
        return json.loads(entries["_context/MANIFEST.json"])

    def index(self, entries):
        return entries["_context/INDEX.md"].decode("utf-8")

    def refused(self, message, **arguments):
        with self.assertRaisesRegex(ValueError, message):
            self.make(**arguments)
        self.assertFalse((self.tmp / "a.zip").exists())


class TestEntries(ArchiveTestCase):
    def test_the_order_of_the_entries_and_the_bytes_of_the_files(self):
        for name in ("z.py", "a/c/k.py", "a.b/k.py", "a-b/k.py", "a/k.py", "été.py"):
            self.write(name)
        self.write("crlf.py", b"A = 1\r\nB = 2")
        self.write("latin.py", "# coding: latin-1\nA = 'é'\n".encode("latin-1"))
        entries = self.make()
        files = sorted(["a-b/k.py", "a.b/k.py", "a/c/k.py", "a/k.py", "crlf.py", "latin.py",
                        "z.py", "été.py"], key=str.encode)
        self.assertEqual(list(entries), [
            "_START_HERE.md", "_context/INDEX.md", "_context/MANIFEST.json", "_context/maps.md",
            "_context/maps/a-b.md", "_context/maps/a.b.md", "_context/maps/a.md",
            "_context/maps/a/c.md", *files])
        manifest = self.manifest(entries)
        self.assertEqual(list(manifest["files"]), files)
        for name in files:
            data = Path(name).read_bytes()
            self.assertEqual(entries[name], data)
            self.assertEqual(manifest["files"][name]["sha256"], hashlib.sha256(data).hexdigest())
            self.assertEqual(manifest["files"][name]["bytes"], len(data))
        self.assertEqual(manifest["files"]["crlf.py"]["eol"], "crlf")
        self.assertEqual(manifest["files"]["latin.py"]["encoding"], "iso8859-1")
        self.assertEqual(
            (self.result.files, self.result.maps, self.result.maps_only, self.result.left_out),
            (8, 5, 0, {}))

    def test_the_fields_of_each_entry_say_nothing_of_the_machine(self):
        self.write("a.py")
        self.make()
        with zipfile.ZipFile("../a.zip") as made:
            for info in made.infolist():
                self.assertEqual(
                    (info.compress_type, info.date_time, info.create_system, info.extra,
                     info.external_attr >> 16),
                    (zipfile.ZIP_STORED, (1980, 1, 1, 0, 0, 0), 3, b"", 0o100644))

    def test_the_same_files_give_the_same_archive(self):
        """V-40: one fingerprint, the same on every system and Python."""
        self.write("été.py", "def été():\n    return 1\n")
        self.write("crlf.py", b"def f():\r\n    return 1\r\n")
        self.write("empty.py", "")
        self.write("latin.py", "# coding: latin-1\nA = 'é'\n".encode("latin-1"))
        self.write("root.py", PY)
        for directory in ("a", "a-b", "a.b", "a/c"):
            self.write(f"{directory}/k.py", PY)
        made = {"version": "4.9.0", "python": "3.13", "chardet": "7.6.0", "parsers": {}}
        with patch.object(archive, "made_with", lambda maps: made), \
                patch.object(archive, "_commit", lambda found: (None, False)):
            self.make()
            first = (self.tmp / "a.zip").read_bytes()
            os.utime("root.py", (1, 1))
            os.chmod("root.py", 0o600)
            self.make()
        self.assertEqual((self.tmp / "a.zip").read_bytes(), first)
        self.assertEqual(hashlib.sha256(first).hexdigest(), "315dc26da88cfc326edc23c662b7d847257ff67cb60cd25936e3c0967d615207")

    def test_another_seed_of_hashing_changes_nothing(self):
        for name in ("a.py", "b.js", "c/d.md"):
            self.write(name)
        script = ("from code_assembler import assemble_zip\n"
                  "assemble_zip(['.'], ['.py', '.js', '.md'], output='../{}.zip', show_progress=False)")
        source = str(Path(archive.__file__).parent.parent)
        for seed in ("1", "2"):
            subprocess.run([sys.executable, "-c", script.format(seed)], check=True, capture_output=True,
                           env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": os.pathsep.join(
                               filter(None, [source, os.environ.get("PYTHONPATH")]))})
        self.assertEqual((self.tmp / "1.zip").read_bytes(), (self.tmp / "2.zip").read_bytes())

    def test_paths_that_name_the_same_files_give_the_same_archive(self):
        self.write("src/a.py")
        self.write("docs/b.md")
        first = self.make(paths=["src"])
        os.chdir("docs")
        self.assertEqual(self.make(paths=["../src"]), first)
        self.assertIn("The names start from ..", self.screen.getvalue())
        os.chdir(self.tmp)
        entries = self.make(paths=[str(self.project / "src")], output="a.zip")
        self.assertIn("proj/src/a.py", entries)

    def test_a_path_outside_is_refused(self):
        self.write("src/a.py")
        self.write("../outside/k.py")
        self.refused(r"\.\./outside/k\.py can't be put with the others: their names don't start from "
                     "the same directory", paths=["src", "../outside"])

    def test_an_output_that_is_not_a_zip_file(self):
        self.write("a.py")
        for output in ("", "out/", ".", "a.txt"):
            with self.subTest(output), self.assertRaisesRegex(ValueError, "the output"):
                assemble_zip(["."], [".py"], output=output, show_progress=False)
        self.assertEqual(os.listdir("."), ["a.py"])

    def test_the_output_is_not_in_itself(self):
        self.write("a.py")
        first = self.make(extensions=[".py", ".zip"], output="a.zip")
        self.assertEqual(self.make(extensions=[".py", ".zip"], output="a.zip"), first)
        self.assertNotIn("a.zip", first)


class TestNames(ArchiveTestCase):
    def test_the_names_of_the_archive_are_refused(self):
        for name in ("_start_here.MD", "_Context/x.py"):
            with self.subTest(name):
                self.write(name)
                self.refused("this name is the archive's own", extensions=[".py", ".md", ".MD"])
                os.remove(name)
        self.write("sub/_context/x.py")
        self.assertIn("sub/_context/x.py", self.make())

    def test_two_maps_that_would_be_one_file(self):
        self.write("x/a.py")
        self.write("x.md/y/b.py")
        self.refused("the maps of x/ and x.md/y/ can't be in the same archive")

    def test_two_directories_that_differ_by_their_case(self):
        self.write("src/a.py")
        self.write("Src/b.py")
        if len(os.listdir(".")) == 1:  # the system keeps one directory
            return
        self.refused("two directories would have the same map: Src/ and src/")

    def test_a_directory_named_root_has_its_own_map(self):
        self.write("_root/a.py")
        self.write("b.py")
        entries = self.make()
        self.assertIn("_context/maps.md", entries)
        self.assertIn("_context/maps/_root.md", entries)

    def test_odd_names_are_in_the_archive_and_readable_in_the_index(self):
        names = ["a b.py", "a`b.py", "[...slug].py", "-x.py", "d/é.py"]
        if os.name != "nt":
            names += ["n\nl.py", "a|b/c.py"]
        for name in names:
            self.write(name, "def (:\n")
        entries = self.make()
        for name in names:
            self.assertIn(name, entries)
        self.assertIn("`` a`b.py ``", self.index(entries))
        if os.name != "nt":
            self.assertIn("`n\\x0al.py`", self.index(entries))
            self.assertIn("| `a\\|b/` |", self.index(entries))

    def test_a_name_that_can_not_be_extracted_is_left_out(self):
        self.write("vendor/.git/hooks/pre.py")
        self.write("a.py")
        entries = self.make(use_default_excludes=False)
        self.assertNotIn("vendor/.git/hooks/pre.py", entries)
        reason = "refused: it is in the .git directory of a repository"
        self.assertEqual(self.manifest(entries)["left_out"], {"vendor/.git/hooks/pre.py": reason})
        self.assertIn(f"- `vendor/.git/hooks/pre.py`: {reason}.", self.index(entries))
        self.assertIn("vendor/.git/hooks/pre.py", self.errors.getvalue())
        os.remove("a.py")
        os.remove("../a.zip")
        self.refused("every name is refused", use_default_excludes=False)


class TestIndex(ArchiveTestCase):
    def test_the_whole_text(self):
        self.write("src/pkg/a.py", PY)
        self.write("src/pkg/bad.py", "def (:\n")
        self.write("data.json", b"{\r\n}\r\n")
        self.write("img.png", b"\x89PNG\x00")
        with patch.object(archive, "_commit", lambda found: ("c" * 40, True)):
            entries = self.make(extensions=[".py", ".json", ".png"], description="A test.")
        sizes = {name: estimate_tokens(entries[name].decode("utf-8", "replace"))
                 for name in ("src/pkg/a.py", "src/pkg/bad.py", "data.json")}
        total = sum(sizes.values())
        map_size = estimate_tokens(entries["_context/maps/src/pkg.md"].decode("utf-8"))
        self.assertEqual(self.index(entries), f"""\
# Index

A test.

4 files, about {total} tokens. Only these were asked for: .json, .png, .py, and the README files. The project may have others.

Commit `{"c" * 40}`, but some of the files are not as they are in it.

## Directories

The map of `a/b/` is `_context/maps/a/b.md`, the one of the root is `_context/maps.md`. The subdirectories have their own line. Sizes are in tokens.

| Directory | Files | Size | Size of its map |
|---|--:|--:|--:|
| (root) | 2 | {sizes["data.json"]} | no map |
| `src/pkg/` | 2 | {sizes["src/pkg/a.py"] + sizes["src/pkg/bad.py"]} | {map_size} |

## Good to know

- No map for 1 file, syntax error on line 1: `src/pkg/bad.py`.
- Not text: `img.png`.
- Line endings other than LF in 1 file, to keep as they are: `data.json`.
""")

    def test_ten_names_on_a_line(self):
        for number in range(12):
            self.write(f"f{number:02}.zig", "const a = 1;\n")
        line = "- No map for 12 files, no compression for .zig: " \
               + ", ".join(f"`f{number:02}.zig`" for number in range(10)) + " and 2 more."
        self.assertIn(line + "\n", self.index(self.make(extensions=[".zig"])))

    def test_what_was_left_out_or_is_special(self):
        self.write("big.py", "#" * 2000)
        self.write("a.py", "A = 1\n")
        self.write("l1.py", "# coding: latin-1\nA = 'é'\n".encode("latin-1"))
        self.write("d/A.py")
        self.write("d/a.py")
        cases = len(os.listdir("d")) == 2
        self.write("../outside.py")
        try:
            os.symlink(self.tmp / "outside.py", "out.py")
        except OSError:
            pass
        index = self.index(self.make(max_file_size_mb=0.001))
        self.assertIn("- `big.py`: too large: 0.0MB.", index)
        self.assertIn("- Encoding, not UTF-8 but iso8859-1: `l1.py`.", index)
        if cases:
            self.assertIn("- Only their case differs, so Windows and macOS keep one of them: "
                          "`d/A.py`, `d/a.py`.", index)
        if os.path.islink("out.py"):
            self.assertIn("- Read through a link that leads out of the project: `out.py`.", index)

    def test_a_large_project_has_a_small_index(self):
        for number in range(2600):
            self.write(f"packages/part{number % 670:03}/module_{number}.py", "A = 1\n")
        index = self.index(self.make(show_progress=False))
        self.assertLess(estimate_tokens(index), 15_000)
        self.assertIn("2,600 files, about", index)


class TestOnlyReadmes(ArchiveTestCase):
    """A README shown as context goes with files: alone, it is a mistake in
    what was asked."""

    def test_context_readmes_alone_are_refused(self):
        self.write("README.md", "# R\n")
        self.write("src/README.md", "# S\n")
        self.write("src/a.py")
        self.refused('no .pyy file in "."', extensions=[".pyy"])
        self.refused("left out: .*src/a.py.: too large", max_file_size_mb=0.000001)

    def test_a_readme_that_is_asked_for_is_a_file(self):
        self.write("README.md", "# R\n")
        self.assertIn("README.md", self.make(extensions=[".md"]))
        self.assertIn("README.md", self.make(paths=["README.md"], extensions=[".md"]))
        self.write("d/README.md", "# D\n")
        self.assertIn("d/README.md", self.make(paths=["d"], extensions=["md"]))

    def test_a_module_with_only_readmes_fails(self):
        self.write("a/x.py")
        self.write("b/README.md", "# R\n")
        configs = {name: AssemblerConfig(paths=[name], extensions=[".py"]) for name in ("a", "b")}
        with self.assertRaisesRegex(ValueError, 'module "b": No file to assemble'):
            write_archive(configs, "../a.zip", modules={name: Module() for name in configs})
        self.assertFalse((self.tmp / "a.zip").exists())


class TestWhatToTellTheModel(ArchiveTestCase):
    SENTENCE = '     Tell the model: "Read _START_HERE.md first, and follow it."'

    def test_the_screen_gives_it_under_the_first_line(self):
        self.write("a.py")
        self.make()
        lines = [line for line in self.screen.getvalue().splitlines() if line]
        first = next(i for i, line in enumerate(lines) if line.startswith("[OK]"))
        self.assertEqual(lines[first + 1], self.SENTENCE)

    def test_it_is_not_shown_without_progress(self):
        self.write("a.py")
        self.make(show_progress=False)
        self.assertNotIn("Tell the model", self.screen.getvalue())


class TestControlCharacters(ArchiveTestCase):
    def test_the_index_names_them(self):
        """`unzip` drops a line break from a name without saying it (AUD-062)."""
        if os.name == "nt":  # such a name can't be made
            return
        for name in ("nl\nx.py", "d\ty/a.py", "plain.py"):
            self.write(name)
        entries = self.make()
        self.assertIn("nl\nx.py", entries)
        self.assertIn("- A control character in their name, which some tools change when they "
                      "extract: `d\\x09y/a.py`, `nl\\x0ax.py`.\n", self.index(entries))


class TestMapsOnly(ArchiveTestCase):
    def setUp(self):
        super().setUp()
        self.write("pkg/code.py", PY)
        self.write("pkg/bad.py", "def (:\n")
        self.write("pkg/__init__.py", "")
        self.write("lone/__init__.py", "")
        self.write("README.md", "# R\n")
        self.write("img.png", b"\x89PNG\x00")

    def made(self, **options):
        return self.make(extensions=[".py", ".md", ".png"], compress=True, **options)

    def test_code_is_only_in_its_map_and_the_rest_is_there(self):
        entries = self.made()
        manifest = self.manifest(entries)
        self.assertEqual(list(manifest["maps_only"]), ["pkg/code.py"])
        self.assertEqual(list(manifest["files"]),
                         ["README.md", "img.png", "lone/__init__.py", "pkg/__init__.py", "pkg/bad.py"])
        for name in manifest["files"]:
            self.assertEqual(entries[name], Path(name).read_bytes())
        self.assertNotIn("pkg/code.py", entries)
        self.assertFalse(any(b"x * 2" in data for data in entries.values()))
        self.assertEqual((self.result.files, self.result.maps_only), (5, 1))
        self.assertIn("     1 more file is only in the maps\n", self.screen.getvalue())
        self.assertIn("Warning: 1 file of code without a map, in the archive whole: pkg/bad.py.",
                      self.screen.getvalue())
        index = self.index(entries)
        self.assertIn("**1 more file is only in the maps:** the bodies of the functions are not "
                      "in this archive.", index)
        self.assertIn("**1 file of code without a map, here whole:** `pkg/bad.py`.", index)
        self.assertIn("| `pkg/` | 2 + 1 in the map |", index)
        self.assertEqual(manifest["options"]["compress_level"], "signatures")

    def test_the_maps_are_those_of_code_maps(self):
        """API-1. A file that is in the archive has the first line of its docstrings."""
        with redirect_stderr(StringIO()):
            full = code_maps(["."], [".py"], docstrings="full")
            first = code_maps(["."], [".py"], docstrings="first_line")
        self.assertEqual(self.made()["_context/maps/pkg.md"].decode(), full["pkg"])
        self.assertEqual(self.made(compress_level="summaries")["_context/maps/pkg.md"].decode(),
                         first["pkg"])
        self.assertEqual(self.make()["_context/maps/pkg.md"].decode(), first["pkg"])

    def test_a_partial_map_is_said(self):
        try:
            import tree_sitter_c  # noqa: F401
        except ImportError:
            return
        self.write("m.c", "int f(void) { return 1; }\nint g( {{{\n")
        entries = self.make(extensions=[".c"], compress=True)
        self.assertTrue(self.manifest(entries)["maps_only"]["m.c"]["partial_map"])
        self.assertIn("The parser did not understand everything in 1 file", self.index(entries))
        self.assertIn("Bodies may be left in the map", self.errors.getvalue())

    def test_without_a_parser_the_file_is_whole(self):
        self.write("a.js", "function f() { return 1 }\n")
        with patch.dict(sys.modules, {"tree_sitter": None}), redirect_stdout(StringIO()):
            entries = self.make(extensions=[".js"], compress=True)
        self.assertIn("a.js", entries)
        self.assertIn("a.js", self.screen.getvalue())


class TestModules(ArchiveTestCase):
    def test_a_file_asked_whole_by_one_module_is_whole(self):
        self.write("app/a.py", PY)
        self.write("lib/b.py", PY)
        self.write("both.py", PY)
        whole = AssemblerConfig(paths=["app", "both.py"], extensions=[".py"], output_file="x.zip")
        mapped = AssemblerConfig(paths=["lib", "both.py"], extensions=[".py"], output_file="x.zip",
                                 compress=True)
        for order in (("app", "lib"), ("lib", "app")):
            configs = {name: {"app": whole, "lib": mapped}[name] for name in order}
            modules = {name: Module(description=f"The {name}.",
                                    depends_on=("lib",) if name == "app" else ()) for name in order}
            with self.subTest(order), redirect_stdout(StringIO()):
                write_archive(configs, "../a.zip", modules=modules)
                entries = self.read("../a.zip")
                manifest = self.manifest(entries)
                self.assertEqual(list(manifest["files"]), ["app/a.py", "both.py"])
                self.assertEqual(list(manifest["maps_only"]), ["lib/b.py"])
                self.assertEqual(manifest["files"]["both.py"]["modules"], ["app", "lib"])
                self.assertNotIn("options", manifest)
                self.assertEqual(manifest["modules"]["app"]["paths"], ["app", "both.py"])
                self.assertIn("- `app`, in `app`, `both.py`: The app. Depends on `lib`.",
                              self.index(entries))


class TestNothingOfTheMachine(ArchiveTestCase):
    def test_no_absolute_path_and_no_pattern_in_the_context(self):
        self.write("a.py")
        self.write("client-secret/k.py")
        for excluded in ([], ["private-clients"]):
            entries = self.make(
                paths=[str(self.project), "../private-clients/acme"],
                exclude_patterns=["client-secret", str(self.project / "nothing"), *excluded])
            context = b"".join(data for name, data in entries.items() if name.startswith("_"))
            for secret in (str(self.tmp), "client-secret", "private-clients", "acme"):
                self.assertNotIn(secret.encode(), context)
            self.assertIn("private-clients", self.errors.getvalue())
            self.assertIn('excluded nothing', self.errors.getvalue())


@unittest.skipUnless(shutil.which("git"), "needs git")
class GitTestCase(ArchiveTestCase):
    def git(self, *arguments, cwd="."):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *arguments],
                              cwd=cwd, check=True, capture_output=True).stdout.decode()


class TestCommit(GitTestCase):
    def setUp(self):
        super().setUp()
        self.write("src/a.py")
        self.write("other.md")
        self.write(".gitignore", "ignored.py\n")

    def commit(self):
        self.git("init", "-q")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "core.symlinks", "true")
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def state(self, *paths):
        index = Path(self.project, ".git/index")
        before = index.read_bytes() if index.exists() else None
        manifest = self.manifest(self.make(paths=paths or ["."]))
        self.assertEqual(index.read_bytes() if index.exists() else None, before)
        if "source_commit" not in manifest:
            return None
        return "modified" if manifest.get("dirty") else "clean"

    def test_outside_git_and_before_the_first_commit(self):
        self.assertIsNone(self.state())
        self.git("init", "-q")
        self.assertIsNone(self.state())

    def test_only_the_files_of_the_archive_count(self):
        self.commit()
        self.assertEqual(self.state(), "clean")
        self.write("other.md", "changed\n")
        self.assertEqual(self.state(), "clean")
        self.write("src/a.py", b"X = 1\r\n")  # line endings alone: a limit, written
        self.assertEqual(self.state(), "clean")
        self.write("src/a.py", "X = 2\n")
        self.assertEqual(self.state(), "modified")

    def test_a_file_that_git_ignores_and_a_subdirectory(self):
        self.commit()
        os.chdir("src")
        self.assertEqual(self.state(), "clean")
        os.chdir(self.project)
        self.write("ignored.py")
        self.assertEqual(self.state(), "modified")

    def test_without_git_on_the_path(self):
        self.commit()
        with patch("shutil.which", return_value=None):
            self.assertIsNone(self.state())

    def test_links(self):
        self.write("real.py")
        self.write("dir/d.py")
        self.write("../outside.py")
        try:
            os.symlink("real.py", "link.py")
        except OSError:
            return
        os.symlink("link.py", "twice.py")
        os.symlink("dir", "to_dir", target_is_directory=True)
        os.symlink(os.path.join("..", "outside.py"), "out.py")
        self.commit()
        for name, state in (("link.py", "clean"), ("twice.py", "clean"), ("to_dir", "clean"),
                            ("out.py", "modified")):
            with self.subTest(name):
                self.assertEqual(self.state(name), state)
        self.write("real.py", "X = 2\n")
        self.assertEqual(self.state("link.py"), "modified")
        self.write("real.py")
        os.remove("link.py")
        os.symlink(os.path.join("src", "a.py"), "link.py")  # another target, same bytes
        self.assertEqual(self.state("link.py"), "modified")
        os.remove("src/a.py")
        os.symlink(os.path.join("..", "real.py"), "src/a.py")  # a link where a file was
        self.assertEqual(self.state("src/a.py"), "modified")


class TestInASubdirectory(GitTestCase):
    def line(self):
        lines = [line.strip() for line in self.screen.getvalue().splitlines()
                 if "git apply" in line]
        return lines[0] if lines else None

    def test_no_line_outside_git_or_at_the_root(self):
        self.write("a.py")
        self.make()
        self.assertIsNone(self.line())
        self.git("init", "-q")
        self.make()
        self.assertIsNone(self.line())

    def test_the_command_on_the_screen_works_from_anywhere(self):
        """`git apply` alone skips the patch of an archive made in a
        subdirectory, with exit code 0. No commit is needed for the line."""
        self.git("init", "-q")
        self.git("config", "core.autocrlf", "false")
        for directory, typed in (("packages/app", "packages/app"),
                                 ("packages/my app", '"packages/my app"')):
            with self.subTest(directory):
                self.write(f"{directory}/src/a.py", "a = 1\n")
                os.chdir(directory)
                self.make()
                self.assertEqual(self.line(), "To apply a patch here: git apply "
                                              f"--directory={typed} changes.patch")
                os.chdir(self.project)
                patch_file = self.tmp / "changes.patch"
                patch_file.write_bytes(b"diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n"
                                       b"+++ b/src/a.py\n@@ -1 +1 @@\n-a = 1\n+a = 2\n")
                for where in (".", directory, f"{directory}/src"):
                    self.write(f"{directory}/src/a.py", "a = 1\n")
                    self.git("apply", f"--directory={directory}", str(patch_file), cwd=where)
                    self.assertEqual(Path(directory, "src/a.py").read_bytes(), b"a = 2\n", where)


class TestThePatch(GitTestCase):
    """V-21: the commands are those of `_START_HERE.md`, run as written."""

    FILES = {
        "lf.py": b"a = 1\n", "crlf.py": b"a = 1\r\nb = 2\r\n", "mixed.py": b"a = 1\r\nb = 2\n",
        "latin.py": "# coding: latin-1\na = 'é'\n".encode("latin-1"), "bin.dat": b"\x00\x01\n",
        "end.py": b"a = 1", "sub/ignored.py": b"a = 1\n", "old.py": b"moved = True\n",
        "gone.py": b"gone = True\n",
    }

    def bash(self):
        """The bash of Git for Windows, not the one of WSL."""
        if os.name != "nt":
            return shutil.which("bash")
        for above in Path(shutil.which("git")).resolve().parents:
            if (above / "bin" / "bash.exe").exists():
                return str(above / "bin" / "bash.exe")
        return None

    def change_and_patch(self, autocrlf, attributes, first=True, between=False, below=False):
        root = Path(tempfile.mkdtemp(dir=self.tmp))
        project, box = root / "project", root / "box"
        project.mkdir()
        os.chdir(project)
        for name, content in self.FILES.items():
            self.write(name, content)
        self.write(".gitignore", "ignored.py\n__pycache__/\n")
        if attributes:
            self.write(".gitattributes", "* text=auto\n")
        extensions = [".py", ".dat", ".gitignore", ".gitattributes"]
        self.make(extensions=extensions, output=str(root / "a.zip"), show_progress=False)
        with zipfile.ZipFile(root / "a.zip") as made:
            made.extractall(box)
        blocks = (box / "_START_HERE.md").read_text(encoding="utf-8").split("```bash\n")[1:]
        before, after = (block.split("```")[0] for block in blocks)
        environment = {**os.environ, "GIT_CONFIG_GLOBAL": str(root / "gitconfig"),
                       "GIT_CONFIG_NOSYSTEM": "1"}
        (root / "gitconfig").write_text(
            f"[core]\n\tautocrlf = {autocrlf}\n[diff]\n\tnoprefix = true\n")

        def run(commands, where=box):
            return subprocess.run([self.bash(), "-e", "-c", commands], cwd=where,
                                  env=environment, capture_output=True)

        if first:
            self.assertEqual(run(before).returncode, 0)
        os.chdir(box)
        changed = {"lf.py": b"a = 2\n", "crlf.py": b"a = 2\r\nb = 2\r\n",
                   "mixed.py": b"a = 2\r\nb = 2\n",
                   "latin.py": "# coding: latin-1\na = 'à'\n".encode("latin-1"),
                   "bin.dat": b"\x00\x02\n", "end.py": b"a = 2", "sub/ignored.py": b"a = 2\n",
                   "sub/new.py": b"new = 1\r\n", "new name.py": self.FILES["old.py"]}
        for name, content in changed.items():
            self.write(name, content)
            if between and name == "lf.py":
                self.assertEqual(run("git add -A && git -c user.name=m -c user.email=m@m "
                                     "commit -qm middle").returncode, 0)
        os.remove("old.py")
        os.remove("gone.py")
        self.write("__pycache__/x.pyc", b"\x00")
        if first:
            self.assertEqual(run("git add -A && git rm -q --cached lf.py").returncode, 0)
        done = run(after, box / "sub" if below else box)
        os.chdir(self.project)
        return done, root, project, changed

    def test_the_patch_gives_back_the_changes(self):
        self.assertIsNotNone(self.bash(), "git is there, so bash must be too")
        for autocrlf, attributes, between, below in (
                ("false", False, False, False), ("true", False, False, False),
                ("false", True, False, False), ("true", True, False, False),
                ("false", False, True, True)):
            with self.subTest(autocrlf=autocrlf, attributes=attributes, between=between):
                done, root, project, changed = self.change_and_patch(
                    autocrlf, attributes, between=between, below=below)
                self.assertEqual(done.returncode, 0, done.stderr)
                environment = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull,
                               "GIT_CONFIG_NOSYSTEM": "1"}
                subprocess.run(["git", "apply", str(root / "changes.patch")], cwd=project,
                               env=environment, check=True, capture_output=True)
                for name, content in changed.items():
                    self.assertEqual((project / name).read_bytes(), content, name)
                self.assertFalse((project / "old.py").exists())
                self.assertFalse((project / "gone.py").exists())
                self.assertFalse((project / "__pycache__").exists())
                self.assertFalse((project / "_context").exists())

    def test_without_the_first_commands_there_is_no_empty_patch(self):
        self.assertIsNotNone(self.bash(), "git is there, so bash must be too")
        done, root, _, _ = self.change_and_patch("false", False, first=False)
        self.assertNotEqual(done.returncode, 0)
        patch_file = root / "changes.patch"
        self.assertFalse(patch_file.exists() and patch_file.stat().st_size)


if __name__ == "__main__":
    unittest.main()
