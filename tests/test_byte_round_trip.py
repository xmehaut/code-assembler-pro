"""
Assemble then rebuild must give back the same bytes, or say which file it
doesn't give back.

Up to 4.7.1, files were read and written in text mode, and always written in
UTF-8: a CRLF file came back with LF endings on Linux, an LF file with CRLF
endings on Windows, a Latin-1 file as UTF-8, and `--rebuild` answered "[OK]".
The snapshot's text is still UTF-8 with LF endings, readable by an LLM. What
it can't carry goes to the `formats` key of the metadata block.
"""

import codecs
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

# Add src to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from code_assembler.core import CodebaseAssembler
from code_assembler.config import AssemblerConfig
from code_assembler.rebuilder import CodebaseRebuilder

FRENCH = (
    "# Calcule la période : début, fin, durée écoulée depuis l'année précédente.\n"
    "def durée(début, fin):\n"
    "    '''Renvoie la durée où l'élève a été présent à l'école.'''\n"
    "    return fin - début\n"
)


class RoundTripTestCase(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.cwd = os.getcwd()
        (self.tmp / "src").mkdir()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self.cwd)
        shutil.rmtree(self.tmp)

    def _assemble(self, files, **options):
        """Write {name: bytes} in src/, assemble it. Returns (snapshot,
        stderr, statistics)."""
        for name, data in files.items():
            (self.tmp / "src" / name).write_bytes(data)
        snapshot = self.tmp / "snapshot.md"
        assembler = CodebaseAssembler(AssemblerConfig(
            paths=["src"], extensions=[".py"], output_file=str(snapshot),
            show_progress=False, **options))
        err = StringIO()
        with redirect_stderr(err):
            content = assembler.assemble()
        snapshot.write_text(content, encoding="utf-8")
        return snapshot, err.getvalue(), assembler.stats

    def _rebuild(self, snapshot):
        """Returns ({name: bytes}, messages)."""
        out = self.tmp / "rebuilt"
        shutil.rmtree(out, ignore_errors=True)
        _, messages = CodebaseRebuilder(str(snapshot), str(out)).rebuild()
        return ({p.name: p.read_bytes() for p in (out / "src").rglob("*") if p.is_file()},
                messages)

    @staticmethod
    def _metadata(snapshot):
        text = snapshot.read_text(encoding="utf-8")
        return json.loads(re.findall(
            r"<!-- CODE_ASSEMBLER_METADATA\s+(.*?)\s+-->", text, re.DOTALL)[-1])

    @staticmethod
    def _edit(snapshot, old, new):
        """What an LLM does to a snapshot."""
        text = snapshot.read_text(encoding="utf-8")
        assert text.count(old) == 1, old
        snapshot.write_text(text.replace(old, new), encoding="utf-8")


