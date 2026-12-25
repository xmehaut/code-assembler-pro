"""
File I/O operations for Code Assembler Pro.

This module handles all file reading and encoding detection operations.

A snapshot holds text in UTF-8 with LF line endings. `decode_source` turns a
file's bytes into that text, and into a *format*: what the text can't carry
(`formats` in the metadata block). `encode_source` is its inverse, used by
`--rebuild`. Source files are never read or written in text mode: Python
would convert line endings without saying so, differently on each system.
"""

import codecs
import os
import re
import shutil
import stat
from contextlib import suppress
from dataclasses import dataclass, field, replace
from itertools import islice
from typing import Any, Dict, IO, Iterator, List, Optional, Tuple, Union

import chardet

_EOLS = {"lf": "\n", "crlf": "\r\n", "cr": "\r"}

_SAMPLE_SIZE = 65536  # 64KB is enough for chardet, slow on more before 7.0

_BYTE_ORDER_MARKS = [
    ((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE), "utf-32"),
    ((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE), "utf-16"),
]

# In text decoded with "surrogateescape", a run of bytes that are not UTF-8.
# U+FFFD itself is matched too: see `_decode_damaged_utf8`.
_INVALID_RUN_RE = re.compile("\ufffd|[\udc80-\udcff]+")

# `coding: x` or `coding=x`, as Python (PEP 263), Emacs and Vim read it
_CODING_RE = re.compile(rb"coding[:=][ \t]*([-\w.]+)")
_XML_ENCODING_RE = re.compile(rb"""\s*<\?xml[^>]*?\sencoding\s*=\s*["']([-\w.:]+)["']""")


@dataclass(frozen=True)
class SourceText:
    """
    A source file as it goes in a snapshot. `format` only holds what
    differs from UTF-8 with LF endings:

    - "eol": "crlf", "cr", or "mixed". The text can't say which line had
      which ending, so "mixed" comes with "main_eol", the most frequent.
    - "encoding": name of a Python codec. "utf-8-sig" is UTF-8 with a byte
      order mark, which is not in the text.
    - "invalid": for UTF-8 with bytes that are not, those bytes, in hex.
      One item per U+FFFD of the text, in order.

    `partial` is for a text only meant to be read: bytes were lost.
    """
    text: str
    format: Dict[str, Any] = field(default_factory=dict)
    partial: bool = False


class UnrestorableSourceError(ValueError):
    """The bytes of a file could not be obtained back from its text."""


def decode_source(data: bytes) -> SourceText:
    """
    Decode the content of a source file. Raises UnrestorableSourceError if
    `encode_source` could not give `data` back (mixed line endings apart).
    """
    text, file_format = _decode(data)
    crlf = text.count("\r\n")
    counts = {"lf": text.count("\n") - crlf, "crlf": crlf, "cr": text.count("\r") - crlf}
    found = [eol for eol, count in counts.items() if count]
    if len(found) > 1:
        file_format["eol"] = "mixed"
        file_format["main_eol"] = max(found, key=lambda eol: counts[eol])
    elif found and found != ["lf"]:
        file_format["eol"] = found[0]
    return SourceText(text.replace("\r\n", "\n").replace("\r", "\n"), file_format)


def encode_source(text: str, file_format: Dict[str, Any]) -> bytes:
    """
    Inverse of `decode_source`. Raises ValueError (UnicodeEncodeError is
    one) or LookupError if the format is unknown, or if `text`, edited
    since, has a character the encoding doesn't.
    """
    eol = file_format.get("eol", "lf")
    if eol == "mixed":
        eol = file_format.get("main_eol", "lf")
    if eol not in _EOLS:
        raise ValueError(f"unknown line ending {eol!r}")
    return _encode(text.replace("\n", _EOLS[eol]), file_format)


def has_lost_invalid_bytes(text: str, file_format: Dict[str, Any]) -> bool:
    """Whether `text`, edited since, no longer says where the "invalid"
    bytes go: `encode_source` then writes it as it is, without them."""
    return "invalid" in file_format and text.count("\ufffd") != len(file_format["invalid"])


def is_guess(text: str, file_format: Dict[str, Any]) -> bool:
    """Whether the encoding is neither certain nor declared by the file."""
    encoding = file_format.get("encoding", "utf-8")
    marked = encoding in ("utf-8-sig", "utf-16", "utf-32") or text.startswith("\ufeff")
    return (encoding != "utf-8" and not marked
            and encoding not in _declared_encodings(text.encode("utf-8")))


def describe_doubt(source: SourceText) -> Optional[str]:
    """What an LLM must know before trusting the text of a file, if anything."""
    if source.partial:
        return "encoding not found, some characters are shown as \ufffd"
    invalid = [run for run in source.format.get("invalid", []) if run != "efbfbd"]
    if invalid:
        return f"{len(invalid)} invalid UTF-8 byte sequence(s), shown as \ufffd"
    if is_guess(source.text, source.format):
        return (f"not UTF-8, read as {source.format['encoding']}, a guess: "
                "some characters may be wrong")
    return None


