# 🚀 Build & Release Guide — Code Assembler Pro

Step-by-step guide to developing, testing, and publishing a new version of the package.

`X.Y.Z` below stands for whatever version you're releasing — this guide is
kept version-agnostic on purpose. Earlier revisions hardcoded a specific
version number throughout (`4.5.2`, then later ones), and every one of them
went stale the moment the next release shipped. Don't reintroduce that: if
you're tempted to write a real version number in this file, write `X.Y.Z`
instead.

---

## Prerequisites

```bash
pip install -U build twine
```

plus [uv](https://docs.astral.sh/uv/), to keep `uv.lock` in step with
`pyproject.toml`. The development tools (`pytest`, `pyyaml`, `towncrier`) come with the
package's `dev` extra, installed in Step 1.

`-U` matters: `setuptools` writes version 2.4 of the metadata, which an old
`twine`, or `twine` 6.0 with an old `pkginfo`, refuses. The message then
mentions `Metadata-Version` or `license-file`.

Required accounts:
- [PyPI](https://pypi.org/manage/account/) — Production publication
- [TestPyPI](https://test.pypi.org/manage/account/) — Test publication

Configuration file `~/.pypirc` (Windows: `C:\Users\<user>\.pypirc`):
```ini
[testpypi]
  username = __token__
  password = pypi-xxxxxxx   # TestPyPI Token

[pypi]
  username = __token__
  password = pypi-xxxxxxx   # Production PyPI Token
```

---

## Step 1 — Development Installation

```bash
pip install -e ".[dev]"
```

Installs the package in **editable** mode: changes made to the source code in `src/` are immediately active without reinstallation.
The `dev` extra adds the test suite's dependencies and `towncrier`.

**To test compression with non-Python languages:**
```bash
# Install with extras during development
pip install -e ".[compress-web]"       # JS + TS
pip install -e ".[compress-systems]"   # Rust, Go, C, C++
pip install -e ".[compress-all]"       # Everything
```

**Verifications:**
```bash
code-assembler --version          # Should display X.Y.Z
code-assembler --show-excludes    # Test a quick command
code-assembler src/ --ext py --compress --output test_compress.md   # Test compression
```

---

## Step 2 — Update Version, Lock File and CHANGELOG

In `pyproject.toml`:
```toml
[project]
version = "X.Y.Z"
```

Right after, refresh the lock file and commit it with `pyproject.toml`:

```bash
uv lock
```

`uv.lock` records the project's own version as well as its dependencies.
Without this step it is stale, `uv lock --check` fails, and so does any
install made with `uv sync --locked` — which is how CI installs.

Also check `src/code_assembler/constants.py`'s `__version__` fallback
string (used only in dev mode, when the package isn't properly
pip-installed and `importlib.metadata` has nothing to read) — keep it in
sync so it doesn't silently drift from `pyproject.toml`. The test suite
fails if the two differ (`test_version_fallback_matches_pyproject`).

Same for the version badge at the top of `README.md`
(`test_readme_badge_follows_pyproject_version`), and for `ROADMAP.md`: its
last line names the version being released, and its *Shipped* table has a
row for the version's `X.Y`
(`test_roadmap_footer_and_shipped_follow_pyproject_version`). The test suite
fails until all are updated.

Verify that `code-assembler --version` returns the correct version.

### Build the CHANGELOG

`CHANGELOG.md` is not edited by hand: each user-visible change brought its
own fragment in `changelog.d/` (see `AGENTS.md`). Assemble them into the
release's entry, passing the version you just wrote in `pyproject.toml`:

```bash
towncrier build --version X.Y.Z --yes
```

The version is always passed explicitly — towncrier is deliberately not
configured to read `__version__`, whose fallback is maintained by hand.
`--yes` deletes the fragments it used: that deletion, the new
`CHANGELOG.md` entry and the version bump all go into the release commit
(Step 4). Preview first with `towncrier build --draft --version X.Y.Z`.

---

## Step 3 — Run the Test Suite

```bash
pytest tests/ -v
```

**All tests must pass before publishing.** Don't rely on a specific test
count in this guide — it grows with every feature and any number written
here would be stale within a release or two. Read pytest's own summary
line instead:

```
===== N passed, 1 skipped =====
```

The one skip is **expected**: it corresponds to a tree-sitter test that
only runs when the optional tree-sitter packages are installed. Do not try
to "fix" it or make it mandatory — see `AGENTS.md` if you're unsure why.

> **Rule:** Never publish if a single test fails (the one expected skip is fine).

---

## Step 4 — Commit & Push, Without a Tag

```bash
git add -A
git commit -m "feat: vX.Y.Z - <one-line summary of what shipped>"
git push origin main
```

No tag yet: it goes on this commit once CI and TestPyPI have accepted it
(Step 8).

---

## Step 5 — Wait for CI on This Commit

In the repository's *Actions* tab, every job must be green on the commit
you just pushed: the tests on Linux, Windows and macOS, the round trip on
this repository's own source, and the package, built, installed and used.

**Don't build or publish before that.** A version published on PyPI can't
be replaced: a problem found afterwards costs a new version number. If a
job fails, fix it, push another commit, and wait for CI again.

---

## Step 6 — Build and Check the Package

Build from the commit CI accepted, and nothing else:

```bash
git status --short     # must print nothing
git log -1 --oneline   # must be the commit that is green in CI
python -m build
```

This generates two files in `dist/`:
```
dist/
├── code_assembler_pro-X.Y.Z-py3-none-any.whl
└── code_assembler_pro-X.Y.Z.tar.gz
```

CI built and checked its own files. These are the ones you will publish, so
check them too.

**Install the wheel in a new environment, and use it:**
```bash
python .github/scripts/check_package.py dist/code_assembler_pro-X.Y.Z-py3-none-any.whl
```

The script creates the environment and removes it. It checks `--version`,
the `LICENSE` file, the round trip on this repository, `--compress` on Python without any extra,
a `modules` config, `--compress` on JavaScript with the `compress-js`
extra, then the maps of every language with `compress-all`, and the last
versions of the parsers. Every line must say `OK`. It fails if a template is not in the wheel
(`package-data` in `pyproject.toml` only covers `templates/` and
`templates/components/`) or if a dependency is not declared.

**Check what PyPI will read:** the metadata, and the README of the project
page.
```bash
twine check dist/code_assembler_pro-X.Y.Z*
```

---

## Step 7 — Publish to TestPyPI

A version can be uploaded **only once**, to TestPyPI too: its files can't be
replaced, even after deleting them. If something is wrong from here on, the
fix needs a new version number: **go back to Step 2.** That is why
everything that can be checked without uploading is in Step 6.

```bash
twine upload --repository testpypi dist/code_assembler_pro-X.Y.Z*
```

Only two things are left to check, that a local file can't show:

- the project page on TestPyPI: the README is displayed as it should be,
  the links in the sidebar work;
- the package can be installed by its name, in a new environment:

```bash
python -m venv test_install
test_install\Scripts\activate        # Linux/macOS: source test_install/bin/activate

# The released version, from PyPI, for its dependencies
pip install code-assembler-pro
# Then the new one, from TestPyPI, and nothing else from there
pip install --index-url https://test.pypi.org/simple/ \
            --no-deps --force-reinstall code-assembler-pro==X.Y.Z

code-assembler --version             # X.Y.Z
```

Never give pip both indexes at once: it takes a dependency from whichever has
the highest version, and anyone can upload a package of that name to TestPyPI.
If this version adds a dependency, install it from PyPI too.

---

## Step 8 — Tag & Push the Tag

Once TestPyPI validation is successful, still on the same commit:

```bash
git tag vX.Y.Z
git push origin vX.Y.Z
```

**The tag comes before PyPI.** Every snapshot's frontmatter has an
`agents_doc` link to `AGENTS.md` at the tag `vX.Y.Z`. That link must work
from the moment the package is public.

---

## Step 9 — Publish to PyPI (Production)

Upload the files tested in Step 7, without rebuilding them:

```bash
twine upload dist/code_assembler_pro-X.Y.Z*
```

The package will be available at:
`https://pypi.org/project/code-assembler-pro/X.Y.Z/`

---

## Quick Checklist

```
[ ] 1. pip install -e ".[dev]"
[ ] 2. Update version in pyproject.toml (and constants.py's fallback, README.md's
       badge, ROADMAP.md)
       to X.Y.Z, then uv lock, then towncrier build --version X.Y.Z --yes
[ ] 3. pytest tests/ -v                 → all pass, 1 expected skip
[ ] 4. git commit + git push            → no tag yet
[ ] 5. CI green on this commit          → nothing is built or published before
[ ] 6. python -m build, from this commit → .whl + .tar.gz in dist/
       python .github/scripts/check_package.py dist/<the .whl> → OK everywhere
       twine check dist/*X.Y.Z*         → PASSED twice
[ ] 7. twine upload --repository testpypi dist/*X.Y.Z*
       Look at the project page, install by name
       Something wrong? New version number, back to 2
[ ] 8. git tag vX.Y.Z + git push origin vX.Y.Z
[ ] 9. twine upload dist/*X.Y.Z*        → Production PyPI
```

**Release gate, not optional**: run `code-assembler` on this repository's
own source tree and `--rebuild` the result before publishing. Two real,
non-synthetic bugs (a self-referential metadata match, and false
truncation-warning positives) were only ever found this way — every
synthetic test fixture in the suite missed both. See `ROADMAP.md`'s
*Release gate* section.

This step is now automatic: CI (`.github/workflows/ci.yml`) does it on
every pull request and every push to `main`, for its code and documents, and
fails if a rebuilt file differs by a single byte. Step 5 waits for it before anything is built.
To run it locally: `python .github/scripts/check_roundtrip.py`.
`--verify` will replace that script once it exists (`ROADMAP.md`, 2.3).

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `403 Forbidden` on twine | Check the token in `.pypirc` (TestPyPI token ≠ PyPI token) |
| `code-assembler` not found | Run `pip install -e ".[dev]"` to register the entry point |
| Missing templates in .whl (`check_package.py` fails) | Check `package-data` configuration in `pyproject.toml` |
| Rebuild fails on paths | Ensure you are testing with a file containing the Metadata Block |
| Clipboard fails on Linux | Install `xclip` or `xsel` (`sudo apt install xclip`) |
| `--compress` does nothing on .js | Install `pip install "code-assembler-pro[compress-js]"` |
| `ImportError: tree_sitter` | Run `pip install "tree-sitter>=0.25"` (core package required) |
| tree-sitter API error | Run `pip install "tree-sitter>=0.25"` — older versions can't load today's grammars |
| `--since`/`--compress`/`--description` silently ignored with `--config` | Expected if the config has a `"modules"` key — CLI overrides are rejected outright in batch mode, not silently dropped; check for that error message |

---

*This guide is intentionally left without a "last updated" version stamp —
see the note at the top on why hardcoding one here goes stale by design.*