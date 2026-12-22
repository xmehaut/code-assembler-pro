`--since` could confuse files sharing a name: `config.py` compared with
`api/config.py` was reported as modified, or listed as deleted, with
nothing changed, and a new `staging/settings.py`, copied from a known
`settings.py`, was left out of the delta. Files are now looked up by
their exact path. The paths in a snapshot are relative to the directory
it was made from, so run `--since` from there: the current directory is
used as soon as it holds one of the snapshot's files. Otherwise `--since`
looks for the directory above the files. It warns on stderr when it used
another directory, when another one holds more of the snapshot's files,
and when it found none; in the last two cases the delta says so too,
since its lists may then be wrong. A path going through a symlink to the
project is recognized, and a new link inside the project is reported.
