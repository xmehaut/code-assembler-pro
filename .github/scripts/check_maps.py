"""
Checks the maps of `--compress` on real code: a map that loses a signature hides
a function, and one that keeps a body changes at each commit.

    python .github/scripts/check_maps.py [--installed] [directory...]

Without a directory: the standard library of this Python, and the sample of
each other language in tests/data/maps, which needs the `compress-all` extra.
With `--installed`, the installed package is checked, not the code in src/.

For Python:
1. the map is valid Python, and the same program as the source once the bodies
   are taken away: signatures, docstrings, decorators, code of the module;
2. a statement or a comment added to every function, in every place, changes no
   map by a byte.

For the others:
1. the map can be parsed again, without a new error;
2. it has as many functions as the source;
3. another body for every function changes no map by a byte;
4. the map of a map is the same one: an expression that becomes a block, as in
   `x => x * 2`, changes nothing either.
In a sample, `hidden` is in every body and nowhere else, and all the other names
start with `kept`. The map of a sample whose name starts with `partial`, and
no other, is said to be partial.
"""
import ast
import re
import sys
import sysconfig
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if "--installed" not in sys.argv:
    sys.path.insert(0, str(ROOT / "src"))

from code_assembler.compressor import (  # noqa: E402
    GRAMMARS, CodeCompressor, parse_python, python_definitions)
from code_assembler.constants import LANGUAGE_MAP  # noqa: E402
from code_assembler.file_io import decode_source  # noqa: E402

SAMPLES = ROOT / "tests" / "data" / "maps"
EXCLUDED = {"test", "tests", "site-packages", "dist-packages", ".git"}
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


# --- Python -------------------------------------------------------------------

def functions(source: str) -> list:
    return [node for node in python_definitions(parse_python(source)) if isinstance(node, FUNCTIONS)]


def without_bodies(source: str, summaries: bool = False) -> tuple:
    """(the program, without the bodies; how many functions have one)"""
    tree, left = parse_python(source), 0
    for node in [tree, *python_definitions(tree)]:
        docstring = [] if ast.get_docstring(node) is None else node.body[:1]
        if isinstance(node, FUNCTIONS):
            body = node.body[len(docstring):]
            left += [ast.dump(statement) for statement in body] != ["Expr(value=Constant(value=Ellipsis))"]
            node.body = docstring
        lines = ast.get_docstring(node).strip().split("\n") if docstring else []
        if summaries and len(lines) > 1:
            docstring[0].value.value = lines[0].rstrip() + " ..."
    return ast.dump(tree), left


def edit_of(node: ast.stmt, place: str, lines: list) -> tuple:
    """(line, whether it is a new one before it, text)"""
    documented = ast.get_docstring(node) is not None
    body = node.body[documented:]
    first = body[0] if body else None
    margin = lines[node.lineno - 1][:node.col_offset].replace("\f", "")
    start = first and min([first.lineno] + [d.lineno for d in getattr(first, "decorator_list", [])])
    inline = (lines[node.body[0].lineno - 1].encode()[:node.body[0].col_offset].strip() != b""
              or lines[node.body[0].lineno - 2].endswith("\\")
              or documented and start == node.body[0].end_lineno)
    indent = margin + "    "
    if not inline:
        indent = re.match(r"\s*", lines[node.body[0].lineno - 1]).group()
    end = node.end_lineno
    if place == "comment at the end of the last line" or inline:
        return end, False, "  # hidden"
    if place == "comment after the body":
        return end + 1, True, f"{indent}# hidden"
    if place == "comment after the body, more indented":
        return end + 1, True, f"{indent}        # hidden"
    if place == "statement at the end":
        return end + 1, True, f"{indent}hidden = 1"
    text = "# hidden" if place == "comment before the body" else "hidden = 1"
    return start or end + 1, True, indent + text


PLACES = ("comment before the body", "comment at the end of the last line", "comment after the body",
          "comment after the body, more indented", "statement at the start", "statement at the end")


def edited(source: str, place: str) -> str:
    lines = source.split("\n")
    new, ends = {}, {}
    for node in functions(source):
        line, is_new, text = edit_of(node, place, lines)
        (new if is_new else ends)[line] = text
    result = []
    for number, line in enumerate([*lines, None], 1):
        if number in new:
            result.append(new[number])
        if line is not None:
            result.append(line + ends.get(number, ""))
    return "\n".join(result)


def check_python(source: str, name: str, compressor: CodeCompressor) -> list:
    problems = []
    for level in ("summaries", "signatures"):
        compressor.level = level
        result = compressor.map(source, name)
        if result.whole:
            return [f"left whole: {result.whole}"]
        try:
            program, left = without_bodies(result.text)
        except SyntaxError as error:
            return [f"the map is not valid Python ({level}): {error}"]
        if program != without_bodies(source, level == "summaries")[0]:
            problems.append(f"the map is not the same program ({level})")
        if left:
            problems.append(f"{left} bodies left ({level})")
    for place in PLACES:
        change = edited(source, place)
        try:
            parse_python(change)
        except SyntaxError as error:
            problems.append(f"this check is wrong ({place}): {error}")
            continue
        if compressor.map(change, name).text != result.text:
            problems.append(f"the map changes: {place}")
    return problems


