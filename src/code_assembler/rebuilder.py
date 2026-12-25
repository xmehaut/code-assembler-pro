"""
Rebuilder module for Code Assembler Pro.

This module reconstructs a project's directory structure and file contents
from a generated Markdown snapshot, using the embedded JSON metadata.
"""

import os
import re
from itertools import chain
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .file_io import encode_source, has_lost_invalid_bytes, is_archive, is_guess
from .paths import reason_to_refuse, without_common_climb
from .snapshot import (
    FoundContent, SnapshotReader, UnusedBlock, find_metadata, frontmatter_int, has_guard,
    made_by, metadata_check, text_after_metadata)
from .utils import bytes_sha256

# Matches only the exact, static last line core.py appends when it
# genuinely truncates a file (see process_file()'s "# ... [TRUNCATED] ..."
# block), anchored to the end of the extracted content. A bare substring
# check on "[TRUNCATED]" instead — matching anywhere in the content — is a
# false-positive magnet: this very codebase's own files legitimately
# contain that string (core.py defines it, rebuilder.py checks for it,
# the test suite asserts on it) without being truncated at all. Anchoring
# on the real marker's distinctive final line, as a true suffix, only
# matches genuine truncation.
_TRUNCATION_SUFFIX_RE = re.compile(r'# Only the first \d+ lines are shown for context\.\s*\Z')


