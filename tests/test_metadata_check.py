"""
The metadata block of a snapshot that an LLM gives back. In six answers out of
six, it had updated the block: a file that it forgot, and took out of the
list, was lost without a word.
"""
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from code_assembler import cli
from code_assembler.core import assemble_codebase
from code_assembler.rebuilder import CodebaseRebuilder
from code_assembler.snapshot import find_metadata, metadata_check

DATA = Path(__file__).resolve().parent / "data"
GUIDE = "# Guide\n\n```bash\nls\n```\n"
FILES = {"src/a.py": b"A = 1\n", "src/guide.md": GUIDE.encode(), "src/w.py": b"W = 1\r\n", "src/z.py": b"Z = 1\n"}
MESSAGE = "The metadata block at the end of the snapshot was changed since the assembly."


class MetadataTestCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(os.path.realpath(temporary.name))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        self.output = self.root / "rebuilt"

    def assemble(self, files):
        for name, data in files.items():
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_bytes(data)
        with redirect_stderr(StringIO()):
            return assemble_codebase(["src"], [".py", ".md"], output="s.md", show_progress=False)

    def edit_metadata(self, snapshot, edit, indent=2, sort_keys=False):
        start = snapshot.index("{", find_metadata(snapshot)[0])
        metadata = json.loads(snapshot[start:snapshot.rindex("-->")])
        edit(metadata)
        return f"{snapshot[:start]}{json.dumps(metadata, indent=indent, sort_keys=sort_keys)}\n-->"

    def rebuild(self, snapshot):
        """({path: bytes}, messages, exit code)"""
        Path("edited.md").write_text(snapshot, encoding="utf-8")
        self.rebuilder = CodebaseRebuilder("edited.md", str(self.output))
        messages = self.rebuilder.rebuild()[1]
        code = 0
        with patch("sys.argv", ["code-assembler", "--rebuild", "edited.md", "--output-dir", "again"]), \
                redirect_stdout(StringIO()):
            try:
                cli.main()
            except SystemExit as stop:
                code = stop.code
        return {path.relative_to(self.output).as_posix(): path.read_bytes()
                for path in self.output.rglob("*") if path.is_file()}, messages, code


class TestAlteredMetadata(MetadataTestCase):
    def assert_reported(self, snapshot, expected=FILES):
        files, messages, code = self.rebuild(snapshot)
        self.assertEqual(files, expected)
        self.assertTrue(messages[-1].startswith(MESSAGE), messages)
        self.assertEqual(code, 1)
        return messages

    def without(self, snapshot, path):
        """What an LLM does when it takes a file out, block included."""
        start = re.search(rf"^#+ `{re.escape(path)}`$", snapshot, re.MULTILINE).start()
        end = snapshot.index("\n#", snapshot.index("```\n\n", start)) + 1

        def edit(metadata):
            for key in ("files", "hashes"):
                del metadata[key][path]
        return self.edit_metadata(snapshot[:start] + snapshot[end:], edit)

    def test_a_file_forgotten_and_taken_out_of_the_list(self):
        snapshot = self.without(self.assemble(FILES), "src/a.py")
        left = {path: data for path, data in FILES.items() if path != "src/a.py"}
        self.assertEqual(len(self.assert_reported(snapshot, left)), 2)  # with the number of files
        self.assertEqual(self.rebuilder.missing, 1)
        self.assertEqual(len(self.assert_reported(snapshot.replace("\nfiles: 4\n", "\nfiles: 3\n"), left)), 1)
        self.assertEqual(self.rebuilder.missing, 0)

    def test_as_many_files_added_as_forgotten(self):
        snapshot = self.without(self.assemble(FILES), "src/a.py").replace(
            "### `src/z.py`", "### `src/new.py`\n\n```python\nNEW = 1\n\n```\n\n### `src/z.py`")
        snapshot = self.edit_metadata(snapshot, lambda m: m["files"].update({"src/new.py": "2026-12-23 12:00"}))
        left = {path: data for path, data in FILES.items() if path != "src/a.py"}
        self.assertEqual(len(self.assert_reported(snapshot, {**left, "src/new.py": b"NEW = 1\n"})), 1)

    def test_any_change_in_the_block(self):
        """The files are written all the same."""
        snapshot = self.assemble({**FILES, "src/d/README.md": GUIDE.encode(), "src/d/d.py": b"D = 1\n"})
        files = {**FILES, "src/d/README.md": GUIDE.encode(), "src/d/d.py": b"D = 1\n"}
        for name, edit in {
            "a hash": lambda m: m["hashes"].update({"src/a.py": "sha256:" + "0" * 64}),
            "a date": lambda m: m["files"].update({"src/a.py": "2026-12-24 08:00"}),
            "a format added": lambda m: m["formats"].update({"src/a.py": {"eol": "lf"}}),
            "the version": lambda m: m.update(version="5.0"),
            "check": lambda m: m.update(check="sha256:" + "0" * 64),
            "no check": lambda m: m.pop("check"),
            "no hashes": lambda m: m.pop("hashes"),
            "hashes emptied": lambda m: m.update(hashes=None),
        }.items():
            with self.subTest(changed=name):
                self.assert_reported(self.edit_metadata(snapshot, edit), files)

    def test_without_formats_it_is_not_a_4_7_snapshot(self):
        """That reading only knows fences of three backticks: the guide was
        lost. Now, only the line endings are."""
        snapshot = self.assemble(FILES)
        for removed in (["formats"], ["formats", "hashes"], ["formats", "check"], ["formats", "hashes", "check"]):
            with self.subTest(removed=removed):
                edited = self.edit_metadata(snapshot, lambda m: [m.pop(key) for key in removed])
                self.assert_reported(edited, {**FILES, "src/w.py": b"W = 1\n"})

    def test_another_layout_is_not_a_change(self):
        snapshot = self.assemble({**FILES, "src/été.py": b"E = 1\n"})
        for indent, sort_keys in ((None, False), (4, True)):
            with self.subTest(indent=indent):
                edited = self.edit_metadata(snapshot, lambda m: None, indent, sort_keys)
                self.assertNotEqual(edited, snapshot)
                self.assertEqual(self.rebuild(edited), ({**FILES, "src/été.py": b"E = 1\n"}, [], 0))

    def test_a_4_7_snapshot_has_no_check(self):
        snapshot = self.assemble({"src/a.py": b"A = 1\n"})
        start, metadata = find_metadata(snapshot)
        self.assertEqual(metadata["check"], metadata_check(metadata))
        for key in ("check", "formats", "hashes"):
            del metadata[key]
        files, messages, code = self.rebuild(
            f"{snapshot[:start]}<!-- CODE_ASSEMBLER_METADATA\n{json.dumps(metadata)}\n-->")
        self.assertEqual((list(files), messages, code), (["src/a.py"], [], 0))


