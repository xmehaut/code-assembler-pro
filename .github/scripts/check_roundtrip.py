"""
Release gate: assemble this repository's own src/ and tests/, rebuild the
snapshot elsewhere, and compare the two trees byte for byte.

    python .github/scripts/check_roundtrip.py

Uses the code in src/, through the command line, whether or not the
package is installed. To be replaced by `--verify` once it exists
(ROADMAP.md, 1.2).
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TREES = ("src", "tests")
EXTENSIONS = (".py", ".j2")


def files_of(root: Path) -> dict:
    """{relative path: bytes}, listed without code-assembler's own rules, so
    that a file it leaves out by mistake shows up as missing."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for tree in TREES for path in (root / tree).rglob("*")
        if path.is_file() and path.suffix in EXTENSIONS and "__pycache__" not in path.parts
    }


def code_assembler(*args: str) -> None:
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "code_assembler", *args], cwd=ROOT, env=env,
        capture_output=True, text=True, encoding="utf-8",
    )
    if result.returncode != 0:
        sys.exit(f"code-assembler {' '.join(args)} failed:\n{result.stdout}{result.stderr}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        config, snapshot, rebuilt = (Path(tmp) / n for n in ("config.json", "snapshot.md", "rebuilt"))
        config.write_text(json.dumps({
            "paths": list(TREES), "extensions": list(EXTENSIONS), "output": str(snapshot),
            "truncate_large_files": False, "include_readmes": False,
        }), encoding="utf-8")
        code_assembler("--config", str(config))
        code_assembler("--rebuild", str(snapshot), "--output-dir", str(rebuilt))
        before, after = files_of(ROOT), files_of(rebuilt)

    problems = [f"missing after rebuild: {p}" for p in sorted(before.keys() - after.keys())]
    problems += [f"not in the source: {p}" for p in sorted(after.keys() - before.keys())]
    problems += [f"content differs: {p}" for p in sorted(before.keys() & after.keys())
                 if before[p] != after[p]]
    if not before:
        problems.append("no source file found")
    for problem in problems:
        print(problem)
    print(f"{len(before)} files, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
