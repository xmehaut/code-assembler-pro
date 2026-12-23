`--rebuild` no longer takes the content of a file for the structure of the
snapshot. A Markdown file quoting another file, with its path as a heading
and its code, came back cut, with an `[OK]`; if that other file was in the
project, the example replaced it. A file, or a README shown for context,
is now told from what it quotes: the fence around a file is longer than
any fence in it, and its hash has the last word. In case of doubt about an
edited file, it is not written, and a message says so.