class TestUnmodifiedFilesComeBackIdentical(RoundTripTestCase):

    CASES = {
        "lf.py": b"x = 1\ny = 2\n",
        "crlf.py": b"x = 1\r\ny = 2\r\n",
        "cr.py": b"x = 1\ry = 2\r",
        "no_final_newline.py": b"x = 1\r\ny = 2",
        "single_line.py": b"x = 1",
        "empty.py": b"",
        "blank_lines.py": b"\r\n\r\nx = 1\r\n\r\n\r\n",
        "bom.py": codecs.BOM_UTF8 + b"x = 1\ny = 2\n",
        "bom_crlf.py": codecs.BOM_UTF8 + "x = 'été'\r\n".encode("utf-8"),
        "bom_only.py": codecs.BOM_UTF8,
        "latin1.py": FRENCH.encode("latin-1"),
        "latin1_crlf.py": FRENCH.replace("\n", "\r\n").encode("latin-1"),
        "latin1_one_accent.py": "x = 1  # é\n".encode("latin-1"),
        "cp1252.py": (FRENCH + "# prix : 10 € – « œuvre » …\n").encode("cp1252"),
        "cp1250.py": "# zażółć gęślą jaźń\nx = 'łódź'\n".encode("cp1250"),
        "shift_jis.py": "# 日本語のコメントです。設定を確認する\nx = 1\n".encode("shift_jis"),
        "utf16_le.py": codecs.BOM_UTF16_LE + "x = 'été'\r\n".encode("utf-16-le"),
        "utf16_be.py": codecs.BOM_UTF16_BE + "x = 'été'\r\n".encode("utf-16-be"),
        # The first 64 KB are ASCII: only those used to be looked at, and
        # the accent came out as U+FFFD, lost
        "latin1_after_64_kb.py": b"x = 1\n" * 12_000 + "# été\n".encode("latin-1"),
        # Beyond what recent versions of chardet read by default
        "latin1_after_1_mb.py": b"x = 1\n" * 200_000 + "# été\n".encode("latin-1"),
        # Line breaks for str.splitlines(), not for a text file
        "other_separators.py": "a = '\x85 \u2028 \x0b \x0c \x1c'\n".encode("utf-8"),
    }

    def test_round_trip_is_byte_for_byte(self):
        """
        Each file comes back with the bytes it had: line endings, encoding
        and byte order mark included. No message from `--rebuild`, since
        there is nothing to say.
        """
        snapshot, _, _ = self._assemble(self.CASES)
        rebuilt, messages = self._rebuild(snapshot)
        self.assertEqual(set(rebuilt), set(self.CASES))
        for name, data in self.CASES.items():
            with self.subTest(file=name):
                self.assertTrue(rebuilt[name] == data,
                                f"{rebuilt[name][-40:]!r} != {data[-40:]!r}")
        self.assertEqual(messages, [])

    def test_formats_only_lists_what_the_text_cannot_carry(self):
        """
        `formats` has no entry for a UTF-8 file with LF endings, but is
        always present: that is how `--rebuild` tells a new snapshot, whose
        files are LF unless said otherwise, from one made by 4.7.
        """
        snapshot, _, _ = self._assemble({"a.py": b"x = 1\n"})
        self.assertEqual(self._metadata(snapshot)["formats"], {})

        names = ("lf.py", "crlf.py", "cr.py", "bom.py", "latin1_crlf.py")
        (self.tmp / "src" / "a.py").unlink()
        snapshot, _, _ = self._assemble({name: self.CASES[name] for name in names})
        formats = self._metadata(snapshot)["formats"]
        self.assertEqual(set(formats), {f"src/{name}" for name in names[1:]})
        self.assertEqual(formats["src/crlf.py"], {"eol": "crlf"})
        self.assertEqual(formats["src/cr.py"], {"eol": "cr"})
        self.assertEqual(formats["src/bom.py"], {"encoding": "utf-8-sig"})
        self.assertEqual(formats["src/latin1_crlf.py"]["eol"], "crlf")
        codecs.lookup(formats["src/latin1_crlf.py"]["encoding"])  # known to Python

    def test_the_snapshot_text_is_lf_without_byte_order_mark(self):
        """The LLM reads plain text, whatever the file's format."""
        snapshot, _, _ = self._assemble(
            {n: self.CASES[n] for n in ("crlf.py", "cr.py", "bom_crlf.py")})
        text = snapshot.read_bytes().replace(os.linesep.encode(), b"\n")
        self.assertNotIn(b"\r", text)
        self.assertNotIn(codecs.BOM_UTF8, text)

    def test_a_file_starting_with_error_is_not_taken_for_a_read_error(self):
        """Read errors used to be returned as text starting with [ERROR]:
        a file starting that way was skipped as unreadable."""
        data = b"[ERROR] disk full\n"
        snapshot, err, stats = self._assemble({"log.py": data})
        self.assertEqual((stats.skipped_files, err), ([], ""))
        self.assertEqual(self._rebuild(snapshot)[0]["log.py"], data)

    def test_a_modified_file_keeps_its_format(self):
        """
        An LLM adds a line to a CRLF, Latin-1 file: the new line gets the
        file's line ending and encoding, like the others.
        """
        data = FRENCH.replace("\n", "\r\n").encode("latin-1")
        with patch("code_assembler.file_io.chardet.detect",
                   return_value={"encoding": "ISO-8859-1"}):
            snapshot, _, _ = self._assemble({"a.py": data})
        self._edit(snapshot, "    return fin - début\n", "    écart = fin - début\n    return écart\n")
        rebuilt, _ = self._rebuild(snapshot)
        self.assertEqual(
            rebuilt["a.py"],
            data.replace("    return fin - début\r\n".encode("latin-1"),
                         "    écart = fin - début\r\n    return écart\r\n".encode("latin-1")))


