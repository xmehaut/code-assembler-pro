"""
Core assembly engine for Code Assembler Pro.

This module orchestrates the traversal of directories, file processing,
and the final assembly of the Markdown document, including delta analysis
and metadata injection.
"""

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .analyzers import ArchitectureAnalyzer
from .config import AssemblerConfig, FileEntry, CodebaseStats
from .constants import README_FILENAMES, EMOJI
from .file_io import (
    SourceText, UnrestorableSourceError, decode_source, describe_doubt, read_context,
    read_source_head,
)
from .formatters import MarkdownFormatter
from .paths import file_key, path_from_here
from .snapshot import SnapshotReader, frontmatter_int
from .utils import (
    should_exclude, excluding_patterns, get_file_extension, count_lines, estimate_tokens,
    file_sha256, bytes_sha256, warn,
)


def _display_path(file_path: str) -> str:
    """Shortest unambiguous path for a message on stderr."""
    try:
        return os.path.relpath(file_path)
    except ValueError:  # other drive (Windows)
        return file_path


class CodebaseAssembler:
    """Main assembler class that orchestrates codebase consolidation."""

    def __init__(self, config: AssemblerConfig, since: Optional[str] = None):
        """
        Initialize the assembler.

        Args:
            config: Configuration for the assembly process.
            since: Path to a previous .md snapshot for delta analysis.
        """
        self.config = config
        self.since = since
        self.since_filter: Optional[Set[str]] = None
        self.deleted_files: Set[str] = set()
        self.stats = CodebaseStats()
        self.toc_entries: List[FileEntry] = []
        self.content_buffer: List[str] = []
        self.formatter = MarkdownFormatter()
        self._seen: Set[str] = set()
        # {key: hash of the text in the snapshot, or None if it isn't all of the
        # original file, so that `--rebuild` won't recognize it}
        self._contents: Dict[str, Optional[int]] = {}
        self._walk_from(os.curdir)
        self._not_used: Dict[str, str] = {}  # {path given: why it is not used}
        self._excluded_names: List[str] = []
        # {pattern to compare: pattern as given}. An absolute pattern may go
        # through a link to the project, as $PWD does with /tmp on macOS.
        self._patterns = {pattern: pattern for pattern in config.exclude_patterns}
        self._has_absolute_pattern = False
        for pattern in filter(os.path.isabs, config.exclude_patterns):
            self._patterns.setdefault(os.path.abspath(path_from_here(pattern)), pattern)
            self._has_absolute_pattern = True
        self._used_patterns: Set[str] = set()

        # Compression (v4.5) — initialised once so parsers load a single time
        self.compressor = None
        if config.compress:
            from .compressor import CodeCompressor
            self.compressor = CodeCompressor(config.extensions, config.compress_level)
        # {what the compression did not do: paths, for stderr}
        self._not_compressed: Dict[str, List[str]] = {}

    def _walk_from(self, path: str) -> None:
        """
        Start from one of the paths given. The walk keeps the paths as they
        are given, since the exclusion patterns are compared with them: with an
        absolute path, a pattern may be absolute too. For anything else, see
        `_path_from_here`.
        """
        self._given, self._from_here = path, path_from_here(path)

    def _path_from_here(self, path: str) -> str:
        """The path of a file or directory met in the walk, relative to the
        current directory if it is in it: see `paths.path_from_here`."""
        return os.path.join(self._from_here, os.path.relpath(path, self._given))

    def _key(self, path: str) -> str:
        return file_key(self._path_from_here(path))

    def _is_new(self, path: str) -> bool:
        """
        Whether a file or directory is met for the first time: with `. src`,
        src/ is met twice. A file has one place in a snapshot. Given twice, an
        LLM may edit one copy only, and `--rebuild` can't tell which is right.
        """
        key = os.path.normcase(self._key(path))
        if key in self._seen:
            return False
        self._seen.add(key)
        return True

    def _excluded_by(self, path: str) -> Optional[str]:
        """
        The pattern that excludes a file or directory met in the walk, or None.
        The directories above it were compared when they were met. Those above
        a path given by the user never are.
        """
        absolute = os.path.abspath(self._path_from_here(path)) if self._has_absolute_pattern else ""
        excluding = [self._patterns[pattern] for pattern in excluding_patterns(
            path, list(self._patterns), above=os.path.dirname(path), absolute=absolute)]
        self._used_patterns.update(excluding)
        return excluding[0] if excluding else None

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

    def _paths_to_walk(self) -> List[str]:
        """The paths given, without those that are missing or excluded. A file
        given by its own path is never excluded."""
        paths = []
        for given in self.config.paths:
            path = str(Path(given)) if given else given
            if path:
                self._walk_from(path)
            if not os.path.exists(path):
                self._not_used[given] = "not found"
                self.stats.missing_paths.append(file_key(path_from_here(path)) if path else '""')
            elif os.path.isdir(path) and (pattern := self._excluded_by(path)):
                self._not_used[given] = f'excluded by the pattern "{pattern}"'
            else:
                paths.append(path)
        return paths

    def _why_nothing(self) -> str:
        """Why there is no file to assemble, with the paths as they were given."""
        walked = [path for path in self.config.paths if path not in self._not_used]

        def some(items: List[str]) -> str:
            return ", ".join(items[:5]) + (f" and {len(items) - 5} more" if len(items) > 5 else "")

        reasons = [f'"{path}" {reason}' for path, reason in self._not_used.items()]
        if self.stats.skipped_files:
            reasons.append(f"left out: {some(self.stats.skipped_files)}")
        elif walked:
            reason = (f"no {some(self.config.extensions + self.config.exact_filenames)} file in "
                      + some([f'"{path}"' for path in walked]))
            if self._excluded_names:
                reason += f" (excluded: {some(self._excluded_names)})"
            reasons.append(reason)
        return f"No file to assemble, so nothing was written: {'; '.join(reasons)}"

    def _collect_all_files(self, paths: List[str]) -> Set[str]:
        """Collect all candidate files without processing them."""
        result: Set[str] = set()
        for path in paths:
            self._walk_from(path)
            if os.path.isfile(path):
                if self._matches_file(Path(path)):
                    result.add(os.path.abspath(self._path_from_here(path)))
            elif os.path.isdir(path):
                self._collect_dir(path, result)
        return result

    def _collect_dir(self, dir_path: str, result: Set[str]) -> None:
        """Recursively traverse a directory to collect file paths."""
        try:
            for item in sorted(Path(dir_path).iterdir(), key=lambda p: p.name.lower()):
                if self._excluded_by(str(item)):
                    continue
                if item.is_file() and self._matches_file(item):
                    result.add(os.path.abspath(self._path_from_here(str(item))))
                elif item.is_dir() and self.config.recursive:
                    self._collect_dir(str(item), result)
        except PermissionError:
            pass

    def _matches_file(self, filepath: Path) -> bool:
        """Check if a file matches configured extensions or exact filenames."""
        name = filepath.name
        if any(name.endswith(ext) for ext in self.config.extensions):
            return True
        if name in self.config.exact_filenames:
            return True
        return False

    def process_file(self, file_path: str, depth: int = 0) -> bool:
        """
        Process a single file and add its content to the buffer.
        Handles large files by truncating them if configured.
        When compression is active, reduces content to its map.
        """
        if (self.since_filter is not None
                and os.path.abspath(self._path_from_here(file_path)) not in self.since_filter):
            return False
        if not self._is_new(file_path):
            return False
        key = self._key(file_path)

        try:
            # The hash must be the one of the content that goes in the
            # snapshot. If the file is edited while the assembly runs and
            # the new hash sits next to the old content, --since never
            # reports the edit: hash the very bytes that are decoded, or,
            # for a truncated file, hash it before reading it.
            size_bytes = os.path.getsize(file_path)
            size_mb = size_bytes / (1024 * 1024)
            content = ""
            file_format = {}
            is_truncated = False

            if size_mb > self.config.max_file_size_mb:
                if self.config.truncate_large_files:
                    limit = self.config.truncation_limit_lines
                    digest = file_sha256(file_path)
                    source = read_source_head(file_path, limit)
                    self._report_doubt(file_path, source)
                    content = source.text + (
                        f"\n\n# ... [TRUNCATED] ...\n"
                        f"# Content truncated because > {self.config.max_file_size_mb}MB.\n"
                        f"# Only the first {limit} lines are shown for context."
                    )
                    is_truncated = True
                    if self.config.show_progress:
                        print(f"  {EMOJI['warning']}  Truncated (too large): {Path(file_path).name}")
                else:
                    self.stats.skip_file(key, f"too large: {size_mb:.1f}MB")
                    return False
            else:
                data = Path(file_path).read_bytes()
                digest = bytes_sha256(data)
                source = decode_source(data)
                content, file_format = source.text, source.format
                self._report_doubt(file_path, source)
                self._warn_about_line_endings(file_path, file_format)

        except UnrestorableSourceError as e:
            warn(f"{_display_path(file_path)}: left out of the snapshot: {e}.")
            self.stats.skip_file(key, str(e))
            return False
        except OSError as e:
            # str(e) holds the path as the system knows it: for stderr only
            warn(f"{_display_path(file_path)}: left out of the snapshot: {e}.")
            self.stats.skip_file(key, f"read error: {e.strerror or type(e).__name__}")
            return False

        is_map = False
        if self.compressor is not None and not self.compressor.is_data(content, file_path):
            if is_truncated:  # half a function can't be parsed
                self._report_compression(file_path, "too large: cut instead")
            else:
                compressed = self.compressor.map(content, file_path)
                content = compressed.text
                is_map = not compressed.whole
                self._report_compression(file_path, compressed.whole, compressed.partial)
        is_whole = content == source.text and file_format.get("eol") != "mixed"

        line_count = count_lines(content)
        md_block = self.formatter.format_file_block(
            file_path=key, content=content, depth=depth,
            size_bytes=size_bytes, line_count=line_count
        )

        self.content_buffer.append(md_block)
        self._contents[key] = hash(content) if is_whole else None
        self.stats.add_file(get_file_extension(file_path), line_count, size_bytes)
        self.stats.update_largest_file(file_path, size_bytes)
        self.toc_entries.append(FileEntry(
            path=file_path, key=key, type='file', depth=depth,
            size_bytes=size_bytes, line_count=line_count, sha256=digest, format=file_format
        ))

        if self.config.show_progress and not is_truncated:
            compress_tag = " [compressed]" if is_map else ""
            print(f"  {EMOJI['success']} {Path(file_path).name} ({line_count:,} lines{compress_tag})")

        return True

    def _report_compression(
            self, file_path: str, whole: Optional[str], partial: bool = False) -> None:
        """A file that `--compress` leaves whole must not pass for a map, nor a
        body that is left for one that matters."""
        if whole:
            self.stats.whole_files.append(f"`{self._key(file_path)}`: {whole}")
            what = f"Not compressed, {whole}"
        elif partial:
            self.stats.partial_files.append(f"`{self._key(file_path)}`")
            what = "Compressed, but the parser did not understand everything in"
        else:
            return
        self._not_compressed.setdefault(what, []).append(_display_path(file_path))

    def _report_doubt(self, file_path: str, source: SourceText) -> None:
        """
        Say, on stderr and in the snapshot, that a text may be wrong. An
        encoding that is certain is only reported on stderr.
        """
        doubt = describe_doubt(source)
        encoding = source.format.get("encoding", "utf-8")
        if doubt:
            warn(f"{_display_path(file_path)}: {doubt}.")
            self.stats.doubt_file(self._key(file_path), doubt)
        elif not encoding.startswith("utf-8"):
            warn(f"{_display_path(file_path)}: not UTF-8, read as {encoding}, as the file says.")

    @staticmethod
    def _warn_about_line_endings(file_path: str, file_format: Dict[str, Any]) -> None:
        if file_format.get("eol") == "mixed":
            warn(f"{_display_path(file_path)}: mixed line endings, a snapshot can't say which "
                 f"line has which: a rebuild will use {file_format['main_eol'].upper()} "
                 "throughout.")

    def process_readme(self, dir_path: str, depth: int = 0) -> bool:
        """Process README file if it exists in the directory for context."""
        for readme_name in README_FILENAMES:
            readme_path = os.path.join(dir_path, readme_name)
            if os.path.exists(readme_path) and not self._excluded_by(readme_path):
                try:
                    source = read_context(readme_path)
                except OSError:
                    continue
                self._report_doubt(readme_path, source)
                self.content_buffer.append(self.formatter.format_readme_context(source.text, depth))
                if self.config.show_progress:
                    print(f"  {EMOJI['readme']}  README found: {readme_name}")
                return True
        return False

    def process_directory(self, dir_path: str, depth: int = 0) -> None:
        """Process a directory recursively."""
        current_path = Path(dir_path)
        if self.config.show_progress:
            print(f"{'  ' * depth}{EMOJI['folder']} {current_path.name}")

        try:
            if self.config.include_readmes:
                self.process_readme(str(current_path), depth)

            items = sorted(current_path.iterdir(), key=lambda p: p.name.lower())
            for item in items:
                if self._excluded_by(str(item)):
                    if item.is_dir():
                        self._excluded_names.append(f"{item.name}/")
                    elif self._matches_file(item):
                        self._excluded_names.append(item.name)
                    continue
                if item.is_file() and self._matches_file(item):
                    self.process_file(str(item), depth)
                elif item.is_dir() and self.config.recursive and self._is_new(str(item)):
                    self.content_buffer.append(self.formatter.format_directory_header(str(item), depth))
                    self.toc_entries.append(FileEntry(path=str(item), type='dir', depth=depth))
                    self.process_directory(str(item), depth + 1)
        except PermissionError:
            self.stats.skip_file(self._key(str(current_path)), "permission denied")

    def assemble(self) -> str:
        """
        Assemble the complete codebase into a single Markdown string.

        Raises ValueError if there is no file to assemble: an empty snapshot is
        the sign of a mistake, and must not replace a good one. An empty delta
        is a result, as long as one of the paths exists.
        """
        delta_summary = ""
        paths = self._paths_to_walk()
        if len(self.stats.missing_paths) == len(self.config.paths):
            raise ValueError(self._why_nothing())
        if self.since is not None:
            if not os.path.isfile(self.since):
                raise FileNotFoundError(f"--since: snapshot not found: {self.since}")
            from .delta import compute_delta, format_delta_summary
            all_files = self._collect_all_files(paths)
            # One read of the snapshot: compute_delta may hash every file,
            # and warns on stderr when it has to guess.
            delta = compute_delta(self.since, all_files)
            files_to_assemble = delta.modified | delta.added
            self.deleted_files = delta.deleted
            self.since_filter = files_to_assemble
            delta_summary = format_delta_summary(
                delta.modified, delta.added, delta.deleted, delta.note)

            if self.config.show_progress:
                print(f"\n{EMOJI['mag']} Delta mode: {len(files_to_assemble)} file(s) changed")

        if self.config.show_progress:
            compress_info = f" (compress={self.config.compress_level})" if self.config.compress else ""
            print(f"\n{EMOJI['rocket']} Starting assembly{compress_info}...\n")

        for path in paths:
            self._walk_from(path)
            if os.path.isfile(path):
                if self._matches_file(Path(path)):
                    self.process_file(path)
            elif os.path.isdir(path):
                # A top-level `paths` entry never got its own header before —
                # only subdirectories *found inside* one did (see
                # process_directory()'s `elif item.is_dir()` branch below).
                # A directory like "src" that happens to contain exactly one
                # subdirectory ("code_assembler") looked fine by accident,
                # since that child's header appeared at the same depth a
                # top-level header would have. But "examples" or "tests" —
                # files directly inside, no subdirectory — produced no
                # header at all: their files spilled into the flat top
                # level of the TOC with no indication of origin. Two
                # same-named files in different top-level paths (both
                # projects' `__init__.py`, for instance) then showed up as
                # visually identical TOC entries, even though the real
                # metadata manifest and each file's own content header
                # always kept the full, correct, distinguishing path.
                if not self._is_new(path):
                    continue
                self.content_buffer.append(self.formatter.format_directory_header(path, 0))
                self.toc_entries.append(FileEntry(path=path, type='dir', depth=0))
                self.process_directory(path, depth=1)

        if self.since is None and self.stats.total_files == 0:
            raise ValueError(self._why_nothing())
        for path, reason in self._not_used.items():
            warn(f'"{path}" {reason}.')
        for what, files in self._not_compressed.items():
            more = f" and {len(files) - 10} more, named in the snapshot" if len(files) > 10 else ""
            warn(f"{what}: {', '.join(files[:10])}{more}.")

        full_content = "".join(self.content_buffer)
        self.stats.total_chars = len(full_content)
        self.stats.estimated_tokens = estimate_tokens(full_content)

        toc = self.formatter.generate_toc(self.toc_entries)
        analyzer = ArchitectureAnalyzer(self.toc_entries, self.stats)
        archi_data = analyzer.analyze_data()
        architecture_md = self.formatter.render("components/architecture.md.j2", archi_data)

        header = self.formatter.generate_header(self.stats, self.config, toc, architecture_md)
        if delta_summary:
            header = header.replace("---", f"{delta_summary}\n\n---", 1)

        # Generated separately from generate_header() and prepended only
        # here, i.e. after the delta_summary substitution above: this
        # block starts and ends with its own "---" delimiters, and doing
        # the substitution first (on `header` alone) guarantees it can
        # never mistake the frontmatter's own "---" for the header's.
        frontmatter = self.formatter.generate_frontmatter(
            self.stats.total_files, self.stats.estimated_tokens,
            description=self.config.description,
        )

        document = frontmatter + header + "\n\n" + full_content
        reader = SnapshotReader(document, lambda key, text: hash(text) == self._contents[key])
        reader.read(list(self._contents))
        metadata_block = self.formatter.generate_metadata_block(
            self.toc_entries, reader.quoted, reader.copies, reader.blocks)

        if self.config.show_progress:
            self._print_summary()

        return document + metadata_block

    def _print_summary(self) -> None:
        """Print assembly summary to console."""
        from .utils import format_file_size, format_number
        print(f"\n{EMOJI['success']} Assembly completed!")
        print(f"\n{EMOJI['chart']} Summary:")
        print(f"   {EMOJI['file']} Files: {format_number(self.stats.total_files)}")
        print(f"   {EMOJI['mag']} Lines: {format_number(self.stats.total_lines)}")
        print(f"   {EMOJI['floppy']} Size: {format_file_size(self.stats.total_chars)}")
        print(f"   {EMOJI['target']} Tokens: ~{format_number(self.stats.estimated_tokens)}")
        if self.config.compress:
            print(f"   {EMOJI['recycle']} Compression: {self.config.compress_level}")


