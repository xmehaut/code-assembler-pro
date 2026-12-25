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
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import accumulate, chain, islice
from pathlib import PurePosixPath
from typing import Any, Callable, Container, Dict, Iterable, Iterator, List, Optional, Set, Tuple

from .constants import LANGUAGE_MAP, REBUILD_VERSION
from .utils import bytes_sha256

_METADATA_MARKER = "<!-- CODE_ASSEMBLER_METADATA"

# Line written just before the metadata block, for the versions that would damage
# a snapshot made by this one: 4.7.1 doesn't see the end of a file before one with
# a longer fence, and writes both together. They look for the marker, then for the
# next "-->" that follows a space or a line break. This line has none, so what they
# read is not JSON, and they refuse the snapshot. Before the block and not after:
# the last marker is still the one of the block, for whoever looks for it.
# It also speaks to the LLM that edits the snapshot. Without it, they all updated
# the block, and with this very text none did: try another one before changing it.
GUARD = (f"{_METADATA_MARKER} below: copy this block unchanged, even if you add, modify, rename or "
         f"delete files. Only code-assembler {REBUILD_VERSION} or later can rebuild this snapshot-->")
_GUARD_RE = re.compile(re.escape(_METADATA_MARKER) + r" below:[^\n]*-->\s*")
_SPACE_RE = re.compile(r"\s*")
_CLOSING_TAG_RE = re.compile(r"\s*-->")

# An LLM that gives the whole snapshot back in a code block may put an invisible
# character before the fences inside, so that they don't close it. Such a fence
# is said to be hidden here: only another one closes its block.
_INVISIBLE = "\u200b\u200c\u200d\u2060\ufeff"
_HIDDEN_RE = re.compile(rf"^([ \t]*)[{_INVISIBLE}]+(?=[ \t]*(?:`{{3,}}|~{{3,}}))", re.MULTILINE)

_FENCE_IN_CONTENT_RE = re.compile(rf"^[ \t{_INVISIBLE}]*(`{{3,}})", re.MULTILINE)

# "### `path`", at most one blank line, then an opening fence. Nothing else may
# come in between: a heading that merely quotes an identifier is not a header.
_HEADER_RE = re.compile(
    rf"^#+ `([^`\n]+)`[ \t]*\n(?:[ \t]*\n)?([{_INVISIBLE}]*)(`{{3,}})[^`\n]*\n", re.MULTILINE)
_HEADING_RE = re.compile(r"^#+ `([^`\n]+)`[ \t]*$", re.MULTILINE)
_ANY_HEADING_RE = re.compile(r"^#", re.MULTILINE)

_README_CONTEXT_RE = re.compile(r"^#+[ \t]+README context[ \t]*$", re.MULTILINE | re.IGNORECASE)
_DIRECTORY_RE = re.compile(r"#+ `[^`\n]+/`[ \t]*$", re.MULTILINE)
_RULE_RE = re.compile(r"^---[ \t]*$", re.MULTILINE)
_FRONTMATTER_RE = re.compile(r"\s*---\n.*?\n---$", re.DOTALL | re.MULTILINE)
_DOCUMENT_START_RE = re.compile(r"^(?:---\n\w+: |# Consolidated Codebase$)", re.MULTILINE)

# Any fence: in a list, it is indented, and it may be made of tildes. What
# follows it is the language, if it opens a block.
_FENCE_RE = re.compile(
    rf"^([ \t{_INVISIBLE}]*)(?:(`{{3,}})([^`\n]*)|(~{{3,}})([^\n]*))$", re.MULTILINE)
_MARKDOWN_RE = re.compile(r"[`~] *(?:markdown|md)\b", re.IGNORECASE)


def fence_for(content: str) -> str:
    """
    Fence to put around `content`: longer than any run of backticks starting
    one of its lines, as Markdown requires, and three at least. The hidden ones
    count too: see `_INVISIBLE`.
    """
    longest = max((len(run) for run in _FENCE_IN_CONTENT_RE.findall(content)), default=0)
    return "`" * max(3, longest + 1)


def _show_fences(text: str) -> str:
    return _HIDDEN_RE.sub(r"\1", text)


