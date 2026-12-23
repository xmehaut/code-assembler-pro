`--rebuild` reads a file that an LLM added after the end of the snapshot, or in
a snapshot given back in a code block. Any other code block that it added is
reported, with its line number and exit code 1: it may be a new file whose
heading is not exactly the one expected. All of these were ignored without a
word. And a file that the LLM shows as it was, in a comment before the snapshot,
no longer takes the place of the one that it modified.