def assemble_codebase(
        paths: List[str],
        extensions: List[str],
        exclude_patterns: Optional[List[str]] = None,
        output: str = "codebase.md",
        since: Optional[str] = None,
        **kwargs
) -> str:
    """Main entry point function to assemble a codebase."""
    assembler = _assembler_for(
        paths=paths, extensions=extensions, exclude_patterns=exclude_patterns,
        output=output, since=since, **kwargs)
    content = _assemble_to_file(assembler)
    _warn_about_patterns(assembler.unused_patterns())
    return content


def _warn_about_patterns(unused: List[str], where: str = "") -> None:
    for pattern in unused:
        warn(f'{where}the exclusion pattern "{pattern}" excluded nothing.')


def _assembler_for(
        output: str = "codebase.md", since: Optional[str] = None,
        exclude_patterns: Optional[List[str]] = None, **kwargs) -> CodebaseAssembler:
    if 'output_file' in kwargs:
        output = kwargs.pop('output_file')
    return CodebaseAssembler(AssemblerConfig(
        exclude_patterns=exclude_patterns or [], output_file=output, **kwargs), since=since)


def _assemble_to_file(assembler: CodebaseAssembler) -> str:
    from .file_io import write_file_content

    config = assembler.config
    content = assembler.assemble()
    if not write_file_content(config.output_file, content):
        raise OSError(f"Failed to write output file: {config.output_file}")
    if config.show_progress:
        print(f"\n{EMOJI['floppy']} Saved: {config.output_file}\n")
    return content


