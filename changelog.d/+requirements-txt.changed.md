`requirements.txt` is removed. It was not the project's dependency list
but a freeze of one personal environment (UTF-16, Windows-only packages,
a path to a local wheel), and nothing read it. Dependencies are declared
in `pyproject.toml`; for development, install the `dev` extra.
