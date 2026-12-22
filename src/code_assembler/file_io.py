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
from dataclasses import dataclass, field
from typing import BinaryIO, Dict, Optional

import chardet

_EOLS = {"lf": "\n", "crlf": "\r\n", "cr": "\r"}

_SAMPLE_SIZE = 65536  # 64KB is enough for chardet, slow on more before 7.0


@dataclass(frozen=True)
class SourceText:
    """
    A source file as it goes in a snapshot. `format` only holds what
    differs from UTF-8 with LF endings:

    - "eol": "crlf", "cr", or "mixed". The text can't say which line had
      which ending, so "mixed" comes with "main_eol", the most frequent.
    - "encoding": name of a Python codec. "utf-8-sig" is UTF-8 with a byte
      order mark, which is not in the text.
    """
    text: str
    format: Dict[str, str] = field(default_factory=dict)


class UnrestorableSourceError(ValueError):
    """The bytes of a file could not be obtained back from its text."""


def decode_source(data: bytes) -> SourceText:
    """
    Decode the content of a source file. Raises UnrestorableSourceError if
    `encode_source` could not give `data` back (mixed line endings apart).
    """
    encoding = _encoding_of(data)
    text = data.decode(encoding)
    file_format = {} if encoding == "utf-8" else {"encoding": encoding}

    crlf = text.count("\r\n")
    counts = {"lf": text.count("\n") - crlf, "crlf": crlf, "cr": text.count("\r") - crlf}
    found = [eol for eol, count in counts.items() if count]
    if len(found) > 1:
        file_format["eol"] = "mixed"
        file_format["main_eol"] = max(found, key=lambda eol: counts[eol])
    elif found and found != ["lf"]:
        file_format["eol"] = found[0]
    return SourceText(text.replace("\r\n", "\n").replace("\r", "\n"), file_format)


def encode_source(text: str, file_format: Dict[str, str]) -> bytes:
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
    return text.replace("\n", _EOLS[eol]).encode(file_format.get("encoding", "utf-8"))


def _encoding_of(data: bytes) -> str:
    """A codec that decodes `data` and encodes it back to the same bytes."""
    try:
        data.decode("utf-8")
        return "utf-8-sig" if data.startswith(codecs.BOM_UTF8) else "utf-8"
    except UnicodeDecodeError:
        pass

    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        # "utf-16" always writes the byte order of the machine it runs on.
        # The others leave the byte order mark in the text.
        candidates = ["utf-16", "utf-16-le", "utf-16-be"]
    else:
        start = _first_non_ascii(data)
        candidates = [_guess_encoding(data[start:start + _SAMPLE_SIZE])]

    for encoding in filter(None, candidates):
        try:
            text = data.decode(encoding)
            text.encode("utf-8")  # no lone surrogate: it goes in the snapshot
            if text.encode(encoding) == data:
                return encoding
        except UnicodeError:
            continue
    raise UnrestorableSourceError(
        f"not UTF-8, and its bytes can't be obtained back from {candidates[0]}"
        if candidates[0] else "not UTF-8, and its encoding is unknown")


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


def _is_utf8(stream: BinaryIO) -> bool:
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        while chunk := stream.read(1024 * 1024):
            decoder.decode(chunk)
        decoder.decode(b"", final=True)
        return True
    except UnicodeDecodeError:
        return False


def detect_encoding(file_path: str) -> str:
    """
    Detect the encoding of a file with intelligent fallback. The whole file
    is checked against UTF-8, without loading it in memory: a byte that
    isn't UTF-8 may come after any number of ASCII ones.
    """
    with open(file_path, 'rb') as f:
        if _is_utf8(f):
            return 'utf-8'
        f.seek(0)
        start = 0
        while (chunk := f.read(1024 * 1024)) and chunk.isascii():
            start += len(chunk)
        f.seek(start + _first_non_ascii(chunk))
        return _guess_encoding(f.read(_SAMPLE_SIZE)) or 'utf-8'


def read_file_content(file_path: str, encoding: Optional[str] = None) -> str:
    """
    Read the content of a file with automatic encoding detection, for
    display only: undecodable bytes are replaced. See `decode_source` for a
    file that `--rebuild` must give back.
    """
    try:
        if encoding is None:
            encoding = detect_encoding(file_path)

        with open(file_path, 'r', encoding=encoding, errors='replace') as f:
            return f.read()

    except FileNotFoundError:
        return f"[ERROR] File not found: {file_path}"
    except PermissionError:
        return f"[ERROR] Permission denied: {file_path}"
    except Exception as e:
        return f"[ERROR] Error reading file: {str(e)}"


def write_file_content(file_path: str, content: str, encoding: str = 'utf-8') -> bool:
    """
    Write content to a file.
    """
    try:
        with open(file_path, 'w', encoding=encoding) as f:
            f.write(content)
        return True
    except Exception as e:
        print(f"[ERROR] Error writing file {file_path}: {e}")
        return False


def read_file_head(file_path: str, max_lines: int, encoding: Optional[str] = None) -> str:
    """
    Read only the first N lines of a file.
    """
    if encoding is None:
        encoding = detect_encoding(file_path)

    lines = []
    try:
        with open(file_path, 'r', encoding=encoding, errors='replace') as f:
            for _ in range(max_lines):
                line = f.readline()
                if not line:
                    break
                lines.append(line)
        return "".join(lines)
    except Exception as e:
        return f"[ERROR] Error reading file head: {str(e)}"
