A file that isn't UTF-8 is now reported on stderr, with the encoding it
was read as: it is a guess, and characters may be wrong in the snapshot.
If its bytes couldn't be restored from that encoding, it is left out,
with a message, instead of being silently altered. `--rebuild` also warns
about such a file if it was modified since. An accent after the first
64 KB of a file is no longer replaced by `�`.
