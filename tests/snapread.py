"""
A snapshot reader written from docs/SNAPSHOT_FORMAT.md alone (parts 2 and 3),
first by the auditor. It imports nothing from code_assembler.

RULE: this file changes only if the document changes. If test_snapshot_format
fails, the document or the tool is wrong, not this reader.

    files, why, meta = read("codebase.md")
    files: {key: bytes} of the files given back, hash checked
    why:   {key: reason} of those that can't be
    meta:  the metadata block
    check_ok(meta): is `check` the sum of the block?
"""
import hashlib
import json
import re
from pathlib import Path

OPENING = "<!-- CODE_ASSEMBLER_METADATA\n"


def find_metadata(doc):
    """§2.4: from the end, the first block of the exact form whose object has a `files` object."""
    at = len(doc)
    while (at := doc.rfind(OPENING, 0, at)) >= 0:
        try:
            obj, end = json.JSONDecoder().raw_decode(doc, at + len(OPENING))
        except ValueError:
            continue
        if doc.startswith("\n-->", end) and isinstance(obj, dict) and isinstance(obj.get("files"), dict):
            return obj, at
    return None, None


def to_bytes(text, fmt):
    """§3, step 5."""
    eol = fmt.get("eol", "lf")
    if eol == "mixed":
        eol = fmt.get("main_eol", "lf")
    text = text.replace("\n", {"crlf": "\r\n", "cr": "\r", "lf": "\n"}[eol])
    encoding = fmt.get("encoding", "utf-8")
    if "invalid" not in fmt:
        return text.encode(encoding)
    out = b"\xef\xbb\xbf" if encoding == "utf-8-sig" else b""
    for n, part in enumerate(text.split("\ufffd")):
        out += part.encode("utf-8")
        if n < len(fmt["invalid"]):
            out += bytes.fromhex(fmt["invalid"][n])
    return out


def candidates(lines, at):
    """§3, steps 3 and 4: the content of the block under each heading of `at`."""
    for i in at:
        j = i + 1
        if j < len(lines) and lines[j] == "":  # at most one blank line
            j += 1
        opening = re.fullmatch(r"(`{3,})[^`]*", lines[j]) if j < len(lines) else None
        if not opening:
            continue
        for k in range(j + 1, len(lines)):
            if re.fullmatch(opening.group(1) + r"[ \t]*", lines[k]):
                yield "\n".join(lines[j + 1:k])
                break


def read(path):
    doc = Path(path).read_bytes().decode("utf-8")
    doc = doc.replace("\r\n", "\n").replace("\r", "\n")  # step 1
    meta, start = find_metadata(doc)  # step 2
    if meta is None:
        raise ValueError("no metadata block")
    lines = doc[:start].split("\n")  # only LF ends a line
    headings = {}
    for i, line in enumerate(lines):
        if match := re.fullmatch(r"#+ `(.*)`", line):
            headings.setdefault(match.group(1), []).append(i)
    files, why = {}, {}
    for key in meta["files"]:
        if key in meta.get("partial", {}):
            why[key] = "partial"
            continue
        if "`" in key or "\n" in key:  # §2.2: can't be read back from its heading
            why[key] = "no block"
            continue
        why[key] = "no block"
        for content in candidates(lines, headings.get(key, [])):  # step 6
            why[key] = "no candidate has the hash"
            try:
                data = to_bytes(content, meta.get("formats", {}).get(key, {}))
            except (LookupError, UnicodeError, ValueError):
                continue
            if meta["hashes"][key] == "sha256:" + hashlib.sha256(data).hexdigest():
                files[key] = data
                del why[key]
                break
    return files, why, meta


def check_ok(meta):
    """§2.4."""
    block = {k: v for k, v in meta.items() if k != "check"}
    digest = hashlib.sha256(json.dumps(block, sort_keys=True).encode("ascii")).hexdigest()
    return meta.get("check") == "sha256:" + digest
