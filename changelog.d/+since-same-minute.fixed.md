`--since` missed a file edited within the same minute as the snapshot:
saved at 10:00:05, assembled, edited and saved again at 10:00:40, it was
left out of the delta without any warning, because dates were compared
to the minute. Conversely, a `touch`, a checkout or a fresh clone made
unchanged files "modified". The metadata block now records a SHA-256 of
each source file under `hashes`, and `--since` compares those: a file is
modified if and only if its content changed. On a snapshot written by
4.7 or earlier, which has no hashes, `--since` falls back to dates: a
file counts as modified if it was saved at or after the snapshot's
`generated_at` (to the second), or if its date, to the minute, is not the
one the snapshot recorded for it. A warning on stderr says so. If that
`generated_at` is missing or unreadable, every file is treated as
modified, with a warning. The `files` dates stay in the metadata block
for now.
