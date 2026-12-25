# Changelog

<!-- towncrier release notes start -->

## [4.9.0] - 2026-12-25

The first version on PyPI since 4.7.1: it also brings everything listed under
4.8.0 below, such as Python 3.12 or later. Changes that can break a script or
a config start with **Breaking:**.

### Added

- After `--zip`, the screen and the README give the sentence to tell the model: `Read _START_HERE.md first, and follow it.` Some models don't open that file on their own.
- With `--compress`, a file that is left whole is named on stderr and under
  *Stats*, with the reason: a missing parser, a language that is not supported, or
  a syntax error. So is a file that the parser did not fully understand. Nothing is
  said of documents and data (Markdown, JSON…), which have no functions.
- `--compress-level summaries`: only the first line of each docstring is kept, in
  Python. It takes the place of `docstrings_only`, which never did anything, and is
  still accepted, with a warning.
- `--zip`, or `"zip": true` in a config, writes an archive for an LLM that can open files (`codebase.zip` by default). With `--compress`, a file of code that has a map is only in its map. A `modules` config gives one archive for all its modules.
  In a subdirectory of a Git repository, the screen says how to apply a
  patch there.
- `.mts` and `.cts` files are TypeScript: they have a map, and their code blocks their language.
- `assemble_zip()` writes an archive of a project for an LLM that can open files: the files as they are on the disk, and `_context/`, with an index, a map of each directory and a manifest. The same files and options give the same archive, byte for byte. A README shown as context does not make an archive on
  its own.
- `code_maps()`, from Python: the code map of each directory, without writing anything. A map holds what each file offers (imports, constants, signatures, docstrings), and a commit that only changes function bodies changes no map.

### Changed

- **Breaking:** `--dry-run` and `--output-dir` without `--rebuild` are an
  error. They had no effect: with `--dry-run`, the snapshot or the archive
  was written all the same.
- **Breaking:** `--rebuild` ends with code 1 when a file is found in fewer blocks than at the assembly: it may have been removed, and the block that is left be an example of it, in a README.
- **Breaking:** `--rebuild` no longer writes a file of which the snapshot only holds a part, its map (`--compress`) or its first lines (too large). It names them and ends with code 1. It used to replace the file with its signatures, and end with code 0. The snapshot says which files these are, in its header and in its metadata block (`partial`). Snapshots made before are rebuilt as before.
- **Breaking:** in `siblings`, `file` is now the path from the document to that of the sibling, such as `../core/codebase.md`, not its name alone.
- **Breaking:** the whole config, every module included, is checked before anything is written: an unknown key, a value of the wrong type or invalid, `"since"`, and `--clip` with `"modules"` are errors. A config that had `"recursive": "false"`, or another text where true or false is expected, is now refused: it was read as true. A text in place of a list is refused too, from Python as well.
- **Breaking:** in the frontmatter of a batch, the names of modules and files, and the descriptions, are now quoted: a YAML parser reads them back as they are, whether they are `yes`, `a: b` or hold an emoji. A script that reads these lines without a YAML parser finds `module: "api"`, no longer `module: api`.
- The `compress-*` extras ask for tree-sitter 0.25 or later, which `pip` installs: the grammars published today can't be loaded by older versions.
- A delta gives the deleted files by their whole path, 50 at most in its header and all of them in its metadata block (`deleted`). "Added" only counts files that are in the delta: a file that the snapshot had left out was announced as added every time, and "No changes detected" never appeared again.
- When `--since` finds the files of the snapshot in another directory than the current one, the delta says so, and no longer "No changes detected".

### Fixed

- A directory that can't be read is named on stderr in Markdown too. The
  index of an archive names the files whose name holds a control character,
  which `unzip` changes. The refusal of files that have no directory to be
  named from no longer says that they are not under one directory. The
  README says that `--rebuild` doesn't write truncated or compressed files.
- A file whose name is not UTF-8 is left out and named. One such file made the whole assembly fail, and emptied the previous output.
- `--clip` says on stderr when nothing was copied, as on Linux without `xclip` or `xsel`. It said nothing.
- A function whose closing brace is missing, or is found too late by the parser, no longer takes the following ones out of the map: its body stays, and the file is named as partial.
- A link to a directory that holds it is not followed any more, and is named: `src/loop -> ..` put the same files in the snapshot dozens of times.
- A name that the output can't write, such as a Japanese one when the output
  is redirected on Windows, is shown escaped: the command stopped with
  `'charmap' codec can't encode characters`.
- An error while writing no longer damages the previous output: the new one is written beside it, then put in its place, with the same permissions.
  An output that can't be replaced, such as a file mounted alone in a container, is written in place.
