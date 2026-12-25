"""
The files to put in an archive or in the code maps: their bytes, and their
names, relative to the directory that holds them all.
"""

import os
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from .config import AssemblerConfig
from .file_io import SourceText, UnrestorableSourceError, decode_source
from .paths import file_key, path_from_here, reason_to_refuse, without_common_climb
from .selection import SourceWalker
from .utils import estimate_tokens, warn, warn_grouped

# A byte order mark of UTF-16 or UTF-32: their text holds null bytes
_WIDE_BOMS = (b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")


@dataclass
class Source:
    path: str                   # as walked
    key: str                    # paths.file_key
    data: bytes                 # as on the disk
    level: Optional[str] = None  # None if asked for whole, else the level of its map
    name: str = ""
    leads_out: bool = False     # read through a link out of the directory of the names
    modules: List[str] = field(default_factory=list)

    @cached_property
    def decoded(self) -> Optional[SourceText]:
        """None if it isn't a text."""
        if b"\x00" in self.data and not self.data.startswith(_WIDE_BOMS):
            return None
        try:
            return decode_source(self.data)
        except UnrestorableSourceError:
            return None

    @property
    def text(self) -> Optional[str]:
        return self.decoded.text if self.decoded else None

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text or "")


@dataclass
class Sources:
    files: List[Source]                       # sorted by name, in UTF-8 bytes
    left_out: Dict[str, str]                  # {name: reason}
    root: str                                 # real path of the directory the names start from
    climb: int                                # how many `../` were taken off the keys
    unused_patterns: Dict[str, List[str]]     # {module: patterns that excluded nothing}
    not_used: Dict[str, Set[str]]             # {module: paths given that are missing or excluded}

    def name_of(self, path: str) -> str:
        """The name of a path given by the user."""
        return "/".join(file_key(path_from_here(path)).split("/")[self.climb:]) or "."


def _read(config: AssemblerConfig,
          walker: SourceWalker) -> Tuple[List[Source], Set[str], Dict[str, str]]:
    """The files of one config, the keys of those that were asked for (not only
    shown as context), and those left out."""
    files: Dict[str, Source] = {}
    asked: Set[str] = set()
    left_out: Dict[str, str] = {}
    for found in walker.walk(walker.paths()):
        # A README may be met twice: shown as context, then as a file
        if found.kind == "file":
            asked.add(found.key)
        if found.kind == "directory" or found.key in files:
            continue
        try:
            size_mb = os.path.getsize(found.path) / (1024 * 1024)
            if size_mb > config.max_file_size_mb:
                left_out[found.key] = f"too large: {size_mb:.1f}MB"
                continue
            data = Path(found.path).read_bytes()
        except OSError as error:
            left_out[found.key] = f"read error: {error.strerror or type(error).__name__}"
            if found.kind == "readme":
                walker.try_next_readme()
            continue
        level = config.compress_level if config.compress else None
        files[found.key] = Source(found.path, found.key, data, level)
    # What the walk could not take, but for the files being written
    left_out.update({key: reason for key, reason in walker.left_out.items()
                     if key not in walker.outputs_met})
    return list(files.values()), asked & set(files), left_out


def read_sources(configs: Dict[str, AssemblerConfig], outputs: Iterable[str] = (),
                 writes: bool = True) -> Sources:
    """
    The files of the configs, each one once. `configs` is {module: config},
    or {"": config} without modules. What is left out is named on stderr.
    `writes` is False if the caller writes nothing: its errors don't say it.

    Raises ValueError if a module fails, if there is no file, or if the files
    have no directory in common to be named from.
    """
    outputs = list(outputs)
    files: Dict[str, Source] = {}
    left_out: Dict[str, str] = {}
    asked_for: Set[str] = set()
    unused: Dict[str, List[str]] = {}
    not_used: Dict[str, Set[str]] = {}
    for module, config in configs.items():
        walker = SourceWalker(config, outputs)
        found, asked, dropped = _read(config, walker)
        prefix = f'module "{module}": ' if module else ""
        if module and walker.missing:  # as MODULES_SPEC §10 has it
            raise ValueError(f"{prefix}path(s) not found: {', '.join(walker.missing)}")
        if not asked:  # a README shown as context goes with files, it is not one
            raise ValueError(prefix + walker.why_nothing(
                (f"`{key}`: {why}" for key, why in dropped.items()), writes))
        # On the screen only: such a path may be outside the project
        for path, reason in walker.not_used.items():
            warn(f'{prefix}"{path}" {reason}.')
        for key in walker.outputs_met:
            warn(f"{key}: left out: {walker.left_out[key]}.")
        for source in found:
            known = files.setdefault(source.key, source)
            if known is not source:  # whole if one module asks for it whole
                levels = {known.level, source.level}
                known.level = None if None in levels else min(levels)  # "signatures" over "summaries"
            known.modules.append(module)
        left_out.update(dropped)
        asked_for |= asked
        unused[module] = walker.unused_patterns()
        not_used[module] = set(walker.not_used)

    left_out = {key: reason for key, reason in left_out.items() if key not in files}
    names = without_common_climb(files, added=left_out)
    for key, source in list(files.items()):
        source.name = names[key]
        if source.name.startswith("../"):
            raise ValueError(_apart(source.name, "their names don't start from the same directory"))
        if os.name == "nt" and key.startswith("_drives/"):
            raise ValueError(_apart(source.name, "they are not on one drive"))
        if refused := reason_to_refuse(source.name):
            left_out[key] = f"refused: {refused}"
            del files[key]
    warn_grouped("Left out", left_out)
    if not asked_for & set(files):
        nothing = ", so nothing was written" if writes else ""
        raise ValueError(f"No file to assemble{nothing}: every name is refused")

    first = next(iter(files.values()))
    climb = first.key.count("/") - first.name.count("/")
    root = os.path.realpath(os.path.join(os.curdir, *[os.pardir] * climb))
    holds = os.path.join(os.path.normcase(root), "")
    for source in files.values():
        source.leads_out = not os.path.normcase(os.path.realpath(source.path)).startswith(holds)
    return Sources(
        files=sorted(files.values(), key=lambda source: source.name.encode("utf-8")),
        left_out={names[key]: reason for key, reason in sorted(left_out.items())},
        root=root, climb=climb, unused_patterns=unused, not_used=not_used)


def _apart(name: str, why: str) -> str:
    return (f"{name} can't be put with the others: {why}. Run code-assembler from a directory "
            "that holds them all.")
