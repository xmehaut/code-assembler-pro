With a `modules` config, the exit code is 1 as soon as a module fails. The
others are still written. It used to be 0, even when all of them had failed.
