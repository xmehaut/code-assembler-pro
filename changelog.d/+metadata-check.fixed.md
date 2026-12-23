`--rebuild` says that the metadata block of a snapshot was changed, and exits
with code 1. LLMs often update it: a file that they forgot, and took out of its
list, was lost without a word. The snapshot now asks them to copy the block
unchanged. And if `hashes` or `formats` is missing, the snapshot is no longer
read as one made by 4.7, which lost the files that contain code blocks.
