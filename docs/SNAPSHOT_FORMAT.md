# The snapshot format

What a program, or a person, needs to read a snapshot made by code-assembler 4.8 or later, without code-assembler.

Sections 1 to 3 are enough to get the files back from a snapshot that nobody has modified. Section 4 is about snapshots
that an AI, or someone, has edited, and section 5 about the archive of `--zip`, which holds the files as they are.

## 1. What a snapshot is for

A snapshot is one Markdown document that holds a set of text files, for an LLM to read and possibly to edit.

| Kind | Made by | It holds |
|---|---|---|
| Snapshot | a plain run | every file that was selected |
| Delta | `--since` | only the files added or changed since a previous snapshot |
| Module snapshot | `modules` in a config | the files of one module; its frontmatter names the others (see [MODULES_SPEC.md](MODULES_SPEC.md)) |
| Compressed | `--compress` | signatures and docstrings instead of the whole code of some files: those can't be given back |

All have the same layout.

## 2. Layout

The document is UTF-8, with LF line endings. A tool may have converted them (Git, an editor): convert CRLF and CR to LF
before reading. The line endings of the source files are recorded in the metadata, not in the text.

**Only LF ends a line.** U+2028, U+2029, U+0085, form feed and the like are content: don't split the document with a
function that knows them as line breaks.

In this order:

1. A YAML frontmatter between two `---` lines.
2. A header for readers: title, table of contents, architecture, statistics. It also lists what is **not** in the
   document or should be read with care: skipped files, doubtful encodings, files not compressed.
3. The body: directory headings, README context, and one block per file.
4. The guard line and the metadata block.

### 2.1 Frontmatter

`type` is `source-bundle`. `generator_version` is the version that wrote the file, `files` the number of files in it,
`tokens_estimate` a rough count. `description` is there when one was given. `rebuild` is the command that gives the
files back. In a module snapshot, `module`, `depends_on` and `siblings` are added.

### 2.2 Body

A file is a heading that holds its key in backticks and nothing else, at most one blank line, and a fenced block:

````markdown
### `src/app.py`

```python
print("hello")

```
````

- The number of `#` follows the depth of the directory, and carries no other meaning.
- The fence is three backticks or more, always longer than any run of backticks that starts a line of the content
  (after spaces or tabs). So the first line made of exactly the same fence ends the block.
- The content is everything between the opening line and the line break that precedes the closing fence. A file that
  ends with a line break therefore shows a blank line before the closing fence.

Two cases, with the fences written `~~~` here so that they can be shown:

| File | Block, between the opening and the closing fence |
|---|---|
| Empty | one empty line |
| `x = 1`, without a final line break | the line `x = 1`, and nothing else |

A key that holds a backtick or a line break can't be read back from its heading: don't look for it, and say that the
file is not given back. The assembly names such a file.

A directory has a heading of the same shape, whose name ends with `/`, and no block.

A README is shown first in its directory, under a `README context` heading, up to a `---` line. It is **not fenced**, so
it can contain headings and code blocks that look like files. It is context only: if the README is among the files, it
also has its own block, like any other file.

A file larger than the size limit may be cut. Its content then ends with a comment saying how many lines are shown.

### 2.3 Keys

The key of a file is its path relative to the directory the snapshot was made from, with `/` separators, on every system.
It is the same in the heading and in every part of the metadata.

- A file outside that directory has a key starting with `../`.
- A file on another Windows drive is `_drives/D/path`, or `_drives/UNC/server/share/path`.

### 2.4 The guard line and the metadata block

The document ends with a comment that tells whoever edits it to copy the block unchanged, then the block itself:

```text
<!-- CODE_ASSEMBLER_METADATA below: copy this block unchanged, …-->
<!-- CODE_ASSEMBLER_METADATA
{
  "version": "4.9.0",
  "generated_at": "2026-12-24 10:00:00",
  "files": {"src/app.py": "2026-12-23 18:12"},
  "hashes": {"src/app.py": "sha256:…"},
  "formats": {},
  "check": "sha256:…"
}
-->
```

The block is exactly: `<!-- CODE_ASSEMBLER_METADATA`, a line break, the JSON object, a line break, `-->`.

The words `CODE_ASSEMBLER_METADATA` may also appear in the files themselves. To find the block, try each occurrence from
the **end** of the document: it is the first one followed by a JSON object that has a `files` object.

| Key | Content |
|---|---|
| `version` | the version that wrote the snapshot |
| `generated_at` | local date and time of the assembly |
| `files` | `{key: modification date, to the minute}`, or `""` if unknown. **The list of the files.** |
| `hashes` | `{key: "sha256:<hex>"}`, of the bytes of the source file. Every key of `files` has one |
| `formats` | `{key: format}`, only for the files that are not UTF-8 with LF line endings |
| `quoted` | optional. Keys of the file headings that are examples inside a README, with repetitions |
| `copies` | optional. `{key: number of blocks that hold its content}`, when it is not one |
| `blocks` | optional. Space-separated digests of the code blocks that belong to no file (see §4) |
| `partial` | optional. `{key: "map" or "cut"}`: the block is not all of the file, only its signatures and docstrings (`--compress`) or its first lines. Take any other value as `"cut"`. A compressed or cut snapshot made by 4.8 has no `partial`: it doesn't say which files are whole |
| `deleted` | optional, in a delta. Sorted keys of the files of the previous snapshot that are gone |
| `check` | hash of the rest of the block |

`check` is `sha256:` followed by the SHA-256 of the block without `check`, written as JSON with its keys sorted at every
level, `, ` and `: ` as separators, and every non-ASCII character as `\uxxxx`. In Python:
`json.dumps(block_without_check, sort_keys=True).encode("ascii")`. It tells whether the list of files was altered.

