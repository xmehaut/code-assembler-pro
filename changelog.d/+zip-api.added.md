`assemble_zip()` writes an archive of a project for an LLM that can open files: the files as they are on the disk, and `_context/`, with an index, a map of each directory and a manifest. The same files and options give the same archive, byte for byte. A README shown as context does not make an archive on
its own.
