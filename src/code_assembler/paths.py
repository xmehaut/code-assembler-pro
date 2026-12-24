"""
The key of a file in a snapshot, and the way back from a key to a path.

A file has one key, the same in its header, in the metadata and in the list of
skipped files: its path relative to the current directory, with forward
slashes. `--since` and `--rebuild` start from these keys.
"""

import ntpath
import os
import re
from itertools import chain
from types import ModuleType
from typing import Dict, Iterable, Optional

# Files that no relative path leads to: those on another drive (Windows).
# D:\lib\a.py is `_drives/D/lib/a.py`, \\server\share\a.py is
# `_drives/UNC/server/share/a.py`.
_DRIVES = "_drives/"
_DRIVE_KEY_RE = re.compile(r"_drives/(?:([A-Z])|UNC/([^/]+/[^/]+))/(.+)", re.DOTALL)

# "\\?\C:\dir" and "\\?\UNC\server\share" are other names for "C:\dir" and
# "\\server\share", that Windows uses for long paths.
_LONG_PATH_RE = re.compile(r"\\\\\?\\(?:(UNC\\)|(?=[A-Za-z]:))")


def plain_path(path: str, os_path: ModuleType = os.path) -> str:
    """The usual name of a path given as a long one (Windows), to compare it."""
    if os_path is not ntpath:
        return path
    return _LONG_PATH_RE.sub(lambda m: "\\\\" if m.group(1) else "", path, count=1)


def file_key(path: str, start: Optional[str] = None, os_path: ModuleType = os.path) -> str:
    """
    Key of a file. `start` is the current directory by default. `os_path` is
    for tests: `ntpath` gives the keys of Windows paths on any system.
    """
    path = plain_path(path, os_path)
    try:
        relative = os_path.relpath(path, start) if start else os_path.relpath(path)
        # Not "\\" everywhere: it can be in a file name on Linux
        return relative.replace(os_path.sep, "/")
    except ValueError:  # another drive
        drive, rest = os_path.splitdrive(os_path.abspath(path))
        name = f"UNC{drive[1:]}" if drive.startswith("\\\\") else drive[0].upper()
        return _DRIVES + (name + rest).replace("\\", "/")


def path_on_drive(key: str, os_path: ModuleType = os.path) -> Optional[str]:
    """
    Absolute path of a file on another drive than the current directory, from
    its key; None if the key is a relative path. That is always the case
    except on Windows, where the project may also hold a real `_drives`
    directory: the file it holds is then the one meant.
    """
    match = _DRIVE_KEY_RE.fullmatch(key) if os_path is ntpath else None
    if match is None or os.path.exists(key):
        return None
    letter, share, rest = match.groups()
    drive = f"{letter}:" if letter else "\\\\" + share
    return f"{drive}\\{rest}".replace("/", "\\")


def path_from_here(path: str) -> str:
    """
    `path` relative to the current directory if it leads into it, whatever the
    way: absolute, or through a link to the project. As given otherwise.

    Only the way into the current directory is resolved. A link inside the
    project is a path of its own, as for `--since` (`delta._path_in_snapshot`).
    """
    here = os.path.realpath(os.getcwd())
    try:
        relative = os.path.relpath(plain_path(path))
    except ValueError:  # another drive, unless a link or `subst` leads back here
        relative = os.pardir
    if not _climbs(relative):
        return relative

    absolute = os.path.abspath(plain_path(path))
    parents = [absolute]
    while (parent := os.path.dirname(parents[-1])) != parents[-1]:
        parents.append(parent)
    for parent in reversed(parents):
        try:
            inside = os.path.relpath(os.path.realpath(parent), here)
        except ValueError:
            continue
        if not _climbs(inside):
            return os.path.normpath(os.path.join(inside, os.path.relpath(absolute, parent)))
    return path


def _climbs(relative: str) -> bool:
    return relative.split(os.sep, 1)[0] == os.pardir


def without_common_climb(keys: Iterable[str], added: Iterable[str] = ()) -> Dict[str, str]:
    """
    {key: path}, where path is the key without its leading `../`s if every
    relative key has the same number of them, and the key itself otherwise.
    The same `../`s are removed from the `added` keys that start with them.

    A snapshot made from a directory that doesn't hold the files (`../p/src`,
    absolute paths in a config) only has keys like `../p/src/a.py`. They are
    relative to the directory they climb to, in which the file is `p/src/a.py`.
    """
    def climb(key: str) -> int:
        parts = key.split("/")
        return next((i for i, part in enumerate(parts) if part != ".."), len(parts))

    keys = list(keys)
    climbs = {climb(key) for key in keys if not _DRIVE_KEY_RE.fullmatch(key)}
    common = climbs.pop() if len(climbs) == 1 else 0
    return {key: "/".join(key.split("/")[common if climb(key) >= common else 0:])
            for key in chain(keys, added)}


def readable(name: str) -> str:
    """
    A name that can be written in UTF-8: itself, or with the bytes that are not
    in escape sequences, as `caf\\xe9.py`. Python holds them as surrogates.
    """
    try:
        name.encode("utf-8")
        return name
    except UnicodeEncodeError:
        pass
    try:
        return name.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")
    except UnicodeEncodeError:  # Windows: a surrogate that stands for no byte
        return name.encode("utf-8", "backslashreplace").decode("utf-8")


def _is_git_directory(name: str) -> bool:
    """
    What is written there can make Git run a command, and shows neither in `git
    status` nor in `git diff`. No ordinary snapshot has such a path. Windows and
    macOS ignore the case, and Windows also ignores the dots and spaces at the end
    of a name, and gives it a short one.
    """
    return name.rstrip(". ").lower() in (".git", "git~1")


def reason_to_refuse(path: str) -> Optional[str]:
    """
    Why a path found in a snapshot can't be written under the output
    directory, whatever the system, or None if it can.

    Components are compared, not the text: `app/[...slug]/page.tsx` holds
    "..", and is a common name with Next.js.
    """
    parts = re.split(r"[/\\]", path)
    if ".." in parts:
        return "it is outside the directory the snapshot was made from"
    if not parts[0]:
        return "it is an absolute path"
    if re.match(r"[A-Za-z]:", path):
        return "it starts with a drive letter"
    if any(_is_git_directory(part) for part in parts):
        return "it is in the .git directory of a repository"
    if os.name == "nt" and ":" in path:
        # Windows would write it in a hidden stream of another file
        return "Windows doesn't allow a colon in a file name"
    return None


def markdown_code(name: str) -> str:
    """A name as inline code in Markdown, whatever it holds."""
    name = re.sub(r"[\x00-\x1f\x7f\x85\u2028\u2029]", lambda m: f"\\x{ord(m.group()):02x}", name)
    ticks = "`" * (max(map(len, re.findall("`+", name)), default=0) + 1)
    pad = " " if "`" in name else ""
    return f"{ticks}{pad}{name}{pad}{ticks}"
