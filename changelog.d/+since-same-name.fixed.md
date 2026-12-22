`--since` could confuse files sharing a name: `config.py` compared with
`api/config.py` was reported as modified, or listed as deleted, with
nothing changed, and a new `staging/settings.py`, copied from a known
`settings.py`, was left out of the delta. Files are now looked up by
their exact path. The paths in a snapshot are relative to the directory
it was made from: `--since` looks for that directory (the current one, or
one above the files) by checking where the snapshot's files exist. If it
can't tell, every file counts as new. A renamed directory now shows up as
added and deleted files, where it went unnoticed.