class TestWhatCannotComeBackIsSaid(RoundTripTestCase):

    def test_a_file_that_is_not_utf8_is_reported_with_its_encoding(self):
        """
        The encoding is a guess: the bytes come back whatever it is, but
        the LLM may be reading the wrong characters. A UTF-8 file, with or
        without a byte order mark, is not reported.
        """
        _, err, _ = self._assemble({
            "ok.py": "x = 'été'\n".encode("utf-8"),
            "bom.py": codecs.BOM_UTF8 + b"x = 1\n",
            "legacy.py": FRENCH.encode("latin-1"),
        })
        self.assertIn(os.path.join("src", "legacy.py"), err)
        self.assertRegex(err, r"not UTF-8.*read as (cp1252|iso8859-1)")
        self.assertNotIn("ok.py", err)
        self.assertNotIn("bom.py", err)

    def test_a_file_that_cannot_be_restored_is_left_out(self):
        """
        If decoding then encoding doesn't give the same bytes, a rebuild
        would write another file. It is left out, with a message, counted
        as skipped, and the others are assembled.
        """
        guesses = {"undecodable": "ascii", "unknown to Python": "EUC-TW", "none": None}
        for case, encoding in guesses.items():
            with self.subTest(case=case), patch(
                    "code_assembler.file_io.chardet.detect", return_value={"encoding": encoding}):
                snapshot, err, stats = self._assemble({
                    "ok.py": b"x = 1\n", "legacy.py": FRENCH.encode("latin-1")})
                self.assertIn(os.path.join("src", "legacy.py"), err)
                self.assertIn("left out", err)
                self.assertEqual(len(stats.skipped_files), 1)
                self.assertEqual(set(self._metadata(snapshot)["files"]), {"src/ok.py"})

    def test_mixed_line_endings_are_reported_and_the_main_one_is_used(self):
        """
        The text holds LF only, so which line had which ending is lost.
        Both the assembly and `--rebuild` say so, and the most frequent
        ending is used.
        """
        snapshot, err, _ = self._assemble({
            "mostly_crlf.py": b"a = 1\r\nb = 2\r\nc = 3\n",
            "mostly_lf.py": b"a = 1\nb = 2\nc = 3\r\n",
        })
        for name in ("mostly_crlf.py", "mostly_lf.py"):
            self.assertRegex(err, rf"{name}: mixed line endings")
        self.assertEqual(
            {f["eol"] for f in self._metadata(snapshot)["formats"].values()}, {"mixed"})

        rebuilt, messages = self._rebuild(snapshot)
        self.assertEqual(rebuilt["mostly_crlf.py"], b"a = 1\r\nb = 2\r\nc = 3\r\n")
        self.assertEqual(rebuilt["mostly_lf.py"], b"a = 1\nb = 2\nc = 3\n")
        self.assertEqual(len(messages), 2)
        self.assertTrue(all("mixed line endings" in m for m in messages))

    def test_a_character_the_encoding_does_not_have_only_fails_that_file(self):
        """
        An LLM adds an arrow to a Latin-1 file. It can't be written there,
        and writing something else would be silent corruption: the file is
        an error, not created at all, and the others are rebuilt.
        """
        with patch("code_assembler.file_io.chardet.detect",
                   return_value={"encoding": "ISO-8859-1"}):
            snapshot, _, _ = self._assemble({
                "legacy.py": FRENCH.encode("latin-1"), "other.py": b"x = 1\r\n"})
        self._edit(snapshot, "return fin - début", "return fin - début  # début → fin")
        rebuilt, messages = self._rebuild(snapshot)
        self.assertEqual(rebuilt, {"other.py": b"x = 1\r\n"})
        self.assertEqual(len(messages), 1)
        self.assertIn("src/legacy.py", messages[0])
        self.assertIn("'→'", messages[0])
        self.assertIn("iso8859-1", messages[0])

    def test_an_edit_in_a_guessed_encoding_is_reported(self):
        """
        A short Latin-1 file with only a `©` was taken for cp720. Unchanged,
        its bytes come back. But an accent added by an LLM is then written
        as cp720 has it, which is another character in Latin-1: the bytes
        are wrong, and nothing failed. `--rebuild` says to check.
        """
        data = "# \xa9 2004 Acme\nx = 1\n".encode("latin-1")
        with patch("code_assembler.file_io.chardet.detect", return_value={"encoding": "CP720"}):
            snapshot, _, _ = self._assemble({"a.py": data})
        rebuilt, messages = self._rebuild(snapshot)
        self.assertEqual((rebuilt["a.py"], messages), (data, []))

        self._edit(snapshot, "x = 1\n", "x = 1  # été\n")
        _, messages = self._rebuild(snapshot)
        self.assertEqual(len(messages), 1)
        self.assertIn("src/a.py", messages[0])
        self.assertIn("cp720", messages[0])


class TestSnapshotsWithoutFormats(RoundTripTestCase):

    def test_a_4_7_snapshot_is_rebuilt_as_before(self):
        """No `formats` key: UTF-8, with the system's line endings."""
        snapshot, _, _ = self._assemble({"a.py": "x = 'été'\ny = 2\n".encode("utf-8")})
        meta = self._metadata(snapshot)
        del meta["formats"], meta["hashes"]
        text = snapshot.read_text(encoding="utf-8")
        head = text[:text.rindex("<!-- CODE_ASSEMBLER_METADATA")]
        snapshot.write_text(
            f"{head}<!-- CODE_ASSEMBLER_METADATA\n{json.dumps(meta)}\n-->", encoding="utf-8")

        rebuilt, messages = self._rebuild(snapshot)
        self.assertEqual(
            rebuilt["a.py"], f"x = 'été'{os.linesep}y = 2{os.linesep}".encode("utf-8"))
        self.assertEqual(messages, [])

    def test_an_unknown_format_is_an_error_not_a_guess(self):
        """The metadata block may have been edited, or come from a later
        version."""
        for entry in ({"eol": "nel"}, {"encoding": "no-such-codec"}, {"encoding": "rot13"}):
            with self.subTest(entry=entry):
                snapshot, _, _ = self._assemble({"a.py": b"x = 1\r\n", "b.py": b"y = 1\n"})
                self._edit(snapshot, '"eol": "crlf"', json.dumps(entry)[1:-1])
                rebuilt, messages = self._rebuild(snapshot)
                self.assertEqual(rebuilt, {"b.py": b"y = 1\n"})
                self.assertEqual(len(messages), 1)
                self.assertIn("src/a.py", messages[0])


if __name__ == "__main__":
    unittest.main()
