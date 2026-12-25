"""
Command Line Interface (CLI) for Code Assembler Pro.

This module serves as the main entry point for the application. It handles
argument parsing and dispatches execution to the appropriate engine:
1. Assembly Engine: Consolidates code into Markdown (Direct or Config mode).
2. Rebuild Engine: Reconstructs a project from a Markdown snapshot.
3. Interactive Engine: Guided wizard for configuration.

New in v4.4.0:
    - --rebuild: Restore project structure from a .md file.
    - --clip: Direct copy to system clipboard.
    - --since: Incremental updates based on previous snapshots.

New in v4.5.2:
    - --compress / -z: Reduce files to signatures + docstrings only.
    - --compress-level: Control compression depth.
    - CLI flags (--compress, --since) now work when combined with --config.
      Since v4.8.0, all of them do.
"""

import argparse
import json
import sys
from typing import Any, Dict, List, Optional

from .archive import ZipResult, archive_output, assemble_zip
from .constants import (
    __version__,
    DEFAULT_MAX_FILE_SIZE_MB,
    DEFAULT_EXCLUDE_PATTERNS,
    EMOJI
)
from .core import assemble_codebase, assemble_from_config
from .utils import warn


# Options that change what a config says: {name in the parser: key of the config}
_CONFIG_KEYS = {
    "paths": "paths",
    "extensions": "extensions",
    "output": "output",
    "exclude_patterns": "exclude_patterns",
    "recursive": "recursive",
    "include_readmes": "include_readmes",
    "use_default_excludes": "use_default_excludes",
    "max_size": "max_file_size_mb",
    "compress": "compress",
    "compress_level": "compress_level",
    "description": "description",
    "zip": "zip",
}


def _show_excludes() -> None:
    """Print the default exclusion patterns to stdout."""
    print(f"\n{EMOJI['mag']} Default exclusion patterns ({len(DEFAULT_EXCLUDE_PATTERNS)}):\n")
    for pattern in sorted(DEFAULT_EXCLUDE_PATTERNS):
        print(f"  - {pattern}")
    print(
        f"\nThese are added automatically unless you pass --no-default-excludes.\n"
        f"Add extra patterns with: --exclude pattern1 pattern2"
    )


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    return build_parser().parse_args()


def typed_options() -> Dict[str, Any]:
    """
    The options that are really on the command line, without the default values
    of the others: with `--config`, a default value must not replace the one of
    the config.
    """
    parser = build_parser()
    not_typed = object()
    options = argparse.Namespace(**{action.dest: not_typed for action in parser._actions})
    parser.parse_args(namespace=options)
    # `paths` is an empty list when there is none
    return {name: value for name, value in vars(options).items()
            if value is not not_typed and value != []}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Consolidate a codebase into a single Markdown file for LLM analysis or rebuild it."
    )

    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    # --- Execution Modes ---
    parser.add_argument("--interactive", "-i", action="store_true", help="Launch interactive wizard")
    parser.add_argument("--config", "-c", type=str, help="Path to a JSON configuration file")

    # --- Rebuild Mode ---
    rebuild_group = parser.add_argument_group("Rebuild Mode")
    rebuild_group.add_argument("--rebuild", type=str, metavar="MD_FILE", help="Reconstruct project")
    rebuild_group.add_argument("--output-dir", type=str, default="./rebuilt_project", help="Target directory")
    rebuild_group.add_argument("--dry-run", action="store_true", help="Preview rebuild")

    # --- Compression Mode ---
    compress_group = parser.add_argument_group(
        "Compression Mode",
        description=(
            "Reduce source files to what they offer: everything but the bodies "
            "of the functions. Python is always supported via stdlib ast. "
            "Other languages require: pip install \"code-assembler-pro[compress-all]\". "
            "Works with both direct paths and --config."
        )
    )
    compress_group.add_argument(
        "--compress", "-z",
        action="store_true",
        help="Leave the bodies of the functions out"
    )
    compress_group.add_argument(
        "--compress-level",
        dest="compress_level",
        default="signatures",
        choices=["signatures", "summaries", "docstrings_only"],  # the last one: see AssemblerConfig
        metavar="{signatures,summaries}",
        help="signatures: whole docstrings (default). summaries: their first line only (Python)"
    )

    # --- Utility Flags ---
    parser.add_argument("--show-excludes", action="store_true", help="Show default exclusions")
    parser.add_argument("--save-config", type=str, metavar="FILE", help="Save CLI args to JSON")
    parser.add_argument("--clip", "-k", action="store_true", help="Copy to clipboard")
    parser.add_argument("--zip", action="store_true",
                        help="Write an archive: the files as they are, an index and maps (codebase.zip)")

    # --- Main Arguments ---
    parser.add_argument("paths", nargs="*", help="Files or directories to analyze")
    parser.add_argument("--ext", "-e", dest="extensions", nargs="+", help="Extensions to include")
    parser.add_argument("--output", "-o", default="codebase.md", help="Output filename")
    parser.add_argument("--exclude", "-x", dest="exclude_patterns", nargs="+", help="Extra exclusions")

    # --- Flags ---
    parser.add_argument("--no-recursive", action="store_false", dest="recursive", help="Disable recursion")
    parser.add_argument("--no-readmes", action="store_false", dest="include_readmes", help="Disable READMEs")
    parser.add_argument("--no-default-excludes", action="store_false", dest="use_default_excludes",
                        help="Disable defaults")
    parser.add_argument("--max-size", type=float, default=DEFAULT_MAX_FILE_SIZE_MB, help="Max size in MB")
    parser.add_argument("--since", "-s", type=str, metavar="SNAPSHOT", help="Delta mode")
    parser.add_argument("--description", type=str, default=None,
                         help="Optional free-text description embedded in the frontmatter")

    parser.set_defaults(recursive=True, include_readmes=True, use_default_excludes=True)
    return parser


