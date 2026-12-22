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


def normalize_key(path: str) -> str:
    """Normalize a path to lowercase forward-slash form."""
    return str(Path(path)).replace('\\', '/').lower().strip('/')


def get_delta(md_file: str, current_files: Set[str]) -> Tuple[Set[str], Set[str], Set[str]]:
    """
    Compare `current_files` with the snapshot `md_file`; returns
    (modified, added, deleted).

    A file present in the snapshot is modified:
    - if the snapshot has `hashes`: when its SHA-256 differs. No date is
      looked at, so a `touch` or a fresh checkout changes nothing;
    - otherwise (4.7 snapshot): when its modification date is at or after
      the snapshot's `generated_at`, compared to the second. A file saved
      during that very second is included — in doubt, a file goes in the
      delta. Per-file dates were recorded to the minute and cannot tell
      10:00:05 from 10:00:40, so they are not used. Without a readable
      `generated_at`, every file is modified. Either way a warning goes to
      stderr.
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
                "earlier). Changes were detected from modification dates, "
                f"compared with its generated_at ({manifest.generated_at}); a "
                "file saved during that second counts as modified. Regenerate "
                "the snapshot to compare file contents."
            )
    snapshot = manifest.paths

    modified: Set[str] = set()
    added: Set[str] = set()
    deleted: Set[str] = set()
    matched_keys: Set[str] = set()

    if current_files:
        try:
            common_root = os.path.commonpath(list(current_files))
            if os.path.isfile(common_root):
                common_root = os.path.dirname(common_root)
        except ValueError:
            common_root = os.getcwd()
    else:
        common_root = os.getcwd()

    for abs_path in current_files:
        try:
            rel_path = os.path.relpath(abs_path, common_root).replace('\\', '/')
            if rel_path.startswith('./'):
                rel_path = rel_path[2:]
        except ValueError:
            rel_path = normalize_key(abs_path)

        match_key = None

        if rel_path in snapshot:
            match_key = rel_path
        else:
            for snap_key in snapshot:
                if rel_path.endswith(snap_key) or snap_key.endswith(rel_path):
                    if Path(rel_path).name == Path(snap_key).name:
                        match_key = snap_key
                        break

        if match_key:
            matched_keys.add(match_key)
            if _has_changed(abs_path, match_key, manifest):
                modified.add(abs_path)
        else:
            added.add(abs_path)

    for snap_key in snapshot:
        if snap_key not in matched_keys:
            deleted.add(snap_key)

    return modified, added, deleted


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
        return mtime >= manifest.generated_at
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