"""
Release gate: install a wheel in a new environment and use it, as someone who
gets it from PyPI does. The tests run on src/, so they can't see a template
left out of the package, or a dependency that is not declared.

    python .github/scripts/check_package.py dist/code_assembler_pro-X.Y.Z-py3-none-any.whl

Needs network access: the dependencies come from PyPI, in their latest version
and not in the one of uv.lock.
"""
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import venv
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PYTHON_SOURCE = 'def f(x):\n    """Docstring."""\n    secret = x * 2\n    return secret\n'
JS_SOURCE = "/** Comment. */\nfunction f(x) {\n  const secret = x * 2;\n  return secret;\n}\n"


class Package:
    def __init__(self, wheel: Path, directory: Path):
        self.wheel = wheel
        self.work = directory / "work"
        self.work.mkdir()
        # The source must not be found by another way than the package
        self.env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        self.env["PYTHONIOENCODING"] = "utf-8"
        venv.create(directory / "env", with_pip=True)
        scripts = directory / "env" / ("Scripts" if os.name == "nt" else "bin")
        self.python = str(scripts / "python")
        self.command = str(scripts / "code-assembler")
        self.install()

    def run(self, *command: str) -> str:
        result = subprocess.run(
            command, cwd=self.work, env=self.env, capture_output=True, text=True, encoding="utf-8")
        if result.returncode != 0:
            raise AssertionError(f"{' '.join(command)}\n{result.stdout}{result.stderr}")
        return result.stdout

    def install(self, extra: str = "") -> None:
        self.run(self.python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                 f"{self.wheel}{extra}")

    def assemble(self, name: str, source: str, *options: str) -> str:
        (self.work / name).write_text(source, encoding="utf-8")
        self.run(self.command, name, "--ext", Path(name).suffix[1:], "--output", "out.md", *options)
        return (self.work / "out.md").read_text(encoding="utf-8")

    def check_version(self) -> None:
        expected = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        version = self.run(self.command, "--version").split()[-1]
        assert version == expected["project"]["version"], f"{version}, not the one of pyproject.toml"

    def check_license(self) -> None:
        # The MIT license asks for its text to be in every copy
        with zipfile.ZipFile(self.wheel) as archive:
            files = [name for name in archive.namelist() if name.endswith("/licenses/LICENSE")]
            assert len(files) == 1, "LICENSE is not in the wheel"
            text = archive.read(files[0]).decode("utf-8")
        assert text.split() == (ROOT / "LICENSE").read_text(encoding="utf-8").split(), text

    def check_round_trip(self) -> None:
        self.run(self.python, str(ROOT / ".github" / "scripts" / "check_roundtrip.py"), self.command)

    def check_compress(self) -> None:
        text = self.assemble("a.py", PYTHON_SOURCE, "--compress")
        assert "Docstring." in text and "secret" not in text, text

    def check_modules(self) -> None:
        for name in ("one", "two"):
            (self.work / name).mkdir()
            (self.work / name / "a.py").write_text(PYTHON_SOURCE, encoding="utf-8")
        (self.work / "modules.json").write_text(json.dumps({
            "extensions": [".py"], "output": "smoke.md",
            "modules": {"one": {"paths": ["one"]}, "two": {"paths": ["two"], "depends_on": ["one"]}},
        }), encoding="utf-8")
        self.run(self.command, "--config", "modules.json")
        text = (self.work / "smoke_two.md").read_text(encoding="utf-8")
        for line in ('module: "two"', 'depends_on: ["one"]', '- { module: "one", file: "smoke_one.md",'):
            assert line in text, f"{line!r} not in:\n{text}"

    def check_compress_extra(self) -> None:
        self.install("[compress-js]")
        text = self.assemble("a.js", JS_SOURCE, "--compress")
        assert "Comment." in text and "secret" not in text, text

    def check_compress_all(self) -> None:
        """With the last versions of the parsers: the extras don't fix them, and
        a new grammar may give another name to its functions."""
        self.install("[compress-all]")
        self.run(self.python, str(ROOT / ".github" / "scripts" / "check_maps.py"), "--installed",
                 str(ROOT / "tests" / "data" / "maps"))


def main() -> int:
    wheel = Path(sys.argv[1]).resolve()
    failed = False
    with tempfile.TemporaryDirectory() as directory:
        package = Package(wheel, Path(directory))
        for check in (package.check_version, package.check_license, package.check_round_trip,
                      package.check_compress, package.check_modules, package.check_compress_extra,
                      package.check_compress_all):
            name = check.__name__.removeprefix("check_").replace("_", " ")
            try:
                check()
                print(f"OK      {name}")
            except (AssertionError, OSError) as error:
                failed = True
                print(f"FAILED  {name}: {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
