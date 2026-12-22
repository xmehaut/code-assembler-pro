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
from pathlib import Path
from typing import Dict, Optional, Set, Tuple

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


def get_delta(md_file: str, current_files: Set[str]) -> Tuple[Set[str], Set[str], Set[str]]:
    """
    Compare `current_files` with the snapshot `md_file`; returns
    (modified, added, deleted).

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
    A file absent from the snapshot is added.
    """
    manifest = read_manifest(md_file)

    # No metadata → treat everything as new (backwards compat with old snapshots)
    if manifest is None or not manifest.paths:
        return set(current_files), set(current_files), set()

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
    matches = _match_files(current_files, manifest.paths)
    modified = {path for path, key in matches.items()
                if _has_changed(path, key, manifest)}
    added = set(current_files) - set(matches)
    deleted = manifest.paths - set(matches.values())
    return modified, added, deleted


def _match_files(current_files: Set[str], snapshot: Set[str]) -> Dict[str, str]:
    """
    Pair each current file with its key in the snapshot: {path: key}.
    An unpaired file is new.

    All the keys of a snapshot are relative to one directory, the working
    directory of the run that wrote it (`generate_metadata_block`). It is
    not recorded, so it is searched for: the current directory, the common
    root of the files, and that root's parents are tried, and the one under
    which the most keys exist on disk is kept. The current directory wins a
    tie. Any other tie is left undecided, and no file is paired: a file
    reported as new for no reason is better than a new one left out.

    From there, only exact paths count. Never compare path endings: a new
    `staging/settings.py` would be paired with a known `settings.py`, and
    left out of the delta if it is a copy of it.
    """
    if not current_files:
        return {}

    def locate(root: str, keys: Dict[str, str]) -> Tuple[int, Dict[str, str]]:
        """Where the files would be under `root`, and how many are there."""
        located = {_absolute(os.path.join(root, path)): key for path, key in keys.items()}
        return sum(map(os.path.isfile, located)), located

    best_count, from_cwd = locate(os.getcwd(), {key: key for key in snapshot})
    best, tied = from_cwd, False
    try:
        common_root = os.path.commonpath(list(current_files))
    except ValueError:  # files on several drives (Windows)
        common_root = None
    if common_root is not None:
        if not os.path.isdir(common_root):  # a single file
            common_root = os.path.dirname(common_root)
        keys = _without_common_climb(snapshot)
        for root in (common_root, *map(str, Path(common_root).parents)):
            count, located = locate(root, keys)
            if count > best_count:
                best_count, best, tied = count, located, False
            elif count == best_count and best is not from_cwd:
                tied = True

    if tied or not best_count:
        return {}
    return {path: best[_absolute(path)]
            for path in current_files if _absolute(path) in best}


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


def format_delta_summary(modified: Set[str], added: Set[str], deleted: Set[str]) -> str:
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

    if not lines:
        lines.append("> ✅ No changes detected since last snapshot")
    return '\n'.join(lines)