Development tools are declared as a `dev` extra:
`pip install -e ".[dev]"` installs `pytest`, `pyyaml` (used by the test
suite) and `towncrier`. Until now `pytest` and `pyyaml` were not declared
anywhere. The package's own dependencies are unchanged.
