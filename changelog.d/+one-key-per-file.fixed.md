A snapshot made from an absolute path, or from `./src/a.py`, can be rebuilt:
`--rebuild` found none of its files. The path of a file is now the same
everywhere in a snapshot: relative to the current directory, with `/`,
never absolute. It can still hold the names of the directories leading to a
file that is outside of the current directory.