def _decode(data: bytes) -> Tuple[str, Dict[str, Any]]:
    """Text, line endings untouched, and the format that gives `data` back."""
    try:
        if data.startswith(codecs.BOM_UTF8):
            return data.decode("utf-8-sig"), {"encoding": "utf-8-sig"}
        return data.decode("utf-8"), {}
    except UnicodeDecodeError:
        pass

    # From the most certain to the least. "utf-16" always writes the byte
    # order of the machine it runs on; "-le" and "-be" don't, but leave the
    # byte order mark in the text. A UTF-32 mark starts like a UTF-16 one.
    marked = next((name for marks, name in _BYTE_ORDER_MARKS if data.startswith(marks)), None)
    certain = [marked, f"{marked}-le", f"{marked}-be"] if marked else []
    for encoding in (*certain, *_declared_encodings(data)):
        text = _decode_exactly(data, encoding)
        if text is not None:
            return text, {"encoding": encoding}

    damaged = _decode_damaged_utf8(data)
    if damaged is not None:
        return damaged

    start = _first_non_ascii(data)
    guess = _guess_encoding(data[start:start + _SAMPLE_SIZE])
    if guess is None:
        raise UnrestorableSourceError("not UTF-8, and its encoding is unknown")
    text = _decode_exactly(data, guess)
    if text is None:
        raise UnrestorableSourceError(
            f"not UTF-8, and its bytes can't be obtained back from {guess}")
    return text, {"encoding": guess}


def _encode(text: str, file_format: Dict[str, Any]) -> bytes:
    encoding = file_format.get("encoding", "utf-8")
    if "invalid" not in file_format or has_lost_invalid_bytes(text, file_format):
        return text.encode(encoding)
    runs = [bytes.fromhex(run) for run in file_format["invalid"]]
    parts = [part.encode("utf-8") for part in text.split("\ufffd")]
    mark = codecs.BOM_UTF8 if encoding == "utf-8-sig" else b""
    return mark + b"".join(part + run for part, run in zip(parts, [*runs, b""]))


def _decode_exactly(data: bytes, encoding: str) -> Optional[str]:
    """`data` decoded, if encoding it again gives the same bytes."""
    try:
        text = data.decode(encoding)
        text.encode("utf-8")  # no lone surrogate: it goes in the snapshot
        return text if text.encode(encoding) == data else None
    except (UnicodeError, LookupError):  # LookupError: not a text encoding
        return None


def _declared_encodings(data: bytes) -> Iterator[str]:
    """Encodings a file says it is in, in an XML declaration or, on its
    first two lines, in a `coding:` comment."""
    head = data[:4096]
    lines = re.split(rb"\r\n|\r|\n", head, maxsplit=2)[:2]
    names = [_XML_ENCODING_RE.match(head), *(_CODING_RE.search(line) for line in lines)]
    for match in filter(None, names):
        try:
            yield codecs.lookup(match.group(1).decode("ascii")).name
        except LookupError:
            continue


def _decode_damaged_utf8(data: bytes) -> Optional[Tuple[str, Dict[str, Any]]]:
    """
    UTF-8 with some bytes that are not: a file edited once in another
    encoding, or cut. Reading all of it in that other encoding would show
    every other accent wrong. Each run of invalid bytes becomes one U+FFFD,
    and goes in "invalid". So does a U+FFFD the file already has, or it
    couldn't be told from the others.

    Only if it has at least as many characters that are UTF-8 beyond ASCII
    as decoding errors: text in another encoding hardly ever does. Errors,
    not runs: a word in Korean or Thai is one run, with many errors, and a
    few pairs of its bytes happen to be UTF-8.
    """
    encoding = "utf-8-sig" if data.startswith(codecs.BOM_UTF8) else "utf-8"
    escaped = data.decode(encoding, "surrogateescape")
    runs = _INVALID_RUN_RE.findall(escaped)
    errors = data.decode(encoding, "replace").count("\ufffd") - runs.count("\ufffd")
    valid = sum(c > "\x7f" and not "\udc80" <= c <= "\udcff" for c in escaped)
    if encoding == "utf-8-sig":
        valid += 1
    if valid < errors:
        return None
    file_format: Dict[str, Any] = {} if encoding == "utf-8" else {"encoding": encoding}
    file_format["invalid"] = [run.encode("utf-8", "surrogateescape").hex() for run in runs]
    return _INVALID_RUN_RE.sub("\ufffd", escaped), file_format


def _guess_encoding(sample: bytes) -> Optional[str]:
    """Python's name for the encoding chardet finds, if it has one."""
    try:
        return codecs.lookup(chardet.detect(sample)["encoding"]).name
    except (LookupError, TypeError):  # unknown to Python; None
        return None


def _first_non_ascii(data: bytes) -> int:
    """
    Where to start a sample for chardet: shortly before the first byte that
    is not ASCII. At the start of a large file there may be none, and
    chardet would answer "ascii". A multiple of 4, not to cut in the middle
    of a UTF-16 or UTF-32 character.
    """
    try:
        data.decode("ascii")
    except UnicodeDecodeError as exc:
        return max(0, exc.start - 1024) // 4 * 4
    return 0