- An output that can't be a file (empty, `out/`, `.`, a directory) is refused before anything is assembled, and in a batch before the first module is written. `-o ""` left the snapshot in a `.tmp` file next to the current directory.
- The assembly names a file that `--rebuild` won't be able to read back. `--rebuild` recognizes a 4.8 snapshot stripped of its checks, and says that it was changed. It counts a file added since and not written apart from the files of the snapshot that are missing.
- The assembly says when `--rebuild` will refuse files: some are outside the current directory and others are not (`. ../shared`). A module with an empty name is refused. `"exact_filenames": null` is accepted again, as in 4.8.0; other `null` values such as `"recursive": null` stay refused.
- The file being written is never assembled, in a batch those of all the modules, and neither is the snapshot given to `--since`: it is named under *Stats*. Run twice in a directory with its `.md` files, the second snapshot held the first one, and `--since` listed the old snapshot as added.
- The map of a C or C++ file no longer loses whole classes and namespaces. `class EXPORT Name {` was read as a function, and so were the namespaces of a `.h`, read as C: what they held was taken out as its body. A `.h` is now read as C++ when that works better (with `tree-sitter-cpp` installed).
- The map of a C# file with an `#if` inside a `=> …` member was invalid. Such a member now stays whole, and the file is named as partial.
- When there is nothing to assemble, a directory that was left out no longer hides the reason. Directories left out are no longer counted as files, and `code_maps()` no longer says that nothing was written.
- `--compress` replaces the exact body of a function, and nothing else. It lost
  the signature of the functions written on one line, left the bodies of those
  under an `if` or a `try`, made invalid code when a body started with a
  decorator, and shifted everything after a form feed.
- `--compress` works on TypeScript, C#, PHP, Ruby, Lua, Swift, Kotlin and Scala,
  which were left whole, and on the arrow functions, closures, accessors and
  one-line functions of all languages. R is no longer announced: its parser is
  not published on PyPI.
- `code_maps()` names a file of code that it can't read as text, in the map of its directory and on stderr, instead of saying nothing. It also says when it had to guess an encoding.
- `output_file` means `output` everywhere: in a module, and in `assemble_modules()`, where a root `output_file` now gives each module its own file. `--save-config` also saves `--description`.

### Docs

- New `docs/SNAPSHOT_FORMAT.md`: what a snapshot holds, and how to get the files back from it without code-assembler. The specification of `modules` now describes what 4.9.0 does, and the release guide no longer installs the test package with two package indexes at once.
- The README, `AGENTS.md` and `docs/` describe the archive of `--zip`, its manifest and `code_maps()`. In a subdirectory of a Git repository, a patch made from the archive must be applied with `git apply --directory=`: without it, Git skips it without an error. The screen gives the
  command.

## [4.8.0] - 2026-12-24

Not published on PyPI: the next version there is 4.9.0.

### Added

- A warning names the exclusion patterns you gave that excluded nothing.
- The *Stats* section of a snapshot names the files that were skipped, with
  the reason, and those whose text may be wrong because of their encoding.
  It only gave the number of skipped files.
- `--rebuild` lists the files whose content is not the one that was
  assembled, to check that each of them was meant to be edited.

### Changed

- A file with mixed line endings is reported at assembly time, and rebuilt
  with the most frequent one, with a warning.
- Development tools are declared as a `dev` extra:
  `pip install -e ".[dev]"` installs `pytest`, `pyyaml` (used by the test
  suite) and `towncrier`. Until now `pytest` and `pyyaml` were not declared
  anywhere. The package's own dependencies are unchanged.
- In a snapshot, a file containing code blocks is now surrounded by a longer
  fence (four backticks or more). Rebuild a snapshot with the version that made
  it, or a later one: 4.7.1 and earlier would damage some files, so they are
  made to refuse it ("No valid metadata found"). Their `--since` reports every
  file. The `rebuild` command in the frontmatter now asks for 4.8 or later.
- Python 3.12 or later is now required (`requires-python = ">=3.12"`);
  3.12 and 3.13 are the tested versions. On Python 3.9 to 3.11, `pip` keeps
  installing 4.7.1, the last release that supports them.
- The package holds the text of its license, and declares it as the standard
  expression `MIT`.
- When there is no file to assemble, nothing is written, the exit code is 1,
  and the error says why: a path not found, an excluded directory, no file
  with these extensions. An empty snapshot used to be written over the
  previous one. In Python, `assemble_codebase()` raises `ValueError`. A path
  not found among others is reported on stderr and in the *Stats* section.
- With a `modules` config, the exit code is 1 as soon as a module fails. The
  others are still written. It used to be 0, even when all of them had failed.
- `--rebuild` exits with code 1 if a file of the snapshot is missing from the
  rebuilt project, or if the snapshot can't be read. It used to exit with 0,
  even after "0 file(s) reconstructed".
- `requirements.txt` is removed. It was not the project's dependency list
  but a freeze of one personal environment (UTF-16, Windows-only packages,
  a path to a local wheel), and nothing read it. Dependencies are declared
  in `pyproject.toml`; for development, install the `dev` extra.

### Fixed

- A file starting with the text `[ERROR]`, such as a log, is no longer
  skipped as unreadable.
- A file that isn't UTF-8 is no longer altered without a word. It is read
  in the encoding it declares, if any, or else in a guessed one, and
  reported on stderr. A UTF-8 file with a few invalid bytes stays readable:
  they are shown as `�`, and `--rebuild` puts them back. A file whose
  bytes couldn't be restored is left out, with a message. `--rebuild` also
  warns about a file in a guessed encoding that was modified since. An
  accent after the first 64 KB of a file is no longer lost.
- A project in a directory named `build`, `dist` or `env` can be assembled from
  elsewhere: exclusion patterns no longer apply to the directories above the
  path given. A directory that is itself excluded is still left out when it is
  given, and a message now names the pattern.
