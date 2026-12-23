`--rebuild` exits with code 1 if a file of the snapshot is missing from the
rebuilt project, or if the snapshot can't be read. It used to exit with 0,
even after "0 file(s) reconstructed".