class TestRealAnswers(MetadataTestCase):
    """
    Answers of real LLMs, as they were given. The request: add a method to the
    cart, create shipping.py, rename discount.py to promotions.py, delete
    legacy.py, and add a section to the guide.
    """

    LABELS = ('# -*- coding: latin-1 -*-\n"""Libellés affichés au client."""\n\nLABELS = {"pen": "Stylo", '
              '"notebook": "Cahier d\'écolier", "backpack": "Sac à dos"}\n').encode("latin-1")
    PRICES = (b'"""Prices, in euros."""\r\n\r\nPRICES = {\r\n    "pen": 1.50,\r\n    "notebook": 4.20,\r\n'
              b'    "backpack": 39.00,\r\n}\r\n')
    README = b"# Shop\n\nA small shop, to try things.\n\n```bash\npytest\n```\n"

    def assert_right(self, answer):
        files, messages, code = self.rebuild((DATA / answer).read_text(encoding="utf-8"))
        self.assertEqual(set(files), {
            "README.md", "docs/guide.md", "tests/test_cart.py", *(f"src/shop/{name}.py" for name in (
                "__init__", "cart", "labels", "prices", "promotions", "shipping"))})
        self.assertEqual(files["src/shop/__init__.py"], b"")
        self.assertEqual(files["src/shop/labels.py"], self.LABELS)
        self.assertEqual(files["src/shop/prices.py"], self.PRICES)
        self.assertEqual(files["README.md"], self.README)
        self.assertTrue(files["tests/test_cart.py"].rstrip().endswith(b'Cart().add("car")'))
        for name in ("cart", "promotions", "shipping"):
            compile(files[f"src/shop/{name}.py"], name, "exec")
        self.assertIn(b"def remove(self, name: str)", files["src/shop/cart.py"])
        guide = files["docs/guide.md"].decode("utf-8")
        for text in ("## Fill a cart", "## Shipping", '    "ruler": 2.00,\n}\n```\n'):
            self.assertIn(text, guide)
        self.assertEqual(guide.count("\n```") % 2, 0)
        self.assertNotIn("\u200b", guide)
        self.assertEqual(code, 1)
        return messages

    def test_the_hashes_were_removed(self):
        """Read as a 4.7 snapshot, it lost the guide and the README."""
        messages = self.assert_right("llm_answer_hashes_removed.md")
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages[0].startswith(MESSAGE))
        self.assertEqual(self.rebuilder.missing, 0)


if __name__ == "__main__":
    unittest.main()
