"""
Markdown formatters for Code Assembler Pro using Jinja2 templates.

This module handles the transformation of analyzed codebase data into
structured Markdown, including the generation of a hidden metadata block
for delta analysis.
"""
import json
import re
import os
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional

from jinja2 import Environment, FileSystemLoader

from .config import FileEntry, CodebaseStats, AssemblerConfig
from .constants import LANGUAGE_MAP, EMOJI, REBUILD_VERSION, REPO_URL, __version__
from .paths import file_key
from .snapshot import GUARD, fence_for, metadata_check
from .utils import slugify_path, format_file_size, format_number, file_sha256


def _modification_date(path: str) -> str:
    """Date of a file to the minute; empty if it is gone since it was read."""
    try:
        return datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return ""


# What JSON leaves as it is, and YAML reads otherwise: controls, line and
# paragraph separators, byte order mark
_NOT_IN_YAML_RE = re.compile("[\x7f-\x9f\u2028\u2029\ufeff]")


def _yaml_text(text: str) -> str:
    """A text in double quotes, that a YAML parser reads back as it is: `yes`,
    `123` or `a: b` stay texts, and an emoji stays one character."""
    return _NOT_IN_YAML_RE.sub(lambda found: f"\\u{ord(found.group()):04x}",
                               json.dumps(text, ensure_ascii=False))


