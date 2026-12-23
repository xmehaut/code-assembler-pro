`--rebuild` accepts names holding `..`, such as Next.js's
`app/[...slug]/page.tsx`. It now refuses, on every system, paths starting
with a drive letter, which could write a file out of the output directory on
Windows, and doesn't follow a link leading out of it. Nor does it write in a
`.git` directory.