### 2.5 Formats

The text of a block is the file with its line endings turned into LF. The entry in `formats` says what else differs:

| Field | Meaning |
|---|---|
| `eol` | `crlf`, `cr`, or `mixed`. Absent means LF. |
| `main_eol` | with `mixed`: the most frequent of `lf`, `crlf`, `cr`. Which line had which ending is lost. |
| `encoding` | a Python codec name. Absent means UTF-8. `utf-8-sig` is UTF-8 with a byte order mark. `utf-16` and `utf-32` start with a byte order mark and are little-endian; in the `-le` and `-be` forms the mark, if any, is in the text. |
| `invalid` | for UTF-8 that holds invalid bytes: a list of hex strings. The n-th U+FFFD of the text stands for the n-th one. |

## 3. Reading an unmodified snapshot

1. Read the document as UTF-8 and convert CRLF and CR to LF.
2. Find the metadata block (§2.4). The files to get are the keys of `files`, but for those of `partial`: their bytes
   are not in the snapshot. Ignore everything from the guard line on.
3. For each key, look for the headings that hold it: lines made of one or more `#`, a space, the key in backticks, and
   nothing else. Keep those followed, after at most one blank line, by a line of three or more backticks, possibly with
   a language.
4. For each of them, the content goes from the next line to the line break before the first line made of exactly the same
   number of backticks (trailing spaces allowed).
5. Turn that text into bytes:
   - replace each LF with the ending given by `eol` (`main_eol` if `mixed`);
   - encode with `encoding`;
   - if there is `invalid`: split the text on U+FFFD, encode each part in UTF-8, and put the n-th byte string of
     `invalid` after the n-th part. With `utf-8-sig`, put the byte order mark first.
6. **Keep the candidate whose bytes have the SHA-256 of `hashes`.** This is what tells the file from an example of it in
   a README or in another document.

No candidate has the hash when the file had mixed line endings or was edited. Its bytes can't be
had from this snapshot: say so, and don't write a candidate as if it were the file. `--rebuild` writes such a file from
the structure of the document, and reports it.

Before writing to disk, refuse a key that is absolute, starts with a drive letter, or has a `..` or `.git` component.
The one exception: when every relative key starts with the same number of `../`, `--rebuild` removes them.

## 4. What `--rebuild` does more on a modified snapshot

An edited snapshot can't be checked by hash, so only its structure is left. `--rebuild` then:

- takes the content of a modified file from its block, only if a single heading can be the file's own, and warns if the
  end of the block is not clear (a code block added inside it without a longer fence);
- writes a **new file**, given as a heading and a block with a path that is not in `files` or `quoted`, without ever
  replacing another file of the output directory;
- doesn't write a file of `partial`, even if its block was edited, and names it;
- reports a file of `files` that has no block any more, and never deletes anything;
- reports the code blocks and headings that belong to no file and were not there at the assembly, using `blocks`. An LLM
  may have added a file with the wrong heading;
- accepts that an LLM put the snapshot in a code block, or wrote files before or after it, and says which;
- reads fences hidden by an invisible character (zero-width space and the like), which some LLMs write to nest blocks;
- compares `check`, and the `files` count of the frontmatter, with what it finds.

It exits with code 1 when a file of the snapshot is missing or partial, a new file is not written, a block is not used, a file was
found outside the snapshot, a file has fewer copies than at the assembly, or the metadata block was changed. A modified
file is listed, and is not an error.

Snapshots made by 4.7 or earlier have no `formats`: their fences are always three backticks, their files are written
with the line endings of the system, and new files are not looked for.

## 5. The archive of `--zip`

A zip file, entries not compressed, dated 1980-01-01, in this order: `_START_HERE.md`, `_context/INDEX.md`,
`_context/MANIFEST.json`, the maps (`_context/maps.md` for the root, `_context/maps/<directory>.md`), then the files,
sorted by the UTF-8 bytes of their names. A file has its name relative to the directory the paths have in common with
the one the tool was run from, with `/`, and its bytes are those of the disk.

`_context/MANIFEST.json` is UTF-8 JSON:

| Key | Content |
|---|---|
| `format` | `1`. It grows if a key changes its meaning or goes away: then don't guess |
| `generator`, `version`, `python`, `chardet`, `parsers` | what made the archive; `parsers` holds those that made a map |
| `source_commit`, `dirty` | the Git commit of the files; `dirty: true` if one of them is not as in it (line endings aside). Absent outside Git |
| `options` | `extensions`, `recursive`, `include_readmes`, `use_default_excludes`, `max_file_size_mb`, and `compress`, `compress_level` if compressed. Absent with modules |
| `modules` | with a `modules` config: `{name: {description, depends_on, paths, options}}` |
| `files` | `{name: entry}`: exactly the files of the archive |
| `maps_only` | the same, for the files that are only in a map (`--compress`). Absent if none |
| `left_out` | `{name: reason}` |

An entry has `sha256` (hexadecimal, of the bytes) and `bytes`; then only what applies: `eol` and `encoding` (as in
`formats`), `no_map` (the reason), `partial_map`, `modules`.

## 6. What may change, and how a reader knows

- `generator_version` in the frontmatter and `version` in the metadata say which version wrote the snapshot.
- The guard line and the `rebuild` command name the oldest version able to rebuild it, currently 4.8. It is raised only
  when an older version could no longer read the new snapshots correctly.
- Keys may be added to the metadata block: ignore those you don't know. They are covered by `check`.
- A new field in `formats` changes what the bytes are: if you don't know it, the hash will not match, and you should say
  that you can't give the file back.
- The header before the first file (table of contents, statistics) is written for people and LLMs, and may change in
  any version. Don't parse it.
