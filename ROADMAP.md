# 🗺️ Roadmap — Code Assembler Pro

## Where this is going

Models get better, and more of them work with tools. That leaves two readers for
what this tool makes:

```
Code ↔ [code-assembler] ↔ Markdown ↔ [LLM]            a person hands the code over
Code → [code-assembler] → code maps → agent, program  it asks for what it needs
```

- **A person whose LLM can't see the files:** a web chat, an API call. The single
  Markdown document is for them. It must be exact, both ways.
- **An agent with a shell, or a program.** It already lists, searches and reads
  files, so a dump of everything is no use to it. What it lacks is the level
  between file names and whole files: a **code map**, the signatures and
  docstrings of a directory, in one read.

Every feature has to pass one of two tests: it gives something that `ls`, `grep`
and `cat` don't, or it protects the user from a demonstrated failure. Anything
else is in [Non-goals](#-non-goals).

---

## 1. 🧭 Next, 4.9.0: code maps, and a zip to carry them

**Maps that can be trusted.** `--compress` already makes most of a map, with
gaps: it loses some signatures, keeps some bodies, and leaves TypeScript, PHP and
several other languages whole. A map with a missing signature is worse than no
map: the agent concludes that the function doesn't exist. 4.9.0 fixes this for
every language announced, and checks it in CI: on real code for Python, on a test
file for each other language.

**`--zip`.** An LLM with a sandbox can open an archive. It then gets:

- the files, byte for byte, with nothing to parse on the way;
- `_START_HERE.md`: what to read first, and how to give changes back as a patch;
- `_context/INDEX.md`: every file with its size in tokens, and what was left out;
- `_context/maps/`: one map per directory, so that it opens only the ones it needs;
- `_context/MANIFEST.json`: hashes, source commit, tool versions.

The same files, with the same tools and options, give the same archive. A commit
that only changes the body of a function changes no map: a program that keeps
the maps of a repository sees a new version only when what the code offers
changes. The maps are also available from Python, without a zip.

The single Markdown file stays the default.

---

## 2. 🔒 Then: protect the user

### 2.1 Secret scanning (`--scan-secrets`)

**The tool's worst outcome:** a user assembles a project, gives it to a cloud LLM,
and ships a key, a `.env` or a token to a third party. It can't be undone, and the
tool made it easy. A zip makes it easier still.

- Common credential formats, plus an allow-list.
- The file is **left out** by default, with a loud warning. `--fail-on-secret` for CI.
- Same check for Markdown, `--clip` and `--zip`.

### 2.2 Preview a rebuild (`--rebuild --diff`)

Since 4.8.0, `--rebuild` lists the files that differ from the ones assembled, and
exits with an error if one is missing. `--dry-run` writes nothing, but it only
names the files: it shows neither which ones differ, nor what would change in them.

- `--diff` shows what would change, before anything is written.
- A file that comes back much shorter is not overwritten without `--force`: that
  is what a truncated LLM response looks like.

### 2.3 `--verify`

Assemble, rebuild in memory, compare. CI already does this on this repository
(`.github/scripts/check_roundtrip.py`); this makes it one command for any project.

---

## 3. 🤖 Then: maps on demand, for agents

This section is the design discussion `AGENTS.md` refers to.

**Why not "expose everything as MCP tools", the first plan.** An agent with a
shell has no reason to call a tool that dumps a project. And rebuild is the wrong
half to give it: an agent that can write files edits them. A map does pay, in
three situations precise enough to be written in a skill:

1. **First contact with unfamiliar code:** one read instead of a dozen.
2. **The surface of a dependency** it is about to call.
3. **Handing over** to a sub-agent that starts cold, or to a long-context model
   asked a question nobody knows how to search for.

Not for: reading a file about to be edited, or finding a symbol.

### 3.1 From the command line

```bash
code-assembler src/billing --ext py --compress --max-tokens 8000 --stdout
```

- **Standard output holds the document and nothing else**, as UTF-8 bytes on every
  system. Progress and warnings go to standard error.
- **`--max-tokens`** chooses the files that fit, with a stated strategy: most
  recent first, entry points first, or most files. The top of the output names
  what was left out and what could not be compressed, each with its size.
- Both options follow the `--config` rule of `AGENTS.md`: forwarded with an
  ordinary config, where `max_tokens` is also a key; refused with `modules`.
- `--stdout` works with `--since`. It is refused with `--clip` and `--rebuild`.

### 3.2 A Markdown snapshot without a clock

Two snapshots of the same code differ today: they hold the time of the run and
the date of every file. A cached prompt is then paid for again, and a job that
stores snapshots sees a change every night.

- No date in the default output. `--timestamp` puts `generated_at` back, in the
  metadata block.
- Paths relative to the assembled root, not to the working directory. No user name
  ends up in a path, and `--since` has no directory to guess when both runs are
  given the same paths. Still to be defined: the root when several paths are given,
  and what `--since` and `--rebuild` do when it has changed.
- A stable order, including for two names that differ only in case.
- `source_commit` when everything comes from one Git repository, with
  `dirty: true` if there are uncommitted changes. Never an error without Git.

**The guarantee, and its limit:** same bytes for the same files, options and
version of code-assembler. With `--compress`, also the same version of Python and
of the parsers, since they decide what can be compressed. For a file that isn't
UTF-8, also the same version of chardet, which guesses its encoding.

**What it breaks:** agents that read `generated_at` in the frontmatter. An older
version given such a snapshot with `--since` reports every file as new. The
`generated_at` shared by the files of a `modules` batch goes too. The metadata must
keep a `files` dictionary, or 4.8 answers "No valid metadata found". Every path
changes once for a program that stores snapshots.

### 3.3 A skill, measured before it ships

The same questions on an unfamiliar repository, with and without it, counting tool
calls and input tokens to the first right answer. No gain, no release.

### 3.4 An MCP server, only if 3.1 and 3.3 prove useful

A thin wrapper, in an optional extra. It gives maps. It doesn't rebuild before 2.2
has shipped, and then with a preview by default.

---

## 4. 📦 5.0: the zip by default?

Only if it is measured to be better: the same questions, with a zip and with a
single file, for models that have a sandbox. Changing a default breaks scripts,
and `assemble_codebase()` returns text today, hence a major version. The single
file stays available, for every LLM that can't open an archive.

---

## 🚫 Non-Goals

Each is a reasonable idea that would dilute the tool:

| Not doing | Why |
|---|---|
| Knowledge graph / import graph | That's [Graphify](https://github.com/Graphify-Labs/graphify)'s fight, with far more resources. This tool gives the code itself, or a map computed from the files when asked. |
| Vector store / RAG / embeddings | Retrieval pays when the corpus can't fit. Below that it adds failure modes for nothing. |
| Applying edits for an agent | It already has better: its editor, or `git apply`. |
| Executable helpers in the zip | A careful agent doesn't run code from an uploaded archive, and it has `find` and `grep`. |
| Web UI (viewer + chat) | A separate product, not a feature of a CLI tool. |
| Watch mode | `--since` already covers incremental work. |
| Named profiles | `--config file.json` already does this. |
| Dependency summary | An LLM reads `pyproject.toml` or `package.json` directly. |

---

## 🔧 Maintenance

Small enough for any release:

- **Validate the whole config before writing** (4.9.0): an unknown key such as
  `"extentions"` still surfaces as a cryptic error.
- **Describe the snapshot format** in `docs/`, for other tools that read it (4.9.0).
- **Say what `--compress` saved:** `Original: X → Compressed: Y`.

---

## 🐛 Known issues

- **Paths are relative to the working directory**, not to the assembled root (3.2).
  Run from elsewhere, a snapshot has paths like `../../Users/me/project/a.py`.
  `--rebuild` and `--since` cope with them, but the snapshot changes with the
  directory it was made from.
- **`--compress` doesn't handle every language announced** (1): TypeScript, TSX,
  PHP, C#, Ruby, Lua, Swift, Kotlin and Scala files are left whole, and JavaScript
  arrow functions keep their body. In Python, a function written on one line loses
  its signature, and a function defined under `if` or `try` keeps its body.
- **The output file is assembled into the next snapshot** when it lies in the
  assembled directory and its extension is asked for. Until 4.9: `--exclude
  codebase.md`.
- **A symbolic link to a parent directory is followed**, and the same files are
  assembled many times (4.9.0).

---

## ✅ Shipped

| Version | Feature |
|---------|---------|
| **v4.4.0** | Rebuild Mode (`--rebuild`), Delta Mode (`--since`), Clipboard (`--clip`) |
| **v4.5.x** | Code compression (`--compress`), per-language tree-sitter extras, robustness pass |
| **v4.6.0** | YAML frontmatter (agent-discoverable rebuild instructions), README-context fence fix, docs consolidation |
| **v4.6.1** | Metadata/truncation false-positive fixes (found by running the tool on itself) |
| **v4.7.x** | `description`; multi-module assembly (`modules`, `depends_on`, `siblings` with token counts); table-of-contents headers for top-level paths |
| **v4.8.x** | Reliability: unmodified files rebuilt byte for byte on every system, or named when they can't be; files added by the LLM written back; `--since` compares contents; exclusion patterns with wildcards and absolute paths, and a warning when one excludes nothing; an error instead of a silent loss; tests on Linux, Windows and macOS |

---

## 🧪 Release gate

**Run code-assembler on code-assembler before every release**, and rebuild the
result: its own documentation describes its own markers, which no synthetic test
had thought to do. One such run on 4.6.0 found two bugs that 106 passing tests had
missed. CI now does it on every pull request, on Linux, Windows and macOS, and
fails if a single byte differs (`.github/scripts/check_roundtrip.py`).

---
*Last updated: December 2026 — v4.8.0*