def assemble_modules(config_data: dict) -> Dict[str, Dict[str, str]]:
    """
    Batch-assemble every module declared under a "modules" key
    (docs/MODULES_SPEC.md §2-4, §6-7, §9-10).

    Two phases, both required to satisfy §9's batch-consistency guarantee
    ("every module's siblings and generated_at are computed from the same,
    complete batch"):

    Phase 1 assembles every module in turn via the normal, already-tested
    `assemble_codebase()` — each is written to disk once, with an ordinary
    single-module frontmatter that doesn't yet know about the rest of the
    batch (no `module`/`depends_on`/`siblings`). One module's runtime
    failure (bad path, permission error) is recorded and does NOT abort
    the batch (§10) — this is the only phase where partial failure can
    occur.

    Phase 2 runs only after every module in phase 1 has been attempted, so
    every *successful* module's name, output filename, description, and
    token count are all known at once. For each successful module, its
    frontmatter is regenerated — this time with `module`, `depends_on`,
    and a `siblings` entry for every other successful module — and spliced
    onto the front of the file already written in phase 1, replacing the
    incomplete one. A single shared `generated_at`, computed once here,
    is used for every module's regenerated frontmatter, rather than each
    drifting by the few milliseconds between per-module writes.

    A pragmatic implementation choice, not a literal reading of §9's step
    ordering: rather than deferring every write until the whole batch is
    known (which would need `assemble_codebase()` itself split into a
    "compute" and a "write" phase — a deeper change to an engine already
    validated through several rounds this session), each module is
    written once in phase 1 and its frontmatter is corrected in phase 2.
    From the caller's perspective the result is the same — no module is
    left with stale sibling data once `assemble_modules()` returns — and
    no already-tested single-module code path is touched to get there.

    Returns a summary, not file content — there is no single string to
    hand back for N output files:
        {"succeeded": {module_name: output_path, ...},
         "failed":    {module_name: error_message, ...}}
    """
    from .config import resolve_module_configs
    from .formatters import MarkdownFormatter

    resolved = resolve_module_configs(config_data)  # raises on any static error

    succeeded: Dict[str, str] = {}
    failed: Dict[str, str] = {}
    # name -> {output, description, depends_on, tokens, total_files} for
    # every module that made it through phase 1 — the raw material phase 2
    # needs to build each other module's `siblings` entry.
    batch_info: Dict[str, dict] = {}
    # Patterns of the root that excluded nothing in any module so far
    unused: Optional[List[str]] = None

    # --- Phase 1: assemble every module -------------------------------
    for name, module_config in resolved.items():
        module_config = dict(module_config)  # don't mutate the resolved dict
        assembler = None
        try:
            paths = module_config.pop("paths")
            # assemble_codebase() only warns about a missing path if another
            # one exists. In a batch, §10 makes any missing path a failure of
            # its module.
            missing = [p for p in paths if not Path(p).exists()]
            if missing:
                raise FileNotFoundError(f"path(s) not found: {', '.join(missing)}")
            output = module_config.pop("output")
            depends_on = module_config.pop("depends_on", [])
            description = module_config.get("description")

            assembler = _assembler_for(paths=paths, output=output, **module_config)
            _assemble_to_file(assembler)

            written = Path(output).read_text(encoding='utf-8')
            total_files = frontmatter_int(written, "files") or 0
            estimated_tokens = frontmatter_int(written, "tokens_estimate") or 0

            succeeded[name] = output
            batch_info[name] = {
                "output": output,
                "description": description,
                "depends_on": depends_on,
                "total_files": total_files,
                "tokens": estimated_tokens,
            }
        except Exception as e:
            failed[name] = str(e)
        if assembler is not None:
            if "exclude_patterns" in config_data["modules"][name]:
                _warn_about_patterns(assembler.unused_patterns(), f'module "{name}": ')
            else:
                unused = [pattern for pattern in assembler.unused_patterns()
                          if unused is None or pattern in unused]
    _warn_about_patterns(unused or [])

    # --- Phase 2: patch every successful module's frontmatter ----------
    # One shared timestamp for the whole batch (§9) — computed once, not
    # per module, so every frontmatter written in this phase agrees.
    batch_generated_at = datetime.now().isoformat(timespec="seconds")
    formatter = MarkdownFormatter()
    frontmatter_re = re.compile(r'\A---\n.*?\n---\n', re.DOTALL)

    for name, info in batch_info.items():
        siblings = [
            {
                "module": other,
                "file": os.path.basename(other_info["output"]),
                "description": other_info["description"],
                "tokens": other_info["tokens"],
            }
            for other, other_info in batch_info.items() if other != name
        ]
        new_frontmatter = formatter.generate_frontmatter(
            info["total_files"], info["tokens"],
            description=info["description"],
            module=name,
            depends_on=info["depends_on"],
            siblings=siblings,
            generated_at=batch_generated_at,
        )
        output_path = Path(info["output"])
        content = output_path.read_text(encoding='utf-8')
        patched = frontmatter_re.sub(lambda _match: new_frontmatter, content, count=1)
        output_path.write_text(patched, encoding='utf-8')

    return {"succeeded": succeeded, "failed": failed}


