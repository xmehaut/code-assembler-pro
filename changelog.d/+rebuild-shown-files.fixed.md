When an LLM adds or modifies a document that shows a file as it was, under its
exact heading, `--rebuild` no longer takes this content for the file. It took
the place of the one that the LLM modified, and the document was not written.
And a file that is not in the snapshot any more, but before or after it, is
reported with its line number and exit code 1: the LLM may have removed it.