- A project whose files mention the marker of the metadata block, as this
  one's do, can be rebuilt, and `--since` works on it: it used to report
  every file as both modified and added.
- A snapshot made from a directory that doesn't hold the project
  (`code-assembler ../p/src`) can be rebuilt: the `../` common to all its
  files is dropped. Its files were all refused.
- A snapshot made from an absolute path, or from `./src/a.py`, can be rebuilt:
  `--rebuild` found none of its files. The path of a file is now the same
  everywhere in a snapshot: relative to the current directory, with `/`,
  never absolute. It can still hold the names of the directories leading to a
  file that is outside of the current directory.
- Exclusion patterns with a `/` can hold wildcards: `src/*/keys.py`,
  `tests/fixtures/*`, `**/secret/*`. They excluded nothing, without a word. An
  absolute pattern also applies when the paths to assemble are relative.
- In a `modules` config, two modules that would write the same file are an
  error, and nothing is written. The second used to replace the file of the
  first, and both were reported as assembled.
- Objective-C files (`.m`) are rebuilt from a new snapshot: `--rebuild` never
  recognized their code block.
- On Windows, a file on another drive than the current directory was in the
  snapshot, but `--rebuild` left it out without a word, and `--since` always
  reported it as added. Its path in a snapshot is now `_drives/D/lib/a.py`
  for `D:\lib\a.py`.
- Run from a source checkout without `pip install`, the tool reported
  version 4.6.1 (`--version`, and `generator_version` in every snapshot's
  frontmatter): the fallback used when no package metadata is available
  had not followed the 4.7 releases. It now matches `pyproject.toml`, and
  a test fails if the two differ.
- Two `modules` config errors (root-level `paths`, and a path separator in
  a module name) sent users to `MODULES_SPEC.md`, a file that was in
  neither the repository nor the installed package. Each message now
  states the rule and how to fix the config.
- When an LLM adds a document that shows a file as it was, under its exact
  heading, `--rebuild` no longer takes this content for the file. It took the
  place of the one that the LLM modified, and the document was not written.
  And a file that is not in the snapshot any more, but before or after it, is
  reported with its line number and exit code 1: the LLM may have removed it.
- With `--compress` and an R file, `pip install tree-sitter-r` is no longer
  suggested: there is no such package on PyPI, so anyone could have published one
  under this name. R files are left whole, as before.
- With `--config`, every option typed on the command line applies, and paths
  too. Most of them, `--exclude` included, were ignored without a word.
  `--exclude` adds its patterns to those of the config; the other options
  replace the value of the config. With a `modules` config, they are refused.
- With paths that overlap, such as `. src`, each file is assembled once. It
  was in the document twice, and counted twice.
- `--rebuild` accepts names holding `..`, such as Next.js's
  `app/[...slug]/page.tsx`. It now refuses, on every system, paths starting
  with a drive letter, which could write a file out of the output directory on
  Windows, and doesn't follow a link leading out of it. Nor does it write in a
  `.git` directory.
- `--rebuild` gives unmodified files back byte for byte, whatever the
  system. Until now, CRLF files came back with LF endings on Linux and
  macOS, LF files with CRLF endings on Windows, and files in another
  encoding than UTF-8 as UTF-8, all without a message. The metadata block
  has a new `formats` key for what the snapshot's text can't carry: line
  endings, encoding, byte order mark. Snapshots made before it are rebuilt
  as they were.
- `--rebuild` no longer takes the content of a file for the structure of the
  snapshot. A Markdown file quoting another file, with its path as a heading
  and its code, came back cut, with an `[OK]`; if that other file was in the
  project, the example replaced it. A file, or a README shown for context,
  is now told from what it quotes: the fence around a file is longer than
  any fence in it, and its hash has the last word. In case of doubt about an
  edited file, it is not written, and a message says so.
- `--rebuild` reads a file that an LLM added after the end of the snapshot, or in
  a snapshot given back in a code block. Any other code block that it added is
  reported, with its line number and exit code 1: it may be a new file whose
  heading is not exactly the one expected. All of these were ignored without a
  word. And a file that the LLM shows as it was, in a comment before the snapshot,
  no longer takes the place of the one that it modified.
- `--rebuild` reads the files whose fences come after an invisible character. An
  LLM may write them so to put the whole snapshot in a code block: its files were
  reported as missing, and the new ones ignored without a word. A heading that
  names an unknown file, with no code block after it, is now reported too.
- `--rebuild` says that the metadata block of a snapshot was changed, and exits
  with code 1. LLMs often update it: a file that they forgot, and took out of its
  list, was lost without a word. The snapshot now asks them to copy the block
  unchanged. And if `hashes` or `formats` is missing, the snapshot is no longer
  read as one made by 4.7, which lost the files that contain code blocks.
- `--rebuild` writes the files that an LLM added to a snapshot, or renamed, and
  says so. They were ignored without a word. A new file never replaces one that
  the output directory already has with another content: it is reported, with
  exit code 1.
