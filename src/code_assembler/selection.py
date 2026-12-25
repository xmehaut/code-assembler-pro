"""
Which files of a project are taken: the walk of the paths of a configuration.

The walker reads no file and prints nothing. It yields what it finds in the
order of a snapshot (a directory, its README, then what it holds, sorted), and
keeps what it leaves aside, and why.
"""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Hashable, Iterable, Iterator, List, Optional, Set

from .config import AssemblerConfig
from .constants import README_FILENAMES
from .paths import file_key, path_from_here, readable
from .utils import excluding_patterns, should_exclude


@dataclass(frozen=True)
class Found:
    kind: str   # "directory", "readme" (shown as context) or "file"
    path: str   # as walked: it starts with the path given
    key: str    # paths.file_key
    depth: int


class SourceWalker:
    """
    The paths are walked as they are given, since the exclusion patterns are
    compared with them: with an absolute path, a pattern may be absolute too.
    For anything else, see `_path_from_here`. `key` and `absolute` are about
    what `walk` has just yielded, or a path under the same one given.
    """

    def __init__(self, config: AssemblerConfig, outputs: Iterable[str] = (),
                 snapshot: Optional[str] = None):
        """`outputs` are the files being written, and `snapshot` the one given
        to `--since`: none of them is ever taken."""
        self.config = config
        self._outputs = {self._identity(path) for path in outputs if path}
        self._outputs |= {self._real(path) for path in outputs if path}
        self._snapshot = {self._identity(snapshot), self._real(snapshot)} if snapshot else set()
        self.outputs_met: List[str] = []    # keys of those the last walk left out
        self._met: Set[Hashable] = set()    # the same, as file and name
        self.directories_left_out: Set[str] = set()     # their keys in `left_out`
        # The directories being walked, and those that hold them
        self._holding: Set[Hashable] = set()
        self.left_out: Dict[str, str] = {}  # {key: reason}, met by the last walk
        self.missing: List[str] = []        # keys of the paths given that don't exist
        self.not_used: Dict[str, str] = {}  # {path given: why it is not used}
        self._excluded_names: List[str] = []
        self._seen: Set[str] = set()
        self._next_readme = False
        self._walk_from(os.curdir)
        # {pattern to compare: pattern as given}. An absolute pattern may go
        # through a link to the project, as $PWD does with /tmp on macOS.
        self._patterns = {pattern: pattern for pattern in config.exclude_patterns}
        self._has_absolute_pattern = False
        for pattern in filter(os.path.isabs, config.exclude_patterns):
            self._patterns.setdefault(os.path.abspath(path_from_here(pattern)), pattern)
            self._has_absolute_pattern = True
        self._used_patterns: Set[str] = set()

    def paths(self) -> List[str]:
        """The paths given, without those that are missing or excluded. A file
        given by its own path is never excluded."""
        paths = []
        for given in self.config.paths:
            path = str(Path(given)) if given else given
            if path:
                self._walk_from(path)
            if not os.path.exists(path):
                self.not_used[given] = "not found"
                self.missing.append(readable(file_key(path_from_here(path))) if path else '""')
            elif os.path.isdir(path) and (pattern := self._excluded_by(path)):
                self.not_used[given] = f'excluded by the pattern "{pattern}"'
            else:
                paths.append(path)
        return paths

    def walk(self, paths: List[str]) -> Iterator[Found]:
        """
        What the paths hold, each file and directory once: with `. src`, src/
        is met twice. A file has one place in a snapshot. Given twice, an LLM
        may edit one copy only, and `--rebuild` can't tell which is right.

        What was seen belongs to the call: the walk can be made again.
        """
        self._seen, self._excluded_names, self.left_out = set(), [], {}
        self.outputs_met, self._met = [], set()
        self.directories_left_out = set()
        for path in paths:
            self._walk_from(path)
            if os.path.isfile(path):
                if self._matches(Path(path)) and self._can_be_taken(path) and self._is_new(path):
                    yield Found("file", path, self.key(path), 0)
            elif os.path.isdir(path) and self._has_utf8_name(path) and self._is_new(path):
                # A path given has its own header, like a directory found in
                # one: without it, the files directly in "examples" or "tests"
                # showed at the top of the table of contents.
                yield Found("directory", path, self.key(path), 0)
                self._holding = set()
                self._enter(self._real(path))
                yield from self._walk_directory(path, 1)

    def try_next_readme(self) -> None:
        """The README just yielded can't be read: look for another one."""
        self._next_readme = True

    def key(self, path: str) -> str:
        return file_key(self._path_from_here(path))

    def absolute(self, path: str) -> str:
        return os.path.abspath(self._path_from_here(path))

    def unused_patterns(self) -> List[str]:
        """
        The patterns given by the user that excluded nothing: a mistake in one
        lets out what it was meant to keep.

        Not those that another pattern makes useless: with `build` excluded by
        default, nothing in it is ever compared with `build/*`.
        """
        unused: List[str] = []
        useless: List[str] = []
        for pattern in self.config.user_patterns:
            if pattern in self._used_patterns:
                continue
            others = [p for p in self.config.exclude_patterns if p != pattern and p not in useless]
            (useless if should_exclude(pattern, others) else unused).append(pattern)
        return unused

    def why_nothing(self, left_out: Iterable[str] = (), writes: bool = True) -> str:
        """Why there is no file to assemble, with the paths as they were given.
        `left_out` names what was found and could not be taken. `writes` is
        False if there was nothing to write anyway."""
        walked = [path for path in self.config.paths if path not in self.not_used]
        left_out = list(left_out)

        def some(items: List[str]) -> str:
            return ", ".join(items[:5]) + (f" and {len(items) - 5} more" if len(items) > 5 else "")

        reasons = [f'"{path}" {reason}' for path, reason in self.not_used.items()]
        # A directory left out may hold nothing asked for: it doesn't say why
        if walked and len(left_out) == len(self.directories_left_out):
            reason = (f"no {some(self.config.extensions + self.config.exact_filenames)} file in "
                      + some([f'"{path}"' for path in walked]))
            if self._excluded_names:
                reason += f" (excluded: {some(self._excluded_names)})"
            reasons.append(reason)
        if left_out:
            reasons.append(f"left out: {some(left_out)}")
        nothing = ", so nothing was written" if writes else ""
        return f"No file to assemble{nothing}: {'; '.join(reasons)}"

    def _walk_from(self, path: str) -> None:
        """Start from one of the paths given."""
        self._given, self._from_here = path, path_from_here(path)

    def _path_from_here(self, path: str) -> str:
        """The path of a file or directory met in the walk, relative to the
        current directory if it is in it: see `paths.path_from_here`."""
        return os.path.join(self._from_here, os.path.relpath(path, self._given))

    def _is_new(self, path: str) -> bool:
        key = os.path.normcase(self.key(path))
        if key in self._seen:
            return False
        self._seen.add(key)
        return True

    @staticmethod
    def _real(path: str) -> str:
        return os.path.normcase(os.path.realpath(path))

    @classmethod
    def _identity(cls, path: str) -> Hashable:
        """
        What two names of the same file or directory share: a file system may
        ignore the case, as that of macOS, and a hard link is one more name.
        The real path if there is no file, or no number for it (some network
        drives).
        """
        try:
            status = os.stat(path)
        except (OSError, ValueError):
            return cls._real(path)
        return (status.st_dev, status.st_ino) if status.st_ino else cls._real(path)

    def _enter(self, real: str) -> List[Hashable]:
        """Add a directory being walked, with those that hold it. Returns what
        was not there yet, to take out on the way back."""
        added: List[Hashable] = []
        while (identity := self._identity(real)) not in self._holding:
            self._holding.add(identity)
            added.append(identity)
            real = os.path.dirname(real)
        return added

    def _has_utf8_name(self, path: str) -> bool:
        """A snapshot is in UTF-8: it can't name a file whose name is not."""
        key = self.key(path)
        if readable(key) == key:
            return True
        self.left_out[readable(key)] = "its name is not UTF-8"
        if os.path.isdir(path):
            self.directories_left_out.add(readable(key))
        return False

    def _can_be_taken(self, path: str) -> bool:
        """Not a file that the run is writing, or comparing with: it would hold
        itself, or show as added to its own delta."""
        names = {self._identity(path), self._real(path)}
        if names & self._outputs:
            reason = "it is the file being written"
        elif names & self._snapshot:
            reason = "it is the snapshot given to --since"
        else:
            return self._has_utf8_name(path)
        key = readable(self.key(path))
        # Once, though every name a README can have is tried. A hard link is
        # another name; two files may differ by their case only.
        met = (self._identity(path), key.casefold())
        if met not in self._met:
            self._met.add(met)
            self.left_out[key] = reason
            self.outputs_met.append(key)
        return False

    def _excluded_by(self, path: str) -> Optional[str]:
        """
        The pattern that excludes a file or directory met in the walk, or None.
        The directories above it were compared when they were met. Those above
        a path given by the user never are.
        """
        absolute = self.absolute(path) if self._has_absolute_pattern else ""
        excluding = [self._patterns[pattern] for pattern in excluding_patterns(
            path, list(self._patterns), above=os.path.dirname(path), absolute=absolute)]
        self._used_patterns.update(excluding)
        return excluding[0] if excluding else None

    def _matches(self, filepath: Path) -> bool:
        """Check if a file matches configured extensions or exact filenames."""
        name = filepath.name
        return (any(name.endswith(ext) for ext in self.config.extensions)
                or name in self.config.exact_filenames)

    def _readmes(self, dir_path: str, depth: int) -> Iterator[Found]:
        """The README of a directory, then the others as long as the one
        before can't be read."""
        for name in README_FILENAMES:
            path = os.path.join(dir_path, name)
            if os.path.exists(path) and not self._excluded_by(path) and self._can_be_taken(path):
                self._next_readme = False
                yield Found("readme", path, self.key(path), depth)
                if not self._next_readme:
                    return

    def _walk_directory(self, dir_path: str, depth: int) -> Iterator[Found]:
        current_path = Path(dir_path)
        try:
            if self.config.include_readmes:
                yield from self._readmes(str(current_path), depth)

            items = sorted(current_path.iterdir(), key=lambda p: p.name.lower())
            for item in items:
                if self._excluded_by(str(item)):
                    if item.is_dir():
                        self._excluded_names.append(f"{readable(item.name)}/")
                    elif self._matches(item):
                        self._excluded_names.append(readable(item.name))
                    continue
                if item.is_file() and self._matches(item):
                    if self._can_be_taken(str(item)) and self._is_new(str(item)):
                        yield Found("file", str(item), self.key(str(item)), depth)
                elif item.is_dir() and self.config.recursive and self._has_utf8_name(str(item)):
                    # It is, or holds, one being walked: it would be followed for ever
                    if self._identity(str(item)) in self._holding:
                        self.left_out[self.key(str(item))] = "a link to a directory it is in"
                        self.directories_left_out.add(self.key(str(item)))
                    elif self._is_new(str(item)):
                        entered = self._enter(self._real(str(item)))
                        yield Found("directory", str(item), self.key(str(item)), depth)
                        yield from self._walk_directory(str(item), depth + 1)
                        self._holding.difference_update(entered)
        except PermissionError:
            self.left_out[self.key(str(current_path))] = "permission denied"
            self.directories_left_out.add(self.key(str(current_path)))
