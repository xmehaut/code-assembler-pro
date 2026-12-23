"""
Structure of a snapshot: how files are delimited in it, and how to read them
back without taking the content of one for the structure of the document.

Any text can be in a file: a guide quoting the header of another file and its
code, documentation of this tool quoting its own markers, a whole snapshot.
Three things tell the structure from the content:

- the fence around a file is longer than any fence in it (`fence_for`), so
  nothing in the content can close it;
- the document is read in order, and what is inside a block is never looked at
  as a header;
- the hash of each file is in the metadata, and has the last word.
"""

import json
import re
from bisect import bisect_left, bisect_right, insort
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from itertools import accumulate, chain, islice
from typing import Any, Callable, Container, Dict, Iterable, List, Optional, Set, Tuple

from .constants import REBUILD_VERSION

_METADATA_MARKER = "<!-- CODE_ASSEMBLER_METADATA"

# Line written just before the metadata block, for the versions that would damage
# a snapshot made by this one: 4.7.1 doesn't see the end of a file before one with
# a longer fence, and writes both together. They look for the marker, then for the
# next "-->" that follows a space or a line break. This line has none, so what they
# read is not JSON, and they refuse the snapshot. Before the block and not after:
# the last marker is still the one of the block, for whoever looks for it.
GUARD = (f"{_METADATA_MARKER} below: only code-assembler {REBUILD_VERSION} or later can rebuild "
         "this snapshot-->")
_GUARD_RE = re.compile(re.escape(_METADATA_MARKER) + r" below:[^\n]*-->\s*")
_SPACE_RE = re.compile(r"\s*")

_FENCE_IN_CONTENT_RE = re.compile(r"^[ \t]*(`{3,})", re.MULTILINE)

# "### `path`", at most one blank line, then an opening fence. Nothing else may
# come in between: a heading that merely quotes an identifier is not a header.
_HEADER_RE = re.compile(r"^#+ `([^`\n]+)`[ \t]*\n(?:[ \t]*\n)?(`{3,})[^`\n]*\n", re.MULTILINE)

_README_CONTEXT_RE = re.compile(r"^#+[ \t]+README context[ \t]*$", re.MULTILINE | re.IGNORECASE)
_DIRECTORY_RE = re.compile(r"#+ `[^`\n]+/`[ \t]*$", re.MULTILINE)
_RULE_RE = re.compile(r"^---[ \t]*$", re.MULTILINE)
_FRONTMATTER_RE = re.compile(r"\s*---\n.*?\n---$", re.DOTALL | re.MULTILINE)


def fence_for(content: str) -> str:
    """
    Fence to put around `content`: longer than any run of backticks starting
    one of its lines, as Markdown requires, and three at least.
    """
    longest = max((len(run) for run in _FENCE_IN_CONTENT_RE.findall(content)), default=0)
    return "`" * max(3, longest + 1)


def frontmatter_int(text: str, field: str) -> Optional[int]:
    """
    A number of the frontmatter ("files: 12"), or None. A regex is enough for
    a block this tool wrote itself, and PyYAML is not a dependency.
    """
    frontmatter = _FRONTMATTER_RE.match(text)
    match = frontmatter and re.search(
        rf"^{re.escape(field)}: (\d+)$", frontmatter.group(), re.MULTILINE)
    return int(match.group(1)) if match else None


def has_metadata_marker(text: str) -> bool:
    return _METADATA_MARKER in text


def find_metadata(text: str) -> Optional[Tuple[int, Dict[str, Any]]]:
    """
    Content of the metadata block of a snapshot, and the position where the
    document ends: the one of the block, or of the line before it (`GUARD`).
    None if there is no such block.

    It is the last one, but not always the last marker: an LLM may mention it
    after the document it gives back. So markers are tried from the end, until
    one is followed by JSON with a `files` object. The JSON is read from the
    marker on. Looking for the closing `-->` instead would make a mention of
    the marker, in a file that documents it, run until the end of the real
    block, and swallow it.
    """
    decoder = json.JSONDecoder()
    end = len(text)
    while (start := text.rfind(_METADATA_MARKER, 0, end)) != -1:
        end = start
        body = _SPACE_RE.match(text, start + len(_METADATA_MARKER)).end()
        try:
            data, _ = decoder.raw_decode(text, body)
        except (ValueError, RecursionError):
            continue
        if isinstance(data, dict) and isinstance(data.get("files"), dict):
            guard = text.rfind(_METADATA_MARKER, 0, start)
            if guard != -1 and _GUARD_RE.fullmatch(text, guard, start):
                start = guard
            return start, data
    return None


@dataclass(frozen=True)
class _Header:
    path: str
    start: int
    content_start: int
    fence: int  # number of backticks


