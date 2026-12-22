"""
Delta analysis engine for Code Assembler Pro.

This module provides the logic to compare the current state of a codebase
against a previously generated Markdown snapshot. It enables "incremental"
updates by identifying which files have been modified, added, or deleted
since the last assembly.
"""

import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, Iterator, Optional, Set, Tuple

from .utils import file_sha256

_METADATA_RE = re.compile(r'<!-- CODE_ASSEMBLER_METADATA\s+(.*?)\s+-->', re.DOTALL)


@dataclass
class SnapshotManifest:
    """
    What `--since` needs from a snapshot's metadata block.

    `hashes` is None for a snapshot written by 4.7 or earlier, which only
    recorded dates: per file to the minute (`files`), and `generated_at`
    to the second. `generated_at` is None if absent or unreadable.
    """
    paths: Set[str] = field(default_factory=set)
    files: Dict[str, datetime] = field(default_factory=dict)
    hashes: Optional[Dict[str, str]] = None
    generated_at: Optional[datetime] = None


def read_manifest(md_file: str) -> Optional[SnapshotManifest]:
    """
    Read the hidden metadata block of a snapshot. Returns None if the
    snapshot has no metadata block or cannot be read; read errors are
    reported, a missing block is not (pre-metadata snapshots).
    """
    try:
        with open(md_file, 'r', encoding='utf-8') as f:
            content = f.read()

        match = _METADATA_RE.search(content)
        if not match:
            # Old snapshot without metadata — caller treats all files as new
            return None

        data = json.loads(match.group(1))
        manifest = SnapshotManifest()

        for path, date_str in data.get('files', {}).items():
            manifest.paths.add(path)
            try:
                manifest.files[path] = datetime.strptime(date_str, "%Y-%m-%d %H:%M")
            except (TypeError, ValueError):
                continue

        hashes = data.get('hashes')
        if isinstance(hashes, dict):
            manifest.hashes = {str(k): str(v) for k, v in hashes.items()}
            manifest.paths = set(manifest.hashes)

        try:
            manifest.generated_at = datetime.strptime(
                data.get('generated_at'), "%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            manifest.generated_at = None

        return manifest

    except FileNotFoundError:
        pass  # Safe: caller checks existence before calling in most paths
    except PermissionError as exc:
        # FIX: was bare `except Exception: pass` — real errors now surface
        print(f"  [!] Cannot read snapshot (permission denied): {exc}")
    except json.JSONDecodeError as exc:
        print(f"  [!] Snapshot metadata is corrupted (invalid JSON): {exc}")
    except Exception as exc:
        print(f"  [!] Unexpected error reading snapshot metadata: {exc}")

    return None


def extract_metadata(md_file: str) -> Dict[str, datetime]:
    """
    Extract the {path: datetime} dict (dates to the minute) from the hidden
    metadata block. Kept for existing callers: `--since` no longer decides
    anything from these dates — see `get_delta`.
    """
    manifest = read_manifest(md_file)
    return dict(manifest.files) if manifest else {}


def _warn(message: str) -> None:
    print(f"  [!] {message}", file=sys.stderr)


@dataclass
class Delta:
    """
    `modified` and `added` are paths of current files, `deleted` keys of
    the snapshot. `note` is a line for the delta's summary, when a reader
    must not take these lists at face value; it never holds an absolute
    path, since the document is shared.
    """
    modified: Set[str]
    added: Set[str]
    deleted: Set[str]
    note: Optional[str] = None


def get_delta(md_file: str, current_files: Set[str]) -> Tuple[Set[str], Set[str], Set[str]]:
    """(modified, added, deleted) of `compute_delta`."""
    delta = compute_delta(md_file, current_files)
    return delta.modified, delta.added, delta.deleted


def compute_delta(md_file: str, current_files: Set[str]) -> Delta:
    """
    Compare `current_files` with the snapshot `md_file`.

    A file present in the snapshot is modified:
    - if the snapshot has `hashes`: when its SHA-256 differs. No date is
      looked at, so a `touch` or a fresh checkout changes nothing;
    - otherwise (4.7 snapshot), from dates, when either is true:
      - its modification date is at or after the snapshot's
        `generated_at`, compared to the second. A file saved during that
        very second is included — in doubt, a file goes in the delta;
      - its modification date, to the minute, is not the one recorded for
        it, or that one is missing or unreadable.
      Neither is enough alone: dates recorded to the minute can't tell
      10:00:05 from 10:00:40, and `generated_at` misses a file replaced by
      an older one (restored backup, `cp -p`, extracted archive). Without
      a readable `generated_at`, every file is modified. Either way a
      warning goes to stderr.
    A file absent from the snapshot is added. A file of the snapshot is
    deleted if it is gone from the disk, not merely out of `current_files`.

    See `_locate_snapshot` for how the snapshot's paths are read.
    """
    manifest = read_manifest(md_file)

    # No metadata → treat everything as new (backwards compat with old snapshots)
    if manifest is None or not manifest.paths:
        return Delta(set(current_files), set(current_files), set())

    if manifest.hashes is None:
        if manifest.generated_at is None:
            _warn(
                f"--since: {md_file} has no content hashes (written by 4.7 or "
                "earlier) and no readable generated_at: every file it lists "
                "is treated as modified. Regenerate the snapshot to compare "
                "file contents."
            )
        else:
            _warn(
                f"--since: {md_file} has no content hashes (written by 4.7 or "
                "earlier). Changes were detected from modification dates: a "
                "file counts as modified if it was saved at or after the "
                f"snapshot's generated_at ({manifest.generated_at}), or if its "
                "date is not the one recorded in the snapshot. Regenerate the "
                "snapshot to compare file contents."
            )
    located = _locate_snapshot(md_file, manifest.paths, current_files)
    pairs = _pair_files(current_files, located)
    return Delta(
        modified={path for path, key in pairs.items() if _has_changed(path, key, manifest)},
        added=set(current_files) - set(pairs),
        deleted={key for path, key in located.files.items() if not os.path.isfile(path)},
        note=located.note,
    )


@dataclass
class _LocatedSnapshot:
    """
    Where a snapshot's files are: `files` maps the absolute path each one
    has under `root` to its key. Empty if no directory was retained.
    """
    root: str = ""
    files: Dict[str, str] = field(default_factory=dict)
    note: Optional[str] = None


def _locate_snapshot(
        md_file: str, snapshot: Set[str], current_files: Set[str]) -> _LocatedSnapshot:
    """
    Find the directory the snapshot's keys are relative to.

    All the keys are relative to one directory, the working directory of
    the run that wrote them (`generate_metadata_block`), but the snapshot
    doesn't record which one.

    - The current directory is retained as soon as one of the snapshot's
      files exists there. It is where `--since` is meant to be run from,
      and counting files would favour a copy of the project: one placed
      inside it, or the repository around a nested worktree.
    - Otherwise, the one with the most files is, among the common root of
      the current files and its parents. A tie is not decided.

    This is a guess, so it warns on stderr whenever it may be wrong: the
    directory is not the current one, another one holds more files, or
    none was retained. In the last two cases the lists may be wrong, and
    the delta says so itself (`note`), since an LLM reading it doesn't see
    stderr.
    """
    def locate(root: str, keys: Dict[str, str]) -> Tuple[Dict[str, str], int]:
        files = {_absolute(os.path.join(root, path)): key for path, key in keys.items()}
        return files, sum(map(os.path.isfile, files))

    total = len(snapshot)
    cwd = os.getcwd()
    cwd_files, cwd_count = locate(cwd, {key: key for key in snapshot})
    if cwd_count == total:
        return _LocatedSnapshot(cwd, cwd_files)

    best_root, best_files, best_count, tied = "", {}, 0, False
    keys = _without_common_climb(snapshot)
    for root in _roots_above(current_files):
        files, count = locate(root, keys)
        if count > best_count:
            best_root, best_files, best_count, tied = root, files, count, False
        elif count == best_count:
            tied = True

    exist = "exists" if cwd_count == 1 else "exist"
    if cwd_count and best_count > cwd_count:
        _warn(
            f"--since: the paths in {md_file} were read from the current "
            f"directory ({cwd}), where {cwd_count} of its {total} files {exist}, "
            f"but {best_root} holds {best_count}. If the snapshot was made there, "
            "the delta may be wrong, and a changed file may be missing: run "
            "--since from there."
        )
        return _LocatedSnapshot(cwd, cwd_files, note=(
            f"Only {cwd_count} of the {total} files listed in the snapshot {exist} "
            f"where this delta was made from; another directory holds {best_count}. "
            "If the snapshot was made there, the lists below may be wrong, and "
            "a changed file may be missing."
        ))
    if cwd_count:
        return _LocatedSnapshot(cwd, cwd_files)

    if best_count and not tied:
        _warn(
            f"--since: none of the files listed in {md_file} exists from the "
            f"current directory ({cwd}); {best_count} of {total} were found from "
            f"{best_root}, which was used instead. If the snapshot was not made "
            "there, moved or copied files may be missing from the delta."
        )
        return _LocatedSnapshot(best_root, best_files)

    _warn(
        f"--since: can't tell which directory the paths in {md_file} are "
        "relative to, so every file is treated as new. Run --since from the "
        "directory the snapshot was made from."
    )
    return _LocatedSnapshot(note=(
        "The files listed in the snapshot could not be located: every file "
        "counts as added, changed or not, and deleted files are not listed."
    ))


def _roots_above(files: Set[str]) -> Iterator[str]:
    """The common root of the files and its parents, as given and with
    links resolved, each directory once."""
    if not files:
        return
    try:
        common_root = os.path.commonpath(list(files))
    except ValueError:  # files on several drives (Windows)
        return
    if not os.path.isdir(common_root):  # a single file
        common_root = os.path.dirname(common_root)
    seen = set()
    for start in (common_root, os.path.realpath(common_root)):
        for root in (start, *map(str, Path(start).parents)):
            real = _absolute(os.path.realpath(root))
            if real not in seen:
                seen.add(real)
                yield root


def _pair_files(current_files: Set[str], located: _LocatedSnapshot) -> Dict[str, str]:
    """
    Pair each current file with its key in the snapshot: {path: key}.
    An unpaired file is new.

    Only exact paths count. Never compare path endings: a new
    `staging/settings.py` would be paired with a known `settings.py`, and
    left out of the delta if it is a copy of it.

    Links are resolved on the way into the snapshot's tree only, e.g.
    through a symlink to the project (`_path_in_snapshot`).
    """
    if not located.files:
        return {}
    in_snapshot = _path_in_snapshot(located)
    pairs = {}
    for path in current_files:
        key = located.files.get(_absolute(path)) or located.files.get(in_snapshot(path))
        if key is not None:
            pairs[path] = key
    return pairs


def _path_in_snapshot(located: _LocatedSnapshot) -> Callable[[str], str]:
    """
    Return a function giving the path a file has in the snapshot's tree,
    when it may have been reached through a link leading there.

    It takes the topmost parent directory whose real path is in the tree,
    and appends the rest as it is. Links in that rest are not resolved:
    within the tree, a link is a path of its own. Resolving it would pair
    a new link with the known file it leads to, and leave it out of the
    delta.

    The tree is the snapshot's directory, plus the one holding the files
    outside of it (keys in `../`), if any.
    """
    root = Path(_absolute(located.root))
    beyond = [os.path.dirname(path) for path in located.files
              if not Path(path).is_relative_to(root)]
    trees = [root] + ([Path(os.path.commonpath(beyond))] if beyond else [])

    @lru_cache(maxsize=None)
    def real(directory: Path) -> Path:
        return Path(_absolute(os.path.realpath(directory)))

    def in_snapshot(path: str) -> str:
        absolute = Path(_absolute(path))
        for parent in reversed(absolute.parents):
            for tree in trees:
                if real(parent).is_relative_to(real(tree)):
                    inside = real(parent).relative_to(real(tree))
                    return str(tree / inside / absolute.relative_to(parent))
        return str(absolute)

    return in_snapshot


def _without_common_climb(snapshot: Set[str]) -> Dict[str, str]:
    """
    {path: key}, where path is the key without its leading `../`s if every
    key has the same number of them, and the key itself otherwise.

    A snapshot made from a directory that doesn't hold the files (absolute
    paths in a config, for instance) only has keys like `../../proj/a.py`.
    That directory is not above the files, so it can't be found; but the
    one the keys climb to is, and `proj/a.py` is relative to it.
    """
    climbs = {key.split('/').count('..') for key in snapshot}  # always leading
    climb = climbs.pop() if len(climbs) == 1 else 0
    return {'/'.join(key.split('/')[climb:]): key for key in snapshot}


def _absolute(path: str) -> str:
    """Absolute path in a form that can be compared: on Windows, the same
    file may come with another case or other separators."""
    return os.path.normcase(os.path.abspath(path))


def _has_changed(abs_path: str, snapshot_key: str, manifest: SnapshotManifest) -> bool:
    """See `get_delta` for the rule. An unreadable file counts as changed."""
    try:
        if manifest.hashes is not None:
            return file_sha256(abs_path) != manifest.hashes.get(snapshot_key)
        if manifest.generated_at is None:
            return True
        mtime = datetime.fromtimestamp(os.path.getmtime(abs_path))
        # generated_at is truncated to the second: `>=` keeps every file
        # saved during that second, including on filesystems whose dates
        # are themselves truncated to the second.
        if mtime >= manifest.generated_at:
            return True
        # Older than the snapshot, but is it the file it recorded? A date
        # missing from `files` (None) never compares equal.
        return mtime.replace(second=0, microsecond=0) != manifest.files.get(snapshot_key)
    except OSError:
        return True


def filter_changed_files(md_file: str, all_files: Set[str]) -> Tuple[Set[str], Set[str]]:
    modified, added, deleted = get_delta(md_file, all_files)
    return modified | added, deleted


def format_delta_summary(
        modified: Set[str], added: Set[str], deleted: Set[str],
        note: Optional[str] = None) -> str:
    lines = []

    def _fmt(files: Set[str], label: str, icon: str) -> None:
        if not files:
            return
        count = len(files)
        names = sorted(Path(p).name for p in files)
        disp = ', '.join(names[:5]) + (f", ... (+{count - 5})" if count > 5 else "")
        lines.append(f"> {icon} {label} ({count}): {disp}")

    _fmt(modified, "Modified", "✏️ ")
    _fmt(added, "Added", "➕")
    _fmt(deleted, "Deleted", "❌")

    if note:
        # Never next to "No changes": the note says the lists are uncertain
        lines = [f"> ⚠️ {note}", *([">", *lines] if lines else [])]
    elif not lines:
        lines.append("> ✅ No changes detected since last snapshot")
    return '\n'.join(lines)