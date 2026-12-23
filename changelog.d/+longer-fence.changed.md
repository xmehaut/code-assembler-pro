In a snapshot, a file containing code blocks is now surrounded by a longer
fence (four backticks or more). Rebuild a snapshot with the version that made
it, or a later one: 4.7.1 and earlier would damage some files, so they are
made to refuse it ("No valid metadata found"). Their `--since` reports every
file. The `rebuild` command in the frontmatter now asks for 4.8 or later.