@dataclass(frozen=True)
class FoundContent:
    """
    Content of a file in a snapshot. `text` is None if it can't be told, and
    `problem` says why; otherwise `problem` is a warning, if any. `intact`
    means that it is the original content, according to its hash.
    """
    text: Optional[str]
    problem: Optional[str] = None
    intact: bool = False


@lru_cache(maxsize=None)
def _closing_re(fence: int) -> "re.Pattern[str]":
    return re.compile(rf"^`{{{fence}}}[ \t]*$", re.MULTILINE)


class SnapshotReader:
    """
    Finds the content of the files of a snapshot. `is_original(path, content)`
    tells whether a content is the one that was assembled.

    An unmodified file is always found, by its hash. For the others, there is
    only the structure, and an LLM may have altered it: left a file out, added
    a code block, shortened a fence. A content is then given only if a single
    header can be the file's own, and with a warning if its end is not clear.

    A header that is in no file, with a path that is not one of the snapshot, is
    a file added since (`new`), unless it was already there when the snapshot
    was made: a README shown for context may hold one (`quoted`).
    """

    def __init__(self, document: str, is_original: Callable[[str, str], bool]):
        """`document` is the snapshot without its metadata block."""
        self._text = document
        self._is_original = is_original
        self._headers = [
            _Header(_normalize(m.group(1)), m.start(), m.end(), len(m.group(2)))
            for m in _HEADER_RE.finditer(document)
        ]
        self._readmes = [m.start() for m in _README_CONTEXT_RE.finditer(document)]
        self._headings = sorted([h.start for h in self._headers] + self._readmes)
        self._originals: Dict[Tuple[str, _Header], Optional[str]] = {}
        self._copies: Dict[str, int] = {}
        self._intact = _Spans()
        self._read_in_order({})
        self._not_intact: List[_Header] = []  # headers of modified and new files
        self.quoted: List[str] = []
        self.copies: Dict[str, int] = {}
        self.new: Dict[str, FoundContent] = {}

    def _read_in_order(self, intact: Dict[_Header, str], files: Container[str] = ()) -> None:
        """
        Tell the headers of the document from those in its content.

        A README shown for context is not fenced: it goes from its heading to
        a "---" line. A header found before that line is part of it. It may
        also leave a fence open, and hide the files after it. So this is done
        again with those that were found: {header: content}. But in the longer
        fence of another of the `files`, a header is an example.
        """
        # Headers of the document, and those inside a block: {header: its block}
        self._blocks: Dict[_Header, None] = {}
        self._inside: Dict[_Header, _Header] = {}
        readmes = [start for start in self._readmes if not self._intact.contain(start)]
        position, last = 0, None
        for header in self._headers:
            inside = header.start < position
            if inside and (header not in intact or last in intact
                           or last.path in files and last.fence > header.fence):
                self._inside[header] = last
                continue
            i = bisect_left(readmes, header.start) - 1
            in_readme = (not inside and i >= 0 and readmes[i] >= position
                         and not _RULE_RE.search(self._text, readmes[i], header.start))
            if header in intact:
                position, last = header.content_start + len(intact[header]) + 1, header
            elif not in_readme:
                closing = self._first_closing(header)
                position, last = closing.end() if closing else header.content_start, header
            if not in_readme:
                self._blocks[header] = None

    def read(
            self, paths: List[str], quoted: Optional[List[str]] = None,
            copies: Optional[Dict[str, int]] = None,
    ) -> Dict[str, FoundContent]:
        """
        Content of each file. Those that were not modified are looked for
        first: what is inside them is then known to be content.

        The assembly reads its own document, as it will be read later, and
        records what can't be told then, to be given back here:
        - `quoted`, the paths of the headers that are in no file and are not the
          one of a file. The others are those of files added since (`new`);
        - `copies`, the number of blocks that hold the original content of a
          file, when it is not one: a README may show it word for word.
        """
        originals = self._find_originals(paths)
        if quoted is None:
            self.copies = {path: n for path, n in self._copies.items() if n != 1}
        else:
            # An example may show the original content of a file that was modified
            # since: an empty `__init__.py`, say. One block is then missing, and
            # another one has its path.
            for path in list(originals):
                if self._copies[path] < (copies or {}).get(path, 1) and (
                        not self._copies[path]
                        or any(h.path == _normalize(path) and self._original_content(path, h) is None
                               for h in self._blocks)):
                    del originals[path]
            self._read_again(originals, paths)
        found = {path: FoundContent(content, intact=True)
                 for path, (_, content) in originals.items()}
        own = {header for header, _ in originals.values()}
        before = Counter(quoted or [])

        candidates = Counter(
            h.path for h in self._headers if h not in own and not self._intact.contain(h.start))
        # If there are no more headers than examples of it, the file is gone
        modified = {path for path in map(_normalize, (p for p in paths if p not in found))
                    if candidates[path] > before[path]}
        self._not_intact = [h for h in self._headers if h.path in modified]
        outside = self._headers_in_no_file(own, modified, quoted)
        self.quoted = [header.path for header in outside]
        known = {_normalize(path) for path in paths}
        added = {}
        if quoted is not None:
            added = self._added([h for h in outside if h.path not in known], quoted)

        by_path: Dict[str, List[_Header]] = {}
        for header in self._not_intact:
            by_path.setdefault(header.path, []).append(header)
        blocks = []
        for path in paths:
            if path not in found:
                headers = [header for header in by_path.get(_normalize(path), [])
                           if self._original_content(path, header) is None]
                found[path], block = self._modified_content(headers, added)
                blocks += block
        self._read_new(added, blocks)
        return found

    def _find_originals(self, paths: List[str]) -> Dict[str, Tuple[_Header, str]]:
        """
        {path: (header, content)} of the files whose original content is in the
        document. Also counts the blocks that hold it (`_copies`).

        A block of the document comes first, then any header: a fence that a
        README leaves open may hide a file. Each file found is content for the
        others, so the document is then read again.
        """
        by_path: Dict[str, List[_Header]] = {}
        for header in self._headers:
            by_path.setdefault(header.path, []).append(header)
        found: Dict[str, Tuple[_Header, str]] = {}
        for _ in range(10):  # two are enough for most documents
            before = found
            found = {}
            self._copies = {}
            for path in paths:
                originals = [(h, content) for h in by_path.get(_normalize(path), [])
                             if (content := self._original_content(path, h)) is not None]
                blocks = [original for original in originals if original[0] in self._blocks]
                self._copies[path] = len(blocks)
                if originals:
                    found[path] = (blocks or originals)[0]
            if found == before:
                break
            self._read_again(found, paths)
        return found

    def _read_again(self, found: Dict[str, Tuple[_Header, str]], paths: List[str]) -> None:
        own = dict(found.values())
        self._intact = _Spans((h.start, h.content_start + len(own[h])) for h in own)
        self._read_in_order(own, {_normalize(path) for path in paths})

    def _headers_in_no_file(
            self, own: Iterable[_Header], modified: Set[str], quoted: Optional[List[str]],
    ) -> List[_Header]:
        """Headers of the document that are not the one of a file, nor in one."""
        outside: Dict[_Header, None] = {}
        for header in self._headers:
            enclosing = self._inside.get(header)
            if header in own or header.path in modified or self._intact.contain(header.start):
                continue
            if enclosing is not None and (
                    enclosing.path in modified
                    or (quoted is not None and enclosing in outside
                        and enclosing.path not in quoted)):
                continue  # in a modified file, or in a new one
            outside[header] = None
        return list(outside)

    def _added(self, unknown: List[_Header], quoted: List[str]) -> Dict[str, List[_Header]]:
        """
        {path: headers} of the files added since the snapshot was made.

        A header followed by a block that ends well is then part of the
        structure: the file before it stops there.
        """
        counts, before = Counter(h.path for h in unknown), Counter(quoted)
        added: Dict[str, List[_Header]] = {}
        for header in unknown:
            if counts[header.path] > before[header.path]:
                added.setdefault(header.path, []).append(header)
        for header in sorted(chain(*added.values()), key=lambda h: h.start, reverse=True):
            closing = self._first_closing(header)
            if closing is not None and self._is_end_of_block(closing):
                insort(self._not_intact, header, key=lambda h: h.start)
        # A path that was quoted: one of these headers is the example
        for path, headers in added.items():
            if before[path]:
                self.new[path] = FoundContent(None, (
                    "Can't be told from an example that a README of the snapshot gives of it"))
            elif len(headers) > 1:
                self.new[path] = FoundContent(None, "Several blocks have this path")
        return added

    def _read_new(self, added: Dict[str, List[_Header]], blocks: List[Tuple[int, int]]) -> None:
        """Content of the files added, except those that ended up in one of the
        `blocks`: see the warning given with it."""
        for path, headers in added.items():
            in_blocks = _Spans(blocks)
            if path not in self.new and not in_blocks.contain(headers[0].start):
                self.new[path], block = self._block(headers[0], added)
                blocks += block

    def _first_closing(self, header: _Header) -> Optional["re.Match[str]"]:
        return _closing_re(header.fence).search(self._text, header.content_start)

    def _closings(self, header: _Header, end: int) -> List["re.Match[str]"]:
        return list(_closing_re(header.fence).finditer(self._text, header.content_start, end))

    def _original_content(self, path: str, header: _Header) -> Optional[str]:
        if (path, header) not in self._originals:
            self._originals[path, header] = self._read_original(path, header)
        return self._originals[path, header]

    def _read_original(self, path: str, header: _Header) -> Optional[str]:
        """The content after `header`, if it is the original one. Usually up to
        the first closing fence; up to the last one if fences were shortened."""
        first = self._first_closing(header)
        if first is None:
            return None
        content = self._content(header, first)
        if self._is_original(path, content):
            return content
        next_heading = _next_in(self._headings, header.start, len(self._text))
        for last in self._closings(header, next_heading)[1:][-1:]:
            content = self._content(header, last)
            if self._is_original(path, content):
                return content
        return None

    def _modified_content(
            self, headers: List[_Header], added: Dict[str, List[_Header]],
    ) -> Tuple[FoundContent, List[Tuple[int, int]]]:
        """
        The content of a file that is not the original one: modified since,
        truncated, compressed, or with mixed line endings. Then the part of the
        document it was read from, if any.
        """
        own = []
        for header in headers:
            enclosing = self._inside.get(header)
            if self._intact.contain(header.start):
                continue  # quoted by a file that was not modified
            if enclosing is None and header not in self._blocks:
                continue  # quoted by a README
            if enclosing is not None and enclosing.fence > header.fence:
                continue  # within a longer fence, it can only be content
            own.append(header)
        if not own:
            return FoundContent(None, "Content not found"), []
        if len(own) > 1 or own[0] in self._inside:
            return FoundContent(None, (
                "Modified, and can't be told from an example quoting it in another file")), []
        return self._block(own[0], added)

    def _block(
            self, header: _Header, added: Dict[str, List[_Header]],
    ) -> Tuple[FoundContent, List[Tuple[int, int]]]:
        closings = self._closings(header, self._limit(header))
        if not closings:
            return FoundContent(None, "Closing fence not found"), []
        first, last = closings[0], closings[-1]
        ends_well = self._is_end_of_block(first)
        closing = first if ends_well or header.fence > 3 else last
        problem = None
        if not ends_well:
            problem = ("where it ends is not clear: a code block may have been added to it "
                       "without a longer fence around the file. Check its end")
            swallowed = [path for path, headers in added.items()
                         if any(header.start < h.start < closing.start() for h in headers)]
            if swallowed:
                problem += f", and whether these are new files: {', '.join(swallowed)}"
        content = FoundContent(self._content(header, closing), problem)
        return content, [(header.start, closing.start())]

    def _content(self, header: _Header, closing: "re.Match[str]") -> str:
        # The line break before the closing fence is not in the content
        return self._text[header.content_start:max(header.content_start, closing.start() - 1)]

    def _limit(self, header: _Header) -> int:
        """Where the block of a modified file must be over: the next file. A
        header with a shorter fence, or the path of a file already found
        elsewhere, is in the content."""
        end = _next_in(self._intact.starts, header.start, len(self._text))
        if header.fence == 3:
            end = _next_in(self._readmes, header.start, end)
        following = bisect_right(self._not_intact, header.start, key=lambda h: h.start)
        for other in islice(self._not_intact, following, None):
            if other.start >= end:
                break
            if other.fence >= header.fence:
                return other.start
        return end

    def _is_end_of_block(self, closing: "re.Match[str]") -> bool:
        """Whether a block is followed by what the assembler writes after one:
        a heading for a file, a directory or a README, or the end."""
        start = _SPACE_RE.match(self._text, closing.end()).end()
        if start >= len(self._text) or _is_in(self._intact.starts, start):
            return True
        if _is_in(self._headings, start):
            return _is_in(self._readmes, start) or any(
                h.start == start for h in self._not_intact)
        return _DIRECTORY_RE.match(self._text, start) is not None


class _Spans:
    """Parts of the document, possibly nested."""

    def __init__(self, spans: Iterable[Tuple[int, int]] = ()):
        spans = sorted(spans)
        self.starts = [start for start, _ in spans]
        self._ends = list(accumulate((end for _, end in spans), max))

    def contain(self, position: int) -> bool:
        i = bisect_left(self.starts, position) - 1
        return i >= 0 and position < self._ends[i]


def _next_in(positions: List[int], after: int, default: int) -> int:
    i = bisect_right(positions, after)
    return min(positions[i], default) if i < len(positions) else default


def _is_in(positions: List[int], position: int) -> bool:
    i = bisect_left(positions, position)
    return i < len(positions) and positions[i] == position


def _normalize(path: str) -> str:
    return path.strip().replace("\\", "/")
