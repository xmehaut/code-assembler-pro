"""
Utility functions for Code Assembler Pro.

This module provides helper functions for path normalization,
string formatting, clipboard operations, and other common tasks.
"""

import os
import re
import fnmatch
import hashlib
import subprocess
import sys
import platform
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Dict, Iterator, List, Optional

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


def warn_grouped(what: str, named: Dict[str, str]) -> None:
    """One line on stderr per reason, with ten names at most: `named` is
    {name: reason}. A large project may have thousands for the same one."""
    names: Dict[str, List[str]] = {}
    for name, reason in named.items():
        names.setdefault(reason, []).append(name)
    for reason, some in names.items():
        more = f" and {len(some) - 10} more" if len(some) > 10 else ""
        warn(f"{what}, {reason}: {', '.join(some[:10])}{more}.")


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


def should_exclude(path: str, exclude_patterns: List[str], above: str = "",
                   absolute: str = "") -> Optional[str]:
    """The first pattern that excludes a path, or None: see `excluding_patterns`."""
    return next(excluding_patterns(path, exclude_patterns, above, absolute), None)


def excluding_patterns(path: str, exclude_patterns: List[str], above: str = "",
                       absolute: str = "") -> Iterator[str]:
    """
    The patterns that exclude a path.

    A pattern without "/" (`build`, `*.egg`) is compared with each component
    of the path, except those of `above`, the directory it is in: what is above
    the project (`/home/me/build/project`) says nothing about its files.

    A pattern with "/" (`src/generated`, `src/*/keys.py`, `**/secret/*`) is
    compared with the whole path, component by component, and may match any part
    of it. If the pattern is absolute, it is also compared with the `absolute`
    path, from its root.
    """
    def names(p: str) -> List[str]:
        # "." and ".." are not names: `.*` doesn't exclude the current directory
        return [part for part in normalize_path(p).split("/") if part not in ("", ".", "..")]

    whole_path, absolute_path = normalize_path(path) + "/", normalize_path(absolute) + "/"
    path_parts = names(path)[len(names(above)):]

    for pattern in exclude_patterns:
        if not pattern:
            continue

        clean_pattern = pattern.lower().rstrip("/")

        if "/" in clean_pattern or "\\" in clean_pattern:
            regex = _path_pattern_re(normalize_path(clean_pattern))
            if regex.search(whole_path) or absolute and os.path.isabs(pattern) and (
                    regex.search(absolute_path)):
                yield pattern
            continue

        for part in path_parts:
            if (part == clean_pattern
                    or ("*" in clean_pattern or "?" in clean_pattern)
                    and fnmatch.fnmatch(part, clean_pattern)
                    or clean_pattern.startswith(".") and part.endswith(clean_pattern)):
                yield pattern
                break


@lru_cache(maxsize=None)
def _path_pattern_re(pattern: str) -> "re.Pattern[str]":
    """
    For a pattern with "/", to search in a path followed by "/". `*` and `?`
    stand for characters of a single component, `**` for any number of
    components. The other characters are themselves: "[...slug]" is a name.
    """
    wildcards = {"*": "[^/]*", "?": "[^/]"}
    regex = ""
    for component in pattern.strip("/").split("/"):
        regex += "(?:[^/]+/)*" if component == "**" else "".join(
            wildcards.get(char) or re.escape(char) for char in component) + "/"
    # "/x" is a path from the root, "x/y" any part of a path
    return re.compile((r"\A/" if pattern.startswith("/") else r"(?:\A|/)") + regex)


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