- `--since` could confuse files sharing a name: `config.py` compared with
  `api/config.py` was reported as modified, or listed as deleted, with
  nothing changed, and a new `staging/settings.py`, copied from a known
  `settings.py`, was left out of the delta. Files are now looked up by
  their exact path. The paths in a snapshot are relative to the directory
  it was made from, so run `--since` from there: the current directory is
  used as soon as it holds one of the snapshot's files. Otherwise `--since`
  looks for the directory above the files. It warns on stderr when it used
  another directory, when another one holds more of the snapshot's files,
  and when it found none; in the last two cases the delta says so too,
  since its lists may then be wrong. A path going through a symlink to the
  project is recognized, and a new link inside the project is reported.
- `--since` missed a file edited within the same minute as the snapshot:
  saved at 10:00:05, assembled, edited and saved again at 10:00:40, it was
  left out of the delta without any warning, because dates were compared
  to the minute. Conversely, a `touch`, a checkout or a fresh clone made
  unchanged files "modified". The metadata block now records a SHA-256 of
  each source file under `hashes`, and `--since` compares those: a file is
  modified if and only if its content changed. On a snapshot written by
  4.7 or earlier, which has no hashes, `--since` falls back to dates: a
  file counts as modified if it was saved at or after the snapshot's
  `generated_at` (to the second), or if its date, to the minute, is not the
  one the snapshot recorded for it. A warning on stderr says so. If that
  `generated_at` is missing or unreadable, every file is treated as
  modified, with a warning. The `files` dates stay in the metadata block
  for now.
- `--since` on part of a project no longer announces the files outside of
  it as deleted: *Deleted* only lists files that are gone from the disk.
- `--since` with a snapshot that doesn't exist is an error, with exit code 1.
  It used to assemble the whole project, without a word.

### Docs

- The specification of the `modules` config is in the repository, in
  `docs/MODULES_SPEC.md`, with the known gaps of 4.7.1. The original was
  never committed: this one is reconstructed from the code and its tests.
- `ROADMAP.md` is rewritten. Code maps, and a zip to carry them, come next. It
  lists the known issues, and the releases since 4.7 under *Shipped*.
- `examples/modules_usage.py` writes its snapshots to a temporary
  directory instead of the current one, and its comment describes the
  `tests` module it actually configures.

## [4.7.1] - 2026-08-23

### Fixed