def assemble_from_config(
        config_file: str,
        since: Optional[str] = None,
        **cli_overrides
):
    """
    Assemble codebase using a JSON configuration file.

    CLI flags passed as keyword arguments take precedence over values
    in the JSON config file. This allows combining --config with flags
    like --compress without modifying the config file. Except for
    `exclude_patterns`, added to those of the file: replacing them would
    let out what the file excludes.

    Returns the assembled Markdown content (str) for a normal, single-
    output config. Returns a batch summary dict instead — see
    `assemble_modules()` — when the config contains a top-level "modules"
    key (docs/MODULES_SPEC.md §2). Callers that need to tell the two apart
    (e.g. the CLI) should check `isinstance(result, dict)`.

    Example:
        assemble_from_config("config.json", since="prev.md", compress=True)
    """
    import json
    with open(config_file, 'r', encoding='utf-8') as f:
        config_data = json.load(f)

    # Normalise output key
    if 'output_file' in config_data and 'output' not in config_data:
        config_data['output'] = config_data.pop('output_file')
    elif 'output_file' in config_data:
        config_data.pop('output_file')

    if "modules" in config_data:
        # §11: delta mode is not meaningful across a batch of N independent
        # snapshots — refuse explicitly rather than guessing which module
        # --since was meant for.
        if since is not None:
            raise ValueError(
                '--since is not supported with a "modules" config — run it '
                'against a single module\'s own output file instead'
            )
        # Same reasoning for CLI overrides (--compress, --exclude, a path, …):
        # silently applying them to every module, or to none, would both be
        # guesses. A module that wants --compress declares "compress": true
        # itself (or inherits it from the config root, per §3).
        if cli_overrides:
            raise ValueError(
                f'CLI overrides ({", ".join(cli_overrides)}) are not supported '
                'with a "modules" config — set these keys in the JSON itself, '
                'at the root or per module'
            )
        return assemble_modules(config_data)

    # CLI overrides win over JSON values — only apply truthy/explicit values
    # so that a bare --compress=False doesn't accidentally disable JSON compress:true
    for key, value in cli_overrides.items():
        if value is not None:
            if key == "exclude_patterns":
                value = [*(config_data.get(key) or []), *value]
            config_data[key] = value

    return assemble_codebase(since=since, **config_data)