# --- Other languages ----------------------------------------------------------

COMMENTS = {"ruby": "\n# hidden\n", "lua": "--[[ hidden ]]"}


def check_other(source: str, name: str, compressor: CodeCompressor, unsure: dict) -> list:
    result = compressor.map(source, name)
    if result.whole:
        return [f"left whole: {result.whole}"]
    reading, again = compressor.read(source, name), compressor.read(result.text, name)
    language, grammar = reading.language, GRAMMARS[reading.language]
    unsure["partial files"][language] += reading.partial
    unsure["bodies left"][language] += len(reading.left)
    root, found, map_root, map_found = reading.root, reading.functions, again.root, again.functions
    problems = []
    if map_root.has_error and not root.has_error:
        problems.append("the map has a new syntax error")
    if len(found) != len(map_found) and not root.has_error:
        problems.append(f"{len(found)} functions, {len(map_found)} in the map")
    change = source.encode("utf-8")
    comment = f" {COMMENTS.get(language, '/* hidden */')} ".encode()
    for node, body in sorted(found, key=lambda f: f[1].start_byte, reverse=True):
        start, end = body.start_byte, body.end_byte
        text = change[start:end].rstrip()  # in Scala, a body may go up to the next line
        end = start + len(text)
        new = b"another(1)"
        if grammar.header and change[node.start_byte:node.end_byte].endswith(b"end"):
            start = end = node.end_byte - len(b"end")
            new = comment
        elif body == node or text.startswith(b"try"):  # a lambda, with its parameters
            start = end = end - 1
            new = comment
        elif text.startswith(b"{") and node.type not in ("method", "singleton_method"):
            new = b"{" + comment + b"}"
        else:  # an expression, with its operator in Kotlin and C#
            start += len(re.match(rb"(=>?)?", text).group())
        change = change[:start] + new + change[end:]
    if compressor.map(change.decode("utf-8"), name).text != result.text:
        problems.append("the map changes with the bodies")
    if compressor.map(result.text, name).text != result.text:
        problems.append("the map of the map is not the same")
    return problems


def check_sample(path: Path, compressor: CodeCompressor) -> list:
    """What the grammar table does not know can't be seen by the other checks."""
    source = path.read_text(encoding="utf-8")
    result = compressor.map(source, path.name)
    lost = set(re.findall(r"(?i)kept\d+", source)) - set(re.findall(r"(?i)kept\d+", result.text))
    problems = [f"lost: {', '.join(sorted(lost))}"] if lost else []
    if result.partial != path.stem.startswith("partial"):
        problems.append("said to be partial" if result.partial else "not said to be partial")
    return problems + ["a body is left"] * ("hidden" in result.text)


def main() -> int:
    directories = [Path(argument).resolve() for argument in sys.argv[1:] if argument != "--installed"]
    directories = directories or [Path(sysconfig.get_path("stdlib")), SAMPLES]
    names = {language: extension for extension, language in reversed(LANGUAGE_MAP.items())}
    compressor = CodeCompressor([names[language] for language in GRAMMARS])
    missing = set(GRAMMARS) - set(compressor.parsers)
    files = Counter()
    # Nothing is wrong with them, but many more than before is: see AUD-053
    unsure = {"partial files": Counter(), "bodies left": Counter()}
    failed = 0
    if SAMPLES in directories:
        lacking = set(GRAMMARS) - {LANGUAGE_MAP.get(p.suffix.lower()) for p in SAMPLES.iterdir()}
        lacking -= {"jsx"}  # the grammar of JavaScript
        for language in sorted(lacking | missing):
            failed += 1
            print(f"{language}: no sample, or no parser")
    for directory in directories:
        for path in sorted(directory.rglob("*")):
            language = LANGUAGE_MAP.get(path.suffix.lower())
            parts = path.relative_to(directory).parts
            if (language != "python" and language not in compressor.parsers or not path.is_file()
                    or EXCLUDED & set(parts[:-1])):
                continue
            source = decode_source(path.read_bytes()).text
            if language == "python":
                try:
                    parse_python(source)
                except SyntaxError:
                    files["python, not valid"] += 1
                    continue
            files[language] += 1
            problems = (check_python(source, path.name, compressor) if language == "python"
                        else check_other(source, path.name, compressor, unsure))
            for problem in problems + (check_sample(path, compressor) if directory == SAMPLES else []):
                failed += 1
                print(f"{path}: {problem}")
    print(", ".join(f"{language}: {count} files" for language, count in sorted(files.items())))
    for what, counts in unsure.items():
        print(f"{what}: " + (", ".join(f"{language}: {n}" for language, n in sorted(counts.items()) if n) or "none"))
    print(f"{failed} problem(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
