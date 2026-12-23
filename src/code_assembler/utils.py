"""
Utility functions for Code Assembler Pro.

This module provides helper functions for path normalization,
string formatting, clipboard operations, and other common tasks.
"""

import re
import fnmatch
import hashlib
import subprocess
import sys
import platform
from pathlib import Path, PurePosixPath
from typing import List, Optional

from .constants import CHARS_PER_TOKEN

# Timeout (seconds) for clipboard subprocess calls.
# Prevents infinite blocking if a clipboard manager hangs.
_CLIPBOARD_TIMEOUT = 10


def normalize_path(path: str) -> str:
    """
    Normalize a path to a consistent POSIX-style lowercase string.
    Does NOT resolve against CWD to avoid environment-dependent behavior.
    """
    if not path:
        return ""
    return str(PurePosixPath(path)).replace("\\", "/").lower().rstrip("/")


def warn(message: str) -> None:
    """Print a warning on stderr: stdout may be piped or parsed."""
    print(f"  [!] {message}", file=sys.stderr)


def bytes_sha256(data: bytes) -> str:
    """`file_sha256` of a content already read."""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def file_sha256(path: str) -> str:
    """
    Content fingerprint of a file, as recorded under `hashes` in the
    metadata block and compared by `--since`: "sha256:<hex>" of the file's
    raw bytes on disk. Never computed on the rendered text, which may be
    decoded, truncated or compressed — the fingerprint identifies the
    source file itself, so two runs with different options agree on it.
    """
    with open(path, 'rb') as f:
        return "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()


def slugify_path(path: str) -> str:
    """Convert a file path to a valid HTML anchor identifier."""
    return re.sub(r'[^a-zA-Z0-9]', '_', path).lower()


def should_exclude(path: str, exclude_patterns: List[str], above: str = "") -> Optional[str]:
    """
    The pattern that excludes a path, or None.

    A pattern without "/" (`build`, `*.egg`) is compared with each component
    of the path, except those of `above`, the directory it is in: what is above
    the project (`/home/me/build/project`) says nothing about its files. A
    pattern with "/" (`src/generated`) is compared with the whole path.
    """
    def names(p: str) -> List[str]:
        # "." and ".." are not names: `.*` doesn't exclude the current directory
        return [part for part in normalize_path(p).split("/") if part not in ("", ".", "..")]

    path_norm = normalize_path(path)
    path_parts = names(path)[len(names(above)):]

    for pattern in exclude_patterns:
        if not pattern:
            continue

        clean_pattern = pattern.lower().rstrip("/")

        if "/" in clean_pattern or "\\" in clean_pattern:
            pattern_norm = normalize_path(clean_pattern)
            if ("/" + pattern_norm + "/") in ("/" + path_norm + "/"):
                return pattern
            continue

        for part in path_parts:
            if part == clean_pattern:
                return pattern
            if "*" in clean_pattern or "?" in clean_pattern:
                if fnmatch.fnmatch(part, clean_pattern):
                    return pattern
            if clean_pattern.startswith(".") and part.endswith(clean_pattern):
                return pattern

    return None


def estimate_tokens(text: str) -> int:
    """Estimate the number of tokens in a text (~4 chars per token)."""
    return len(text) // CHARS_PER_TOKEN


def format_file_size(size_bytes: int) -> str:
    """Format a file size in human-readable format."""
    if size_bytes == 0:
        return "0B"
    size = float(size_bytes)
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size < 1024.0:
            return f"{size:.1f}{unit}" if unit != 'B' else f"{int(size)}{unit}"
        size /= 1024.0
    return f"{size:.1f}PB"


def format_number(num: int) -> str:
    """Format a number with thousands separators."""
    return f"{num:,}"


def get_file_extension(path: str) -> str:
    """Get the file extension from a path."""
    return Path(path).suffix


def count_lines(text: str) -> int:
    """Count the number of lines in a text."""
    return len(text.splitlines())


def copy_to_clipboard(text: str) -> bool:
    """
    Copy text to the system clipboard without external dependencies.
    Handles Unicode characters correctly on Windows, macOS, and Linux.
    """
    system = platform.system()
    try:
        if system == "Windows":
            command = [
                "powershell", "-NoProfile", "-Command",
                "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; "
                "$input | Out-String | Set-Clipboard"
            ]
            subprocess.run(
                command, input=text, encoding='utf-8',
                check=True, timeout=_CLIPBOARD_TIMEOUT
            )

        elif system == "Darwin":  # macOS
            subprocess.run(
                "pbcopy", input=text, text=True,
                check=True, timeout=_CLIPBOARD_TIMEOUT
            )

        elif system == "Linux":
            # FIX: previously only fell back to xsel on FileNotFoundError.
            # If xclip is installed but fails (no DISPLAY, permission, etc.),
            # CalledProcessError was caught by the outer except, returning False
            # without ever trying xsel. Now ANY failure from xclip triggers xsel.
            try:
                subprocess.run(
                    ["xclip", "-selection", "clipboard"],
                    input=text, text=True,
                    check=True, timeout=_CLIPBOARD_TIMEOUT
                )
            except (FileNotFoundError, subprocess.CalledProcessError,
                    subprocess.TimeoutExpired):
                subprocess.run(
                    ["xsel", "--clipboard", "--input"],
                    input=text, text=True,
                    check=True, timeout=_CLIPBOARD_TIMEOUT
                )

        return True

    except (subprocess.CalledProcessError, FileNotFoundError,
            subprocess.TimeoutExpired, OSError):
        return False