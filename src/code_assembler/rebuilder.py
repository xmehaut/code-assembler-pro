"""
Rebuilder module for Code Assembler Pro.

This module reconstructs a project's directory structure and file contents
from a generated Markdown snapshot, using the embedded JSON metadata.
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .file_io import encode_source, has_lost_invalid_bytes, is_guess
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
        self.md_path = Path(md_path)
        self.output_dir = Path(output_dir)
        self.dry_run = dry_run
        self.metadata: Dict = {}
        self.md_content: str = ""

    def _extract_metadata(self) -> bool:
        """
        Extract the hidden JSON metadata from the Markdown file.

        Takes the LAST regex match in the document, not the first.
        `core.py`'s assemble() always appends `metadata_block` after all
        file content (`frontmatter + header + full_content +
        metadata_block`), so the real block is structurally guaranteed
        to be the last one — but it is not guaranteed to be the *only*
        one. Any documentation file describing this very feature in
        prose (a CHANGELOG entry, a README section) that writes out
        `<!-- CODE_ASSEMBLER_METADATA ... -->` as a literal example is
        enough to satisfy this pattern earlier in the file. Searching
        for the first match instead of the last picks up that decoy,
        captures whatever non-JSON text sits between it and the next
        unrelated `-->` anywhere later in the document, fails to parse,
        and reports "no metadata found" even though a perfectly valid
        block exists at the real end of the file. Reproduced by running
        code-assembler on its own source tree, where CHANGELOG.md
        documents this exact mechanism.
        """
        if not self.md_path.exists():
            return False

        self.md_content = self.md_path.read_text(encoding='utf-8')
        pattern = re.compile(r'<!-- CODE_ASSEMBLER_METADATA\s+(.*?)\s+-->', re.DOTALL)
        matches = list(pattern.finditer(self.md_content))

        if not matches:
            return False

        try:
            self.metadata = json.loads(matches[-1].group(1))
            return True
        except json.JSONDecodeError:
            return False

    def _find_real_file_headers(self) -> List[Tuple[str, int, int]]:
        """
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

    def _format_warnings(
            self, rel_path: str, content: str, data: bytes, file_format: Dict[str, Any]) -> List[str]:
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
        if (is_guess(content, file_format)
                and self.metadata.get("hashes", {}).get(rel_path) != bytes_sha256(data)):
            # Unmodified, the bytes are right even if the guess is wrong;
            # but a character added since was encoded with it. Same thing
            # if the encoding declared by the file was changed.
            warnings.append(
                f"Warning: {rel_path} is not the original file any more, and was written in "
                f"{file_format['encoding']}, which it doesn't declare: check its accented "
                "characters.")
        return warnings

    def rebuild(self) -> Tuple[int, List[str]]:
        """
        Execute the reconstruction process.

        Returns:
            Tuple[int, List[str]]: (number of files created, list of errors)
        """
        if not self._extract_metadata():
            return 0, ["No valid metadata found in the Markdown file. Rebuild impossible."]

        files_to_rebuild = self.metadata.get("files", {})
        # Absent from a 4.7 snapshot, which didn't record formats: its files
        # are written as 4.7 did, with the system's line endings.
        formats = self.metadata.get("formats")
        created_count = 0
        errors = []

        if not self.dry_run:
            self.output_dir.mkdir(parents=True, exist_ok=True)

        for rel_path in files_to_rebuild:
            content = self._extract_file_content(rel_path)

            if content is None:
                errors.append(f"Content not found for: {rel_path}")
                continue

            # Security: Prevent path traversal
            if ".." in rel_path or rel_path.startswith("/") or rel_path.startswith("\\"):
                errors.append(f"Security skip (invalid path): {rel_path}")
                continue

            target_path = self.output_dir / rel_path

            if self.dry_run:
                print(f"[DRY-RUN] Would create: {target_path}")
                created_count += 1
                continue

            try:
                file_format = (formats or {}).get(rel_path, {})
                if formats is None:
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    target_path.write_text(content, encoding='utf-8')
                else:
                    # Before creating anything: this is what may fail
                    data = encode_source(content, file_format)
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    target_path.write_bytes(data)
                    errors.extend(self._format_warnings(rel_path, content, data, file_format))

                # Check for truncation warning — anchored suffix match,
                # see _TRUNCATION_SUFFIX_RE for why a bare substring
                # search is unsafe.
                if _TRUNCATION_SUFFIX_RE.search(content):
                    errors.append(f"Warning: {rel_path} was truncated in the source MD.")

                created_count += 1
            except UnicodeEncodeError as e:
                errors.append(
                    f"Failed to write {rel_path}: {e.object[e.start]!r} doesn't exist in "
                    f"the file's encoding, {file_format.get('encoding', 'utf-8')}")
            except Exception as e:
                errors.append(f"Failed to write {rel_path}: {str(e)}")

        return created_count, errors