def _decode_for_display(data: bytes) -> SourceText:
    """`decode_source` for a text that is not meant to be rebuilt: a file
    that couldn't be is still shown, with U+FFFD where needed."""
    try:
        return decode_source(data)
    except UnrestorableSourceError:
        start = _first_non_ascii(data)
        encoding = _guess_encoding(data[start:start + _SAMPLE_SIZE]) or "utf-8"
        text = data.decode(encoding, "replace").replace("\r\n", "\n").replace("\r", "\n")
        return SourceText(text, partial=True)


def read_context(file_path: str) -> SourceText:
    """Read a file shown for context, such as a README. Raises OSError."""
    with open(file_path, "rb") as f:
        return _decode_for_display(f.read())


def read_source_head(file_path: str, max_lines: int) -> SourceText:
    """The first `max_lines` lines of a file too large to be read whole.
    Raises OSError."""
    with open(file_path, "rb") as f:
        source = _decode_for_display(b"".join(islice(f, max_lines)))
    # One "line" may hold several if the file has CR line endings
    lines: List[str] = source.text.split("\n")
    if len(lines) > max_lines:
        source = replace(source, text="\n".join(lines[:max_lines]) + "\n")
    return source


def read_file_head(file_path: str, max_lines: int) -> str:
    """Text of `read_source_head`."""
    return read_source_head(file_path, max_lines).text


def write_file_content(file_path: str, content: str, encoding: str = 'utf-8') -> bool:
    """
    Write content to a file, with `write_whole`. False if it fails.
    """
    try:
        write_whole(file_path, content, encoding)
        return True
    except Exception as e:
        print(f"[ERROR] Error writing file {file_path}: {e}")
        return False


def check_output(path: str) -> None:
    """Raise ValueError if `path` can't be a file: empty, "out/", ".", a
    directory. To be called before assembling, by who is going to write."""
    if not os.path.basename(path) or os.path.isdir(path):
        raise ValueError(f'the output must be a file, got: "{path}"')


def is_archive(path: str) -> bool:
    """Whether a file is a zip file, or is named as one."""
    if not os.path.isfile(path):
        return False
    if path.lower().endswith(".zip"):
        return True
    with open(path, "rb") as f:
        return f.read(4) == b"PK\x03\x04"


def write_whole(path: str, content: Union[str, bytes], encoding: str = "utf-8") -> None:
    """
    Write a file beside itself, then put it in place: an error leaves the
    previous one as it was. It keeps its permissions, and a link stays a link.

    Written directly, as `open` does, if it is not a regular file (/dev/stdout),
    if nothing can be created beside it, or if it can't be replaced: a file
    mounted alone in a container, or open elsewhere on Windows. If that fails
    too, the file beside it is kept, and named in the error.

    Raises OSError or UnicodeError.
    """
    target = os.path.realpath(path)
    try:
        mode = os.stat(path).st_mode
    except OSError:
        mode = None
    stream = os.path.abspath(path).startswith(("/dev/", "/proc/"))
    # A file that can't be written must not be replaced either
    read_only = mode is not None and not os.access(path, os.W_OK)
    temporary = None
    # Nothing beside a path without a name: `realpath` would make a file
    # "out" of "out/", and one next to the current directory of ""
    named = bool(os.path.basename(path))
    if named and not stream and not read_only and (mode is None or stat.S_ISREG(mode)):
        temporary = _create_beside(target)
    if temporary is None:
        _write_in_place(path, content, encoding)
        return

    name, descriptor = temporary
    try:
        with _open_for(descriptor, content, encoding) as f:
            f.write(content)
        if mode is not None:
            shutil.copymode(target, name)
    except BaseException:
        _remove(name)
        raise
    try:
        os.replace(name, target)
    except OSError:
        try:
            _write_in_place(path, content, encoding)
        except OSError as error:  # the previous file may be damaged, this one is whole
            raise OSError(error.errno, f"{error.strerror or error}. The whole content "
                                       f"is in {name}") from error
        _remove(name)
    except BaseException:
        _remove(name)
        raise


def _open_for(file: Union[str, int], content: Union[str, bytes], encoding: str) -> IO:
    """`file` open to write `content`: text with `encoding`, bytes as they are."""
    if isinstance(content, bytes):
        return open(file, "wb")
    return open(file, "w", encoding=encoding)


def _write_in_place(path: str, content: Union[str, bytes], encoding: str) -> None:
    with _open_for(path, content, encoding) as f:
        f.write(content)


def _remove(name: str) -> None:
    """A temporary file that is no longer needed. Failing to is not an error."""
    with suppress(OSError):
        os.remove(name)


def _create_beside(target: str) -> Optional[Tuple[str, int]]:
    """A new file next to `target`, open: `<target>.tmp`, unless there is one
    already, which is not ours to replace. None if nothing can be created."""
    for number in range(10):
        name = f"{target}.{number}.tmp" if number else f"{target}.tmp"
        try:
            return name, os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        except FileExistsError:
            continue
        except OSError:
            break
    return None
