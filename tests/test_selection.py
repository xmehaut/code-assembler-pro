"""
What is never assembled, and writing the output without ever damaging the
previous one.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from code_assembler import file_io
from code_assembler.core import assemble_codebase, assemble_modules
from code_assembler.file_io import write_whole


def make_directory_link(link: Path, target: str) -> None:
    """A junction on Windows, where a symlink needs a privilege."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(os.path.normpath(link.parent / target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


class ProjectTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)

    def write(self, name, text="x = 1\n"):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def assemble(self, paths=(".",), extensions=(".py", ".md"), **kwargs):
        kwargs.setdefault("output", "codebase.md")
        kwargs.setdefault("show_progress", False)
        err = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(err):
            document = assemble_codebase(list(paths), list(extensions), **kwargs)
        return document, err.getvalue()

    @staticmethod
    def headers(document):
        return [line.split("`")[1] for line in document.splitlines() if line.startswith(("## `", "### `"))
                or (line.startswith("#") and line.count("`") == 2)]


class TestFilesBeingWritten(ProjectTestCase):
    def test_the_output_is_never_assembled(self):
        self.write("a.py")
        first, _ = self.assemble()
        for _ in range(2):
            document, err = self.assemble()
        self.assertEqual(document.count("x = 1"), 1)
        self.assertNotIn("type: source-bundle\n", document.split("\n---\n", 1)[1])
        self.assertIn("`codebase.md`: it is the file being written", document)
        self.assertIn("codebase.md: left out of the snapshot: it is the file being written.", err)

    def test_the_output_is_not_shown_as_a_readme_either(self):
        self.write("a.py")
        self.write("README.md", "previous\n")
        document, _ = self.assemble(extensions=[".py"], output="README.md")
        self.assertNotIn("previous", document)

    def test_an_output_given_by_its_path_is_left_out(self):
        self.write("a.py")
        self.write("out.md", "previous\n")
        document, _ = self.assemble(paths=["out.md", "a.py"], output="out.md")
        self.assertNotIn("previous", document)

    def test_the_snapshot_of_since_is_not_in_its_own_delta(self):
        source = self.write("a.py")
        self.assemble(output="base.md")
        source.write_text("x = 2\n", encoding="utf-8")
        document, err = self.assemble(since="base.md", output="delta.md")
        self.assertIn("a.py", document)
        self.assertNotIn("Added", document.split("## ", 2)[1])
        self.assertIn("`base.md`: it is the snapshot given to --since", document)
        self.assertIn("base.md: left out of the snapshot", err)

    def test_no_module_assembles_the_output_of_another(self):
        self.write("a.py")
        self.write("docs/b.md", "text of b\n")
        self.write("docs/two.md", "written by the batch\n")
        config = {"modules": {
            "one": {"paths": ["docs"], "extensions": [".md"], "output": "one.md"},
            "two": {"paths": ["a.py"], "extensions": [".py"], "output": "docs/two.md"}}}
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            result = assemble_modules(config)
        self.assertEqual(result["failed"], {})
        one = (self.project / "one.md").read_text(encoding="utf-8")
        self.assertIn("text of b", one)
        self.assertNotIn("written by the batch", one)


class TestTheSameFileUnderAnotherName(ProjectTestCase):
    """macOS ignores the case: `codebase.md` is also the file `Codebase.md`.
    A hard link gives the same situation on any system."""

    def another_name(self, name, other):
        try:
            os.link(self.project / name, self.project / other)
        except FileExistsError:
            pass  # this file system ignores the case: it has the name already

    def test_the_output_is_known_under_its_other_names(self):
        self.write("a.py")
        self.write("Codebase.md", "previous\n")
        self.another_name("Codebase.md", "other.md")
        document, _ = self.assemble(output="Codebase.md")
        self.assertNotIn("previous", document.split("\n---\n", 1)[1])

    def test_so_is_the_snapshot_of_since(self):
        source = self.write("a.py")
        self.assemble(output="base.md")
        self.another_name("base.md", "other.md")
        source.write_text("x = 2\n", encoding="utf-8")
        document, _ = self.assemble(since="base.md", output="delta.md")
        self.assertIn("`other.md`: it is the snapshot given to --since", document)
        self.assertNotIn("Added (", document)

    def test_a_readme_is_named_once_whatever_the_case(self):
        self.write("a.py")
        self.write("README.md", "previous\n")
        self.another_name("README.md", "readme.md")
        document, err = self.assemble(extensions=[".py"], output="README.md")
        self.assertNotIn("previous", document)
        self.assertEqual(err.count("it is the file being written"), 1)

    def test_a_link_to_a_directory_written_in_another_case(self):
        """`src/loop -> ../SRC` leads back where the file system ignores the case."""
        self.write("src/a.py")
        make_directory_link(self.project / "src/loop", "../SRC")
        real_stat = os.stat

        def ignoring_the_case(path, *args, **kwargs):
            # Linux: the link leads nowhere, so say what macOS would
            if isinstance(path, (str, os.PathLike)) and os.path.basename(path) in ("loop", "SRC"):
                path = self.project / "src"
            return real_stat(path, *args, **kwargs)

        with patch("os.stat", ignoring_the_case):
            document, _ = self.assemble()
        self.assertEqual(document.count("x = 1"), 1)
        self.assertIn("a link to a directory it is in", document)