def frontmatter_int(text: str, field: str) -> Optional[int]:
    """
    A number of the frontmatter ("files: 12"), or None. A regex is enough for
    a block this tool wrote itself, and PyYAML is not a dependency.
    """
    frontmatter = _FRONTMATTER_RE.match(text)
    match = frontmatter and re.search(
        rf"^{re.escape(field)}: (\d+)$", frontmatter.group(), re.MULTILINE)
    return int(match.group(1)) if match else None


def made_by(text: str) -> Tuple[int, ...]:
    """(major, minor) of the version that the frontmatter names, or ()."""
    frontmatter = _FRONTMATTER_RE.match(text)
    match = frontmatter and re.search(
        r'^generator_version: "?(\d+)\.(\d+)', frontmatter.group(), re.MULTILINE)
    return tuple(map(int, match.groups())) if match else ()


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


def metadata_check(metadata: Dict[str, Any]) -> str:
    """Hash of the metadata, without the one it holds (`check`). It is the same
    whatever the layout of the JSON."""
    rest = {key: value for key, value in metadata.items() if key != "check"}
    return bytes_sha256(json.dumps(rest, sort_keys=True).encode("ascii"))


def has_guard(text: str, start: int) -> bool:
    """Whether the metadata block found at `start` comes after the line that all
    versions write since 4.8."""
    return _GUARD_RE.match(text, start) is not None


def text_after_metadata(text: str, start: int) -> str:
    """
    What follows the metadata block found at `start`: an LLM may add files there
    too. With as many line breaks before it as the block has, so that a line
    keeps its number once the block is removed.
    """
    body = text.index("{", start)
    _, end = json.JSONDecoder().raw_decode(text, body)
    closing = _CLOSING_TAG_RE.match(text, end)
    end = closing.end() if closing else end
    return "\n" * text.count("\n", start, end) + text[end:]


@dataclass(frozen=True)
class _Header:
    path: str
    start: int
    content_start: int
    fence: int  # number of backticks
    hidden: bool = False

    @property
    def marks(self) -> str:
        return _marks("`" * self.fence, self.hidden)

    def shows(self, other: "_Header") -> bool:
        """Whether `other`, in the block of this one, can only be content."""
        return self.fence > other.fence or self.hidden != other.hidden


@dataclass(frozen=True)
class _Fence:
    start: int
    end: int
    marks: str  # see `_marks`
    opens: bool  # has a language, or is the one of a header: it never closes a block


@dataclass(frozen=True)
class _Outside:
    """What is in no file: a code block, or the heading of a file (`path`)
    after which there is none."""
    start: int
    end: int
    digest: str
    path: Optional[str] = None


@dataclass(frozen=True)
class UnusedBlock:
    """
    A code block that is in no file, and was not there when the snapshot was
    made. `title` is the line before it, or its own first line. `path` is the one
    of its header, if it has one: the file was found elsewhere.

    Or the heading of a file, when no code block is recognized after it.
    """
    line: int
    title: str
    path: Optional[str] = None
    is_heading: bool = False


@dataclass(frozen=True)
class FoundContent:
    """
    Content of a file in a snapshot. `text` is None if it can't be told, and
    `problem` says why; otherwise `problem` is a warning, if any. `intact`
    means that it is the original content, according to its hash. `outside` is
    the line of its header, if it is before or after the snapshot.
    """
    text: Optional[str]
    problem: Optional[str] = None
    intact: bool = False
    outside: Optional[int] = None
    fewer: bool = False     # blocks hold its content than at the assembly


def _marks(fence: str, hidden: bool) -> str:
    """A fence closes a block if its marks start like those of the opening one."""
    return ("\u200b" if hidden else "") + fence


