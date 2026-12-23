On Windows, a file on another drive than the current directory was in the
snapshot, but `--rebuild` left it out without a word, and `--since` always
reported it as added. Its path in a snapshot is now `_drives/D/lib/a.py`
for `D:\lib\a.py`.