class TestLinksThatLeadBack(ProjectTestCase):
    def test_a_link_is_not_counted_as_a_file(self):
        self.write("src/a.py")
        make_directory_link(self.project / "src/loop", "..")
        document, _ = self.assemble()
        self.assertIn("Skipped, not in this document: 0 file(s), 1 directory(ies)", document)

    def test_a_directory_left_out_does_not_hide_why_there_is_nothing(self):
        self.write("src/a.py")
        make_directory_link(self.project / "src/loop", "..")
        with self.assertRaises(ValueError) as raised:
            self.assemble(extensions=[".ts"])
        self.assertIn('no .ts file in "."', str(raised.exception))
        self.assertIn("a link to a directory it is in", str(raised.exception))

    def test_a_link_to_a_directory_it_is_in_is_not_followed(self):
        self.write("src/a.py")
        make_directory_link(self.project / "src/loop", "..")
        make_directory_link(self.project / "src/self", ".")
        document, err = self.assemble()
        self.assertEqual(document.count("x = 1"), 1)
        for name in ("src/loop", "src/self"):
            self.assertIn(f"`{name}`: a link to a directory it is in", document)
            self.assertIn(f"{name}: left out of the snapshot", err)

    def test_two_links_that_cross(self):
        self.write("a/one.py")
        self.write("b/two.py", "y = 2\n")
        make_directory_link(self.project / "a/x", "../b")
        make_directory_link(self.project / "b/y", "../a")
        document, _ = self.assemble()
        self.assertLessEqual(document.count("x = 1"), 3)
        self.assertIn("a link to a directory it is in", document)

    def test_a_link_to_a_neighbour_is_followed(self):
        self.write("lib/a.py")
        (self.project / "src").mkdir()
        make_directory_link(self.project / "src/lib", "../lib")
        document, _ = self.assemble(paths=["src"])
        self.assertIn("x = 1", document)
        self.assertNotIn("a link to", document)


class TestNamesThatAreNotUtf8(ProjectTestCase):
    def create(self, name: bytes) -> bool:
        try:
            with open(os.path.join(os.fsencode(self.project), name), "wb") as f:
                f.write(b"y = 2\n")
            return True
        except (OSError, UnicodeError):  # macOS and Windows refuse such a name
            return False

    def test_it_is_left_out_and_named(self):
        """One such name made the whole snapshot fail, and emptied the previous one."""
        self.write("a.py")
        self.write("codebase.md", "previous\n")
        if not self.create(b"caf\xe9.py"):
            return  # not a skip: exactly one is expected
        document, err = self.assemble()
        self.assertIn("x = 1", document)
        self.assertNotIn("y = 2", document)
        self.assertIn("`caf\\xe9.py`: its name is not UTF-8", document)
        self.assertIn("caf\\xe9.py", err)
        self.assertEqual((self.project / "codebase.md").read_text(encoding="utf-8"), document)


