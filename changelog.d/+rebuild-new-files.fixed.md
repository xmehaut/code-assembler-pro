`--rebuild` writes the files that an LLM added to a snapshot, or renamed, and
says so. They were ignored without a word. A new file never replaces one that
the output directory already has with another content: it is reported, with
exit code 1.
