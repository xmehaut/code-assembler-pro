"""
Robustness tests for Code Assembler Pro.

One test per bug fixed in the review — these are regression guards.
If any of these fail, a previously fixed bug has been reintroduced.

Bugs covered:
    [1] constants   — duplicate keys in LANGUAGE_MAP and EMOJI dicts
    [2] cli         — _show_excludes() missing → AttributeError
    [3] cli         — rebuild errors never displayed
    [4] config      — empty extension string → IndexError on ext[0]
    [5] analyzers   — os.path.commonpath crash on Windows multi-drive paths
    [6] delta       — bare except swallowing PermissionError and JSONDecodeError
    [7] utils       — Linux clipboard: xsel fallback only on FileNotFoundError
    [8] utils       — no timeout on subprocess → potential infinite hang
    [9] core        — write_file_content return value ignored → silent data loss
    [10] interactive — use_default_excludes double-application
    [11] delta       — --since misses an edit made within the same minute
    [12] constants   — __version__ fallback out of date with pyproject.toml
    [13] docs        — ROADMAP.md's Shipped table and footer out of date
    [14] docs        — references to a Markdown file missing from the repository
    [15] delta       — --since reading a snapshot from the wrong directory (in [11])
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch, call

# Add src to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


# ---------------------------------------------------------------------------
# [1] constants — no duplicate keys
# ---------------------------------------------------------------------------

class TestConstantsNoDuplicates(unittest.TestCase):

    def test_language_map_no_duplicate_dot_properties(self):
        """'.properties' must appear exactly once in LANGUAGE_MAP."""
        from code_assembler.constants import LANGUAGE_MAP
        # Python dicts can't hold duplicate keys at runtime (last wins),
        # so we verify the value is what we expect and that the key exists.
        self.assertIn(".properties", LANGUAGE_MAP)
        self.assertEqual(LANGUAGE_MAP[".properties"], "properties")

    def test_language_map_no_duplicate_graphql(self):
        """'.graphql' and '.gql' must each map to 'graphql'."""
        from code_assembler.constants import LANGUAGE_MAP
        self.assertEqual(LANGUAGE_MAP[".graphql"], "graphql")
        self.assertEqual(LANGUAGE_MAP[".gql"], "graphql")

    def test_emoji_recycle_key_is_unique_and_correct(self):
        """
        'recycle' key must not be silently overwritten.
        The surviving value should be the recycling symbol ♻️ (u267b).
        """
        from code_assembler.constants import _EMOJI_ICONS, _ASCII_ICONS
        # Verify 'recycle' exists exactly once (Python dicts guarantee uniqueness
        # of keys, so if it was defined twice the count is still 1 — but we can
        # inspect the value to confirm the right one survived).
        self.assertIn("recycle", _EMOJI_ICONS)
        self.assertIn("recycle", _ASCII_ICONS)
        # The correct final value (not the overwritten 🔄)
        self.assertIn("\u267b", _EMOJI_ICONS["recycle"])  # ♻️
        # ASCII fallback should be a single predictable string, not "[R]" (overwritten)
        self.assertNotEqual(_ASCII_ICONS["recycle"], "[R]")

    def test_no_dead_header_levels_constant(self):
        """HEADER_LEVELS was dead code — it should no longer be exported."""
        import code_assembler.constants as c
        self.assertFalse(
            hasattr(c, "HEADER_LEVELS"),
            "HEADER_LEVELS is dead code and should have been removed"
        )


# ---------------------------------------------------------------------------
# [2] cli — _show_excludes must be callable without error
# ---------------------------------------------------------------------------

class TestCliShowExcludes(unittest.TestCase):

    def test_show_excludes_is_defined(self):
        """_show_excludes must exist in cli module (was missing → AttributeError)."""
        from code_assembler import cli
        self.assertTrue(
            callable(getattr(cli, "_show_excludes", None)),
            "_show_excludes is not defined in cli.py"
        )

    def test_show_excludes_prints_patterns(self):
        """_show_excludes must print at least some of the default patterns."""
        from code_assembler.cli import _show_excludes
        from code_assembler.constants import DEFAULT_EXCLUDE_PATTERNS

        with patch("sys.stdout", new=StringIO()) as fake_out:
            _show_excludes()
            output = fake_out.getvalue()

        # At least one default pattern should appear in the output
        self.assertTrue(
            any(p in output for p in DEFAULT_EXCLUDE_PATTERNS),
            "_show_excludes output doesn't mention any default exclusion pattern"
        )

    def test_main_show_excludes_does_not_crash(self):
        """--show-excludes via main() must not raise AttributeError."""
        from code_assembler.cli import main

        args = argparse.Namespace(
            show_excludes=True,
            interactive=False, config=None, rebuild=None,
            paths=[], extensions=None, output="codebase.md",
            exclude_patterns=None, recursive=True, include_readmes=True,
            use_default_excludes=True, max_size=10.0, since=None,
            clip=False, save_config=None, compress=False, zip=False,
            compress_level="signatures",
                description=None,
    )
        with patch("code_assembler.cli.parse_args", return_value=args):
            with patch("sys.stdout", new=StringIO()):
                # Must not raise
                main()


# ---------------------------------------------------------------------------
# [3] cli — rebuild errors must be displayed
# ---------------------------------------------------------------------------

class TestCliRebuildErrorDisplay(unittest.TestCase):

    def test_rebuild_errors_are_printed(self):
        """Errors returned by rebuilder.rebuild() must be displayed to the user."""
        from code_assembler.cli import main

        args = argparse.Namespace(
            show_excludes=False, interactive=False, config=None,
            rebuild="fake.md", output_dir="./out", dry_run=False,
            paths=[], extensions=None, output="codebase.md",
            exclude_patterns=None, recursive=True, include_readmes=True,
            use_default_excludes=True, max_size=10.0, since=None,
            clip=False, save_config=None, compress=False, zip=False,
            compress_level="signatures",
                description=None,
    )

        mock_rebuilder = MagicMock()
        mock_rebuilder.rebuild.return_value = (1, ["Content not found for: src/lost.py"])
        mock_rebuilder.missing = 1

        with patch("code_assembler.cli.parse_args", return_value=args):
            # FIX: CodebaseRebuilder is imported lazily inside main() so patch
            # the class in its source module, not in cli's namespace
            with patch("code_assembler.rebuilder.CodebaseRebuilder", return_value=mock_rebuilder):
                with patch("sys.stdout", new=StringIO()) as fake_out:
                    with self.assertRaises(SystemExit) as stop:
                        main()
                    output = fake_out.getvalue()

        self.assertEqual(stop.exception.code, 1)
        self.assertIn("lost.py", output, "Rebuild error was not printed to stdout")

    def test_rebuild_success_count_is_printed(self):
        """Successful rebuild should display file count."""
        from code_assembler.cli import main

        args = argparse.Namespace(
            show_excludes=False, interactive=False, config=None,
            rebuild="snap.md", output_dir="./restored", dry_run=False,
            paths=[], extensions=None, output="codebase.md",
            exclude_patterns=None, recursive=True, include_readmes=True,
            use_default_excludes=True, max_size=10.0, since=None,
            clip=False, save_config=None, compress=False, zip=False,
            compress_level="signatures",
                description=None,
    )

        mock_rebuilder = MagicMock()
        mock_rebuilder.rebuild.return_value = (5, [])
        mock_rebuilder.missing = 0
        mock_rebuilder.unused = []
        mock_rebuilder.outside = []
        mock_rebuilder.altered = False
        mock_rebuilder.partial = []
        mock_rebuilder.new_not_written = 0
        mock_rebuilder.fewer = []

        with patch("code_assembler.cli.parse_args", return_value=args):
            with patch("code_assembler.rebuilder.CodebaseRebuilder", return_value=mock_rebuilder):
                with patch("sys.stdout", new=StringIO()) as fake_out:
                    main()
                    output = fake_out.getvalue()

        self.assertIn("5", output)


class TestSinceMissingSnapshot(unittest.TestCase):
    def test_since_with_a_missing_snapshot_is_an_error(self):
        """
        With a mistake in the name of the snapshot, `--since` was ignored: the
        whole project was assembled, without a message, and could be taken for
        a delta. Same thing with an empty name (`--since "$LAST"`).
        """
        import json
        from code_assembler.cli import main

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.py").write_text("x = 1\n", encoding="utf-8")
            output = Path(tmp) / "delta.md"
            config = Path(tmp) / "config.json"
            config.write_text(json.dumps(
                {"paths": [tmp], "extensions": [".py"], "output": str(output)}), encoding="utf-8")
            for since in (str(Path(tmp) / "lost.md"), tmp, ""):
                for source in ([tmp, "--ext", "py", "--output", str(output)], ["--config", str(config)]):
                    with self.subTest(since=since, source=source):
                        with patch("sys.argv", ["code-assembler", *source, "--since", since]), \
                                patch("sys.stdout", new=StringIO()) as out, \
                                self.assertRaises(SystemExit) as stop:
                            main()
                        self.assertEqual(stop.exception.code, 1)
                        self.assertIn(f"snapshot not found: {since}", out.getvalue())
                        self.assertFalse(output.exists())


# ---------------------------------------------------------------------------
# [4] config — empty extension string must not crash
# ---------------------------------------------------------------------------

class TestConfigEmptyExtension(unittest.TestCase):

    def test_empty_string_extension_is_skipped(self):
        """An empty string in extensions must be silently skipped, not crash."""
        from code_assembler.config import AssemblerConfig

        # This must not raise IndexError on ext[0]
        config = AssemblerConfig(
            paths=["."],
            extensions=["", ".py", ""],
            use_default_excludes=False,
        )
        self.assertIn(".py", config.extensions)
        self.assertNotIn("", config.extensions)

    def test_only_empty_extensions_produces_no_match(self):
        """All-empty extensions: no crash, but assembler will find no files."""
        from code_assembler.config import AssemblerConfig

        # The initial check `if not self.extensions` runs BEFORE normalization,
        # so [""] passes. After normalization extensions=[] which is valid config
        # (just matches nothing). Should not raise.
        try:
            config = AssemblerConfig(
                paths=["."],
                extensions=[""],
                use_default_excludes=False,
            )
            self.assertEqual(config.extensions, [])
        except Exception as exc:
            self.fail(f"AssemblerConfig raised unexpectedly on empty extension: {exc}")

    def test_invalid_compress_level_raises(self):
        """An invalid compress_level must raise ValueError with a clear message."""
        from code_assembler.config import AssemblerConfig

        with self.assertRaises(ValueError) as ctx:
            AssemblerConfig(
                paths=["."],
                extensions=[".py"],
                use_default_excludes=False,
                compress_level="full",  # invalid
            )
        self.assertIn("compress_level", str(ctx.exception))


# ---------------------------------------------------------------------------
# [5] analyzers — commonpath must not crash on multi-drive Windows paths
# ---------------------------------------------------------------------------

class TestAnalyzersCommonPath(unittest.TestCase):

    def test_commonpath_value_error_fallback(self):
        """
        When os.path.commonpath raises ValueError (Windows multi-drive),
        _get_components must return an empty list gracefully.
        """
        from code_assembler.analyzers import ArchitectureAnalyzer
        from code_assembler.config import FileEntry, CodebaseStats

        entries = [
            FileEntry(path="C:\\src\\main.py", type="file", depth=1),
            FileEntry(path="D:\\lib\\utils.py", type="file", depth=1),
        ]
        stats = CodebaseStats(total_files=2)

        analyzer = ArchitectureAnalyzer(entries, stats)

        with patch("os.path.commonpath", side_effect=ValueError("Paths don't have same drive")):
            # Must not raise
            result = analyzer._get_components()

        # Result should be a list (possibly empty) — not an exception
        self.assertIsInstance(result, list)

    def test_analyze_data_survives_commonpath_error(self):
        """Full analyze_data() call must survive a commonpath failure."""
        from code_assembler.analyzers import ArchitectureAnalyzer
        from code_assembler.config import FileEntry, CodebaseStats

        entries = [FileEntry(path="/a/file.py", type="file", depth=1)]
        stats = CodebaseStats(total_files=1, files_by_ext={".py": 1})

        analyzer = ArchitectureAnalyzer(entries, stats)

        with patch("os.path.commonpath", side_effect=ValueError("bad paths")):
            result = analyzer.analyze_data()

        self.assertIn("components", result)
        self.assertIn("distribution", result)


# ---------------------------------------------------------------------------
# [6] delta — errors in extract_metadata must surface, not be swallowed
# ---------------------------------------------------------------------------

class TestDeltaErrorSurfacing(unittest.TestCase):

    def test_permission_error_is_reported(self):
        """PermissionError on the snapshot file must print a warning, not silently pass."""
        from code_assembler.delta import extract_metadata

        with patch("builtins.open", side_effect=PermissionError("access denied")):
            with patch("builtins.print") as mock_print:
                result = extract_metadata("fake.md")

        self.assertEqual(result, {})
        printed = " ".join(str(c) for c in mock_print.call_args_list)
        # Message contains "Cannot read snapshot (permission denied)"
        self.assertIn("cannot read snapshot", printed.lower())

    def test_corrupted_json_is_reported(self):
        """Invalid JSON in the metadata block must print a warning, not silently pass."""
        from code_assembler.delta import extract_metadata

        bad_md = "<!-- CODE_ASSEMBLER_METADATA\n{not valid json}\n-->"
        with patch("builtins.open", unittest.mock.mock_open(read_data=bad_md)):
            with patch("builtins.print") as mock_print:
                result = extract_metadata("fake.md")

        self.assertEqual(result, {})
        printed = " ".join(str(c) for c in mock_print.call_args_list)
        # Message contains "corrupted (invalid JSON)"
        self.assertIn("corrupted", printed.lower())

    def test_missing_metadata_block_returns_empty_silently(self):
        """A snapshot without a metadata block returns {} without printing anything."""
        from code_assembler.delta import extract_metadata

        plain_md = "# Consolidated Codebase\n\nSome content, no metadata block."
        with patch("builtins.open", unittest.mock.mock_open(read_data=plain_md)):
            with patch("builtins.print") as mock_print:
                result = extract_metadata("fake.md")

        self.assertEqual(result, {})
        mock_print.assert_not_called()

    def test_file_not_found_returns_empty_silently(self):
        """Missing snapshot file returns {} silently (expected caller behaviour)."""
        from code_assembler.delta import extract_metadata

        with patch("builtins.open", side_effect=FileNotFoundError()):
            with patch("builtins.print") as mock_print:
                result = extract_metadata("does_not_exist.md")

        self.assertEqual(result, {})
        mock_print.assert_not_called()


# ---------------------------------------------------------------------------
# [7] utils — Linux clipboard xsel fallback on ANY xclip failure
# ---------------------------------------------------------------------------

class TestClipboardLinuxFallback(unittest.TestCase):

    def _linux_clip(self, text, xclip_exc):
        """Helper: run copy_to_clipboard under Linux with a given xclip exception."""
        from code_assembler.utils import copy_to_clipboard
        from code_assembler.utils import _CLIPBOARD_TIMEOUT

        with patch("platform.system", return_value="Linux"):
            with patch("subprocess.run") as mock_run:
                # First call (xclip) raises the given exception
                # Second call (xsel) succeeds
                mock_run.side_effect = [xclip_exc, MagicMock()]
                result = copy_to_clipboard(text)

        return result, mock_run

    def test_xsel_fallback_on_file_not_found(self):
        """xclip missing (FileNotFoundError) → try xsel."""
        result, mock_run = self._linux_clip("hello", FileNotFoundError())
        self.assertTrue(result)
        self.assertEqual(mock_run.call_count, 2)
        xsel_call = mock_run.call_args_list[1]
        self.assertIn("xsel", str(xsel_call))

    def test_xsel_fallback_on_called_process_error(self):
        """
        xclip installed but failing (e.g. no DISPLAY) → CalledProcessError.
        Previously this was caught by the outer except and returned False
        without ever trying xsel. Now xsel must be attempted.
        """
        exc = subprocess.CalledProcessError(1, "xclip")
        result, mock_run = self._linux_clip("hello", exc)
        self.assertTrue(result)
        self.assertEqual(mock_run.call_count, 2)
        xsel_call = mock_run.call_args_list[1]
        self.assertIn("xsel", str(xsel_call))

    def test_xsel_fallback_on_timeout(self):
        """xclip timing out → TimeoutExpired → try xsel."""
        exc = subprocess.TimeoutExpired(cmd="xclip", timeout=10)
        result, mock_run = self._linux_clip("hello", exc)
        self.assertTrue(result)
        self.assertEqual(mock_run.call_count, 2)


# ---------------------------------------------------------------------------
# [8] utils — subprocess calls must include a timeout
# ---------------------------------------------------------------------------

class TestClipboardTimeout(unittest.TestCase):

    def _capture_run_kwargs(self, system: str, text: str = "test"):
        """Run copy_to_clipboard and capture all kwargs passed to subprocess.run."""
        from code_assembler.utils import copy_to_clipboard

        calls_kwargs = []

        def fake_run(*args, **kwargs):
            calls_kwargs.append(kwargs)
            return MagicMock()

        with patch("platform.system", return_value=system):
            with patch("subprocess.run", side_effect=fake_run):
                copy_to_clipboard(text)

        return calls_kwargs

    def test_windows_clipboard_has_timeout(self):
        kwargs_list = self._capture_run_kwargs("Windows")
        self.assertTrue(len(kwargs_list) > 0)
        self.assertIn("timeout", kwargs_list[0], "subprocess.run on Windows has no timeout")

    def test_macos_clipboard_has_timeout(self):
        kwargs_list = self._capture_run_kwargs("Darwin")
        self.assertTrue(len(kwargs_list) > 0)
        self.assertIn("timeout", kwargs_list[0], "subprocess.run on macOS has no timeout")

    def test_linux_xclip_has_timeout(self):
        kwargs_list = self._capture_run_kwargs("Linux")
        self.assertTrue(len(kwargs_list) > 0)
        self.assertIn("timeout", kwargs_list[0], "subprocess.run for xclip has no timeout")


# ---------------------------------------------------------------------------
# [9] core — write failure must raise OSError (not silently succeed)
# ---------------------------------------------------------------------------

class TestCoreWriteFailure(unittest.TestCase):

    def test_write_failure_raises_oserror(self):
        """
        If write_file_content returns False, assemble_codebase must raise OSError.
        Previously the return value was ignored and a false "Saved" message shown.
        """
        from code_assembler.core import assemble_codebase

        test_dir = tempfile.mkdtemp()
        try:
            src = Path(test_dir) / "src"
            src.mkdir()
            (src / "hello.py").write_text("print('hi')", encoding="utf-8")

            # FIX: write_file_content is imported lazily inside assemble_codebase(),
            # so patch it in the file_io module, not in core's namespace.
            with patch("code_assembler.file_io.write_file_content", return_value=False):
                with self.assertRaises(OSError):
                    assemble_codebase(
                        paths=[str(src)],
                        extensions=[".py"],
                        output=str(Path(test_dir) / "out.md"),
                        show_progress=False,
                    )
        finally:
            shutil.rmtree(test_dir)

    def test_write_success_does_not_raise(self):
        """Normal write path must not raise any exception."""
        from code_assembler.core import assemble_codebase

        test_dir = tempfile.mkdtemp()
        try:
            src = Path(test_dir) / "src"
            src.mkdir()
            (src / "hello.py").write_text("print('hi')", encoding="utf-8")

            # Patch write to succeed (returns True) — we just verify no exception
            with patch("code_assembler.file_io.write_file_content", return_value=True):
                try:
                    assemble_codebase(
                        paths=[str(src)],
                        extensions=[".py"],
                        output=str(Path(test_dir) / "out.md"),
                        show_progress=False,
                    )
                except OSError:
                    self.fail("assemble_codebase raised OSError on a successful write")
        finally:
            shutil.rmtree(test_dir)


# ---------------------------------------------------------------------------
# [10] interactive — use_default_excludes must be False after wizard run
# ---------------------------------------------------------------------------

class TestInteractiveUseDefaultExcludes(unittest.TestCase):

    def test_wizard_sets_use_default_excludes_false(self):
        """
        The wizard manages exclusions itself. It must pass use_default_excludes=False
        to assemble_codebase so AssemblerConfig doesn't add defaults a second time.
        """
        from code_assembler.interactive import InteractiveWizard

        wizard = InteractiveWizard()

        inputs = [
            "1",    # Current directory
            "1",    # Python preset
            "y",    # Use default exclusions
            "n",    # No custom patterns
            "",     # Default output name
            "n",    # No advanced config
            "y",    # Confirm assembly
            "n",    # Don't save config
        ]

        captured_kwargs = {}

        def fake_assemble(**kwargs):
            captured_kwargs.update(kwargs)
            return "# mock content"

        with patch("builtins.input", side_effect=inputs):
            with patch("code_assembler.interactive.os.path.exists", return_value=False):
                with patch("code_assembler.interactive.assemble_codebase", side_effect=fake_assemble):
                    with patch("sys.stdout", new=StringIO()):
                        wizard.run()

        self.assertIn("use_default_excludes", captured_kwargs,
                      "use_default_excludes was not passed to assemble_codebase")
        self.assertFalse(
            captured_kwargs["use_default_excludes"],
            "use_default_excludes must be False when wizard manages exclusions itself"
        )

    def test_wizard_exclusions_not_doubled(self):
        """
        Default patterns must not appear twice when use_default_excludes=False
        and the wizard already merged them into exclude_patterns.
        """
        from code_assembler.interactive import InteractiveWizard
        from code_assembler.constants import DEFAULT_EXCLUDE_PATTERNS

        wizard = InteractiveWizard()
        inputs = ["1", "1", "y", "n", "", "n", "y", "n"]
        captured_kwargs = {}

        def fake_assemble(**kwargs):
            captured_kwargs.update(kwargs)
            return "# mock"

        with patch("builtins.input", side_effect=inputs):
            with patch("code_assembler.interactive.os.path.exists", return_value=False):
                with patch("code_assembler.interactive.assemble_codebase", side_effect=fake_assemble):
                    with patch("sys.stdout", new=StringIO()):
                        wizard.run()

        patterns = captured_kwargs.get("exclude_patterns", [])
        # No pattern should appear more than once
        for p in DEFAULT_EXCLUDE_PATTERNS:
            count = patterns.count(p)
            self.assertLessEqual(
                count, 1,
                f"Pattern '{p}' appears {count} times — use_default_excludes double-application bug"
            )


# ---------------------------------------------------------------------------
# [11] delta — --since misses an edit made within the same minute
# ---------------------------------------------------------------------------

class TestSinceSameMinute(unittest.TestCase):
    """
    Up to 4.7.1, `--since` decided that a file had changed by comparing its
    modification date, truncated to the minute, with the date recorded in
    the snapshot. A file saved at 10:00:05, assembled, then edited and
    saved again at 10:00:40 had the same minute both times: it was left out
    of the delta without any warning, and the LLM went on working on the
    old code. Conversely, a `touch` (or a checkout) with no change of
    content made a file "modified".

    New snapshots record a SHA-256 fingerprint of each file under `hashes`,
    and `--since` compares fingerprints only. A 4.7 snapshot has no
    `hashes`: `--since` then falls back to the snapshot's `generated_at`,
    which is recorded to the second.
    """

    EDIT_DAY = (2026, 12, 18)

    def setUp(self):
        from datetime import datetime
        # Resolved: on macOS the temporary directory is behind a symlink
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.cwd = os.getcwd()
        self.project = self.tmp / "project"
        self.project.mkdir()
        self.calc = self.project / "calc.py"
        self.other = self.project / "other.py"
        self.calc.write_text("RATE = 0.20\n", encoding="utf-8")
        self.other.write_text("UNCHANGED = True\n", encoding="utf-8")
        self.at = lambda h, m, s: datetime(*self.EDIT_DAY, h, m, s).timestamp()
        for f in (self.calc, self.other):
            os.utime(f, (self.at(10, 0, 5), self.at(10, 0, 5)))

    def tearDown(self):
        os.chdir(self.cwd)  # Windows can't delete the current directory
        shutil.rmtree(self.tmp)

    def _assemble(self, name, since=None):
        from code_assembler.core import assemble_codebase
        out = self.tmp / name
        assemble_codebase(
            paths=[str(self.project)], extensions=[".py"], output=str(out),
            since=str(since) if since else None, show_progress=False,
        )
        return out

    @staticmethod
    def _metadata(snapshot: Path) -> dict:
        from code_assembler.snapshot import find_metadata
        return find_metadata(snapshot.read_text(encoding="utf-8"))[1]

    def _make_4_7_snapshot(self, snapshot: Path, generated_at) -> None:
        """Rewrite a snapshot's metadata block as 4.7.1 wrote it: no
        `hashes`, minute dates under `files`, `generated_at` to the second
        (or absent, if `generated_at` is None)."""
        from code_assembler.snapshot import find_metadata
        content = snapshot.read_text(encoding="utf-8")
        meta = self._metadata(snapshot)
        meta.pop("hashes")
        meta["version"] = "4.7.1"
        if generated_at is None:
            meta.pop("generated_at")
        else:
            meta["generated_at"] = generated_at
        head = content[:find_metadata(content)[0]]
        snapshot.write_text(
            head + "<!-- CODE_ASSEMBLER_METADATA\n" + json.dumps(meta, indent=2) + "\n-->",
            encoding="utf-8",
        )
        self.assertNotIn("hashes", self._metadata(snapshot))

    def _edit_calc_at_10_00_40(self):
        self.calc.write_text("RATE = 0.55\n", encoding="utf-8")
        os.utime(self.calc, (self.at(10, 0, 40), self.at(10, 0, 40)))

    def test_since_detects_edit_within_the_same_minute(self):
        """
        The auditor's scenario: calc.py saved at 10:00:05, snapshot v1.md
        assembled, calc.py edited (RATE = 0.20 -> 0.55) and saved at
        10:00:40. The delta must contain the edit, and only the edit —
        with a new snapshot (fingerprints) and with a 4.7 snapshot
        (generated at 10:00:20, i.e. between the two saves).
        """
        from contextlib import redirect_stderr
        from code_assembler.delta import get_delta

        for kind in ("with hashes", "4.7, without hashes"):
            with self.subTest(snapshot=kind):
                self.calc.write_text("RATE = 0.20\n", encoding="utf-8")
                os.utime(self.calc, (self.at(10, 0, 5), self.at(10, 0, 5)))
                v1 = self._assemble("v1.md")
                if kind.startswith("4.7"):
                    self._make_4_7_snapshot(v1, "2026-12-18 10:00:20")

                self._edit_calc_at_10_00_40()

                with redirect_stderr(StringIO()):
                    modified, added, deleted = get_delta(
                        str(v1), {str(self.calc.resolve()), str(self.other.resolve())})
                    delta = self._assemble("delta.md", since=v1).read_text(encoding="utf-8")

                self.assertEqual(modified, {str(self.calc.resolve())})
                self.assertEqual((added, deleted), (set(), set()))
                self.assertIn("RATE = 0.55", delta)
                self.assertNotIn("UNCHANGED = True", delta)

    def test_since_ignores_touch_when_hashes_are_present(self):
        """
        A `touch`, a checkout or a fresh clone changes every file's date
        without changing its content. With fingerprints in the snapshot,
        no date enters the decision: nothing is reported as modified, and
        nothing is written to stderr.
        """
        from contextlib import redirect_stderr
        from code_assembler.delta import get_delta

        v1 = self._assemble("v1.md")
        later = self.at(15, 30, 0)
        for f in (self.calc, self.other):
            os.utime(f, (later, later))

        err = StringIO()
        with redirect_stderr(err):
            modified, added, deleted = get_delta(
                str(v1), {str(self.calc.resolve()), str(self.other.resolve())})
            delta = self._assemble("delta.md", since=v1).read_text(encoding="utf-8")

        self.assertEqual((modified, added, deleted), (set(), set(), set()))
        self.assertIn("No changes detected", delta)
        self.assertEqual(err.getvalue(), "")

    def test_since_falls_back_to_generated_at_on_a_4_7_snapshot(self):
        """
        A 4.7 snapshot only has minute dates per file, so their seconds
        cannot be recovered; only `generated_at` is recorded to the second.
        A file still dated within its recorded minute is modified if its
        date is at or after `generated_at` (a file saved within that very
        second is included: in doubt, the file goes in the delta). A file
        missing from the snapshot is added. A warning on stderr says the
        delta was made from dates.
        """
        from contextlib import redirect_stderr
        from code_assembler.delta import get_delta

        v1 = self._assemble("v1.md")
        self._make_4_7_snapshot(v1, "2026-12-18 10:00:20")

        # Saved 15 s after the snapshot, content unchanged: dates can't tell.
        os.utime(self.other, (self.at(10, 0, 35), self.at(10, 0, 35)))
        new_file = self.project / "new.py"
        new_file.write_text("NEW = 1\n", encoding="utf-8")

        files = {str(p.resolve()) for p in (self.calc, self.other, new_file)}
        err = StringIO()
        with redirect_stderr(err):
            modified, added, deleted = get_delta(str(v1), files)

        self.assertEqual(modified, {str(self.other.resolve())})
        self.assertEqual(added, {str(new_file.resolve())})
        self.assertEqual(deleted, set())
        self.assertIn("modification dates", err.getvalue())
        self.assertIn("generated_at", err.getvalue())

        # Boundary: a file dated exactly at generated_at's second.
        os.utime(self.calc, (self.at(10, 0, 20), self.at(10, 0, 20)))
        with redirect_stderr(StringIO()):
            modified, _, _ = get_delta(str(v1), files)
        self.assertIn(str(self.calc.resolve()), modified)

    def test_since_on_a_4_7_snapshot_detects_a_file_replaced_by_an_older_one(self):
        """
        A snapshot is made with 4.7, then calc.py is replaced by another
        version whose date is older: a restored backup, `cp -p`, an
        extracted archive. Its date is before `generated_at`, so comparing
        with that alone answered "No changes detected", whereas 4.7.1 saw
        that the date was not the recorded one. The recorded date, to the
        minute, is compared as well; if it is missing or unreadable, there
        is nothing to compare with and the file is modified.
        """
        from contextlib import redirect_stderr
        from code_assembler.delta import get_delta

        files = {str(self.calc.resolve()), str(self.other.resolve())}
        v1 = self._assemble("v1.md")
        self._make_4_7_snapshot(v1, "2026-12-18 10:00:20")
        with redirect_stderr(StringIO()):
            self.assertEqual(get_delta(str(v1), files), (set(), set(), set()))

        self.calc.write_text("RATE = 0.10\n", encoding="utf-8")
        os.utime(self.calc, (self.at(9, 15, 0), self.at(9, 15, 0)))
        with redirect_stderr(StringIO()):
            self.assertEqual(
                get_delta(str(v1), files), ({str(self.calc.resolve())}, set(), set()))
            delta = self._assemble("delta.md", since=v1).read_text(encoding="utf-8")
        self.assertIn("RATE = 0.10", delta)

        # calc.py back to its recorded date, which the snapshot has lost
        os.utime(self.calc, (self.at(10, 0, 5), self.at(10, 0, 5)))
        original = v1.read_text(encoding="utf-8")
        calc_date = next(line for line in original.splitlines()
                         if 'calc.py": "2026-12-18 10:00"' in line)
        for recorded in ('"18/12/2026"', "null"):
            with self.subTest(recorded=recorded):
                v1.write_text(original.replace(
                    calc_date, calc_date.replace('"2026-12-18 10:00"', recorded)),
                    encoding="utf-8")
                with redirect_stderr(StringIO()):
                    self.assertEqual(
                        get_delta(str(v1), files), ({str(self.calc.resolve())}, set(), set()))

    def test_since_treats_every_file_as_modified_when_generated_at_is_unreadable(self):
        """
        A 4.7 snapshot whose `generated_at` is missing or unreadable gives
        nothing to compare dates with: every file present in the snapshot
        is modified, never silently skipped, and stderr says why.
        """
        from contextlib import redirect_stderr
        from code_assembler.delta import get_delta

        files = {str(self.calc.resolve()), str(self.other.resolve())}
        for generated_at in (None, "18/12/2026 10h00"):
            with self.subTest(generated_at=generated_at):
                v1 = self._assemble("v1.md")
                self._make_4_7_snapshot(v1, generated_at)

                err = StringIO()
                with redirect_stderr(err):
                    modified, added, deleted = get_delta(str(v1), files)

                self.assertEqual(modified, files)
                self.assertEqual((added, deleted), (set(), set()))
                self.assertIn("generated_at", err.getvalue())
                self.assertIn("every file", err.getvalue())

    def test_since_does_not_confuse_files_sharing_a_name(self):
        """
        Files were paired with snapshot keys by comparing path endings,
        first hit wins: `project/config.py` was paired with
        `project/api/config.py`, reported as modified against the wrong
        file, and `project/config.py` was listed as deleted, with nothing
        changed at all. Checked from the directory of the first run, and
        from another one, where the recorded keys don't apply as is.
        """
        from code_assembler.delta import get_delta

        for sub in ("api", "db"):
            (self.project / sub).mkdir()
            (self.project / sub / "config.py").write_text(f"NAME = '{sub}'\n", encoding="utf-8")
        root_config = self.project / "config.py"
        root_config.write_text("NAME = 'root'\n", encoding="utf-8")
        files = {str(p.resolve()) for p in self.project.rglob("*.py")}
        elsewhere = self.tmp / "elsewhere" / "deeper"
        elsewhere.mkdir(parents=True)

        os.chdir(self.tmp)
        v1 = self._assemble("v1.md")
        for cwd in (self.tmp, self.project, elsewhere):
            with self.subTest(cwd=cwd.name):
                os.chdir(cwd)
                root_config.write_text("NAME = 'root'\n", encoding="utf-8")
                self.assertEqual(get_delta(str(v1), files), (set(), set(), set()))
                root_config.write_text("NAME = 'edited'\n", encoding="utf-8")
                self.assertEqual(
                    get_delta(str(v1), files), ({str(root_config.resolve())}, set(), set()))

    def test_since_reports_a_new_file_identical_to_a_known_one(self):
        """
        A new empty `pkg/__init__.py` was paired, by its ending, with the
        `__init__.py` already in the snapshot. Same name, same (empty)
        content, so same hash: the new file would be left out of the
        delta. It must be reported as added.
        """
        from code_assembler.delta import get_delta

        os.chdir(self.project)
        (self.project / "__init__.py").write_text("", encoding="utf-8")
        v1 = self._assemble("v1.md")
        new_file = self.project / "pkg" / "__init__.py"
        new_file.parent.mkdir()
        new_file.write_text("", encoding="utf-8")

        files = {str(p.resolve()) for p in self.project.rglob("*.py")}
        self.assertEqual(get_delta(str(v1), files), (set(), {str(new_file.resolve())}, set()))

    def _delta(self, snapshot, scope):
        """get_delta() on the .py files under `scope`, as paths relative
        to self.tmp, from the current directory."""
        from code_assembler.delta import get_delta
        found = get_delta(str(snapshot), {str(p) for p in scope.rglob("*.py")})
        modified, added = ({Path(p).relative_to(self.tmp).as_posix() for p in paths}
                           for paths in found[:2])
        return modified, added, found[2]

    def _delta_document(self, snapshot, *scope):
        """(summary, stderr) of a real --since run on `scope`. Checks that
        no absolute path gets into the summary: the document is shared,
        and must not depend on the machine it was made on."""
        from contextlib import redirect_stderr
        from code_assembler.core import assemble_codebase
        out, err = self.tmp / "delta.md", StringIO()
        with redirect_stderr(err):
            assemble_codebase(
                paths=[str(p) for p in scope], extensions=[".py"], output=str(out),
                since=str(snapshot), show_progress=False)
        text = out.read_text(encoding="utf-8")
        summary = "\n".join(line for line in text.splitlines()
                            if line.startswith("> ") and "Snapshot:" not in line)
        self.assertNotIn(str(self.tmp), summary)
        self.assertNotIn(self.tmp.as_posix(), summary)
        return summary, err.getvalue()

    @staticmethod
    def _link_directory(link: Path, target: Path):
        """A symlink; on Windows a junction, which needs no privilege."""
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)

    def test_since_reports_a_copy_of_the_project_inside_itself(self):
        """
        Same directory all along: the whole project is copied to staging/,
        then a file is deleted at the root, and `--since` runs on staging/
        alone. staging/ now had more of the snapshot's files than the
        directory the snapshot was made from, was taken for it, and the
        delta said "No changes detected": every file of staging/ is new.
        """
        os.chdir(self.project)
        v1 = self._assemble("v1.md")
        staging = self.project / "staging"
        staging.mkdir()
        for f in (self.calc, self.other):
            shutil.copy(f, staging / f.name)
        self.other.unlink()

        self.assertEqual(
            self._delta(v1, staging),
            (set(), {"project/staging/calc.py", "project/staging/other.py"}, {"other.py"}))
        delta, err = self._delta_document(v1, staging)
        self.assertIn("Added (2): calc.py, other.py", delta)
        self.assertIn("Only 1 of the 2 files listed in the snapshot", delta)
        self.assertIn(f"{staging} holds 2", err)

    def test_since_names_the_directory_it_found_when_files_moved(self):
        """
        `mkdir src; mv *.py src/`, then `--since` on src/: seen from the
        paths alone, it can't be told from a snapshot made inside src/ and
        compared from its parent. Nothing is listed, as in 4.7.1, but stderr
        says which directory was used, and the delta that one was.
        """
        os.chdir(self.project)
        v1 = self._assemble("v1.md")
        src = self.project / "src"
        src.mkdir()
        for f in (self.calc, self.other):
            f.rename(src / f.name)

        delta, err = self._delta_document(v1, src)
        self.assertIn("2 of 2 were found from another directory", delta)
        self.assertNotIn("No changes detected", delta)
        self.assertNotIn(str(src), delta)
        self.assertIn(f"were found from {src}", err)

    def test_since_in_a_worktree_nested_in_its_repository(self):
        """
        Coding agents work in a worktree placed inside the repository
        (project/.wt/feat). Snapshot made there, one file deleted, another
        edited. The repository above still had all its files, more than
        the worktree, and was taken for the snapshot's directory: every
        file came out as added, and every path as deleted.
        """
        feat = self.project / ".wt" / "feat"
        feat.mkdir(parents=True)
        for root in (self.project, feat):
            for name in ("a.py", "b.py", "c.py"):
                (root / name).write_text(f"NAME = '{name}'\n", encoding="utf-8")
        os.chdir(feat)
        v1 = self.tmp / "v1.md"
        from code_assembler.core import assemble_codebase
        assemble_codebase(paths=["."], extensions=[".py"], output=str(v1), show_progress=False)

        (feat / "a.py").unlink()
        (feat / "b.py").write_text("NAME = 'edited'\n", encoding="utf-8")
        self.assertEqual(self._delta(v1, feat),
                         ({"project/.wt/feat/b.py"}, set(), {"a.py"}))

    def test_since_with_an_absolute_path_going_through_a_symlink(self):
        """
        Snapshot of the current directory, then `--since` with the
        absolute path of the same directory through a symlink. The current
        directory is known by its real path, the files by the other one:
        nothing matched, and everything was both added and deleted.
        """
        link = self.tmp / "link"
        self._link_directory(link, self.project)
        os.chdir(self.project)
        v1 = self._assemble("v1.md")

        self.assertEqual(self._delta(v1, link), (set(), set(), set()))
        delta, err = self._delta_document(v1, link)
        self.assertIn("No changes detected", delta)
        self.assertEqual(err, "")

    def test_since_reports_a_new_link_to_a_known_directory(self):
        """
        Resolving every link before comparing would hide this one: a new
        directory link inside the project leads to files the snapshot
        knows, under paths it doesn't. Links are only resolved to get into
        the project, not within it.
        """
        pkg = self.project / "pkg"
        pkg.mkdir()
        self.calc.rename(pkg / "calc.py")
        os.chdir(self.project)
        v1 = self._assemble("v1.md")
        self._link_directory(self.project / "alias", pkg)

        _, added, deleted = self._delta(v1, self.project / "alias")
        self.assertEqual((added, deleted), ({"project/alias/calc.py"}, set()))

    def test_since_through_an_outer_link_reports_a_new_link_inside_the_project(self):
        """
        The two cases above at once: the project is reached through a link
        (link -> project), and holds a new link (alias -> pkg). Resolving
        the whole path went through both, and paired link/alias/calc.py
        with pkg/calc.py: on link/alias alone, the delta said "No changes
        detected"; on link, the real pkg/calc.py came out as new. Only the
        way into the project is resolved, and the rest is kept as is.
        """
        pkg = self.project / "pkg"
        pkg.mkdir()
        self.calc.rename(pkg / "calc.py")
        os.chdir(self.project)
        v1 = self._assemble("v1.md")
        link = self.tmp / "link"
        self._link_directory(link, self.project)
        self._link_directory(self.project / "alias", pkg)

        expected = (set(), {"link/alias/calc.py"}, set())
        with self.subTest(scope="link/alias"):
            self.assertEqual(self._delta(v1, link / "alias"), expected)
        with self.subTest(scope="link"):
            # Listed by hand: rglob() doesn't go through links
            from code_assembler.delta import get_delta
            files = {str(link / f) for f in ("other.py", "pkg/calc.py", "alias/calc.py")}
            self.assertEqual(
                get_delta(str(v1), files), (set(), {str(link / "alias/calc.py")}, set()))

    def test_since_through_a_link_next_to_the_project_and_its_shared_files(self):
        """
        Snapshot of project/ and ../shared, then `--since` through a link
        sitting next to both. The link is not in the project, even though
        it is in the directory holding all of the snapshot's files.
        """
        from code_assembler.core import assemble_codebase
        shared = self.tmp / "shared"
        shared.mkdir()
        (shared / "x.py").write_text("X = 1\n", encoding="utf-8")
        link = self.tmp / "link"
        self._link_directory(link, self.project)
        os.chdir(self.project)
        v1 = self.tmp / "v1.md"
        assemble_codebase(paths=[".", "../shared"], extensions=[".py"],
                          output=str(v1), show_progress=False)
        self.assertEqual(self._delta(v1, link), (set(), set(), set()))

    def test_since_warns_that_a_changed_file_may_be_missing(self):
        """
        Snapshot made in project/, then `--since .` from project/api.
        api/__init__.py has just been emptied: compared with the empty
        __init__.py of the root, it looks unchanged and is not in the
        delta. The summary spoke of files wrongly added or deleted only.
        """
        api = self.project / "api"
        api.mkdir()
        (self.project / "__init__.py").write_text("", encoding="utf-8")
        (api / "__init__.py").write_text("VERSION = 1\n", encoding="utf-8")
        os.chdir(self.project)
        v1 = self._assemble("v1.md")
        (api / "__init__.py").write_text("", encoding="utf-8")

        os.chdir(api)
        delta, err = self._delta_document(v1, api)
        self.assertNotIn("Modified", delta)
        for text in (delta, err):
            self.assertIn("If the snapshot was made there", text)
            self.assertIn("a changed file may be missing", text)

    def test_since_says_so_when_a_snapshot_with_mixed_paths_cannot_be_located(self):
        """
        Snapshot made from project/ of its own files and of ../shared:
        some keys climb, others don't. From the parent directory, neither
        it nor any directory above the files has them all, and none is
        guessed. Everything is new, as the delta and stderr must say; and
        nothing is "deleted", since nothing is known to be missing.
        """
        from code_assembler.core import assemble_codebase
        shared = self.tmp / "shared"
        shared.mkdir()
        (shared / "x.py").write_text("X = 1\n", encoding="utf-8")
        os.chdir(self.project)
        v1 = self.tmp / "v1.md"
        assemble_codebase(paths=[".", "../shared"], extensions=[".py"],
                          output=str(v1), show_progress=False)

        os.chdir(self.tmp)
        delta, err = self._delta_document(v1, self.project, shared)
        self.assertIn("Added (3): calc.py, other.py, x.py", delta)
        self.assertIn("could not be located", delta)
        self.assertNotIn("Deleted", delta)
        self.assertNotIn("Modified", delta)
        self.assertIn("every file is treated as new", err)

    def test_since_does_not_answer_no_changes_when_the_snapshot_cannot_be_located(self):
        """
        Every file of the snapshot is gone and none replaced them: no
        directory can be retained, and there is nothing to list. The
        summary must not say "No changes detected".
        """
        os.chdir(self.project)
        v1 = self._assemble("v1.md")
        for f in (self.calc, self.other):
            f.unlink()
        delta, _ = self._delta_document(v1, self.project)
        self.assertIn("could not be located", delta)
        self.assertNotIn("No changes", delta)

    def test_since_does_not_list_files_out_of_scope_as_deleted(self):
        """
        Snapshot of the whole project, then `--since` on one directory:
        every file outside of it was announced as deleted, though it was
        still there. Only files gone from the disk are deleted.
        """
        pkg, docs = self.project / "pkg", self.project / "docs"
        for d in (pkg, docs):
            d.mkdir()
            (d / "conf.py").write_text(f"NAME = '{d.name}'\n", encoding="utf-8")
        os.chdir(self.project)
        v1 = self._assemble("v1.md")

        self.assertEqual(self._delta(v1, pkg), (set(), set(), set()))
        (docs / "conf.py").unlink()
        self.assertEqual(self._delta(v1, pkg), (set(), set(), {"docs/conf.py"}))

    def test_since_reports_a_new_directory_holding_a_copy_of_a_known_file(self):
        """
        Same working directory all along. A snapshot of `.` has other.py
        at the root; then a new staging/ gets a copy of it, plus x.py, and
        `--since` runs on staging/ alone. No recorded path matched as is,
        so files were paired by the end of their path: staging/other.py
        with other.py, same content, "not changed". The delta announced
        x.py only, without a word about the other new file.
        """
        os.chdir(self.project)
        v1 = self._assemble("v1.md")
        staging = self.project / "staging"
        staging.mkdir()
        shutil.copy(self.other, staging / "other.py")
        (staging / "x.py").write_text("X = 1\n", encoding="utf-8")

        _, added, _ = self._delta(v1, staging)
        self.assertEqual(added, {"project/staging/other.py", "project/staging/x.py"})

    def test_since_from_another_directory_does_not_compare_a_file_with_its_namesake(self):
        """
        Snapshot made from the parent directory: the keys are
        project/settings.py and project/prod/settings.py. The development
        settings are then copied over the production ones, and `--since`
        runs from project/ on prod/ alone. prod/settings.py was paired
        with project/settings.py, the content it had just received, and
        left out of the delta although it had changed.
        """
        prod = self.project / "prod"
        prod.mkdir()
        (self.project / "settings.py").write_text("MODE = 'dev'\n", encoding="utf-8")
        (prod / "settings.py").write_text("MODE = 'prod'\n", encoding="utf-8")
        os.chdir(self.tmp)
        v1 = self._assemble("v1.md")

        shutil.copy(self.project / "settings.py", prod / "settings.py")
        os.chdir(self.project)
        modified, added, _ = self._delta(v1, prod)
        self.assertEqual((modified, added), ({"project/prod/settings.py"}, set()))

    def test_since_from_another_directory_reports_nothing_when_nothing_changed(self):
        """
        The recorded paths are relative to the directory of the first run.
        Looking for exact matches only must not turn every file into a new
        one when `--since` runs from elsewhere: that directory is searched
        for. Checked for a snapshot made from the parent, from the project
        itself, and from an unrelated directory (keys in `../../`).
        """
        api = self.project / "api"
        api.mkdir()
        (api / "calc.py").write_text("RATE = 'api'\n", encoding="utf-8")
        unrelated = self.tmp / "work" / "deep"
        elsewhere = self.tmp / "elsewhere"
        unrelated.mkdir(parents=True)
        elsewhere.mkdir()

        places = (self.tmp, self.project, api, unrelated, elsewhere)
        for made_from in (self.tmp, self.project, unrelated):
            os.chdir(made_from)
            v1 = self._assemble("v1.md")
            for run_from in places:
                if (made_from, run_from) == (self.project, api):
                    continue  # api/calc.py is a namesake of calc.py: next test
                with self.subTest(made_from=made_from.name, run_from=run_from.name):
                    os.chdir(run_from)
                    self.assertEqual(self._delta(v1, self.project), (set(), set(), set()))
                    delta = self._assemble("delta.md", since=v1).read_text(encoding="utf-8")
                    # From elsewhere, the delta says where it looked instead
                    self.assertTrue("No changes detected" in delta
                                    or "found from another directory" in delta)
                    for listed in ("Modified (", "Added (", "Deleted ("):
                        self.assertNotIn(listed, delta)

    def test_since_from_a_directory_with_a_namesake_says_why_files_are_new(self):
        """
        The current directory wins as soon as one of the snapshot's files
        exists there, even by accident: from project/api, calc.py exists,
        though the snapshot was made from project/. Nothing changed, and
        everything is reported: too much rather than too little, but not
        without saying so, in the delta and on stderr.
        """
        api = self.project / "api"
        api.mkdir()
        (api / "calc.py").write_text("RATE = 'api'\n", encoding="utf-8")
        os.chdir(self.project)
        v1 = self._assemble("v1.md")

        os.chdir(api)
        modified, added, _ = self._delta(v1, self.project)
        self.assertEqual(modified, {"project/api/calc.py"})
        self.assertEqual(added, {"project/calc.py", "project/other.py"})

        delta, err = self._delta_document(v1, self.project)
        self.assertIn("Only 1 of the 3 files listed in the snapshot", delta)
        self.assertIn(f"({api}), where 1 of its 3 files exists", err)
        self.assertIn(f"{self.project} holds 3", err)

    def test_since_does_not_guess_between_two_possible_directories(self):
        """
        The only key is calc.py. From an unrelated directory, both
        project/ and project/copy/ have a calc.py: nothing says which one
        the snapshot was made from. Choosing could hide a new file, so no
        file is paired, and copy/calc.py is in the delta. calc.py is not
        reported as deleted: there is no knowing where to look for it.
        """
        self.other.unlink()
        os.chdir(self.project)
        v1 = self._assemble("v1.md")
        copy = self.project / "copy"
        copy.mkdir()
        shutil.copy(self.calc, copy / "calc.py")

        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        os.chdir(elsewhere)
        self.assertEqual(self._delta(v1, copy), (set(), {"project/copy/calc.py"}, set()))
        delta, err = self._delta_document(v1, copy)
        self.assertIn("could not be located", delta)
        self.assertNotIn("Deleted", delta)
        self.assertIn("every file is treated as new", err)

    def test_since_detects_edit_made_while_the_snapshot_was_being_assembled(self):
        """
        calc.py is read into the snapshot (RATE = 0.20), then edited
        before the assembly ends. Hashing when the metadata block is
        written, at the very end, would record the new content's hash next
        to the old content, and `--since` would never report the edit.
        """
        from code_assembler.core import CodebaseAssembler
        from code_assembler.delta import get_delta

        process_file = CodebaseAssembler.process_file

        def edited_just_after_being_read(assembler, file_path, depth=0):
            result = process_file(assembler, file_path, depth)
            if Path(file_path).name == "calc.py":
                self.calc.write_text("RATE = 0.55\n", encoding="utf-8")
            return result

        with patch.object(CodebaseAssembler, "process_file", edited_just_after_being_read):
            v1 = self._assemble("v1.md")
        self.assertIn("RATE = 0.20", v1.read_text(encoding="utf-8"))

        modified, _, _ = get_delta(
            str(v1), {str(self.calc.resolve()), str(self.other.resolve())})
        self.assertEqual(modified, {str(self.calc.resolve())})

    def test_metadata_hashes_are_computed_on_the_source_bytes(self):
        """
        The fingerprint identifies the file on disk, not what was rendered
        into the snapshot: with `--compress`, the rendered text of a Python
        file is only its signatures, yet `hashes` must still hold the
        SHA-256 of the full source, so that a later run without
        `--compress` agrees on which files changed.
        """
        import hashlib
        from code_assembler.core import assemble_codebase

        self.calc.write_bytes(b"def rate():\r\n    return 0.20\r\n")
        out = self.tmp / "compressed.md"
        assemble_codebase(
            paths=[str(self.project)], extensions=[".py"], output=str(out),
            compress=True, show_progress=False,
        )
        hashes = self._metadata(out)["hashes"]
        calc_key = next(k for k in hashes if k.endswith("calc.py"))
        expected = "sha256:" + hashlib.sha256(self.calc.read_bytes()).hexdigest()

        self.assertEqual(hashes[calc_key], expected)
        self.assertEqual(len(hashes), 2)
        self.assertEqual(set(hashes), set(self._metadata(out)["files"]))


# ---------------------------------------------------------------------------
# [12] constants — __version__ fallback out of date with pyproject.toml
# ---------------------------------------------------------------------------

class TestVersionFallback(unittest.TestCase):

    def test_version_fallback_matches_pyproject(self):
        """
        Run from a source checkout without `pip install`, there is no
        package metadata to read, and `__version__` falls back to a string
        written by hand in constants.py. In 4.7.1 that string still said
        4.6.1, so snapshots generated from the sources announced
        `generator_version: "4.6.1"`, even though BUILD_AND_RELEASE.md
        asked to keep it in sync. The fallback is executed here with the
        metadata lookup made to fail, and compared with pyproject.toml.
        """
        import runpy
        import tomllib
        from importlib.metadata import PackageNotFoundError

        root = Path(__file__).resolve().parent.parent
        with open(root / "pyproject.toml", "rb") as f:
            expected = tomllib.load(f)["project"]["version"]

        with patch("importlib.metadata.version",
                   side_effect=PackageNotFoundError("code-assembler-pro")):
            namespace = runpy.run_path(str(root / "src" / "code_assembler" / "constants.py"))

        self.assertEqual(namespace["__version__"], expected)


# ---------------------------------------------------------------------------
# [13] docs — ROADMAP.md's Shipped table and footer out of date
# ---------------------------------------------------------------------------

class TestRoadmapFollowsVersion(unittest.TestCase):

    def test_readme_badge_follows_pyproject_version(self):
        """The badge is edited by hand at each release, and nothing said when
        it was forgotten."""
        import re
        import tomllib

        root = Path(__file__).resolve().parent.parent
        version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        readme = (root / "README.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"img\.shields\.io/badge/version-(.+?)-blue", readme), [version])

    def test_roadmap_footer_and_shipped_follow_pyproject_version(self):
        """
        At 4.7.1, ROADMAP.md still ended with "Last updated: August 2026 —
        v4.6.1", and its Shipped table stopped at v4.6.1: the whole 4.7
        line (modules, depends_on, siblings, description) was missing,
        though AGENTS.md names ROADMAP.md as the source of truth on
        direction. Updating it was a manual release step and it drifted.
        The footer must name the version in pyproject.toml, and Shipped
        must have a row for its major.minor (e.g. "v4.7.x" or "v4.7.0").
        """
        import re
        import tomllib

        root = Path(__file__).resolve().parent.parent
        with open(root / "pyproject.toml", "rb") as f:
            version = tomllib.load(f)["project"]["version"]
        major_minor = ".".join(version.split(".")[:2])
        roadmap = (root / "ROADMAP.md").read_text(encoding="utf-8")

        footer = roadmap.rstrip().splitlines()[-1]
        self.assertRegex(footer, rf"^\*Last updated: .+ — v{re.escape(version)}\*$")

        shipped = roadmap.split("## ✅ Shipped", 1)[1].split("\n---", 1)[0]
        self.assertRegex(
            shipped, rf"(?m)^\| \*\*v{re.escape(major_minor)}\.(x|\d+)\*\* \|",
            f"ROADMAP.md's Shipped table has no row for v{major_minor}",
        )


# ---------------------------------------------------------------------------
# [14] docs — references to a Markdown file missing from the repository
# ---------------------------------------------------------------------------

class TestNoDeadMarkdownReference(unittest.TestCase):
    """
    Up to 4.7.1, eleven places sent readers to a spec of the `modules`
    config that had never been committed: AGENTS.md (twice), docstrings in
    core.py, config.py, formatters.py and tests/test_modules.py, and two
    error messages shown to users by config.py. The spec now lives in
    `docs/MODULES_SPEC.md`, and the error messages explain the rule
    themselves, since `docs/` is not part of the installed package.
    """

    ROOT = Path(__file__).resolve().parent.parent

    # A repository document, cited by name: capitals by convention
    # (AGENTS.md, ROADMAP.md, docs/MODULES_SPEC.md), possibly with its
    # directory. Lower-case names in this code base are snapshots the tool
    # writes (codebase.md, delta.md), not documents.
    DOC_REFERENCE = r"(?<![\w.-])((?:[\w-]+/)*[A-Z][A-Z0-9_]*\.md)\b"
    REPOSITORY = "https://github.com/xmehaut/code-assembler-pro/blob/main/"

    @staticmethod
    def _prose(source: str) -> str:
        """Comments and docstrings of a Python file. In tests, string
        literals are fixtures (a fake changelog path inside a synthetic
        snapshot), not references."""
        import ast
        import io
        import tokenize
        parts = [tok.string for tok in tokenize.generate_tokens(io.StringIO(source).readline)
                 if tok.type == tokenize.COMMENT]
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                doc = ast.get_docstring(node, clean=False)
                if doc:
                    parts.append(doc)
        return "\n".join(parts)

    def _cited_documents(self):
        """{citation: [files citing it]} over src/ (all text: docstrings,
        comments and messages), tests/ (prose only), AGENTS.md, README.md."""
        import re
        sources = []
        for path in sorted((self.ROOT / "src").rglob("*")):
            if path.suffix in (".py", ".j2") and "__pycache__" not in path.parts:
                sources.append((path, path.read_text(encoding="utf-8")))
        for path in sorted((self.ROOT / "tests").rglob("*.py")):
            sources.append((path, self._prose(path.read_text(encoding="utf-8"))))
        for name in ("AGENTS.md", "README.md"):
            path = self.ROOT / name
            sources.append((path, path.read_text(encoding="utf-8")))

        cited = {}
        for path, text in sources:
            for ref in re.findall(self.DOC_REFERENCE, text.replace(self.REPOSITORY, "")):
                cited.setdefault(ref, []).append(str(path.relative_to(self.ROOT)))
        return cited

    def test_no_reference_to_a_missing_markdown_file(self):
        """
        Every Markdown document cited in src/, tests/, AGENTS.md or
        README.md exists at that path from the repository root — a bare
        name must be at the root, so the spec has to be cited as
        `docs/MODULES_SPEC.md`.
        """
        cited = self._cited_documents()
        self.assertIn("docs/MODULES_SPEC.md", cited)  # the check does see the case
        # Entries of the archive made by --zip, not documents of the repository
        of_the_archive = {"_START_HERE.md", "_context/INDEX.md", "INDEX.md"}
        missing = {ref: sorted(set(where)) for ref, where in cited.items()
                   if not (self.ROOT / ref).is_file() and ref not in of_the_archive}
        self.assertEqual(missing, {}, "cited but not in the repository")

    def test_the_links_of_the_readme_work_on_pypi(self):
        """PyPI shows README.md too, where a relative link leads nowhere."""
        import re
        text = re.sub(r"```.*?```|`[^`\n]*`", "", (self.ROOT / "README.md").read_text(encoding="utf-8"), flags=re.S)
        links = re.findall(r"\]\(([^)\s]+)", text)
        self.assertEqual([link for link in links if not link.startswith("https://")], [])
        ours = [link.removeprefix(self.REPOSITORY) for link in links if link.startswith(self.REPOSITORY)]
        self.assertIn("ROADMAP.md", ours)
        self.assertEqual([path for path in ours if not (self.ROOT / path).is_file()], [])

    def test_modules_config_errors_explain_the_fix_without_citing_a_file(self):
        """
        The two `modules` config errors used to end with "see
        MODULES_SPEC" and a section number, pointing pip users to a file
        they don't have. Each now states the rule and how to fix the
        config, and cites no file.
        """
        from code_assembler.config import resolve_module_configs

        cases = [
            ({"paths": ["./src"], "extensions": [".py"],
              "modules": {"api": {"paths": ["./api"]}}},
             ['mutually exclusive', '"modules": {"api": {"paths": ["./api"]}}']),
            ({"extensions": [".py"], "modules": {"backend/api": {"paths": ["./api"]}}},
             ['path separator', 'such as "backend_api"', '"paths"']),
        ]
        for config, expected in cases:
            with self.subTest(expected=expected[0]):
                with self.assertRaises(ValueError) as ctx:
                    resolve_module_configs(config)
                message = str(ctx.exception)
                for fragment in expected:
                    self.assertIn(fragment, message)
                self.assertNotIn(".md", message)
                self.assertNotIn("SPEC", message)


if __name__ == "__main__":
    unittest.main()