def _refuse_with_zip(args: argparse.Namespace) -> None:
    """Before anything is read."""
    for option, given, why in (
            ("--since", args.since, "an archive has no delta"),
            ("--clip", args.clip, "an archive is not a text"),
            ("--rebuild", args.rebuild, "unzip the archive instead"),
            ("--interactive", args.interactive, "the wizard writes Markdown")):
        if given:
            raise ValueError(f"--zip can't be used with {option}: {why}")


def _save_config(args: argparse.Namespace, extensions: List[str]) -> None:
    """Save CLI arguments as a JSON config file: every option that has a key."""
    config = {key: getattr(args, name) for name, key in _CONFIG_KEYS.items()}
    config["extensions"] = extensions
    if not args.zip:
        del config["zip"]
    elif "output" not in typed_options():  # the default one is for Markdown
        del config["output"]
    # What was not given has no line
    config = {key: value for key, value in config.items() if value not in (None, [])}

    with open(args.save_config, 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


def main() -> None:
    """Main entry point."""
    # A name, or the text of an LLM, may hold what the output can't write:
    # redirected on Windows, it is often in cp1252
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    args = parse_args()
    content: Optional[str] = None

    try:
        if args.show_excludes:
            _show_excludes()
            return

        if args.zip:
            _refuse_with_zip(args)

        if not args.rebuild:  # before anything is read: it would be taken for a trial run
            typed = typed_options()  # --output-dir has a default value
            for name in ("dry_run", "output_dir"):
                if name in typed:
                    raise ValueError(f"--{name.replace('_', '-')} goes with --rebuild")

        if args.interactive:
            from .interactive import run_interactive_mode
            run_interactive_mode()
            return

        if args.rebuild:
            from .rebuilder import CodebaseRebuilder
            rebuilder = CodebaseRebuilder(args.rebuild, args.output_dir, args.dry_run)
            count, errors = rebuilder.rebuild()
            if errors:
                print(f"\n{EMOJI['warning']} Rebuild completed with {len(errors)} warning(s):")
                for err in errors:
                    print("   - " + err)
            if rebuilder.new:
                print()
                for path in rebuilder.new:
                    print(f"New file, not in the original snapshot: {path}")
            if rebuilder.differing:
                shown = rebuilder.differing[:20]
                print(f"\n{len(rebuilder.differing)} file(s) differ from the ones assembled "
                      "(modified since, truncated or compressed):")
                for path in shown:
                    print(f"   - {path}")
                if len(shown) < len(rebuilder.differing):
                    print(f"   ... and {len(rebuilder.differing) - len(shown)} more")
            if not args.dry_run:
                print(f"\n{EMOJI['success']} {count} file(s) reconstructed in: {args.output_dir}")
            if rebuilder.missing:
                print(f"{EMOJI['error']} {rebuilder.missing} file(s) of the snapshot are missing: "
                      "see the messages above.")
            if rebuilder.new_not_written:
                print(f"{EMOJI['error']} {rebuilder.new_not_written} new file(s) not written: "
                      "see the messages above.")
            if rebuilder.unused:
                print(f"{EMOJI['error']} {len(rebuilder.unused)} code block(s) or heading(s) not used: "
                      "see the messages above.")
            if rebuilder.outside:
                print(f"{EMOJI['error']} {len(rebuilder.outside)} file(s) found outside the snapshot: "
                      "see the messages above.")
            if rebuilder.altered:
                print(f"{EMOJI['error']} The metadata block was changed: see the messages above.")
            if (rebuilder.missing != 0 or rebuilder.new_not_written or rebuilder.fewer
                    or rebuilder.partial or rebuilder.unused or rebuilder.outside or rebuilder.altered):
                sys.exit(1)
            return

        if args.config:
            if args.save_config:
                print(f"{EMOJI['error']} --save-config can't be used with --config: "
                      "edit the config file instead.")
                sys.exit(1)
            if args.clip:  # refused before anything is assembled
                with open(args.config, encoding="utf-8") as config_file:
                    said = json.load(config_file)
                    for key, what in (("modules", 'a "modules" config'), ("zip", '"zip": true')):
                        if key in said and said[key]:
                            print(f"{EMOJI['error']} --clip is not supported with {what}.")
                            sys.exit(1)

            # An option that would not be forwarded here would be ignored without
            # a word: `-x secret` would exclude nothing. A test checks them all.
            cli_overrides = {_CONFIG_KEYS[name]: value for name, value in typed_options().items()
                             if name in _CONFIG_KEYS}

            result = assemble_from_config(
                args.config,
                since=args.since,
                **cli_overrides,
            )

            if isinstance(result, dict):
                # Batch mode ("modules" in the config) — a summary, not a
                # single content string. See core.assemble_modules().
                succeeded, failed = result["succeeded"], result["failed"]
                for name, path in succeeded.items():
                    print(f"  {EMOJI['success']} {name} -> {path}")
                for name, err in failed.items():
                    print(f"  {EMOJI['error']} {name}: {err}")
                total = len(succeeded) + len(failed)
                print(f"\n{EMOJI['rocket']} {len(succeeded)}/{total} module(s) assembled")
                if failed:
                    sys.exit(1)
                return

            if isinstance(result, ZipResult):
                return

            content = result
        else:
            if not args.paths or not args.extensions:
                print(f"{EMOJI['error']} Error: Paths and extensions are required.")
                sys.exit(1)

            if args.zip:
                typed = typed_options()
                if "compress_level" in typed and not args.compress:
                    raise ValueError("--compress-level goes with --compress")
                output = archive_output(typed.get("output"), typed=True)
                if args.save_config:
                    _save_config(args, args.extensions)
                assemble_zip(
                    args.paths, args.extensions, output,
                    exclude_patterns=args.exclude_patterns,
                    recursive=args.recursive,
                    include_readmes=args.include_readmes,
                    max_file_size_mb=args.max_size,
                    use_default_excludes=args.use_default_excludes,
                    compress=args.compress,
                    compress_level=args.compress_level,
                    description=args.description,
                )
                return

            if args.save_config:
                _save_config(args, args.extensions)

            content = assemble_codebase(
                paths=args.paths,
                extensions=args.extensions,
                exclude_patterns=args.exclude_patterns,
                output=args.output,
                recursive=args.recursive,
                include_readmes=args.include_readmes,
                max_file_size_mb=args.max_size,
                use_default_excludes=args.use_default_excludes,
                since=args.since,
                compress=args.compress,
                compress_level=args.compress_level,
                description=args.description,
            )

        if args.clip and content:
            from .utils import copy_to_clipboard
            if copy_to_clipboard(content):
                print(f"{EMOJI['clipboard']} Content copied to clipboard!")
            else:  # or the user pastes what was there before
                warn("Nothing was copied: the clipboard can't be reached. On Linux, --clip needs xclip or "
                     "xsel. The file is written all the same.")

    except Exception as e:
        print(f"\n{EMOJI['error']} An error occurred: {str(e)}")
        sys.exit(1)


if __name__ == "__main__":
    main()