`--since` could confuse files sharing a name: `config.py` compared with
`api/config.py` was reported as modified, or listed as deleted, with
nothing changed, and a new `__init__.py` could be taken for an existing
one. Files are now looked up by the path recorded in the snapshot, and
by their closest match only when the snapshot was made elsewhere.
