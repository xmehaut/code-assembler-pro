# Multi-module assembly (`modules`): specification

> **Reconstructed in December 2026.** The original document was never committed and is lost. This version was rebuilt
> from the v4.7.1 code (`55ec53a`), its tests, `AGENTS.md`, `README.md` and the 4.7.0 changelog entry. Section numbers
> match the existing references in the code and tests. Titles and wording are new, and so is anything the sources do
> not state. It describes the behaviour of 4.9.0.

## 1. Purpose

Assemble the sub-projects of a monorepo in one pass, with one complete, independent snapshot per sub-project. Each
snapshot says which others exist, so that an agent can choose what to open next without opening it first.

## 2. Configuration

`modules` is a root-level key of the JSON config. There is no CLI flag: it describes a structure, not a one-shot
command. (`zip`, also a root key, has one: §11.) Its value is a non-empty object of `{name: module config}`. `output_file` is another name for `output`, at the
root and in a module; with both, `output` wins.

```json
{
  "extensions": [".py"],
  "output": "codebase.md",
  "modules": {
    "shared":   { "paths": ["./libs/core", "./libs/utils"] },
    "api":      { "paths": ["./api"], "depends_on": ["shared"],
                  "description": "REST API" },
    "frontend": { "paths": ["./frontend"], "extensions": [".ts", ".tsx"] }
  }
}
```

When the key is present, `assemble_from_config()` returns the batch summary (§10), a `dict`, instead of the Markdown
text. `assemble_modules()` takes the same config as a `dict` and returns the same summary.

### 2.1 `paths` belongs to the modules

- `paths` at the root together with `modules` is an error: the two are mutually exclusive.
- Every module must define its own `paths`.

## 3. Inheritance

Every root key is each module's default, except `modules`, `paths`, `output` and `depends_on`. A key set in a module
**replaces** the root value entirely. Nothing is merged, lists included: a module that needs the root's
`exclude_patterns` plus its own must repeat them. One rule for every key. A pattern of the root that excludes nothing is
only reported if no module needs it.

`extensions` must be set at the root or in the module. A module without any is an error.

## 4. Output files

A module's own `output` is used as is. Otherwise the name is derived from the root `output` (default `codebase.md`):
`_<module name>` is inserted before the extension, `.md` is added if there is none, and the directory is kept.

| Root `output` | Module | File |
|---|---|---|
| `codebase.md` | `api` | `codebase_api.md` |
| `codebase` | `api` | `codebase_api.md` |
| `snapshots/codebase.md` | `api` | `snapshots/codebase_api.md` |

A module name must not contain `/` or `\`, because it becomes part of a file name.

The directory of an output is not created: a module whose `output` is in a missing directory fails, as does one whose
`output` ends with `/`, which names a directory and not a file.

Two modules that would write the same file are an error. The files are compared, not their names (`./same.md` is
`same.md`), and case is ignored on every system.

**With `zip`**, there is one output for the whole batch, the archive: the root `output` (default `codebase.zip`; a
name in `.md` becomes `.zip`). The `output` of a module has no effect, and is named. Nothing is derived, and two
modules may name the same file.

## 5. `description`

Optional free text, also available outside `modules`. It is written to the frontmatter as an escaped YAML string and
left out when not set. In a batch it follows §3: a root `description` applies to every module that has none.

## 6. `depends_on`

A list of names of other modules in the same block. It is declarative: it is copied to the frontmatter, and no import
is analysed.

- An unknown name, or a module naming itself, is a configuration error. The order of declaration does not matter.
- Cycles between different modules are accepted.
- It is not inherited: a root `depends_on` would also apply to the module it names. A root one is ignored.

## 7. Frontmatter of a batch

Each file gets the usual frontmatter plus three fields, which are absent outside a batch:

| Field | Content |
|---|---|
| `module` | the module's name |
| `depends_on` | its list, `[]` if none |
| `siblings` | every other module that was assembled, `[]` if none |

A `siblings` entry has `module`, `file` (the path of its file **from the directory of this one**, with `/`: the file
name alone when both are in the same directory), `description` (`""` if none) and `tokens`. Names, paths and
descriptions are written as quoted YAML strings: a module called `yes`, `123` or `a: x` stays that string.
A module that failed is not a sibling, but may still be named in another's `depends_on`.

## 8. Out of scope

- Nested modules, or names that contain a path.
- Dependencies deduced from imports.
- Merging root and module values.

## 9. Batch consistency

All files of a batch share the `generated_at` of their frontmatter, and every `siblings` list is computed from the same
complete batch. The date in the header of the document and the one in the metadata block are each module's own.

**Implementation note.** This takes two phases. Phase 1 assembles and writes each module with an ordinary
frontmatter. Phase 2, once every module has been attempted, rewrites only the frontmatter of each successful file.
Each file is therefore written twice. The body is not changed by phase 2.

## 10. Errors

**Configuration errors** (§2, §3, §4, §6) raise `ValueError` before any file is written. So do, in any module: a key
that does not exist, a value of the wrong type, a module without `extensions`, and a compression level that does not
exist.

**Runtime failures** (missing path, permission error) concern one module. It is reported and the others are still
assembled. In a batch, a path that does not exist is a failure, whereas `assemble_codebase()` alone only warns about it
if another path exists. A module with no file to assemble fails too: nothing is written for it, and the file of a
previous run is left as it is. The command then exits with code 1, even if other modules were assembled.

```python
{"succeeded": {"api": "codebase_api.md"}, "failed": {"ghost": "path(s) not found: ./ghost"}}
```

**With `zip`**, a module that fails, a missing path included, stops the whole batch: nothing is written. A file asked
by several modules is in the archive once. It is only in its map if every module that asks for it has `compress`. The
`description` of the root is the one of the archive; each module has its own in the index. `zip` is a key of the root:
in a module, it is an error.

## 11. What a `modules` config refuses

- `--since`, and a `since` key in the config: there is no single snapshot to compare N outputs with.
- CLI overrides, that is, paths and any option that changes a key of the config (`--exclude`, `--ext`, `--output`,
  `--compress`, `--description`…): there is no single module to apply them to. Set the key in the JSON. `--zip` is the
  exception: it applies to the whole batch.
- `--clip`: there is no single text to copy. It is refused before anything is assembled.

They are refused with a message, never guessed at. `--rebuild` works on each output file, as on any snapshot.

## 12. Backward compatibility

A run without `modules` and without `description` has the same frontmatter fields as before 4.7.0.
