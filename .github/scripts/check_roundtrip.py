"""
Release gate: assemble this repository's own code and documents, rebuild the
snapshot elsewhere, and compare the two trees byte for byte. The documents
describe snapshots, and quote their markers and headers. Then the same with
files written here in every line ending and a few encodings, so that
the result doesn't depend on what Git did to line endings at checkout.

    python .github/scripts/check_roundtrip.py [COMMAND]

Uses the code in src/, through the command line, whether or not the
package is installed; or COMMAND, the `code-assembler` of an installed
package (see check_package.py). To be replaced by `--verify` once it exists
(ROADMAP.md, 2.3).
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TREES = ("src", "tests", "docs", "changelog.d")
EXTENSIONS = (".py", ".j2", ".md")


# Written as is, on every system
FORMATS = {
    "lf.py": b"x = 1\ny = 2\n",
    "crlf.py": b"x = 1\r\ny = 2\r\n",
    "cr.py": b"x = 1\ry = 2\r",
    "bom.py": b"\xef\xbb\xbfx = 1\r\n",
    "latin1.py": "# période écoulée depuis le début de l'été\nx = 1\n".encode("latin-1"),
}


def files_of(root: Path) -> dict:
    """{relative path: bytes}, listed without code-assembler's own rules, so
    that a file it leaves out by mistake shows up as missing."""
    paths = [*root.glob("*.md"), *(p for tree in TREES for p in (root / tree).rglob("*"))]
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in paths
        if path.is_file() and path.suffix in EXTENSIONS and "__pycache__" not in path.parts
    }


def code_assembler(cwd: Path, *args: str) -> None:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    command = sys.argv[1:2]
    if not command:
        command = [sys.executable, "-m", "code_assembler"]
        env["PYTHONPATH"] = str(ROOT / "src")
    result = subprocess.run(
        [*command, *args], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        sys.exit(f"code-assembler {' '.join(args)} failed:\n{result.stdout}{result.stderr}")


def check(title: str, source: Path, work: Path) -> int:
    """Round trip of the files of `source`. Returns the number of problems."""
    work.mkdir()
    config, snapshot, rebuilt = (work / n for n in ("config.json", "snapshot.md", "rebuilt"))
    config.write_text(json.dumps({
        "paths": [*(tree for tree in TREES if (source / tree).is_dir()),
                  *sorted(path.name for path in source.glob("*.md"))],
        "extensions": list(EXTENSIONS), "output": str(snapshot),
        "truncate_large_files": False, "include_readmes": False,
    }), encoding="utf-8")
    code_assembler(source, "--config", str(config))
    code_assembler(source, "--rebuild", str(snapshot), "--output-dir", str(rebuilt))
    before, after = files_of(source), files_of(rebuilt)

    problems = [f"missing after rebuild: {p}" for p in sorted(before.keys() - after.keys())]
    problems += [f"not in the source: {p}" for p in sorted(after.keys() - before.keys())]
    problems += [f"content differs: {p}" for p in sorted(before.keys() & after.keys())
                 if before[p] != after[p]]
    if not before:
        problems.append("no source file found")
    for problem in problems:
        print(problem)
    print(f"{title}: {len(before)} files, {len(problems)} problem(s)")
    return len(problems)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        formats = Path(tmp) / "formats"
        (formats / "src").mkdir(parents=True)
        for name, data in FORMATS.items():
            (formats / "src" / name).write_bytes(data)
        problems = check("this repository", ROOT, Path(tmp) / "work-1")
        problems += check("line endings and encodings", formats, Path(tmp) / "work-2")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
