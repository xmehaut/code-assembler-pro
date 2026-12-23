"""
Fail if a branch edits CHANGELOG.md without changing the version.

    python .github/scripts/check_changelog.py origin/main

CHANGELOG.md is written by towncrier at release time, in the commit that
changes the version; any other change goes in a fragment (see AGENTS.md).
`towncrier check` can't tell: it takes any branch that edits CHANGELOG.md
for a release, and checks nothing.
"""
import subprocess
import sys
import tomllib


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def version_at(commit: str) -> str:
    return tomllib.loads(git("show", f"{commit}:pyproject.toml"))["project"]["version"]


def main() -> int:
    # What the branch changed, not what was merged in the other one since
    base = git("merge-base", sys.argv[1], "HEAD").strip()
    if not git("diff", "--name-only", base, "HEAD", "--", "CHANGELOG.md"):
        print("CHANGELOG.md is not changed")
        return 0
    before, after = version_at(base), version_at("HEAD")
    if before != after:
        print(f"CHANGELOG.md is changed by a release: {before} -> {after}")
        return 0
    print("CHANGELOG.md is changed, but not the version in pyproject.toml. It is only written by "
          "a release: put this change in a fragment, in changelog.d/ (see AGENTS.md).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
