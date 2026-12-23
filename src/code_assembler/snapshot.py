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
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from functools import lru_cache
from itertools import accumulate, islice
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

_METADATA_MARKER = "<!-- CODE_ASSEMBLER_METADATA"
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
    Position and content of the metadata block of a snapshot, or None.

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
        # Headers of the document, and those inside a block: {header: its block}
        self._blocks: List[_Header] = []
        self._inside: Dict[_Header, _Header] = {}
        self._read_in_order()
        self._block_set = set(self._blocks)
        self._intact = _Spans()
        self._modified: List[_Header] = []

    def _read_in_order(self) -> None:
        """
        Tell the headers of the document from those in its content.

        A README shown for context is not fenced: it goes from its heading to
        a "---" line. A header found before that line is part of it.
        """
        position = 0
        for header in self._headers:
            if self._blocks and header.start < position:
                self._inside[header] = self._blocks[-1]
                continue
            i = bisect_left(self._readmes, header.start) - 1
            if (i >= 0 and self._readmes[i] >= position
                    and not _RULE_RE.search(self._text, self._readmes[i], header.start)):
                continue
            self._blocks.append(header)
            closing = self._first_closing(header)
            position = closing.end() if closing else header.content_start

    def read(self, paths: List[str]) -> Dict[str, FoundContent]:
        """Content of each file. Those that were not modified are looked for
        first: what is inside them is then known to be content."""
        by_path: Dict[str, List[_Header]] = {}
        # Any header may be the right one if the hash says so, even in a README
        for header in [*self._blocks, *(h for h in self._headers if h not in self._block_set)]:
            by_path.setdefault(header.path, []).append(header)

        found: Dict[str, FoundContent] = {}
        spans = []
        for path in paths:
            for header in by_path.get(_normalize(path), []):
                content = self._original_content(path, header)
                if content is not None:
                    spans.append((header.start, header.content_start + len(content)))
                    found[path] = FoundContent(content, intact=True)
                    break

        self._intact = _Spans(spans)
        modified = {_normalize(path) for path in paths if path not in found}
        self._modified = [h for h in self._headers if h.path in modified]
        for path in paths:
            if path not in found:
                found[path] = self._modified_content(by_path.get(_normalize(path), []))
        return found

    def _first_closing(self, header: _Header) -> Optional["re.Match[str]"]:
        return _closing_re(header.fence).search(self._text, header.content_start)

    def _closings(self, header: _Header, end: int) -> List["re.Match[str]"]:
        return list(_closing_re(header.fence).finditer(self._text, header.content_start, end))

    def _original_content(self, path: str, header: _Header) -> Optional[str]:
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

    def _modified_content(self, headers: List[_Header]) -> FoundContent:
        """
        The content of a file that is not the original one: modified since,
        truncated, compressed, or with mixed line endings.
        """
        own = []
        for header in headers:
            enclosing = self._inside.get(header)
            if self._intact.contain(header.start):
                continue  # quoted by a file that was not modified
            if enclosing is None and header not in self._block_set:
                continue  # quoted by a README
            if enclosing is not None and enclosing.fence > header.fence:
                continue  # within a longer fence, it can only be content
            own.append(header)
        if not own:
            return FoundContent(None, "Content not found")
        if len(own) > 1 or own[0] in self._inside:
            return FoundContent(None, (
                "Modified, and can't be told from an example quoting it in another file"))

        header = own[0]
        closings = self._closings(header, self._limit(header))
        if not closings:
            return FoundContent(None, "Closing fence not found")
        first, last = closings[0], closings[-1]
        ends_well = self._is_end_of_block(first)
        closing = first if ends_well or header.fence > 3 else last
        return FoundContent(self._content(header, closing), None if ends_well else (
            "modified, and where it ends is not clear: a code block may have been added to it "
            "without a longer fence around the file. Check its end"))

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
        following = bisect_right(self._modified, header.start, key=lambda h: h.start)
        for other in islice(self._modified, following, None):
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
            return _is_in(self._readmes, start) or any(h.start == start for h in self._modified)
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