class TestWritingBesideTheOutput(ProjectTestCase):
    def assert_nothing_left(self, *names):
        self.assertEqual(sorted(p.name for p in self.project.iterdir()), sorted(names))

    @staticmethod
    def disk_full():
        """Fail to write the file beside the output, which is opened by its
        descriptor."""
        def opening(file, *args, **kwargs):
            if isinstance(file, int):
                os.close(file)
                raise OSError("disk full")
            return open(file, *args, **kwargs)
        return patch.object(file_io, "open", opening, create=True)

    def test_an_error_leaves_the_previous_output(self):
        self.write("out.md", "previous\n")
        with self.disk_full():
            with self.assertRaises(OSError):
                write_whole("out.md", "new\n")
        with self.assertRaises(UnicodeError):
            write_whole("out.md", "new \udce9\n")
        self.assertEqual((self.project / "out.md").read_text(encoding="utf-8"), "previous\n")
        self.assert_nothing_left("out.md")

    def test_an_assembly_that_fails_to_write_leaves_the_previous_output(self):
        self.write("a.py")
        self.write("codebase.md", "previous\n")
        with self.disk_full():
            with self.assertRaises(OSError):
                self.assemble()
        self.assertEqual((self.project / "codebase.md").read_text(encoding="utf-8"), "previous\n")
        self.assert_nothing_left("a.py", "codebase.md")

    def test_written_in_place_if_it_cant_be_replaced(self):
        self.write("out.md", "previous\n")
        with patch.object(file_io.os, "replace", side_effect=OSError("Device or resource busy")):
            write_whole("out.md", "new\n")
        self.assertEqual((self.project / "out.md").read_text(encoding="utf-8"), "new\n")
        self.assert_nothing_left("out.md")

    def test_the_whole_content_is_kept_if_neither_way_works(self):
        self.write("out.md", "previous\n")
        with patch.object(file_io.os, "replace", side_effect=OSError("busy")), \
                patch.object(file_io, "_write_in_place", side_effect=OSError(28, "No space left")):
            with self.assertRaises(OSError) as raised:
                write_whole("out.md", "new\n")
        self.assertIn("out.md.tmp", str(raised.exception))
        self.assertEqual((self.project / "out.md.tmp").read_text(encoding="utf-8"), "new\n")

    def test_a_file_mounted_alone_is_written(self):
        """As `docker run -v $PWD/out.md:/work/out.md`. Mounting needs a right
        that is not always there: nothing is checked then."""
        self.write("out.md", "previous\n")
        self.write("host.md", "previous\n")
        mount = shutil.which("mount") if sys.platform == "linux" else None
        if not mount or subprocess.run([mount, "--bind", "host.md", "out.md"],
                                       capture_output=True).returncode:
            return
        try:
            write_whole("out.md", "new\n")
            self.assertEqual((self.project / "host.md").read_text(encoding="utf-8"), "new\n")
            self.assert_nothing_left("host.md", "out.md")
        finally:
            subprocess.run(["umount", "out.md"], check=True)

    def test_an_output_that_ends_with_a_slash_is_not_a_file(self):
        with self.assertRaises(OSError):
            write_whole("out/", "new\n")
        self.assert_nothing_left()

    def test_a_file_already_named_tmp_is_not_touched(self):
        self.write("out.md.tmp", "mine\n")
        write_whole("out.md", "new\n")
        self.assertEqual((self.project / "out.md.tmp").read_text(encoding="utf-8"), "mine\n")
        self.assertEqual((self.project / "out.md").read_text(encoding="utf-8"), "new\n")
        self.assert_nothing_left("out.md", "out.md.tmp")

    def test_line_endings_are_those_of_the_system(self):
        write_whole("out.md", "a\nb\n")
        self.assertEqual((self.project / "out.md").read_bytes(), f"a{os.linesep}b{os.linesep}".encode())

    def test_permissions_and_links_are_kept(self):
        if os.name == "nt":
            return  # no such permissions, and a symlink needs a privilege
        target = self.write("real/out.md", "previous\n")
        target.chmod(0o600)
        (self.project / "out.md").symlink_to("real/out.md")
        write_whole("out.md", "new\n")
        self.assertTrue((self.project / "out.md").is_symlink())
        self.assertEqual(target.read_text(encoding="utf-8"), "new\n")
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_a_file_that_is_read_only_is_not_replaced(self):
        if os.name == "nt" or os.geteuid() == 0:
            return  # root writes anyway
        target = self.write("out.md", "previous\n")
        target.chmod(0o400)
        with self.assertRaises(PermissionError):
            write_whole("out.md", "new\n")

    def test_standard_output_can_be_the_output(self):
        if not os.path.exists("/dev/stdout"):
            return
        self.write("a.py")
        run = [sys.executable, "-m", "code_assembler", ".", "--ext", "py", "--output", "/dev/stdout"]
        through_a_pipe = subprocess.run(run, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(through_a_pipe.returncode, 0, through_a_pipe.stderr)
        self.assertIn("x = 1", through_a_pipe.stdout)
        with open("redirected.txt", "wb") as f:
            inode = os.fstat(f.fileno()).st_ino
            subprocess.run(run, stdout=f, check=True)
        self.assertEqual(os.stat("redirected.txt").st_ino, inode)  # written, not replaced


if __name__ == "__main__":
    unittest.main()
