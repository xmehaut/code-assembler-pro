A file that isn't UTF-8 is no longer altered without a word. It is read
in the encoding it declares, if any, or else in a guessed one, and
reported on stderr. A UTF-8 file with a few invalid bytes stays readable:
they are shown as `�`, and `--rebuild` puts them back. A file whose
bytes couldn't be restored is left out, with a message. `--rebuild` also
warns about a file in a guessed encoding that was modified since. An
accent after the first 64 KB of a file is no longer lost.