class MarkdownFormatter:
    """Handles formatting of content into Markdown using Jinja2."""

    def __init__(self):
        """Initialize Jinja2 environment and global variables."""
        template_dir = Path(__file__).parent / "templates"

        if not template_dir.exists():
            raise FileNotFoundError(
                f"Templates directory not found: {template_dir}\n"
                f"If installed via .whl, ensure templates are included in package_data."
            )

        self.env = Environment(
            loader=FileSystemLoader(template_dir),
            trim_blocks=True,
            lstrip_blocks=True,
            keep_trailing_newline=True
        )

        self.env.globals.update({
            "format_number": format_number,
            "format_file_size": format_file_size,
            "now": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "version": __version__,
            "emoji": EMOJI
        })

    def render(self, template_name: str, data: Dict[str, Any]) -> str:
        """
        Helper to render a template with data.

        Args:
            template_name: Name of the .j2 template file.
            data: Dictionary of variables for the template.
        """
        template = self.env.get_template(template_name)
        return template.render(**data)

    def _detect_language(self, file_path: str) -> str:
        """
        Detect the programming language for syntax highlighting.
        Checks extensions first, then falls back to exact filenames.
        """
        path_obj = Path(file_path)
        ext = path_obj.suffix.lower()
        filename = path_obj.name.lower()

        # 1. Try by extension
        lang = LANGUAGE_MAP.get(ext, "text")

        # 2. Fallback for special filenames if lang is still 'text'
        if lang == "text":
            if filename == "dockerfile":
                lang = "dockerfile"
            elif filename == "makefile":
                lang = "makefile"
            elif filename == "procfile":
                lang = "ruby"
            elif filename.startswith(".env"):
                lang = "bash"
            elif filename == "cmakelists.txt":
                lang = "cmake"

        return lang

    def format_file_block(self, file_path: str, content: str, depth: int = 0,
                          size_bytes: int = 0, line_count: int = 0) -> str:
        """Format a file's content using the file_block template."""
        lang = self._detect_language(file_path)  # Utilisation de la nouvelle méthode

        data = {
            "header_level": "#" * (2 + depth),
            "filename": Path(file_path).name,
            "anchor": slugify_path(file_path),
            "path": file_path,
            "size": format_file_size(size_bytes),
            "lines": format_number(line_count),
            "lang": lang,
            "fence": fence_for(content),
            "content": content
        }
        return self.render("components/file_block.md.j2", data)

    def format_directory_header(self, dir_path: str, depth: int = 0) -> str:
        """Format a directory header."""
        header_level = "#" * (1 + depth)
        dirname = Path(dir_path).name or "."
        return f'{header_level} `{dirname}/`\n\n'

    def format_readme_context(self, readme_content: str, depth: int = 0) -> str:
        """Format README content using the readme_context template."""
        data = {
            "header_level": "#" * (1 + depth),
            "content": readme_content
        }
        return self.render("components/readme_context.md.j2", data)

    def generate_toc(self, entries: List[FileEntry]) -> str:
        """Generate table of contents using the toc template."""
        toc_data = []
        for e in entries:
            toc_data.append({
                "depth": e.depth,
                "is_directory": e.is_directory,
                "is_file": e.is_file,
                "name": e.name,
                "anchor": slugify_path(e.path),
                "size": format_file_size(e.size_bytes) if e.is_file else "",
                "lines": format_number(e.line_count) if e.is_file else "",
                "mtime": _modification_date(e.path) if e.is_file else "",
            })

        return self.render("components/toc.md.j2", {"entries": toc_data})

    def generate_stats_table(self, stats: CodebaseStats, config: AssemblerConfig) -> str:
        """Generate statistics table using the stats_table template."""
        largest_file_name = "N/A"
        largest_file_size = "N/A"

        if stats.largest_file:
            largest_file_name = Path(stats.largest_file[0]).name
            largest_file_size = format_file_size(stats.largest_file[1])

        clean_extensions = sorted(list(set(
            ext.replace('*', '').lstrip('.') for ext in config.extensions
        )))

        data = {
            "total_files": format_number(stats.total_files),
            "total_lines": format_number(stats.total_lines),
            "total_chars": format_number(stats.total_chars),
            "estimated_tokens": format_number(stats.estimated_tokens),
            "extensions": clean_extensions,
            "largest_file_name": largest_file_name,
            "largest_file_size": largest_file_size,
            "max_depth": stats.max_depth,
            "paths": config.paths,
            "exclude_patterns": config.exclude_patterns[:10],
            "missing_paths": stats.missing_paths,
            "skipped_files": stats.skipped_files,
            "skipped_directories": stats.skipped_directories,
            "doubtful_files": stats.doubtful_files,
            "whole_files": stats.whole_files,
            "partial_files": stats.partial_files,
        }
        return self.render("components/stats_table.md.j2", data)

    def generate_header(
            self, stats: CodebaseStats, config: AssemblerConfig, toc: str, arch_md: str,
            compressed: int = 0) -> str:
        """Generate complete document header using the main_header template."""
        data = {
            "now_short": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "toc": toc,
            "architecture": arch_md,
            "total_files": format_number(stats.total_files),
            "estimated_tokens": format_number(stats.estimated_tokens),
            "skipped_count": len(stats.skipped_files),
            "stats_table": self.generate_stats_table(stats, config),
            "compressed": compressed,
        }
        return self.render("main_header.md.j2", data)

    def generate_frontmatter(
            self,
            total_files: int,
            estimated_tokens: int,
            description: Optional[str] = None,
            module: Optional[str] = None,
            depends_on: Optional[List[str]] = None,
            siblings: Optional[List[Dict[str, Any]]] = None,
            generated_at: Optional[str] = None,
    ) -> str:
        """
        Generate a small YAML frontmatter block for the very top of the
        document — loosely inspired by Google's Open Knowledge Format
        (OKF) conventions, kept intentionally minimal since this remains
        a single portable file, not an OKF multi-file bundle.

        Deliberately rendered as its own template, separate from
        `generate_header` / `main_header.md.j2`: that template's first
        bare "---" is the anchor `assemble()` replaces to inject
        `delta_summary`. Prepending a block that starts and ends with
        "---" directly inside that template would shift which "---" is
        the first one in the document and silently misplace the delta
        summary. Kept as a standalone block, added by the caller after
        the delta substitution has already run on the header alone.

        Takes raw `total_files` / `estimated_tokens` ints rather than a
        `CodebaseStats` instance: docs/MODULES_SPEC.md §9 regenerates a
        module's frontmatter a second time, once every module in a batch
        is known, to fill in `siblings` — at that point there is no live
        `CodebaseStats` object around any more, only the numbers already
        written into the module's own first-pass frontmatter. Numeric
        fields are rendered raw (no thousands separators) since this
        block is meant to be machine-parsed as YAML, not read as prose.

        Every name and free text is written by `_yaml_text`. `description`
        is omitted from the frontmatter entirely when not set — so
        a run that doesn't use it produces byte-for-byte the same
        frontmatter as before this field existed (§5, §12).

        `module` / `depends_on` / `siblings` are only meaningful inside a
        "modules" batch (§7) and are rendered only when `module` is set —
        a normal, non-batch run's frontmatter is therefore also unaffected
        by these params existing. Each `siblings` entry is a dict with
        `module`, `file`, `description` (may be empty), `tokens`.

        `generated_at` defaults to "now" if not given — but every module
        in one batch must share a single, identical value (computed once
        by the caller) rather than each drifting by the few milliseconds
        between per-module regenerations, per §9's batch-consistency
        guarantee.
        """
        siblings_data = None
        if siblings:
            siblings_data = [
                {
                    "module": _yaml_text(s["module"]),
                    "file": _yaml_text(s["file"]),
                    "description_yaml": _yaml_text(s.get("description") or ""),
                    "tokens": s["tokens"],
                }
                for s in siblings
            ]
        data = {
            "repo_url": REPO_URL,
            "rebuild_version": REBUILD_VERSION,
            "now_iso": generated_at or datetime.now().isoformat(timespec="seconds"),
            "total_files": total_files,
            "estimated_tokens": estimated_tokens,
            "description_yaml": _yaml_text(description) if description else None,
            "module": _yaml_text(module) if module else None,
            "depends_on": [_yaml_text(name) for name in depends_on or []],
            "siblings": siblings_data,
        }
        return self.render("components/frontmatter.md.j2", data)

    def generate_metadata_block(
            self, entries: List[FileEntry], quoted: Optional[List[str]] = None,
            copies: Optional[Dict[str, int]] = None, blocks: Optional[List[str]] = None,
            deleted: Optional[List[str]] = None,
            partial: Optional[Dict[str, str]] = None) -> str:
        """
        Generate a hidden JSON metadata block at the end of the Markdown file.

        `files` maps the key of every file of the document (see paths.py) to
        its modification time. None may be missing: `--rebuild` and `--since`
        only know the files listed here.

        `hashes` maps the same keys to "sha256:<hex>" of each source
        file's bytes. It is what `--since` compares: dates recorded to the
        minute missed an edit saved within the same minute, and flagged a
        `touch` as a change. `files` keeps the dates alongside, for
        readers of 4.7 snapshots and until the roadmap removes them.

        `formats` maps a key to what its text here doesn't say: line
        endings, encoding (see file_io.SourceText). Only for files that are
        not UTF-8 with LF endings, but the key itself is always written:
        without it, `--rebuild` takes the snapshot for one made by 4.7,
        which didn't record formats.

        `quoted`, `copies` and `blocks` are about the examples in the READMEs
        shown for context, which are not fenced: see snapshot.SnapshotReader.read.
        They are only there when needed. So is `deleted`, the keys of the files
        that a delta says are gone: its header only shows the first of them.

        `partial` is {key: "map" or "cut"} for the files whose block is not
        all of them: `--rebuild` doesn't write those.

        `check` is the hash of all the rest: an LLM may take a file it forgot
        out of the list, and nothing else would tell.
        """
        meta_files = {}
        meta_hashes = {}
        meta_formats = {}

        for e in entries:
            if e.is_file:
                key = e.key or file_key(e.path)
                meta_files[key] = _modification_date(e.path)
                # Normally taken by process_file() before it read the file
                meta_hashes[key] = e.sha256 or file_sha256(e.path)
                if e.format:
                    meta_formats[key] = e.format

        metadata = {
            "version": __version__,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "files": meta_files,
            "hashes": meta_hashes,
            "formats": meta_formats,
        }
        if quoted:
            metadata["quoted"] = quoted
        if copies:
            metadata["copies"] = copies
        if blocks:
            metadata["blocks"] = " ".join(blocks)  # there may be hundreds of them
        if deleted:
            metadata["deleted"] = deleted
        if partial:
            metadata["partial"] = partial
        metadata["check"] = metadata_check(metadata)

        # Wrap the JSON string in an HTML comment to keep it invisible in UI/Renderers
        # indent=2 makes it readable for debugging in raw text mode
        block = f"<!-- CODE_ASSEMBLER_METADATA\n{json.dumps(metadata, indent=2)}\n-->"
        return f"\n\n{GUARD}\n{block}"
