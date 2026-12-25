"""
Tests for clipboard functionality.
"""
import unittest
import os
import sys
import tempfile
import argparse
from io import StringIO
from pathlib import Path
from unittest.mock import patch, MagicMock

# Add src to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from code_assembler.utils import copy_to_clipboard
from code_assembler.cli import main

class TestClipboard(unittest.TestCase):

    @patch('subprocess.run')
    def test_copy_to_clipboard_windows(self, mock_run):
        """Test clipboard call on Windows using PowerShell with UTF8 forced input."""
        with patch('platform.system', return_value='Windows'):
            test_text = "test content with emoji 🚀"
            result = copy_to_clipboard(test_text)

            self.assertTrue(result)
            # Vérifie la commande complexe et l'encodage utf-8
            mock_run.assert_called_once_with(
                [
                    "powershell", "-NoProfile", "-Command",
                    "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; "
                    "$input | Out-String | Set-Clipboard"
                ],
                input=test_text,
                encoding='utf-8',
                check=True,
                timeout=10
            )

    @patch('subprocess.run')
    def test_copy_to_clipboard_mac(self, mock_run):
        """Test clipboard call on macOS using pbcopy."""
        with patch('platform.system', return_value='Darwin'):
            result = copy_to_clipboard("test content")
            self.assertTrue(result)
            mock_run.assert_called_once_with(
                "pbcopy", input="test content", text=True, check=True, timeout=10
            )

    @patch('subprocess.run')
    def test_copy_to_clipboard_linux_xclip(self, mock_run):
        """Test clipboard call on Linux using xclip."""
        with patch('platform.system', return_value='Linux'):
            result = copy_to_clipboard("test content")
            self.assertTrue(result)
            mock_run.assert_called_with(
                ["xclip", "-selection", "clipboard"],
                input="test content", text=True, check=True, timeout=10
            )

    @patch('sys.argv', ['code-assembler', 'src', '--ext', 'py', '--clip'])  # main() reads it too
    @patch('code_assembler.cli.parse_args')
    @patch('code_assembler.cli.assemble_codebase')
    @patch('code_assembler.utils.copy_to_clipboard')
    def test_cli_calls_clipboard(self, mock_copy, mock_assemble, mock_parse):
        """Test that CLI triggers clipboard copy when --clip is set."""

        # Configuration d'un Namespace complet
        args = argparse.Namespace(
            clip=True,
            paths=["src"],
            extensions=[".py"],
            interactive=False,
            config=None,
            rebuild=None,
            show_excludes=False,
            save_config=None,
            output="codebase.md",
            exclude_patterns=[],
            recursive=True,
            include_readmes=True,
            use_default_excludes=True,
            max_size=10.0,
            since=None,
            compress=False,
            zip=False,
            compress_level="signatures",
            description=None
        )
        mock_parse.return_value = args

        mock_assemble.return_value = "# Generated Content"
        mock_copy.return_value = True

        # Exécution en capturant stdout
        with patch('sys.stdout', new=StringIO()):
            main()

        # Vérification que la fonction de haut niveau a été appelée
        mock_copy.assert_called_once_with("# Generated Content")

    @patch('code_assembler.utils.copy_to_clipboard', return_value=False)
    def test_cli_says_when_nothing_is_copied(self, mock_copy):
        """It said nothing, and the user pasted what was there before (AUD-064)."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(directory.name)
        Path("a.py").write_text("A = 1\n", encoding="utf-8")
        screen, errors = StringIO(), StringIO()
        with patch('sys.argv', ['code-assembler', 'a.py', '--ext', 'py', '--clip']), \
                patch('sys.stdout', new=screen), patch('sys.stderr', new=errors):
            main()  # no SystemExit: the exit code stays 0
        self.assertIn("Nothing was copied: the clipboard can't be reached. On Linux, --clip needs xclip or "
                      "xsel. The file is written all the same.", errors.getvalue())
        self.assertNotIn("copied to clipboard", screen.getvalue())
        self.assertTrue(Path("codebase.md").exists())


if __name__ == '__main__':
    unittest.main()