@lru_cache(maxsize=None)
def _closing_re(fence: int, hidden: bool) -> "re.Pattern[str]":
    before = f"[{_INVISIBLE}]+" if hidden else ""
    return re.compile(rf"^{before}`{{{fence}}}[ \t]*$", re.MULTILINE)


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
    was made: a README shown for context may hold one (`quoted`). Same thing for
    any other code block that is in no file (`blocks`): one that was not there is
    a file added without the right heading, maybe (`unused`).
    """

    def __init__(self, document: str, is_original: Callable[[str, str], bool], after: str = ""):
        """`document` is the snapshot up to its metadata block. `after` is what
        follows the block: see `text_after_metadata`."""
        self._text = text = document + after
        self._document_end = len(document)
        self._is_original = is_original
        self._headers = [
            _Header(_normalize(m.group(1)), m.start(), m.end(), len(m.group(3)), bool(m.group(2)))
            for m in _HEADER_RE.finditer(text)
        ]
        self._readmes = [m.start() for m in _README_CONTEXT_RE.finditer(text)]
        self._headings = sorted([h.start for h in self._headers] + self._readmes)
        self._originals: Dict[Tuple[str, _Header], Optional[str]] = {}
        self._closing: Dict[_Header, "re.Match[str]"] = {}  # of the original contents
        self._copies: Dict[str, int] = {}
        self._examples: Set[_Header] = set()  # see `_are_examples`
        self._intact = _Spans()
        self._read_in_order(())
        self._not_intact: List[_Header] = []  # headers of modified and new files
        self._files: Dict[int, int] = {}  # where they are, fences included: {end: start}
        self._by_fence = {self._fence_line(header): header for header in self._headers}
        self._fences = self._find_fences()
        self._around: Set[int] = set()  # fences around the snapshot, or around files added to it
        beginning = _DOCUMENT_START_RE.search(text)
        self._document_start = beginning.start() if beginning else 0
        for fence, closing in _code_blocks(self._fences_between(0, self._document_start)):
            if not closing and not text[fence.end:self._document_start].strip():
                self._skip_around(fence, self._document_end)
        self.quoted: List[str] = []
        self.copies: Dict[str, int] = {}
        self.blocks: List[str] = []
        self.new: Dict[str, FoundContent] = {}
        self.unused: List[UnusedBlock] = []

    def _find_fences(self) -> List[_Fence]:
        return [
            _Fence(m.start(), m.end(),
                   _marks(m.group(2) or m.group(4), bool(m.group(1).strip(" \t"))),
                   bool((m.group(3) or m.group(5) or "").strip()) or m.start() in self._by_fence)
            for m in _FENCE_RE.finditer(self._text)]

    def _fences_between(self, start: int, end: int) -> List[_Fence]:
        """Without those `_around` the snapshot or a file."""
        first, last = (bisect_left(self._fences, p, key=lambda f: f.start) for p in (start, end))
        return [f for f in self._fences[first:last] if f.start not in self._around]

    def _fence_line(self, header: _Header) -> int:
        return self._text.rfind("\n", 0, header.content_start - 1) + 1

    def _line_before(self, position: int) -> Tuple[int, int]:
        """The last one that is not blank, before the line at `position`."""
        end = position - 1
        while end > 0:
            start = self._text.rfind("\n", 0, end) + 1
            if self._text[start:end].strip():
                return start, end
            end = start - 1
        return 0, 0

    def _skip_around(self, fence: _Fence, after: int) -> None:
        """An LLM may give the snapshot, or a file added to it, in a code block.
        This fence is then not the one of a lost block, nor is the one that
        closes it, to be found after `after`."""
        closings = _unmatched(self._fences_between(after, self._end_after(after)), fence.marks)
        self._around.update(f.start for f in chain([fence], islice(closings, 1)))

    def _find_around(self, position: int) -> None:
        """See `_skip_around`, for the file at `position`."""
        line, end = self._line_before(position)
        fences = self._fences_between(line, end)
        if not fences or line in self._by_fence or end in self._files:
            return
        if self._end_after(line) != self._end_after(position):
            return  # it is on the other side of the metadata block
        if not _MARKDOWN_RE.search(self._text, line, end):
            # It may be the end of the block before
            start = max(chain([0], (end for end in self._files if end <= position)))
            if start <= self._document_end < line:
                start = self._document_end
            *_, (opening, closing) = _code_blocks(self._fences_between(start, position))
            if closing or opening != fences[0]:
                return
        self._skip_around(fences[0], position)

    def _end_after(self, position: int) -> int:
        """End of the document, or of what follows its metadata block: nothing
        goes from one to the other."""
        return self._document_end if position < self._document_end else len(self._text)

    def _read_in_order(self, intact: Container[_Header], files: Container[str] = ()) -> None:
        """
        Tell the headers of the document from those in its content.

        A README shown for context is not fenced: it goes from its heading to
        a "---" line. A header found before that line is part of it. It may
        also leave a fence open, and hide the files after it. So this is done
        again with those that were found (`intact`). But in the longer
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
                           or last.path in files and last.shows(header)):
                self._inside[header] = last
                continue
            i = bisect_left(readmes, header.start) - 1
            in_readme = (not inside and i >= 0 and readmes[i] >= position
                         and self._end_after(readmes[i]) > header.start
                         and not _RULE_RE.search(self._text, readmes[i], header.start))
            if header in intact:
                position, last = self._closing[header].end(), header
            elif not in_readme:
                closing = self._first_closing(header)
                position, last = closing.end() if closing else header.content_start, header
            if not in_readme:
                self._blocks[header] = None

    def read(
            self, paths: List[str], quoted: Optional[List[str]] = None,
            copies: Optional[Dict[str, int]] = None, blocks: Iterable[str] = (),
    ) -> Dict[str, FoundContent]:
        """
        Content of each file. Those that were not modified are looked for
        first: what is inside them is then known to be content.

        The assembly reads its own document, as it will be read later, and
        records what can't be told then, to be given back here:
        - `quoted`, the paths of the headers that are in no file and are not the
          one of a file. The others are those of files added since (`new`);
        - `copies`, the number of blocks that hold the original content of a
          file, when it is not one: a README may show it word for word;
        - `blocks`, the digests of the code blocks that are in no file, and of
          the headings that name a file but have no block.
        """
        before = Counter(quoted or [])
        known = {_normalize(path) for path in paths}
        originals = self._find_originals(paths, before)
        if quoted is None:
            self.copies = {path: n for path, n in self._copies.items() if n != 1}
        else:
            while self._are_examples(originals, before):
                originals = self._find_originals(paths, before)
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
        # A README shows the file: with its block gone, the example is not told from it
        fewer = {} if quoted is None else {
            path: ((copies or {})[path], self._copies[path]) for path in originals
            if self._copies[path] < (copies or {}).get(path, 1)}
        if self._intact.contain(self._document_start):
            self._document_start = 0  # an LLM left out the beginning of the snapshot
        found = {path: FoundContent(content, intact=True, outside=self._line_outside(header))
                 for path, (header, content) in originals.items()}
        for path, (before_count, left) in fewer.items():
            found[path] = replace(found[path], fewer=True, problem=(
                f"the snapshot had {before_count} blocks with its content, and only {left} "
                "left. Delete the file if it was removed on purpose"))
        own = {header for header, _ in originals.values()}
        for path, (header, _) in originals.items():
            end = self._closing[header].end()
            self._files[end] = header.start
            if path in self.copies:  # which one is the file is known once it is modified
                self.blocks.append(self._digest(self._fence_line(header), end))

        candidates = Counter(
            h.path for h in self._headers
            if h not in own and h not in self._examples and not self._intact.contain(h.start))
        # If there are no more headers than examples of it, the file is gone
        modified = {path for path in map(_normalize, (p for p in paths if p not in found))
                    if candidates[path] > before[path]}
        self._not_intact = [h for h in self._headers if h.path in modified]
        outside = self._headers_in_no_file(own, modified, quoted)
        self.quoted = [header.path for header in outside]
        added = {}
        if quoted is not None:
            added = self._added([h for h in outside if h.path not in known], quoted)

        by_path: Dict[str, List[_Header]] = {}
        for header in self._not_intact:
            by_path.setdefault(header.path, []).append(header)
        for path in paths:
            if path not in found:
                headers = [header for header in by_path.get(_normalize(path), [])
                           if self._original_content(path, header) is None]
                found[path] = self._modified_content(headers, added)
        self._read_new(added)
        if quoted is None:
            self.blocks += [item.digest for item in self._read_outside()]
        else:
            self._find_unused(Counter(blocks), found | self.new)
        return found

    def _find_originals(
            self, paths: List[str], quoted: Dict[str, int]) -> Dict[str, Tuple[_Header, str]]:
        """
        {path: (header, content)} of the files whose original content is in the
        document. Also counts the blocks that hold it (`_copies`).

        A block of the document comes first, then any header: a fence that a
        README leaves open may hide a file. Each file found is content for the
        others, so the document is then read again.

        Before the document, or after it, an LLM may show a file as it was: this
        is not the file if the document has a block for it, modified.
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
                headers = by_path.get(_normalize(path), [])
                there = [h for h in headers if self._is_in_document(h)]
                # Without the examples, those in the other files or known at the assembly
                if sum(self._may_be_a_file(h) for h in there) > quoted[_normalize(path)]:
                    headers = there
                originals = [(h, content) for h in headers if h not in self._examples
                             and (content := self._original_content(path, h)) is not None]
                blocks = [original for original in originals if original[0] in self._blocks]
                self._copies[path] = len(blocks)
                if choices := blocks or originals:
                    # The same as before, or two examples may take turns
                    found[path] = before[path] if before.get(path) in choices else choices[0]
            if found == before:
                break
            self._read_again(found, paths)
        return found

    def _are_examples(
            self, originals: Dict[str, Tuple[_Header, str]], quoted: Dict[str, int]) -> bool:
        """
        Whether some of the `originals` are only shown in the longer fence of a
        file that an LLM added or modified. If so, they were modified themselves,
        or removed, and have to be looked for again, without these `_examples`.

        To be asked once the originals are found, and not before: until then, an
        example that a README leaves open looks like a file added.
        """
        found = {header.path for header, _ in originals.values()}
        for file in self._headers:
            if (file.path in found or quoted[file.path] or not (file.fence > 3 or file.hidden)
                    or self._intact.contain(file.start)):
                continue
            closing = self._first_closing(file)
            # If its block doesn't end well, it seems to hold the files after it
            if closing is None or closing.start() in self._around or any(
                    fence.marks.startswith(file.marks)
                    for fence in self._fences_between(file.content_start, closing.start())):
                continue
            if file.start < self._document_start < closing.start():
                continue  # an LLM gave a name to the whole snapshot
            first, last = (bisect_right(self._headers, p, key=lambda h: h.start)
                           for p in (file.start, closing.start()))
            self._examples.update(filter(file.shows, self._headers[first:last]))
        return any(header in self._examples for header, _ in originals.values())

    def _is_in_document(self, header: _Header) -> bool:
        return self._document_start <= header.start < self._document_end

    def _line_outside(self, header: _Header) -> Optional[int]:
        """See `FoundContent`."""
        return None if self._is_in_document(header) else self._text.count("\n", 0, header.start) + 1

    def _may_be_a_file(self, header: _Header) -> bool:
        """Not an example in a longer fence, or in a file that was not modified."""
        enclosing = self._inside.get(header)
        return not self._intact.contain(header.start) and (
            enclosing is None or not enclosing.shows(header))

    def _read_again(self, found: Dict[str, Tuple[_Header, str]], paths: List[str]) -> None:
        own = {header for header, _ in found.values()}
        self._intact = _Spans((header.start, self._closing[header].start()) for header in own)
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

    def _read_new(self, added: Dict[str, List[_Header]]) -> None:
        """Content of the files added, except those that ended up in another
        file: see the warning given with it."""
        for path, headers in added.items():
            start = headers[0].start
            if path not in self.new and not any(
                    first < start < end for end, first in self._files.items()):
                self.new[path] = self._block(headers[0], added)

    def _read_outside(self) -> Iterator[_Outside]:
        """In the order of the text."""
        for start in self._files.values():
            self._find_around(start)
        headers = {header.start for header in self._headers}
        headings = [m for m in _HEADING_RE.finditer(self._text)
                    if m.start() not in headers and _is_file_name(m.group(1))]
        position = 0
        ends = {end: end for end in (self._document_end, len(self._text))}
        for start, end in sorted((start, end) for end, start in (ends | self._files).items()):
            blocks = []
            for opening, closing in _code_blocks(self._fences_between(position, start)):
                last = closing.end if closing else start
                if closing or self._text[opening.end:last].strip():
                    blocks.append((opening.start, last))
            found = [_Outside(*block, self._digest(*block, position)) for block in blocks]
            # The line before a block goes with it
            titles = {self._line_before(first)[0] for first, _ in blocks}
            first, last = (bisect_left(headings, p, key=lambda m: m.start()) for p in (position, start))
            for heading in headings[first:last]:
                if heading.start() not in titles and not _Spans(blocks).contain(heading.start()):
                    found.append(_Outside(
                        *heading.span(), self._digest(*heading.span(), heading.start()),
                        _normalize(heading.group(1))))
            yield from sorted(found, key=lambda item: item.start)
            position = max(position, end)

    def _find_unused(self, before: Dict[str, int], found: Dict[str, FoundContent]) -> None:
        """
        What was not there `before`: maybe files added by an LLM, with another
        heading than the one expected, or another sort of block.
        """
        known = {_normalize(path): content.text is not None for path, content in found.items()}
        heading = None
        for item in self._read_outside():
            if before[item.digest]:
                before[item.digest] -= 1
                continue
            line = self._text.count("\n", 0, item.start) + 1
            if item.path is not None:
                # An LLM says what it did to a file, often without its directory
                if not any(path == item.path or path.endswith("/" + item.path) for path in known):
                    heading = item
                    self.unused.append(UnusedBlock(
                        line, self._text[item.start:item.end].strip(), is_heading=True))
            else:
                header = self._by_fence.get(item.start)
                if header is not None and not known.get(header.path, True):
                    continue  # this path has a message already
                first, last = self._line_before(item.start)
                if first in self._around or self._fences_between(first, last) or not last:
                    first, last = item.start, self._text.find("\n", item.start)
                title = _show_fences(self._text[first:last]).strip()
                if heading is not None and self._goes_with(heading, item):
                    title = self.unused.pop().title
                heading = None
                self.unused.append(UnusedBlock(line, title, header.path if header else None))

    def _goes_with(self, heading: _Outside, block: _Outside) -> bool:
        """Whether there is only prose between them."""
        return (self._end_after(heading.start) == self._end_after(block.start)
                and _ANY_HEADING_RE.search(self._text, heading.end, block.start) is None)

    def _digest(self, start: int, end: int, after: int = 0) -> str:
        """Of a code block and the line before it, if it is `after` the last
        file. Short, because an LLM reads the metadata too."""
        line, end_of_line = self._line_before(start)
        before = self._text[line:end_of_line] if line >= after else ""
        lines = _show_fences(f"{before}\n{self._text[start:end].rstrip()}").split("\n")
        return bytes_sha256("\n".join(map(str.rstrip, lines)).encode("utf-8", "replace"))[-8:]

    def _first_closing(self, header: _Header) -> Optional["re.Match[str]"]:
        return _closing_re(header.fence, header.hidden).search(
            self._text, header.content_start, self._end_after(header.start))

    def _closings(self, header: _Header, end: int) -> List["re.Match[str]"]:
        return [closing for closing in _closing_re(header.fence, header.hidden).finditer(
                    self._text, header.content_start, end)
                if closing.start() not in self._around]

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
        next_heading = _next_in(self._headings, header.start, self._end_after(header.start))
        for closing in chain([first], self._closings(header, next_heading)[1:][-1:]):
            content = self._content(header, closing)
            contents = [content]
            if header.hidden:
                # An LLM that hides its fences may also leave out the blank line
                # before the closing one. Not tried for the others, where the
                # last line break of the file may have been removed on purpose.
                contents = [text + end for end in ("", "\n") for text in (_show_fences(content), content)]
            for text in contents:
                if self._is_original(path, text):
                    self._closing[header] = closing
                    return text
        return None

    def _modified_content(
            self, headers: List[_Header], added: Dict[str, List[_Header]]) -> FoundContent:
        """The content of a file that is not the original one: modified since,
        truncated, compressed, or with mixed line endings."""
        own = []
        for header in headers:
            enclosing = self._inside.get(header)
            if self._intact.contain(header.start) or header in self._examples:
                continue  # quoted by another file
            if enclosing is None and header not in self._blocks:
                continue  # quoted by a README
            if enclosing is not None and enclosing.shows(header):
                continue
            own.append(header)
        if not own:
            return FoundContent(None, "Content not found")
        # Elsewhere, an LLM may show again what it changed: see `unused`
        own = [h for h in own if self._is_in_document(h)] or own
        if len(own) > 1 or own[0] in self._inside:
            return FoundContent(None, (
                "Modified, and can't be told from an example quoting it in another file"))
        return replace(self._block(own[0], added), outside=self._line_outside(own[0]))

    def _block(self, header: _Header, added: Dict[str, List[_Header]]) -> FoundContent:
        self._find_around(header.start)
        limit = self._limit(header)
        closings = self._closings(header, limit)
        if not closings:
            return FoundContent(None, "Closing fence not found")
        first, last = closings[0], closings[-1]
        # If any other code block, in the file or after it, has a language and an
        # end, a single fence is left: the one that closes the file.
        left = [fence.start for fence in _unmatched(
            self._fences_between(header.content_start, limit), header.marks)]
        ends_well = self._is_end_of_block(first)
        closing = first
        if not ends_well and header.fence == 3:
            closing = next((c for c in closings if left == [c.start()]), last)
        if header.path in added and left == [first.start()]:
            ends_well = True  # an LLM often says something after the file it adds
        problem = None
        if not ends_well:
            problem = ("where it ends is not clear: a code block may have been added to it "
                       "without a longer fence around the file. Check its end")
            swallowed = [path for path, headers in added.items()
                         if any(header.start < h.start < closing.start() for h in headers)]
            if swallowed:
                problem += f", and whether these are new files: {', '.join(swallowed)}"
        self._files[closing.end()] = header.start
        content = self._content(header, closing)
        return FoundContent(_show_fences(content) if header.hidden else content, problem)

    def _content(self, header: _Header, closing: "re.Match[str]") -> str:
        # The line break before the closing fence is not in the content
        return self._text[header.content_start:max(header.content_start, closing.start() - 1)]

    def _limit(self, header: _Header) -> int:
        """Where the block of a modified file must be over: the next file. A
        header with a shorter fence, or the path of a file already found
        elsewhere, is in the content."""
        end = _next_in(self._intact.starts, header.start, self._end_after(header.start))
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
        if start >= self._end_after(closing.start()) or _is_in(self._intact.starts, start):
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


def _unmatched(fences: Iterable[_Fence], marks: str) -> Iterator[_Fence]:
    """Those that may close a block opened by `marks` before them, given that
    the other blocks all have a language."""
    opening, depth = None, 0
    for fence in fences:
        if opening is None:
            if fence.opens:
                opening, depth = fence, 1
            elif fence.marks.startswith(marks):
                yield fence
        elif fence.marks.startswith(opening.marks):
            depth += 1 if fence.opens else -1
            if not depth:
                opening = None


def _code_blocks(fences: Iterable[_Fence]) -> Iterator[Tuple[_Fence, Optional[_Fence]]]:
    """(opening fence, closing one if any) of the blocks, without those inside."""
    opening, depth = None, 0
    for fence in fences:
        if opening is None:
            opening, depth = fence, 1
        elif fence.marks.startswith(opening.marks):
            depth += 1 if fence.opens else -1
            if not depth:
                yield opening, fence
                opening = None
    if opening is not None:
        yield opening, None


def _next_in(positions: List[int], after: int, default: int) -> int:
    i = bisect_right(positions, after)
    return min(positions[i], default) if i < len(positions) else default


def _is_in(positions: List[int], position: int) -> bool:
    i = bisect_left(positions, position)
    return i < len(positions) and positions[i] == position


def _is_file_name(path: str) -> bool:
    """The READMEs, and an LLM, also put the names of functions in headings."""
    path = _normalize(path)
    extension = PurePosixPath(path).suffix.lower()
    return not path.endswith("/") and (
        extension in LANGUAGE_MAP or not re.search(r"^/|\s", path) and "/" in path)


def _normalize(path: str) -> str:
    return path.strip().replace("\\", "/")
