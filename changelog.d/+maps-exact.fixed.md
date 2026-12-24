`--compress` replaces the exact body of a function, and nothing else. It lost
the signature of the functions written on one line, left the bodies of those
under an `if` or a `try`, made invalid code when a body started with a
decorator, and shifted everything after a form feed.
