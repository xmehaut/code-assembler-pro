# 🏛️ Code Assembler Pro

> **Hand your code to an LLM as one document, and get it back intact.**

![Version](https://img.shields.io/badge/version-4.8.0-blue)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

**Code Assembler Pro** turns a project, or a part of it, into one Markdown document that any LLM can read, then
rebuilds the files from the document the LLM gives back. A file nobody modified comes back byte for byte
([two exceptions](https://github.com/xmehaut/code-assembler-pro#what-a-rebuild-gives-back)).

## 🎯 When to use it

- **Your LLM can't see your files:** a web chat, an API call, a model without tools.
- **You want it to read the whole:** a review, a question across files, a handover to a colleague.
- **You want to show a library without its details:** `--compress` leaves the bodies of the functions out.
- **A program needs a repository as text:** a nightly job, a knowledge base.

**When your LLM can open an archive** and run commands, give it a [`--zip`](https://github.com/xmehaut/code-assembler-pro#an-archive-for-an-llm-that-opens-files)
instead: the files as they are, with an index and code maps.

**When you don't need it:** an agent that already works in your repository, such as Claude Code or Cursor, lists,
searches and reads the files by itself. Code maps can still save it some reading: see
[*Programmatic API*](https://github.com/xmehaut/code-assembler-pro#-programmatic-api)
([roadmap](https://github.com/xmehaut/code-assembler-pro/blob/main/ROADMAP.md)).

## ✨ What it does

- **Assemble:** every file with its path, a table of contents, the size in tokens, and the files it could not read.
- **Rebuild (`--rebuild`):** the files modified or added by the LLM, and the others intact. It says what is missing.
- **Make an archive (`--zip`)** for an LLM that opens files: your files byte for byte, an index and code maps.
- **Send only what changed (`--since`)** since a previous document.
- **Compress (`--compress`):** everything but the bodies of the functions. Python needs nothing more to install. Other
  languages need an extra: see *Compression Mode* below.
- **Several projects at once (`modules`):** one document each, and each one knows about the others.
- **Copy to the clipboard (`--clip`)**, on Windows, macOS and Linux.

---

## 🚀 Installation

> **4.8.0 is on GitHub only.** `pip install code-assembler-pro` still gives 4.7.1, until 4.9.0. To install 4.8.0:
>
> `pip install "git+https://github.com/xmehaut/code-assembler-pro@v4.8.0"`
>
> With compression: `pip install "code-assembler-pro[compress-js] @ git+https://github.com/xmehaut/code-assembler-pro@v4.8.0"`
>
> The `rebuild` command written in a 4.8 snapshot asks PyPI for 4.8 or later, so it works from 4.9.0 on. Until then, install
> as above.

### Standard install (no compression)
```bash
pip install code-assembler-pro
```

### With compression support

Python files are **always supported** via stdlib `ast` — no extra install needed.

For other languages, install the corresponding extra:

```bash
# JavaScript and TypeScript
pip install "code-assembler-pro[compress-web]"

# Rust + Go + C + C++
pip install "code-assembler-pro[compress-systems]"

# A single language
pip install "code-assembler-pro[compress-js]"
pip install "code-assembler-pro[compress-rust]"

# Everything
pip install "code-assembler-pro[compress-all]"
```

### From source (development)
```bash
git clone https://github.com/xmehaut/code-assembler-pro.git
cd code-assembler-pro
pip install -e ".[dev]"   # adds pytest, pyyaml and towncrier
```

---

## 💻 Quick Start (CLI)

### 1. Assemble & Copy (The "One-Shot" Workflow)
Consolidate your code and copy it directly to your clipboard:
```bash
code-assembler . --ext py md --clip
```
The file being written and the snapshot of `--since` are never assembled. If you assemble `.md` files and keep several snapshots and deltas, write them in a folder of their own and exclude it, so that none ends up in the next one: `code-assembler . --ext py md --exclude snapshots --output snapshots/delta.md --since snapshots/codebase.md`. The folder must exist.

### 2. Iterative Update (The "Token-Saver" Workflow)
Only send what changed since your last assembly:
```bash
code-assembler . --ext py --since codebase.md --output delta.md --clip
```

### 3. Rebuild from AI (The "Round-Trip" Workflow)
Restore a project from a Markdown file (e.g., after an AI refactor):
```bash
code-assembler --rebuild refactored_codebase.md --output-dir ./restored_project
```
The full loop: assemble → paste into your LLM → ask for changes → save the response → `--rebuild` it back into place. Every generated snapshot carries a hidden metadata manifest, so this round-trip works even weeks later.

#### What a rebuild gives back

An unmodified file comes back with the same bytes: line endings (LF, CRLF, CR), encoding and byte order mark included, on any system. A modified file keeps its line endings and encoding. Except:

- **Truncated or compressed files** (`--compress`, or larger than the size limit): the snapshot only holds part of them, so `--rebuild` doesn't write them, names them and exits with code 1. A snapshot made by 4.8 doesn't say which they are: `--rebuild` still writes that part in place of the file.
- **Mixed line endings:** the most frequent one is used throughout. Both the assembly and `--rebuild` say so.

`--rebuild` lists the files whose content is not the original one. Check that you, or your LLM, did edit each of them. If the file itself can't be told from an example quoting it in another file, because both the file and its fences were edited, it isn't written, and a message says so.

Each file is written under `--output-dir`, at its path relative to the directory the snapshot was made from. If all the files were beside that directory (`../p/src`, or an absolute path given from elsewhere), the common `../` is dropped. If only some were (`src ../shared`), those are refused: assemble from a directory that holds them all. Files that were on another Windows drive go in `_drives/D/…`.

**If a file of the snapshot is missing, `--rebuild` says which and exits with code 1.** The others are written.

Your LLM may also change the list of files:

- **A new file** is a block like the others: a heading with nothing but its path in backticks, then its code. It may come anywhere, even after the end of the snapshot. `--rebuild` writes it, in UTF-8 with LF line endings, and says so. It never replaces a file that was already in the output directory with another content. If it is a document that shows other files, its fence must be longer than theirs.
- **A renamed file** is a block with another path. The new file is written, and the old one reported as missing.
- **A deleted file** is a block that is no longer there. It is reported as missing. `--rebuild` never deletes a file of the output directory: that's for you to do. If your LLM shows the deleted file in its comments, `--rebuild` can't tell it from a file that was moved out of the snapshot: it is written, and reported with its line number.

So after a renaming or a deletion, the exit code is 1 by design: check that the files reported are the ones you expect.

**Any other code block that your LLM added is reported**, with its line number and exit code 1: `--rebuild` doesn't guess. It may be a new file whose heading isn't exactly as expected, such as ``### `src/new.py` (new file)``: correct the heading, and run the command again. Or it may be a command in the comments of your LLM: then there is nothing to do. A heading that names an unknown file, with no code block after it, is reported too. So is a file that your LLM shows again in its comments, as it was or as it is now: the one inside the snapshot is used.

**The metadata block at the end of the snapshot must come back unchanged.** It is the list of the files to expect. The snapshot asks your LLM to leave it as it is, but some update it all the same: `--rebuild` then says so and exits with code 1, because it can't name a file that was forgotten and taken out of the list. The files are written. Compare them with the original project.

In a snapshot made by 4.7 or earlier, neither new files, nor these blocks, nor a change of the metadata are recognized.

**Rebuild a snapshot with the version that made it, or a later one.** 4.7.1 and earlier refuse the snapshots made since 4.8 ("No valid metadata found").

A file that isn't UTF-8 also comes back intact if unmodified. It is read in the encoding it declares (`# -*- coding: … -*-`, `<?xml encoding="…"?>`), or else in a guessed one, and then some characters may be wrong in the snapshot. In a UTF-8 file with a few invalid bytes, those are shown as `�`. If its bytes couldn't be restored, a file is left out. The *Stats* section of the snapshot names all of these files, and the ones left out for another reason, such as their size.

What a snapshot holds, and how to read one without this tool: [the snapshot format](https://github.com/xmehaut/code-assembler-pro/blob/main/docs/SNAPSHOT_FORMAT.md).

### 4. Compress a Dependency (The "Skeleton" Workflow)
Generate a lightweight snapshot of a third-party package — full structure, minimal tokens:
```bash
# Your own code — full detail
code-assembler src/ --ext py --output my_package.md

# A dependency — without the bodies of the functions
code-assembler .venv/lib/some_dep/ --ext py --compress --output dep_skeleton.md
```

---

## An archive for an LLM that opens files

```bash
code-assembler . --ext py md --zip
```

With the archive, tell the model: `Read _START_HERE.md first, and follow it.` Some models don't open that file on their own.

The command writes `codebase.zip`, to upload to an LLM that can open files and run commands. It holds:

- your files, byte for byte, with nothing to parse on the way;
- `_START_HERE.md`: what to read first, and how to give changes back as a patch;
- `_context/INDEX.md`: the directories with their size in tokens, and what is missing;
- `_context/maps/`: one code map per directory, so that the model opens only the files it needs;
- `_context/MANIFEST.json`: one entry per file, with its hash, for tools.

**The same files give the same archive**, byte for byte, with the same options and the same versions of code-assembler,
Python, chardet and parsers, at the same Git commit.

**Apply the patch** the model gives back, from the directory the names start from: the current one, unless the screen
said `The names start from …`.

```bash
git apply changes.patch
```

**In a subdirectory of a Git repository, that command does nothing, and says nothing:** Git skips the files of the
patch. The screen then gives the command to use instead, which works from anywhere in the repository:

```bash
git apply --directory=path/to/subdirectory changes.patch
```

For the lines of a file with CRLF line endings, `git apply` warns of `trailing whitespace`. It changes nothing.

**If the model gives back files, or an archive, instead of a patch,** don't copy `_context/` nor `_START_HERE.md` into your project, and look at `git diff` before you commit: a file in which every line changed has lost its line endings.

With `--compress`, a file of code that has a map is **only** in its map: the model knows what exists, not how it works.
Documents, data and the code without a map are still there whole, and the screen names the latter.

**Check what you share.** An archive holds the files as they are, secrets included. `--compress` doesn't hide them: a
map keeps the constants and the code at module level.

A file too large (`--max-size`) is left out and named, never truncated. `--zip` can't be used with `--since`, `--clip`,
`--rebuild` or `--interactive`.

---

## 🧙 Interactive Mode

Prefer a guided setup over remembering flags? Launch the wizard — it shows its own live prompts and a full configuration summary before running, so there's nothing to memorize here:

```bash
code-assembler -i
```

Answer its questions once, then save them to skip the wizard on every future run:

```bash
code-assembler . --ext py md --save-config my_project.json
code-assembler --config my_project.json   # reruns with no prompts — see JSON config below
```

**Keyboard shortcuts:** `Enter` accepts the default value · `Ctrl+C` cancels at any point · `Ctrl+D` ends a list input (paths, patterns).

**FAQ**

- **How do I get my code back from the Markdown file?** `--rebuild` — it uses the hidden JSON metadata to recreate your exact folder structure (see workflow 3 above).
- **Does `--clip` work on Linux?** Yes, but install `xclip` or `xsel` first. Works natively on Windows and macOS.
- **Can I skip the wizard next time?** Yes — see `--save-config` above.

---

## 📖 CLI Options Reference

| Option | Description |
|--------|-------------|
| `paths` | Files or directories to analyze. If there is no file to assemble, nothing is written and the exit code is 1 |
| `--ext` / `-e` | Extensions and filenames to include (e.g., `py md Dockerfile`) |
| `--output` / `-o` | Output file name (default: `codebase.md`, or `codebase.zip` with `--zip`) |
| `--zip` | Write an archive: the files as they are, an index and code maps |
| `--since` / `-s` | Delta Mode: Only include changes since this snapshot |
| `--rebuild` | Reconstruct project from a Markdown file (exit code 1 if a file is missing or was only found outside the snapshot, if a file is only partly in the snapshot, if a new file was not written, if a file that a README shows is in one block less, if a code block was not used, or if the metadata block was changed) |
| `--output-dir` | Target directory for reconstruction |
| `--clip` / `-k` | Copy result directly to clipboard |
| `--dry-run` | Preview rebuild without writing files (only with `--rebuild`, like `--output-dir`) |
| `--compress` / `-z` | Leave the bodies of the functions out |
| `--compress-level` | `signatures` (default), or `summaries`: only the first line of the docstrings (Python) |
| `--interactive` / `-i` | Launch the interactive wizard |
| `--description` | Free-text description embedded in the frontmatter |
| `--config` / `-c` | Load a JSON configuration file |
| `--save-config` | Save the current CLI flags to a JSON file (no wizard needed) |
| `--exclude` / `-x` | Patterns to exclude (added to defaults): see *Exclusion patterns* below |
| `--show-excludes` | Print the full list of default exclusion patterns |
| `--no-recursive` | Disable recursion into subdirectories (default: recursive) |
| `--no-readmes` | Disable automatic README inclusion for folder context |
| `--no-default-excludes` | Disable the built-in exclusion patterns entirely |
| `--max-size` | Maximum file size in MB (default: 10.0) |
| `--version` | Show version and exit |

#### Exclusion patterns

| Pattern | What it excludes |
|---|---|
| `build`, `*.egg` (no `/`) | Every file or directory of that name, in the paths given |
| `src/generated`, `tests/*/data` (with `/`) | The path, wherever it is found in the path of a file. `*` and `?` stand for characters of one name, `**` for any number of directories: `**/secret/*`, `src/**/keys.py` |
| `/home/me/app/src/secret` (absolute) | That path only, however the paths to assemble are given |

- Case is ignored. `[` and `]` are ordinary characters in a pattern with `/`: `app/[slug]/*`.
- **A pattern without `/` only looks at the last name of each path given, and at what is inside.** So `code-assembler venv/lib` does assemble the files of `venv/lib`, although `venv` is excluded by default. And a file given by its own path is never excluded.
- **If one of your patterns excludes nothing, a warning names it.** Check it before you share the snapshot.

---

## 🗜️ Compression Mode — How It Works

`--compress` reduces each file to a map: everything but the bodies of the functions. Signatures, docstrings, imports,
constants and the code at the level of the module stay. The goal is to give an LLM full context about a codebase's shape
and API surface without the implementation noise.

```python
# Original (full file) — ~70 tokens
def connect(host: str, port: int, timeout: float = 30.0) -> Connection:
    """Establish a TCP connection to the server."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    sock.connect((host, port))
    return Connection(sock)

# Compressed — ~35 tokens
def connect(host: str, port: int, timeout: float = 30.0) -> Connection:
    """Establish a TCP connection to the server."""
    ...
```

- **Only the body is replaced, exactly.** So a change in a body, a comment included, doesn't change the map by a byte,
  unless the file is said to be partial.
  In the other languages, a body becomes `{ /* ... */ }`, even if it is a mere expression (`x => x * 2`), wherever that
  is valid code.
- **`--compress-level summaries`** keeps only the first line of each docstring, in Python: the map of a
  well-documented project is about a third shorter.
- **A file that is left whole is named**, with the reason, on stderr and under *Stats*: a missing parser, a language
  that isn't supported, or a syntax error in Python. For the other languages, a map is made even if the parser doesn't
  understand everything, and the file is named too. Documents and data (Markdown, JSON, YAML, CSS…) have no functions:
  they stay whole, and nothing is said.

**Language support:**

| Language | Requirement |
|----------|-------------|
| Python | ✅ Always available (stdlib `ast`) |
| JavaScript / JSX | `pip install "code-assembler-pro[compress-js]"` |
| TypeScript / TSX | `pip install "code-assembler-pro[compress-ts]"` |
| Rust | `pip install "code-assembler-pro[compress-rust]"` |
| Go | `pip install "code-assembler-pro[compress-go]"` |
| Java | `pip install "code-assembler-pro[compress-java]"` |
| C | `pip install "code-assembler-pro[compress-c]"` |
| C++ | `pip install "code-assembler-pro[compress-cpp]"` |
| C# | `pip install "code-assembler-pro[compress-cs]"` |
| PHP | `pip install "code-assembler-pro[compress-php]"` |
| Ruby | `pip install "code-assembler-pro[compress-rb]"` |
| Lua, Swift, Kotlin, Scala | `pip install "code-assembler-pro[compress-all]"` |

**Limits:**

- **C and C++ files are often said to be partial**, because of macros and of the usual `extern "C"` guard. Their maps
  keep what is declared, and may keep some bodies.
- A `.h` file is read as C, or as C++ if that works better: for a project of C++, install both parsers.
- The body of a Python `lambda` stays in the map.
- The functions defined in a function are not in it.

Missing parsers are reported at startup with the exact install command — other files are passed through unchanged.

---

## 🔌 Programmatic API

Code Assembler Pro can be integrated into your Python pipelines (CI/CD, custom AI agents).

### Basic Assembly
```python
from code_assembler import assemble_codebase

markdown = assemble_codebase(
    paths=["./src"],
    extensions=[".py", ".js"],
    output="context.md"
)
```

### Compressed snapshot of a dependency
```python
markdown = assemble_codebase(
    paths=[".venv/lib/requests"],
    extensions=[".py"],
    output="requests_skeleton.md",
    compress=True,
)
```

### Incremental Update (Delta Mode)
```python
assemble_codebase(
    paths=["./src"],
    extensions=[".py"],
    since="previous_snapshot.md",
    output="delta_update.md"
)
```

### Code maps and archives

```python
from code_assembler import assemble_zip, code_maps

maps = code_maps(["./src"], [".py"])  # {"src/pkg": "# Code map of `src/pkg/`…", …}; nothing is written
result = assemble_zip(["."], [".py", ".md"], "codebase.zip", compress=False)
print(result.files, result.tokens, result.left_out)
```

A map holds the imports, constants, signatures and docstrings of the files of one directory, `"."` being the root. It
only changes when those do: a commit that changes the body of a function changes no map. `docstrings="first_line"`
keeps the first line of the Python ones.

### Project Reconstruction
```python
from code_assembler.rebuilder import CodebaseRebuilder

rebuilder = CodebaseRebuilder("ai_response.md", "./new_src")
count, messages = rebuilder.rebuild()
```

### Multi-module (monorepo) assembly
```python
from code_assembler import assemble_modules

result = assemble_modules({
    "extensions": [".py"],
    "output": "codebase.md",
    "modules": {
        "shared": {"paths": ["./libs/core"]},
        "api": {"paths": ["./api"], "depends_on": ["shared"]},
    },
})
# result == {"succeeded": {"shared": "codebase_shared.md", "api": "codebase_api.md"},
#            "failed": {}}
```
One bad module (bad path, permission error) doesn't abort the others — see
`failed` in the result and *Monorepo Assembly* below for the full picture.

---

## ⚙️ Advanced Configuration (JSON)

For complex or repeated setups, save your configuration to a JSON file instead of retyping flags — either by hand from the template below, or generated for you by the interactive wizard's `--save-config`.

```json
{
  "paths": ["./src"],
  "extensions": [".py", ".md"],
  "exclude_patterns": [],
  "output": "codebase.md",
  "description": "",
  "recursive": true,
  "include_readmes": true,
  "use_default_excludes": true,
  "max_file_size_mb": 10.0,
  "truncate_large_files": true,
  "truncation_limit_lines": 500,
  "show_progress": true,
  "compress": false,
  "compress_level": "signatures"
}
```

Only `paths` and `extensions` are required — every other key falls back to the default shown above if omitted.

| Key | Default | Notes |
|---|---|---|
| `paths` | *(required)* | At least one path |
| `extensions` | *(required)* | At least one; exact filenames like `Dockerfile`/`Makefile` are auto-detected (capitalized, no leading dot) |
| `exclude_patterns` | `[]` | Added to the defaults, not a replacement — see `use_default_excludes` |
| `output` | `"codebase.md"` | `output_file` is another name for it |
| `zip` | `false` | An archive instead of Markdown, at the root of the config only. An `output` in `.md` becomes `.zip`. `truncate_large_files` and `truncation_limit_lines` have no effect |
| `description` | *(none)* | Free text embedded in the frontmatter. Omitted entirely from the frontmatter when not set — not written as `null`/`""` |
| `recursive` | `true` | |
| `include_readmes` | `true` | |
| `use_default_excludes` | `true` | `false` disables the built-in `__pycache__`, `.venv`, etc. patterns (run `--show-excludes` to see the full list) |
| `max_file_size_mb` | `10.0` | |
| `truncate_large_files` | `true` | |
| `truncation_limit_lines` | `500` | |
| `show_progress` | `true` | |
| `compress` | `false` | |
| `compress_level` | `"signatures"` | Or `"summaries"`: only the first line of the docstrings (Python) |

Run it with:
```bash
code-assembler --config assembler_config.json
```

**CLI flags override the JSON file, not the other way around** — any flag passed alongside `--config` wins over the matching JSON key, and paths replace `paths`. One exception: `--exclude` *adds* its patterns to `exclude_patterns`, so that nothing the file excludes gets out:
```bash
code-assembler --config base_config.json --compress --since last_snapshot.md
code-assembler --config base_config.json --exclude secrets --output for_review.md
```
Handy for keeping one stable base config and only varying what changes per run. Note that `--since` is never a JSON key itself — delta mode always comes from this flag, config file or not. `--save-config` can't be combined with `--config`.

### 🗂️ Monorepo Assembly (`modules`)

For a repo with several independent sub-projects, `modules` assembles all of
them in one pass — one output file each, instead of one invocation per
sub-project run by hand. **JSON-only** — there's no `--modules` flag, since
this describes a structure, not a one-shot command.

```json
{
  "extensions": [".py"],
  "output": "codebase.md",
  "modules": {
    "shared":   { "paths": ["./libs/core", "./libs/utils"] },
    "api":      { "paths": ["./api"], "depends_on": ["shared"],
                  "description": "REST API — auth, billing, webhooks" },
    "frontend": { "paths": ["./frontend"], "extensions": [".ts", ".tsx"],
                  "depends_on": ["shared"],
                  "description": "React SPA consuming the API" }
  }
}
```

```bash
code-assembler --config monorepo.json
```

- Every root-level key (`extensions`, `compress`, `description`, …) is each
  module's default; a module's own key **replaces** it entirely — no
  merging, so a module needing the root's `exclude_patterns` plus its own
  must repeat them.
- Output filenames are derived from the root `output`: `codebase.md` →
  `codebase_api.md`, `codebase_frontend.md`, `codebase_shared.md`. Set a
  module's own `"output"` to override.
- `depends_on` is a list of other module names, purely declarative (no
  import analysis) — validated when the config loads: an unknown name or a
  module depending on itself fails immediately, before anything is written.
- Every module's frontmatter gets a `siblings` list — the other modules'
  file name, description, and token count — so an agent can decide what
  else to open without opening it first:
  ```yaml
  module: "api"
  depends_on: ["shared"]
  siblings:
    - { module: "frontend", file: "codebase_frontend.md", description: "React SPA consuming the API", tokens: 42000 }
    - { module: "shared",   file: "codebase_shared.md",   description: "",                             tokens: 8500 }
  ```
- One bad module (bad path, permission error) doesn't abort the batch — the
  rest still get built, the failure is reported, and the exit code is 1:
  ```
    ✅ shared -> codebase_shared.md
    ✅ api -> codebase_api.md
    ❌ frontend: path(s) not found: ./frontend

  🚀 2/3 module(s) assembled
  ```
- `--since` and CLI overrides (`--compress`, `--description`, …) aren't
  supported alongside a `modules` config — there's no single snapshot to
  diff against N independent outputs, and no single module to apply an
  override to. Set these inside the JSON itself, at the root or per module.
- Each module's `.md` file is a complete, independent snapshot — `--rebuild`
  works on any one of them exactly as it would on a single-project file.
- **With `--zip`** (or `"zip": true` at the root), the modules make one archive: a file asked by several is in it once,
  and the index describes each module. A module with `"compress": true` has its code only in the maps, except the files
  that another module asks for whole. A module that fails stops everything, and nothing is written.

---

## 🤝 Contributing

Contributions are welcome!
1. Fork the Project.
2. Create your Feature Branch (`git checkout -b feature/AmazingFeature`).
3. Commit your Changes (`git commit -m 'Add some AmazingFeature'`).
4. Push to the Branch.
5. Open a Pull Request.

Read [AGENTS.md](https://github.com/xmehaut/code-assembler-pro/blob/main/AGENTS.md) first: how the tool works, the mistakes to avoid, and how to write the fragment in `changelog.d/` that any visible change needs.

---

## 📄 License

Distributed under the MIT License. See [LICENSE](https://github.com/xmehaut/code-assembler-pro/blob/main/LICENSE) for more information.

---

**Code Assembler Pro** — *Give your AI the context it deserves, then take the code back.* 🚀
