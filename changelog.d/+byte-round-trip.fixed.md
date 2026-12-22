`--rebuild` gives unmodified files back byte for byte, whatever the
system. Until now, CRLF files came back with LF endings on Linux and
macOS, LF files with CRLF endings on Windows, and files in another
encoding than UTF-8 as UTF-8, all without a message. The metadata block
has a new `formats` key for what the snapshot's text can't carry: line
endings, encoding, byte order mark. Snapshots made before it are rebuilt
as they were.