- Top-level entries in `paths` never got their own directory header in
  the table of contents — only subdirectories *found inside* one did.
  A path like `"src"` that happens to contain exactly one subdirectory
  looked correct by accident (that child's header appeared at the
  depth a top-level header would have). A path with files directly
  inside and no subdirectory (`"examples"`, `"tests"`) produced no
  header at all — its files spilled into the flat top level of the TOC,
  and two same-named files from different top-level paths (e.g. both
  projects' `__init__.py`) were visually indistinguishable, even though
  the real metadata manifest and each file's own content header always
  kept the correct, distinguishing full path — `--rebuild` was never
  affected, only the TOC's readability. Found by inspecting this
  release's own self-generated snapshot.

## [4.7.0] - 2026-08-23

### Added

- `description` — optional free-text field, via `--description` on the
  CLI or a root-level `"description"` key in JSON configs. Pure
  passthrough into the frontmatter, escaped with `json.dumps()` rather
  than hand-rolled quoting (a description containing a quote, colon, or
  backslash would otherwise produce invalid or silently wrong YAML).
  Omitted from the frontmatter entirely when not set — never rendered
  as `description: null` or `""` — so a run that doesn't use it
  produces byte-for-byte the same frontmatter as 4.6.x.
- `modules` — JSON-only config key (`MODULES_SPEC.md` §2-4): assemble a
  monorepo's sub-projects in a single pass, one output file per module.
  Each module declares its own `paths`; every other root-level key
  (`extensions`, `exclude_patterns`, `compress`, `description`, …) is
  inherited by default and can be replaced — never merged — per module.
  Output filenames are derived from the root `output`
  (`codebase.md` → `codebase_api.md`), or set explicitly per module.
  `config.resolve_module_configs()` validates the whole block before
  any file is written: unknown shape, missing `paths`/`extensions`, or
  a module name containing a path separator all raise immediately.
  `core.assemble_modules()` then assembles each module in turn — one
  bad module (bad path, permission error) does not abort the batch, the
  rest still get built and the failure is reported in the summary.
- `depends_on` — per-module, JSON-only (§6): a list of other module
  names in the same `modules` block. Purely declarative — echoed into
  the frontmatter, no import analysis. Validated at config-parse time:
  an unknown module name or a module depending on itself is a hard
  error before any file is written. Deliberately not inheritable from
  the config root (a root-level `depends_on` would apply to every
  module including the one it names).
- `siblings` in the frontmatter (§7): every other module in the same
  batch, with its file name, description, and token count — so an
  agent can decide which sibling to open next without opening any of
  them first. Every module in a batch shares one `generated_at`,
  computed once, rather than drifting by the few milliseconds between
  per-module writes.
- `module` in the frontmatter: the current file's own module name,
  present only in batch-mode output.
- `--since` and any CLI override (`--compress`, `--description`, …) are
  explicitly rejected on a `modules` config rather than guessed at —
  there is no single snapshot to diff against N independent outputs,
  and no single module an override should apply to.

### Fixed

- `assemble_codebase()` never raised on a path that doesn't exist — it
  silently produced a near-empty snapshot. Harmless for a single,
  deliberate call, but wrong for a `modules` batch, where a bad path in
  one module must not look identical to success. `assemble_modules()`
  now checks path existence explicitly before assembling each module.
- `assemble_modules` was missing from `code_assembler/__init__.py`'s
  exports — `from code_assembler import assemble_modules` raised
  `ImportError`. Now exported alongside `assemble_codebase` /
  `assemble_from_config`.
- `assemble_modules()`'s frontmatter-patching phase passed the
  regenerated frontmatter directly as `re.sub()`'s replacement
  argument. `re.sub()` interprets backslashes in a *string* replacement
  as backreferences, and `json.dumps()` escapes non-ASCII characters as
  `\uXXXX` — a description containing an em-dash (or any non-ASCII
  character) produced `bad escape \u` and crashed the batch. Found by
  running the exact JSON from this release's own README example. Fixed
  by passing a function instead of a string to `re.sub()`.
- `--description` broke `test_clipboard.py::test_cli_calls_clipboard`
  and, latently, three `Namespace` fixtures in `test_robustness.py` —
  all four construct `argparse.Namespace` by hand (mocking
  `parse_args`) rather than going through the real parser, so they
  don't automatically pick up new argparse defaults the way a real CLI
  invocation does. Added `description=None` to each.

### Changed

- `formatters.generate_frontmatter()` now takes `total_files` /
  `estimated_tokens` as plain ints instead of a `CodebaseStats`
  instance — internal signature change, no effect on generated output
  for existing callers. Needed since `assemble_modules()`'s frontmatter
  patching phase has no live `CodebaseStats` object, only the numbers
  already written into a module's first-pass frontmatter.

### Docs

- `README.md`: added the `modules`/`depends_on`/`siblings` feature (new
  "Monorepo Assembly" section, a Programmatic API example, a Key
  Features bullet, a Why point) and `description` (CLI options table,
  JSON template/reference) — neither had been documented since landing
  across three earlier commits.
- `examples/modules_usage.py`: new, mirrors the style of the four
  existing examples. Writes its demo output to a temp directory, not
  into the repo — see Known limitations below on why.
- `AGENTS.md`: documents `description`/`modules`/`depends_on`/`siblings`
  for agents discovering the tool (Part 1), plus three new pitfalls for
  contributors (Part 2): `modules` deliberately rejects CLI overrides
  rather than forwarding them, `re.sub()` needs a function replacement
  when splicing generated text, and self-referential documents need
  "last match, not first" for anything meant to be unique.

### Known limitations

- A previously-generated code-assembler-pro `.md` file cannot be
  losslessly rebuilt if it's itself swept up as *content* inside a
  later assembly — its internal `` ### `path` `` + fence headers are
  structurally identical to real top-level ones. Fails loud and safe
  (`--rebuild` reports "Content not found" for that one file and
  continues with the rest), never silent corruption. Found by running
  this tool on its own repository; see `AGENTS.md` for the practical
  mitigation and why a proper fix is a larger change, not a patch.

## [4.6.1] - 2026-08-23

### Fixed

- `rebuilder.py`: `_extract_metadata()` took the first regex match in
  the document instead of the last. Since `core.py` always appends the
  real metadata block after all file content, it is structurally
  guaranteed to be the last match — but not the only one. Any file
  documenting this exact feature in prose (e.g. a CHANGELOG entry
  reading "Injects a hidden JSON block (`<!-- CODE_ASSEMBLER_METADATA
  ... -->`)...") creates an earlier, non-JSON decoy that made rebuild
  fail with "No valid metadata found" even though a valid block existed
  at the true end of the file. Found by running code-assembler on its
  own source tree.
- `rebuilder.py`: the truncation-warning check used a bare substring
  search (`"[TRUNCATED]" in content`), which false-positived on any file
  whose own legitimate content mentions that string — `core.py` (defines
  the marker), `rebuilder.py` and the test suite (reference it). Now
  anchored on the real marker's exact final line
  ("# Only the first N lines are shown for context.") as a true suffix.
  Same root cause and same discovery path as the metadata fix above.

Regression tests: `tests/test_metadata_last_match.py`,
`tests/test_rebuild.py::TestRebuild::test_truncation_false_positive_on_legitimate_content`
(and `test_truncation_warning` corrected to use the real marker format
instead of an unrealistic hand-crafted one).

## [4.6.0] - 2026-08-22
### Changed

- Consolidated `README.md`, `QUICKSTART_INTERACTIVE.md`, and
  `INTERACTIVE_MODE.md` into a single `README.md`. The two removed files
  duplicated content already shown live by the tool itself (wizard steps,
  configuration summary) or repeated the "Round-Trip Workflow" narrative
  already covered in README's Quick Start — four independent rewrites of
  the same workflow across the three files, none kept in sync (both
  removed files were still titled "(v4.4.0)" despite the package being at
  4.5.2). The new `## 🧙 Interactive Mode` section keeps only what was
  genuinely unique: the wizard's FAQ, keyboard shortcuts, and the
  `--save-config` bridge to JSON config.
- Removed the `Recommended Use Cases` section from `README.md`: 3 of its
  4 entries repeated the same commands already shown in `Quick Start`
  under different headings.
- `Advanced Configuration (JSON)` section rewritten with a complete,
  directly-runnable template covering every `AssemblerConfig` field
  (the previous example silently omitted `show_progress` and
  `use_default_excludes`), a field-by-field reference table, and an
  explanation of the CLI-flags-override-JSON mechanism — previously
  documented only in `AGENTS.md`, invisible to a human reading the
  README.
- `CLI Options Reference` table completed with five flags that exist in
  `cli.py` but were missing from the table: `--save-config`,
  `--show-excludes`, `--no-recursive`, `--no-readmes`,
  `--no-default-excludes`.

### Added

- Every generated snapshot now starts with a small YAML frontmatter
  block, loosely inspired by Google's Open Knowledge Format (OKF)
  conventions (`type`, `generator`, `source_repo`, timestamp, and a
  small set of producer-defined fields) — kept intentionally minimal
  since this remains a single portable file, not an OKF multi-file
  bundle. Exposes `generator_version`, `source_repo`, `agents_doc`
  (pinned to the `v{version}` tag, not a branch, so it always matches
  the exact release that produced the snapshot), and a `rebuild` field
  with the exact command to reconstruct the project — all readable by
  an agent that only looks at the start of a large file, or that has
  no network access to resolve `agents_doc`. Rendered as its own
  template (`components/frontmatter.md.j2`) and prepended in
  `assemble()` only *after* the existing `delta_summary` substitution
  on the header has already run, so its own `---` delimiters can never
  be mistaken for the header's and steal the delta-summary insertion
  point.
- `constants.py`: added `REPO_URL`, the canonical source repository
  used to build `source_repo` and `agents_doc` in the frontmatter.
- `tests/test_core.py`: `TestFrontmatter` — validates the frontmatter
  is well-formed YAML, its numeric fields (`files`, `tokens_estimate`)
  are raw ints rather than comma-formatted display strings, and that
  it never shifts where `delta_summary` gets inserted.
- `tests/test_rebuild.py`: `TestRebuildWithFrontmatter` — end-to-end
  `assemble()` → `--rebuild` round trip confirming the frontmatter is
  correctly ignored by `_find_real_file_headers()` /
  `_find_boundary_positions()`.
- `tests/test_rebuild.py`: `TestRebuildRegressions
  .test_readme_context_section_with_nested_fence_is_not_absorbed` —
  regression test reproducing the bug above in isolation. 
- `AGENTS.md`: guidance file for AI coding agents (Claude, GPT, Cursor,
  Aider, etc.) working on the repository. Documents the rebuild workflow
  for consuming generated snapshots (`--rebuild`), known architectural
  pitfalls (CLI/`--config` override forwarding, tree-sitter as an optional
  dependency, language detection fallback order, path normalization
  behavior, Windows multi-drive handling), testing conventions, and current
  limitations of the compression feature.

### Fixed

- `rebuilder.py`: root-caused and fixed the known limitation noted in
  [4.5.2] — a file's content block was over-captured when immediately
  followed by a directory-level "README context" section rather than
  another file header. `_find_real_file_headers()` only recognizes a
  boundary when a `` `path` `` heading is immediately followed by an
  opening fence; the `### README context` heading emitted by
  `readme_context.md.j2` never satisfies that (a blank line and prose
  follow, not a fence), so it was never counted as a boundary. When such
  a section's own prose contained a nested ``` example, that example's
  closing fence became the "last bare fence" inside the *preceding*
  file's search window, silently merging the README section — and
  everything up to that nested close — into the wrong file.

  Added `_find_boundary_positions()`, which merges real file headers and
  "README context" headings into a single sorted boundary list;
  `_extract_file_content()` now bounds its search window on the next
  boundary of either kind. Verified against a real 136-file / ~354k-token
  snapshot where 4 files (`tot.py`, `fields.py`, `agent.py`,
  `memory/summarizer.py`) previously failed to compile after rebuild —
  all 4 now round-trip cleanly, with zero compilation errors across the
  full snapshot.


## [4.5.2] - 2026-06-30

### Fixed

- `rebuilder.py`: `CodebaseRebuilder._extract_file_content()` could silently
  truncate or misattribute a file's content when reconstructing a project
  from a Markdown snapshot (`--rebuild`). Three distinct causes, all in the
  same method:
  - A non-greedy `(.*?)` capture stopped at the first ` ``` ` fence it found,
    which is often a fence nested *inside* a file's own content (a markdown
    file documenting code blocks, a README with examples) rather than the
    block's real terminator.
  - The original header-opening regex used an unanchored `.*?` between the
    file path and its opening fence, which could skip past unrelated
    headers and fences entirely if the target filename happened to appear
    elsewhere in the document (e.g. in a table-of-contents entry).
  - Matching by filename substring caused collisions between files sharing
    the same name at different paths (e.g. several `pyproject.toml` across
    a monorepo's members) — the wrong file's content could be returned.

  Rebuilds are now produced by a single validated scan of all real
  file-header blocks (`_find_real_file_headers`), using exact path matching
  and the last closing fence within each block's bounded window. Verified
  byte-for-byte against three independent snapshots.

### Known limitations

- A handful of edge cases (~7 files across one large monorepo snapshot)
  still over-capture when a file's content block is immediately followed
  by a directory-level "README context" section rather than another file
  header — not yet root-caused, left for a follow-up pass.

## [4.5.1] - 2026-05-02

### Fixed

- **`constants.py`**: Removed duplicate keys in `LANGUAGE_MAP` (`.properties`, `.graphql`,
  `.gql` were defined twice — last value silently overwrote the first). Removed duplicate
  `recycle` key in `_EMOJI_ICONS` and `_ASCII_ICONS` (🔄 was overwritten by ♻️).
  Removed dead code `HEADER_LEVELS` (defined but never used).
- **`cli.py`**: Implemented `_show_excludes()` which was referenced by `--show-excludes`
  but never defined, causing an `AttributeError` at runtime. Rebuild errors returned
  by `CodebaseRebuilder.rebuild()` are now displayed to the user before returning.
- **`config.py`**: Added guard against empty string extensions — `ext[0].isupper()`
  raised `IndexError` when an empty string was passed in the extensions list.
- **`analyzers.py`**: Wrapped `os.path.commonpath()` in `try/except ValueError` to
  handle Windows paths spanning multiple drives (e.g. `C:\` and `D:\`).
- **`delta.py`**: Replaced bare `except Exception: pass` in `extract_metadata()` with
  distinct handlers for `PermissionError`, `json.JSONDecodeError`, and the general case,
  each printing an explicit warning. `FileNotFoundError` remains silent (expected path).
- **`utils.py`**: Fixed Linux clipboard fallback — `xsel` was only attempted on
  `FileNotFoundError` from `xclip`; it now also triggers on `CalledProcessError` and
  `TimeoutExpired` (e.g. xclip installed but failing due to no DISPLAY). Added
  `timeout=10` to all `subprocess.run` calls to prevent infinite blocking.
- **`core.py`**: `write_file_content()` return value is now checked — a `False` return
  (disk full, invalid path) now raises `OSError` instead of silently showing a false
  success message.
- **`interactive.py`**: Fixed double-application of `DEFAULT_EXCLUDE_PATTERNS` — the
  wizard now passes `use_default_excludes=False` to `AssemblerConfig` since it already
  manages the full exclusion list itself.

### Added

- **`tests/test_robustness.py`**: 28 regression tests — one per bug fixed above —
  to prevent reintroduction. Covers constants integrity, CLI behaviour, config
  validation, analyzer resilience, delta error surfacing, clipboard fallback logic,
  subprocess timeouts, write failure detection, and wizard exclusion logic.

### Changed

- **`tests/test_clipboard.py`**: Updated subprocess assertions to include `timeout=10`
  to match the new timeout parameter added to all clipboard calls.
- **`pyproject.toml`**: Bumped version to `4.5.1`.

## [4.5.0] - 2026-05-02

### Added

- **Code Compression Mode (`--compress` / `-z`)**
  - New `--compress` flag reduces source files to their structural skeleton:
    function/class signatures and docstrings only, with bodies replaced by `...`.
  - **Python is always supported** via stdlib `ast` — zero additional dependencies.
  - Other languages (JS, TS, Rust, Go, Java, C, C++, Ruby, PHP, C#, Lua, Swift…)
    use individually installed `tree-sitter-<lang>` packages (tree-sitter ≥ 0.21 API).
  - `--compress-level` option: `signatures` (default) keeps signatures + docstrings.
  - Parsers are resolved once at startup based on the extensions configured by the user
    — only the packages actually needed are loaded.
  - Graceful degradation: if a parser is missing, the file is passed through unchanged.
    Missing packages are reported with the exact `pip install` command to fix them.
  - Truncated files (from `--max-size`) are deliberately excluded from compression
    to avoid double-mangling.

- **New module: `src/code_assembler/compressor.py`**
  - `CodeCompressor` class with `_compress_python_ast()` (stdlib) and
    `_compress_treesitter()` (generic, brace-style and indentation-based languages).
  - `TREESITTER_MODULE_MAP`: extension → PyPI package name mapping.
  - `LANGUAGE_NODE_CONFIG`: per-language tree-sitter node type configuration.

- **Optional dependencies in `pyproject.toml`**
  - Per-language extras: `compress-js`, `compress-ts`, `compress-rust`, `compress-go`,
    `compress-java`, `compress-c`, `compress-cpp`, `compress-rb`, `compress-php`, `compress-cs`.
  - Convenience bundles: `compress-web` (JS + TS), `compress-systems` (Rust, Go, C, C++),
    `compress-all` (all supported languages).

- **New test file: `tests/test_compressor.py`** — 19 tests covering:
  - Python AST: function body suppression, docstring preservation, `async def`,
    class method handling, imports/constants preserved, indentation correctness,
    SyntaxError fallback, empty source.
  - Dispatcher: extension routing, unknown extension pass-through, missing parser
    pass-through, tree-sitter exception recovery.
  - Parser loading: missing package reporting, Python never triggers tree-sitter.

### Changed

- **`config.py`**: Added `compress: bool = False` and `compress_level: str = "signatures"`
  fields to `AssemblerConfig`, with validation in `__post_init__` and export in `to_dict()`.
- **`core.py`**: `CodeCompressor` is instantiated once in `CodebaseAssembler.__init__`
  when `config.compress=True`; compression is injected in `process_file()` after reading,
  before formatting. Progress output shows `[compressed]` tag when active.
- **`cli.py`**: Added `--compress / -z` and `--compress-level` flags (new "Compression Mode"
  argument group). Both flags are persisted via `--save-config`.
- **`pyproject.toml`**: Bumped version to `4.5.0`. Added `[project.optional-dependencies]`
  section with individual and bundle extras for compression support.
- **`tests/test_clipboard.py`**: Updated Windows, macOS, and Linux xclip assertions
  to include `timeout=10` following the subprocess timeout fix in `utils.py`.

---

## [4.4.2] - 2026-02-17

### Added
- **Programmatic Rebuild Example**: Added `examples/rebuild_usage.py` to demonstrate project reconstruction via API.
- **Library Documentation**: Added a dedicated "Python Library Usage" section to the README.

### Fixed
- **Rebuilder Regex Robustness**: Improved the content extraction logic in `rebuilder.py` to be agnostic of path separators (`/` vs `\`) and flexible with whitespace/newlines in Markdown snapshots.
- **Path Traversal Security**: Refined the security check to better handle relative paths while maintaining protection against directory traversal attacks.
- **Example Execution Context**: Fixed path resolution in `examples/` scripts by standardizing the working directory to the project root, ensuring clean metadata generation.

### Changed
- **Modernized Examples**: Updated `basic_usage.py` and `advanced_config.py` to showcase Delta Mode and string-based returns.
- **Documentation Polish**: General improvement of CLI and Library documentation for a better developer experience.

---

## [4.4.1] - 2026-02-17

### Fixed
- **Windows Clipboard Unicode Support**: Switched from legacy `clip.exe` to PowerShell `Set-Clipboard` to correctly handle emojis and special characters without encoding errors.
- **Clipboard Test Suite**: Updated tests to validate the new PowerShell-based copy logic and UTF-8 encoding.

---

## [4.4.0] - 2026-02-17

### Added

- **Rebuild Mode (`--rebuild`)**
  - Ability to reconstruct a project's entire directory structure and file contents from a Markdown snapshot.
  - Includes `--output-dir` to specify the restoration target and `--dry-run` for safe previews.
  - Security features: Blocks path traversal attacks and warns about truncated files.
- **Clipboard Support (`--clip` / `-k`)**
  - Direct copy of the generated Markdown to the system clipboard for immediate ingestion into LLMs.
  - Cross-platform support (Windows, macOS, Linux) without external dependencies.
- **Reliable Delta Mode (`--since`)**
  - Incremental updates: generate Markdown containing only files modified, added, or deleted since a previous snapshot.
  - Uses a new hidden Metadata Manifest for 100% accuracy.
- **Hidden Metadata Injection**
  - Injects a hidden JSON block (`<!-- CODE_ASSEMBLER_METADATA -->`) at the end of generated files.
  - Stores exact relative paths and modification timestamps (mtime) for reliable delta and rebuild operations.
- **Enhanced Syntax Highlighting**
  - Added support for **Jinja2 templates** (`.j2`, `.jinja`, `.jinja2`).
  - Added support for modern formats: **HCL/Terraform** (`.tf`), **Astro**, **Prisma**, and **GraphQL**.
  - Smart detection for extensionless files: `Dockerfile`, `Makefile`, `Procfile`, and `.env` files now get proper syntax highlighting.
- **Comprehensive Test Suite**
  - `tests/test_rebuild.py`: Validates project reconstruction and security boundaries.
  - `tests/test_clipboard.py`: Validates cross-platform clipboard commands and CLI integration.
  - `tests/test_delta_scenario.py`: Validates complex delta scenarios and duplicate filenames.
  - `tests/test_formats.py`: Validates language detection logic.

### Fixed

- **Cross-Platform Path Normalization**
  - Fixed a critical bug where Windows backslashes (`\`) and case sensitivity caused delta mismatches.
  - All internal keys are now normalized to lowercase with POSIX forward slashes (`/`).
- **Regex Parsing Fragility**
  - Replaced experimental visual TOC parsing with structured JSON metadata to avoid errors caused by indentation or date formatting changes.

### Changed

- **`cli.py` Refactor**: Completely rewritten to support multiple execution modes (Assembly, Rebuild, Interactive).
- **`rebuilder.py`**: New module dedicated to project reconstruction.
- **`delta.py` Refactor**: Rewritten to prioritize metadata-based analysis.
- **`formatters.py` Refactor**:
  - Isolated language detection into a dedicated `_detect_language` method.
  - Updated to handle JSON metadata generation and injection.
- **Module Documentation**: Added comprehensive technical docstrings to `delta.py`, `rebuilder.py`, and `cli.py`.

---

## [4.3.2] - 2026-02-16

### Fixed

- **Interactive mode: comma-separated extensions corrupted JSON config**
  - When a user typed extensions with commas (e.g. `.py, .yaml, .tsx,`), the wizard
    preserved the commas inside the strings (e.g. `".py,"`) causing zero files to match.
  - `_select_extensions()` in `interactive.py` now strips commas before parsing.
  - Regression test added: `test_select_extensions_custom_with_commas` in `test_interactive.py`.