class CodebaseRebuilder:
    """Handles the reconstruction of files from a Markdown codebase."""

    def __init__(self, md_path: str, output_dir: str, dry_run: bool = False):
        if is_archive(md_path):
            raise ValueError(f"{md_path} is an archive made by --zip: unzip it")
        self.md_path = Path(md_path)
        self.output_dir = Path(output_dir)
        self.dry_run = dry_run
        self.metadata: Dict = {}
        self.md_content: str = ""
        self._metadata_start = 0
        # Files written with another content than the one assembled, according
        # to their hash. Not an error: it is what an edit does. But if the
        # user didn't edit one of them, something went wrong.
        self.differing: List[str] = []
        # Files written that are not in the metadata: added since the assembly
        self.new: List[str] = []
        # Number of files of the snapshot that were not written, None if the
        # snapshot could not be read
        self.missing: Optional[int] = None
        # Files added since the assembly that were not written
        self.new_not_written = 0
        # Files of the snapshot not written because it only holds a part of them
        self.partial: List[str] = []
        # Files found intact, in fewer blocks than at the assembly: one may
        # be gone, and the one that is left an example of it
        self.fewer: List[str] = []
        # Code blocks that are in no file, and were not there at the assembly:
        # a file added with another heading than the one expected, maybe
        self.unused: List[UnusedBlock] = []
        # Files whose block is not in the snapshot any more, but before or after
        # it: an LLM moved them there, or shows what it removed
        self.outside: List[str] = []
        # The metadata block is not the one that was written at the assembly
        self.altered = False
        self._written: Dict[Tuple[int, int], str] = {}

    def _extract_metadata(self) -> bool:
        """
        Extract the hidden JSON metadata from the Markdown file.

        A file of the snapshot may quote the marker of this block (a
        CHANGELOG, this tool's own docs): see `find_metadata`, shared with
        `--since`, for how the real one is told from a mention.
        """
        if not self.md_path.exists():
            return False

        self.md_content = self.md_path.read_text(encoding='utf-8')
        found = find_metadata(self.md_content)
        if found is None:
            return False
        self._metadata_start, self.metadata = found
        # 4.7 wrote none of these. An LLM may have taken one out: without
        # `formats`, the snapshot would be read as if 4.7 had made it.
        if ("check" in self.metadata or "formats" in self.metadata
                or has_guard(self.md_content, self._metadata_start)
                or made_by(self.md_content) >= (4, 8)):
            self.altered = self.metadata.get("check") != metadata_check(self.metadata)
            for key in ("formats", "hashes"):
                if not isinstance(self.metadata.get(key), dict):
                    self.metadata[key] = {}
        return True

    def _read_contents(self) -> Tuple[Dict[str, FoundContent], Dict[str, FoundContent]]:
        """The content of every file listed in the metadata, then of those
        added since."""
        paths = list(self.metadata["files"])
        formats = self.metadata.get("formats")
        hashes = self.metadata.get("hashes")
        if formats is None:
            # Made by 4.7 or earlier: the fence around a file is always
            # three backticks, and can't be told from those in its content.
            # Nor can a file added since be told from an example.
            contents = {}
            for path in paths:
                text = self._extract_file_content(path)
                contents[path] = FoundContent(text, "Content not found" if text is None else None)
            return contents, {}

        def is_original(path: str, content: str) -> bool:
            try:
                return bytes_sha256(encode_source(content, formats.get(path, {}))) == hashes[path]
            except Exception:  # invalid format or character: reported when writing
                return False

        reader = SnapshotReader(
            self.md_content[:self._metadata_start], is_original,
            text_after_metadata(self.md_content, self._metadata_start))
        quoted, copies, blocks = map(self.metadata.get, ("quoted", "copies", "blocks"))
        contents = reader.read(paths, quoted if isinstance(quoted, list) else [],
                               copies if isinstance(copies, dict) else {},
                               blocks.split() if isinstance(blocks, str) else [])
        self.unused = reader.unused
        return contents, reader.new

    def _find_real_file_headers(self) -> List[Tuple[str, int, int]]:
        """
        For snapshots made by 4.7 or earlier; see snapshot.py for the others.

        Scan the whole document once for genuine file-header blocks:
        a '#+ `path`' line immediately followed (at most one blank line
        between) by an opening code fence.

        That tight anchoring — no free-form text allowed between the
        header and the fence — is what filters out prose headings that
        merely *wrap* an identifier in backticks (e.g. "#### `@Contract.
        validate` and `self` in tests"), since those are followed by
        ordinary paragraph text, not directly by a fence. It deliberately
        does NOT require `path` to be a key in the embedded metadata: some
        real header blocks are directory-level README context sections
        (e.g. "#### `behavioral/`" → "##### README context") rather than
        individual files, and excluding them would make this scan skip
        over a real document boundary, silently swallowing the README
        section into whatever file happens to precede it.

        Returns a list of (path, header_start, content_start) ordered by
        position in the document. Used both to locate a specific file's
        content and to bound where each block ends (the next entry's start
        is the bound for the previous one).
        """
        header_re = re.compile(
            r'#+ `([^`]+)`[ \t]*\r?\n(?:[ \t]*\r?\n)?```[a-z0-9]*\r?\n',
            re.IGNORECASE
        )
        return [
            (m.group(1).strip().replace('\\', '/'), m.start(), m.end())
            for m in header_re.finditer(self.md_content)
        ]

    def _find_boundary_positions(self) -> List[int]:
        """
        Every position in the document that must bound a file's content
        window: real file headers (path + immediate fence) AND
        directory-level "README context" headings injected by
        `readme_context.md.j2`.

        The latter are not files — they carry no path in backticks, no
        fence immediately follows them, and they are never a key in the
        embedded metadata — so `_find_real_file_headers` never returns
        them. But they are still a real document boundary: if a
        preceding file's search window is bounded only by the *next real
        file header*, it silently extends across an intervening README
        section. When that section's own prose contains a nested ```
        example, the example's closing fence becomes the new "last bare
        fence" inside the preceding file's window, and
        `_extract_file_content` swallows the README section (and
        everything up to that nested close) into the preceding file.
        Regression: CHANGELOG.md [4.5.2] known limitation, ~7 files on a
        real monorepo snapshot; root-caused and fixed here.
        """
        positions = [start for _, start, _ in self._find_real_file_headers()]
        readme_heading_re = re.compile(
            r'^#+[ \t]+README context[ \t]*\r?$',
            re.MULTILINE | re.IGNORECASE
        )
        positions.extend(m.start() for m in readme_heading_re.finditer(self.md_content))
        return sorted(positions)

    def _extract_file_content(self, rel_path: str) -> Optional[str]:
        """
        Find and extract the content of a specific file from the Markdown.
        Robust against path separators, blank lines, duplicate filenames at
        different paths, nested ``` fences inside the file's own content
        (a markdown file documenting code blocks, a README showing
        examples, etc.), and an intervening directory-level "README
        context" section between this file and the next real file header
        — see `_find_real_file_headers` and `_find_boundary_positions` for
        why a single validated scan is used instead of a per-call regex
        search.
        """
        target_normalized = rel_path.replace('\\', '/').strip()
        headers = self._find_real_file_headers()

        match_index = next(
            (i for i, (path, _, _) in enumerate(headers) if path == target_normalized),
            None
        )
        if match_index is None:
            return None

        _, _, content_start = headers[match_index]

        # Bound by the next boundary of ANY kind — a real file header or
        # a "README context" heading — not just the next real file
        # header, so an intervening README section can never leak past
        # its own start into this file's window.
        boundaries = self._find_boundary_positions()
        content_end_bound = next(
            (pos for pos in boundaries if pos > content_start),
            len(self.md_content)
        )
        search_zone = self.md_content[content_start:content_end_bound]

        # True closing fence = the LAST bare ``` line in the window, since
        # earlier ones may be nested fences belonging to the file's own
        # content rather than the block's real terminator.
        closing_candidates = list(re.finditer(r'\r?\n```[ \t]*(?:\r?\n|$)', search_zone))
        if not closing_candidates:
            return None

        last_closing = closing_candidates[-1]
        return search_zone[:last_closing.start()]

    @staticmethod
    def _format_warnings(
            rel_path: str, content: str, file_format: Dict[str, Any], intact: bool) -> List[str]:
        """What may be wrong in a file written with `file_format`."""
        warnings = []
        if file_format.get("eol") == "mixed":
            warnings.append(
                f"Warning: {rel_path} had mixed line endings, now "
                f"{file_format.get('main_eol', 'lf').upper()} throughout.")
        if has_lost_invalid_bytes(content, file_format):
            warnings.append(
                f"Warning: {rel_path} had invalid UTF-8 bytes, shown as \ufffd. Some were added "
                "or removed since, so it was written as it is, without the original bytes.")
        if not intact and is_guess(content, file_format):
            # Unmodified, the bytes are right even if the guess is wrong;
            # but a character added since was encoded with it. Same thing
            # if the encoding declared by the file was changed.
            warnings.append(
                f"Warning: {rel_path} is not the original file any more, and was written in "
                f"{file_format['encoding']}, which it doesn't declare: check its accented "
                "characters.")
        return warnings

    @staticmethod
    def _describe(block: UnusedBlock) -> str:
        """Nothing is guessed: whether it is a file, and its path, is for the user to tell."""
        if block.path is not None:
            return (f"Line {block.line}: another block for {block.path}, not used. "
                    "The snapshot already has one.")
        title = block.title if len(block.title) <= 80 else block.title[:80] + "..."
        what = ("no code block is recognized after this heading" if block.is_heading
                else "a code block that is in no file, not used")
        return (f"Line {block.line}: {what}: {title!r}. For a new file, the heading must be "
                "exactly ### `path/to/file`, then the block, in a ``` fence.")

    def _reason_not_to_write(self, path: str) -> Optional[str]:
        """See `reason_to_refuse`. The system has the last word: a link in the
        output directory may lead out of it."""
        reason = reason_to_refuse(path)
        if reason is None:
            target = (self.output_dir / path).resolve()
            if not target.is_relative_to(self.output_dir.resolve()):
                reason = "it leads out of the output directory"
        return reason

    def _write(self, rel_path: str, target: Path, data: bytes) -> None:
        """
        Two files of the snapshot can be a single one here: their names differ
        by case only and this system ignores it, or there is a link in the
        output directory. The second must not replace the first.
        """
        if target.exists():
            stat = target.stat()
            other = self._written.get((stat.st_dev, stat.st_ino))
            # 0 for every file on some network drives (Windows)
            if other and stat.st_ino != 0 and target.read_bytes() != data:
                raise FileExistsError(f"it is the same file as {other} here, with another content")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        stat = target.stat()
        self._written[stat.st_dev, stat.st_ino] = rel_path

    def rebuild(self) -> Tuple[int, List[str]]:
        """
        Execute the reconstruction process.

        Returns:
            Tuple[int, List[str]]: (number of files created, list of errors)
        """
        self.missing = None
        self.new_not_written = 0
        self.partial = []
        self.fewer = []
        self.unused = []
        self.outside = []
        self.altered = False
        if not self._extract_metadata():
            return 0, ["No valid metadata found in the Markdown file. Rebuild impossible."]

        contents, added = self._read_contents()
        # Absent from a 4.7 snapshot, which didn't record formats: its files
        # are written as 4.7 did, with the system's line endings.
        formats = self.metadata.get("formats")
        # A snapshot made by 4.7 or earlier may come from anywhere: its paths
        # are taken as they are.
        targets = without_common_climb(contents, added) if formats is not None else {}
        created_count = 0
        errors = []
        # Writing one of these over its file would destroy code. A 4.8
        # snapshot doesn't say which they are.
        partial = self.metadata.get("partial")
        partial = partial if isinstance(partial, dict) else {}
        self.differing = []
        self.new = []
        self._written = {}

        if not self.dry_run:
            self.output_dir.mkdir(parents=True, exist_ok=True)

        # The files added come last, so that they never replace another one
        for rel_path, found in chain(contents.items(), added.items()):
            is_new = rel_path in added
            content = found.text
            if content is None:
                errors.append(f"{found.problem} for: {rel_path}"
                              if found.problem == "Content not found"
                              else f"Not written: {rel_path}. {found.problem}.")
                continue

            if rel_path in partial and not is_new:
                self.partial.append(rel_path)
                continue

            target = targets.get(rel_path, rel_path)
            target_path = self.output_dir / target

            try:
                # Security: Prevent path traversal
                reason = self._reason_not_to_write(target)
                if reason:
                    errors.append(f"Security skip (invalid path): {rel_path}: {reason}.")
                    continue

                file_format = (formats or {}).get(rel_path, {})
                if is_new and target_path.exists() and (
                        target_path.is_dir() or target_path.read_bytes() != content.encode("utf-8")):
                    errors.append(
                        f"Not written: {rel_path}. It is not in the original snapshot, and the "
                        "output directory already has a file of this name.")
                    continue

                if found.outside is not None:
                    self.outside.append(rel_path)
                    errors.append(
                        f"Warning: {rel_path}: the snapshot has no block for it any more. This one is on "
                        f"line {found.outside}, outside the snapshot. Delete the file if it was removed "
                        "on purpose.")

                if self.dry_run:
                    if found.fewer:
                        self.fewer.append(rel_path)
                        errors.append(f"Warning: {rel_path}: {found.problem}.")
                    print(f"[DRY-RUN] Would create: {target_path}")
                    created_count += 1
                    if is_new:
                        self.new.append(rel_path)
                    continue

                if formats is None:
                    self._write(
                        rel_path, target_path, content.replace("\n", os.linesep).encode("utf-8"))
                else:
                    # Before creating anything: this is what may fail
                    data = encode_source(content, file_format)
                    self._write(rel_path, target_path, data)
                    errors.extend(
                        self._format_warnings(rel_path, content, file_format, found.intact))
                    if found.fewer:
                        self.fewer.append(rel_path)
                    if found.problem:
                        errors.append(f"Warning: {rel_path}: {found.problem}.")
                    if is_new:
                        self.new.append(rel_path)
                    elif not found.intact:
                        self.differing.append(rel_path)

                # Check for truncation warning — anchored suffix match,
                # see _TRUNCATION_SUFFIX_RE for why a bare substring
                # search is unsafe.
                if not found.intact and _TRUNCATION_SUFFIX_RE.search(content):
                    errors.append(f"Warning: {rel_path} was truncated in the source MD.")

                created_count += 1
            except UnicodeEncodeError as e:
                errors.append(
                    f"Failed to write {rel_path}: {e.object[e.start]!r} doesn't exist in "
                    f"the file's encoding, {file_format.get('encoding', 'utf-8')}")
            except Exception as e:
                errors.append(f"Failed to write {rel_path}: {str(e)}")

        for is_map, holds in ((True, "their map (--compress)"), (False, "their first lines")):
            names = [path for path in self.partial if (partial[path] == "map") == is_map]
            if names:
                more = f" and {len(names) - 10} more" if len(names) > 10 else ""
                errors.append(
                    f"{len(names)} file(s) not written, the snapshot holds only {holds}: "
                    f"{', '.join(names[:10])}{more}")

        for block in self.unused:
            errors.append(self._describe(block))

        # A file missing from the metadata can't be named, but it can be missed
        announced = frontmatter_int(self.md_content, "files") or 0
        expected = len(contents) + len(added)
        if announced > expected:
            errors.append(
                f"The snapshot says that it holds {announced} file(s), but its metadata lists "
                f"only {len(contents)}" + (f", and {len(added)} new" if added else "")
                # 4.7 also counted a file twice if two of the paths led to it
                + (": some are missing." if formats is not None else
                   ": some are missing, or were assembled twice."))
        # Only the files of the snapshot: those added are counted apart
        self.new_not_written = len(added) - len(self.new)
        # An LLM may have counted the files it added in "files:", or not
        self.missing = (max(announced - len(added), len(contents))
                        - (created_count - len(self.new)) - len(self.partial))
        if self.altered:
            errors.append(
                "The metadata block at the end of the snapshot was changed since the assembly. "
                "If files were removed from its list, they can't be named here: compare with the "
                "original snapshot.")
        return created_count, errors
