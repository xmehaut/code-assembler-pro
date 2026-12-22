Run from a source checkout without `pip install`, the tool reported
version 4.6.1 (`--version`, and `generator_version` in every snapshot's
frontmatter): the fallback used when no package metadata is available
had not followed the 4.7 releases. It now matches `pyproject.toml`, and
a test fails if the two differ.
