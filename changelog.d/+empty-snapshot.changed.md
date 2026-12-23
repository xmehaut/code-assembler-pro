When there is no file to assemble, nothing is written, the exit code is 1,
and the error says why: a path not found, an excluded directory, no file
with these extensions. An empty snapshot used to be written over the
previous one. A path not found among others is reported on stderr and in the
*Stats* section.
