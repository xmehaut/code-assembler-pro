"""
Code maps: what the files of a directory offer, without the bodies of the
functions.

A map depends on the names of the files and on their code without its bodies,
and on nothing else: no date, size, hash or version. A commit that only changes
bodies changes no map.
"""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from .compressor import CodeCompressor
from .config import AssemblerConfig
from .constants import DATA_LANGUAGES, DEFAULT_MAX_FILE_SIZE_MB, LANGUAGE_MAP
from .file_io import describe_doubt
from .paths import markdown_code
from .snapshot import fence_for
from .sources import Source, read_sources
from .utils import warn, warn_grouped

_NOT_TEXT = "it is not a text, or its encoding is unknown"

_LEVELS = {"full": "signatures", "first_line": "summaries"}

_INTRO = ("What each file offers: imports, constants, signatures and docstrings. "
          "The bodies of the functions are left out.\n")


@dataclass(frozen=True)
class FileMap:
    """`text` is None if the file has no map. `reason` says why, but not for
    what has none by nature: a document, data, an image."""
    text: Optional[str] = None
    reason: Optional[str] = None
    partial: bool = False


def map_files(sources: Iterable[Source], level_of: Callable[[Source], str]) -> Dict[str, FileMap]:
    """{name: map}. `level_of` gives the level of each one: see `compress_level`."""
    sources = list(sources)
    compressor = CodeCompressor(sorted({Path(source.name).suffix for source in sources} - {""}))
    maps = {}
    for source in sources:
        maps[source.name] = FileMap()
        if source.text is None:
            # A file of code that can't be read must not just be missing
            language = LANGUAGE_MAP.get(Path(source.name).suffix.lower())
            if language and language not in DATA_LANGUAGES:
                maps[source.name] = FileMap(reason=_NOT_TEXT)
            continue
        if compressor.is_data(source.text, source.name):
            continue
        compressor.level = level_of(source)
        found = compressor.map(source.text, source.name)
        maps[source.name] = (FileMap(reason=found.whole) if found.whole
                             else FileMap(found.text, partial=found.partial))
    return maps


def _map_of_file(name: str, text: str) -> str:
    if not text.strip():
        return f"## {markdown_code(name)}\n\nEmpty.\n"
    fence = fence_for(text)
    language = LANGUAGE_MAP.get(Path(name).suffix.lower(), "")
    text = text.rstrip("\n")
    return f"## {markdown_code(name)}\n\n{fence}{language}\n{text}\n{fence}\n"


def directory_maps(maps: Dict[str, FileMap]) -> Dict[str, str]:
    """
    {directory: text of its map}, "" for the root. A directory has one if one
    of its files has a map that is not empty. The files of its subdirectories
    are not in it.
    """
    directories: Dict[str, List[str]] = defaultdict(list)
    for name in sorted(maps, key=lambda name: name.encode("utf-8")):
        directories[name.rpartition("/")[0]].append(name)
    texts = {}
    for directory, names in sorted(directories.items()):
        if not any((maps[name].text or "").strip() for name in names):
            continue
        title = markdown_code(directory + "/") if directory else "the root"
        parts = [f"# Code map of {title}\n", _INTRO]
        parts += [_map_of_file(name, text) for name in names if (text := maps[name].text) is not None]
        without = [markdown_code(name.rpartition("/")[2]) for name in names if maps[name].reason]
        if without:
            files = "files" if len(without) > 1 else "file"
            parts.append(f"No map for {', '.join(without)}: open the {files}.\n")
        texts[directory] = "\n".join(parts)
    return texts


def code_maps(
        paths: List[str], extensions: List[str], *,
        docstrings: str = "full",
        exclude_patterns: Optional[List[str]] = None,
        recursive: bool = True,
        use_default_excludes: bool = True,
        max_file_size_mb: float = DEFAULT_MAX_FILE_SIZE_MB,
) -> Dict[str, str]:
    """
    The code map of each directory: `{"src/pkg": "# Code map of …", ".": …}`,
    "." for the root. Nothing is written.

    `docstrings` is "full", or "first_line" to keep only the first line of the
    Python ones. The other arguments choose the files, as in `AssemblerConfig`.
    A file left out, and a file of code without a map, are named on stderr.

    Raises ValueError if there is no file, or for a wrong value.
    """
    if docstrings not in _LEVELS:
        raise ValueError(f'docstrings must be one of {", ".join(_LEVELS)}, got: {docstrings!r}')
    config = AssemblerConfig(
        paths=paths, extensions=extensions, exclude_patterns=exclude_patterns or [],
        recursive=recursive, use_default_excludes=use_default_excludes,
        max_file_size_mb=max_file_size_mb, include_readmes=False, show_progress=False)
    found = read_sources({"": config}, writes=False)
    for pattern in found.unused_patterns[""]:
        warn(f'the exclusion pattern "{pattern}" excluded nothing.')
    maps = map_files(found.files, lambda source: _LEVELS[docstrings])
    for source in found.files:
        if maps[source.name].text is not None and (doubt := describe_doubt(source.decoded)):
            warn(f"{source.name}: {doubt}.")
    warn_grouped("No map", {name: m.reason for name, m in maps.items() if m.reason})
    warn_grouped("Bodies may be left in the map", {
        name: "the parser did not understand everything" for name, m in maps.items() if m.partial})
    return {directory or ".": text for directory, text in directory_maps(maps).items()}
