"""
The map of a file: what `--compress` keeps of it. Only the bodies are replaced,
exactly (AUD-035). The same checks run on the standard library, and on a sample
of each other language: see .github/scripts/check_maps.py.
"""
import ast
import importlib.util
import os
import re
import sys
import tempfile
import tomllib
import unittest
import warnings
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from code_assembler.compressor import GRAMMARS, CodeCompressor, Compressed, _hide_macros
from code_assembler.constants import DATA_LANGUAGES, LANGUAGE_MAP
from code_assembler.core import assemble_codebase


class TestPythonMap(unittest.TestCase):

    def map(self, source, level="signatures"):
        compressor = CodeCompressor([".py"], level)
        result = compressor.map(source, "a.py")
        self.assertIsNone(result.whole)
        ast.parse(result.text)
        self.assertEqual(compressor.map(result.text, "a.py").text, result.text)
        return result.text

    def test_the_signature_is_never_touched(self):
        for name, (source, expected) in {
            "one line": ("def area(w, h): return w * h\n", "def area(w, h): ...\n"),
            "one line, with a docstring": ('def f(): "Doc."; return 1\n', 'def f(): "Doc."; ...\n'),
            "one line, only a docstring": ('def f(): "Doc."\n', 'def f(): "Doc."; ...\n'),
            "on several lines, the body on the last": (
                "def f(\n    a,  # one\n    b='#',\n): return a\n", "def f(\n    a,  # one\n    b='#',\n): ...\n"),
            "a backslash": ("def f(b='#'): \\\n    return 1\n", "def f(b='#'): \\\n    ...\n"),
            "a backslash, then a docstring": (
                "def f(b='#'): \\\n    'Doc.'; return 1\n", "def f(b='#'): \\\n    'Doc.'; ...\n"),
            "a backslash in a comment": (
                "def f():  # c \\\n    'Doc.'\n    return 1\n", "def f():  # c \\\n    'Doc.'\n    ...\n"),
            "a body that starts with a decorator": (
                "def f():\n    @a\n    # c\n    @b(1)\n    def g(): pass\n    return g\n", "def f():\n    ...\n"),
            "tabs": ('def f():\n\t"""Doc."""\n\treturn 1\n', 'def f():\n\t"""Doc."""\n\t...\n'),
            "not ASCII": ("def f(é='☃'): x = '☃'; return é\n", "def f(é='☃'): ...\n"),
            "no line break at the end": ("def f():\n    return 1", "def f():\n    ..."),
        }.items():
            for line_end in ("\n", "\r\n", "\r"):
                with self.subTest(case=name, line_end=line_end):
                    self.assertEqual(self.map(source.replace("\n", line_end)), expected.replace("\n", line_end))

    def test_the_first_line_of_an_indented_title(self):
        """As in turtledemo/sorting_animate.py: the spaces stayed."""
        source = 'def f():\n    """\n             title.py\n\n    More.\n    """\n'
        self.assertIn('"""title.py ..."""', self.map(source, "summaries"))

    def test_functions_are_found_everywhere(self):
        blocks = ["if a:", "elif a:", "else:", "try:", "except E:", "finally:", "with a:", "for i in a:",
                  "while a:", "class C:", "match a:\n    case 1:"]
        source = "".join(
            f"{block}\n        def f{i}():\n            return hidden\n" for i, block in enumerate(blocks))
        text = self.map(source)
        self.assertEqual(text, source.replace("return hidden", "..."))

    def test_the_lines_are_those_of_the_parser(self):
        """`splitlines` knows more line breaks, and shifted all that follows."""
        for character in "\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029":
            with self.subTest(character=repr(character)):
                source = f"A = '{character}'  # {character}\n\ndef f(a):\n    return hidden\n\ndef g(b): return hidden\n"
                self.assertEqual(self.map(source), source.replace("return hidden", "..."))
        source = "X = 1\n\x0c\ndef f():\n    return hidden\n\x0c\n"
        self.assertEqual(self.map(source), source.replace("return hidden", "..."))

    def test_the_comments_of_a_body_are_part_of_it(self):
        expected = "class C:\n    def f(self):  # kept\n        ...\n\n    # kept\n    X = 1\n"
        for name, body in {
            "none": "        return 1\n",
            "before": "        # hidden\n\n    # hidden\n        return 1\n",
            "on the last line": "        return 1  # hidden\n",
            "after a semicolon": "        return 1;  # hidden\n",
            "after": "        return 1\n        # hidden\n",
            "after a blank line": "        return 1\n\n     # hidden\n",
            "more indented": "        return 1\n            # hidden\n        # hidden\n",
        }.items():
            with self.subTest(comment=name):
                source = f"class C:\n    def f(self):  # kept\n{body}\n    # kept\n    X = 1\n"
                self.assertEqual(self.map(source), expected)

    def test_a_comment_before_the_docstring_stays(self):
        """It may give the types. The one after the docstring is in the body."""
        source = 'def f(a):\n    # type: (int) -> str\n    """Doc."""  # hidden\n    # hidden\n    return 1\n'
        self.assertEqual(self.map(source), 'def f(a):\n    # type: (int) -> str\n    """Doc."""\n    ...\n')

    def test_the_rest_of_the_code_stays(self):
        source = 'import a\n\nX = lambda x: x + 1\n\nclass C(B, k=1):\n    """Doc."""\n    x: int = 1\n\nprint(X)\n'
        self.assertEqual(self.map(source), source)

    def test_a_syntax_error_is_named(self):
        source = "def f():\n    return 1\ndef g(:\n"
        self.assertEqual(CodeCompressor([".py"]).map(source, "a.py"),
                         Compressed(source, "syntax error on line 3"))

    def test_nothing_is_said_of_the_code_itself(self):
        """`ast.parse` complained of the strings of the user, on stderr."""
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            CodeCompressor([".py"]).map('def f():\n    return "\\d"\n', "a.py")
        self.assertEqual(caught, [])

    def test_summaries(self):
        """The first line of the docstrings, and " ..." if there are others."""
        for docstring, expected in {
            '"""Doc."""': '"""Doc."""',
            '"""Doc.\n    """': '"""Doc.\n    """',
            '"""Doc.\n\n    More."""': '"""Doc. ..."""',
            '"""\n    Doc.\n    More.\n    """': '"""Doc. ..."""',
            "'''It\\'s \"it\".\n    More.'''": '"""It\'s "it". ..."""',
            "'''A \"\"\"quote\"\"\".\n    More.'''": '"""A \\"\\"\\"quote\\"\\"\\". ..."""',
            'r"""a\\b\n    More."""': '"""a\\\\b ..."""',
            '"a" "\\nMore"': '"""a ..."""',
            '"a\\x1b\\nMore"': "'a\\x1b ...'",
        }.items():
            for start, end in (("def f():\n    ", "\n    ..."), ("class C:\n    ", ""), ("", "")):
                with self.subTest(docstring=docstring, start=start):
                    self.assertEqual(self.map(f"{start}{docstring}{end}\n", "summaries"), f"{start}{expected}{end}\n")
                    self.assertIn(docstring, self.map(f"{start}{docstring}{end}\n"))


class TestCompressedSnapshot(unittest.TestCase):

    def assemble(self, files, **options):
        """(the snapshot, stderr)"""
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            os.chdir(directory)
            try:
                for name, text in files.items():
                    Path(name).parent.mkdir(parents=True, exist_ok=True)
                    Path(name).write_text(text, encoding="utf-8")
                with redirect_stderr(StringIO()) as errors:
                    snapshot = assemble_codebase(
                        ["src"], [".py", ".md", ".json", ".r"], output="s.md",
                        **{"compress": True, "show_progress": False, **options})
            finally:
                os.chdir(previous)
        return snapshot, errors.getvalue().replace("\\", "/")

    def test_a_file_left_whole_is_named(self):
        """It passed for a map, and its bodies for what the file offers."""
        snapshot, errors = self.assemble({
            "src/ok.py": "def f():\n    return hidden\n", "src/bad.py": "def f(:\n", "src/a.r": "f()\n"})
        self.assertNotIn("hidden", snapshot)
        self.assertIn(
            "Not compressed: 2 file(s), whole in this document\n\n"
            "- `src/a.r`: no compression for r\n- `src/bad.py`: syntax error on line 1\n", snapshot)
        self.assertIn("Not compressed, syntax error on line 1: src/bad.py.\n", errors)
        self.assertIn("Not compressed, no compression for r: src/a.r.\n", errors)
        self.assertNotIn("ok.py", errors)

    def test_the_extras_and_the_message_ask_for_the_same_tree_sitter(self):
        """The extras accepted 0.21, which can't load any grammar of today (AUD-063)."""
        project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
        minimums = [requirement.removeprefix("tree-sitter>=")
                    for extra in project["project"]["optional-dependencies"].values()
                    for requirement in extra if re.match(r"tree-sitter(?![-\w])", requirement)]
        self.assertEqual(len(minimums), 13)
        self.assertEqual(set(minimums), {"0.25"})
        reason = CodeCompressor([".py"]).map("f() {}\n", "a.js").whole
        self.assertEqual(reason, f"needs tree-sitter {minimums[0]} or later and tree-sitter-javascript")

    def test_a_missing_parser_is_a_reason(self):
        compressor = CodeCompressor([".py"])  # so no other parser is loaded
        for name, reason in {
            "a.js": "needs tree-sitter 0.25 or later and tree-sitter-javascript",
            "a.cs": "needs tree-sitter 0.25 or later and tree-sitter-c-sharp",
            "a.r": "no compression for r", "a.rare": "no compression for .rare",
            "run": "no compression for this sort of file",
        }.items():
            with self.subTest(file=name):
                self.assertEqual(compressor.map("f() {}\n", name), Compressed("f() {}\n", reason))

    def test_stderr_stays_short(self):
        snapshot, errors = self.assemble({f"src/{i:02}.r": "x\n" for i in range(12)})
        self.assertEqual(errors.count("\n"), 1)
        self.assertIn("src/09.r and 2 more, named in the snapshot.", errors)
        self.assertEqual(snapshot.count(": no compression for r\n"), 12)

    def test_nothing_is_said_of_documents_and_data(self):
        """Said each time, it hid the messages that matter."""
        files = {"src/doc.md": "# Doc\n", "src/a.json": "{}\n"}
        for options in ({}, {"max_file_size_mb": 0.000001, "truncate_large_files": True}):
            with self.subTest(options=options), redirect_stdout(StringIO()) as out:
                snapshot, errors = self.assemble(files, **options)
                self.assertNotIn("ompressed", snapshot + out.getvalue())
                self.assertNotIn("compress", errors)
        with redirect_stdout(StringIO()) as out:
            self.assemble({**files, "src/a.py": "x = 1\n"}, show_progress=True)
        self.assertEqual([line.split()[1] for line in out.getvalue().split("\n") if "[compressed]" in line], ["a.py"])

    def test_what_is_a_document_or_data(self):
        for name, content in {
            "a.md": "", "a.yml": "", "a.toml": "", "a.html": "", "a.CSS": "", "a.txt": "", "a.tf": "", "a.j2": "",
            ".gitignore": "", ".env": "", ".env.local": "", "prod.env": "", "Dockerfile": "", "LICENSE": "",
        }.items():
            with self.subTest(file=name):
                self.assertTrue(CodeCompressor.is_data(content, f"src/{name}"))
        for name, content in {"a.py": "", "a.js": "", "a.r": "", "a.sh": "", "a.sql": "", "a.vue": "", "a.zig": "",
                              "run": "#!/bin/sh\n"}.items():
            with self.subTest(file=name):
                self.assertFalse(CodeCompressor.is_data(content, f"src/{name}"))

    def test_every_language_is_one_or_the_other(self):
        """A new one that is neither here nor in DATA_LANGUAGES: choose."""
        code = {
            "python", *GRAMMARS, "r", "objective-c", "julia", "perl", "dart", "elm", "elixir", "erlang", "clojure",
            "fsharp", "haskell", "ocaml", "verilog", "vhdl", "vue", "svelte", "astro", "bash", "zsh", "fish",
            "powershell", "batch", "sql", "gradle", "cmake"}
        self.assertEqual(set(LANGUAGE_MAP.values()), code | DATA_LANGUAGES)
        self.assertEqual(code & DATA_LANGUAGES, set())

    def test_a_file_that_was_cut_is_named(self):
        snapshot, _ = self.assemble(
            {"src/a.py": "def f():\n    return 1\n"}, max_file_size_mb=0.000001, truncate_large_files=True)
        self.assertIn("- `src/a.py`: too large: cut instead\n", snapshot)

    def test_what_the_parser_did_not_understand_is_said(self):
        with patch.object(CodeCompressor, "map", return_value=Compressed("x = 1\n", partial=True)):
            snapshot, errors = self.assemble({"src/a.py": "x = 1\n"})
        self.assertIn("some bodies may be left: 1 file(s)\n\n- `src/a.py`\n", snapshot)
        self.assertIn("the parser did not understand everything in: src/a.py.\n", errors)

    def test_nothing_is_said_without_compression(self):
        snapshot, errors = self.assemble({"src/doc.md": "# Doc\n"}, compress=False)
        self.assertNotIn("ompressed", snapshot)
        self.assertEqual(errors, "")

    def test_the_level(self):
        files = {"src/a.py": 'def f():\n    """Doc.\n\n    More."""\n'}
        self.assertIn("More.", self.assemble(files)[0])
        self.assertNotIn("More.", self.assemble(files, compress_level="summaries")[0])
        snapshot, errors = self.assemble(files, compress_level="docstrings_only")
        self.assertIn("More.", snapshot)
        self.assertIn('"docstrings_only" never did anything', errors)
        with self.assertRaisesRegex(ValueError, "signatures, summaries"):
            self.assemble(files, compress_level="other")


class TestHeaders(unittest.TestCase):
    """What can be checked of the C and C++ maps without the parsers."""

    def test_the_macro_before_a_name_is_hidden(self):
        """`class EXPORT Store {` was read as a function, and emptied."""
        for source in (
                "class DB_EXPORT Store {", "class DB_EXPORT Store final : public Base {",
                "struct DB_EXPORT(x) Store;", "union API_ Store\n{", "class A_API B_API Store {",
                "template <> class DB_EXPORT Store<int> {", "enum DB_EXPORT Store : int {"):
            with self.subTest(source=source):
                shown = _hide_macros(source.encode()).decode()
                self.assertEqual(len(shown), len(source))
                self.assertEqual(shown.count("\n"), source.count("\n"))
                self.assertNotRegex(shown, "EXPORT|API")

    def test_a_name_in_capitals_is_not_a_macro(self):
        for source in (
                "class URL {", "class URL final {", "class URL : public Base {", "struct TM tm = {0};",
                "struct FLAGS field : 3;", "struct NODE *next;", "struct NODE make(void) {", "class URL::Part {"):
            with self.subTest(source=source):
                self.assertEqual(_hide_macros(source.encode()).decode(), source)

    def test_a_header_does_without_the_parser_of_cpp(self):
        """It is tried for a `.h`, but a project of C is not asked to install it."""
        def load(package):
            if package == "tree_sitter_cpp":
                raise ImportError
            return MagicMock()

        with patch.dict(sys.modules, {"tree_sitter": MagicMock()}), redirect_stdout(StringIO()) as out, \
                patch("importlib.import_module", side_effect=load):
            compressor = CodeCompressor([".h"])
        self.assertEqual(set(compressor.parsers), {"c"})
        self.assertEqual(out.getvalue(), "")

    def test_mts_and_cts_are_typescript(self):
        compressor = CodeCompressor([".py"])
        for name in ("a.mts", "a.cts"):
            with self.subTest(file=name):
                self.assertEqual(compressor.map("x\n", name).whole, "needs tree-sitter 0.25 or later and tree-sitter-typescript")


# Without the parsers, the tests below are not collected: skipped, they would be
# more than the one that CI allows. The "Code maps" job installs them and runs
# this file.
if all(map(importlib.util.find_spec, (
        "tree_sitter", "tree_sitter_c", "tree_sitter_cpp", "tree_sitter_c_sharp", "tree_sitter_typescript"))):

    class TestMapsWithParsers(unittest.TestCase):

        def map(self, source, name):
            result = CodeCompressor([Path(name).suffix]).map(source, name)
            self.assertIsNone(result.whole)
            return result

        def test_nothing_that_a_header_declares_is_lost(self):
            """Namespaces and classes were taken for functions, and emptied."""
            source = (
                "namespace db {\n"
                "class DB_EXPORT Store {\n public:\n"
                "  virtual bool open(const char* name) = 0;\n  void close();\n"
                "  int size() const { return hidden(); }\n"
                "  explicit operator bool() const { return hidden(); }\n};\n"
                "struct DB_EXPORT Options final : public Base { int limit; };\n"
                "inline Store::operator int() const { return hidden(); }\n}\n")
            result = self.map(source, "a.h")
            for kept in ("namespace db", "class DB_EXPORT Store", "open(const char* name) = 0", "void close();",
                         "struct DB_EXPORT Options", "int limit;"):
                with self.subTest(kept=kept):
                    self.assertIn(kept, result.text)
            self.assertNotIn("hidden", result.text)
            self.assertFalse(result.partial)

        def test_what_has_no_parameters_is_not_emptied(self):
            """A macro that isn't seen: the map keeps more, and says it."""
            for name in ("a.h", "a.cpp", "a.c"):
                with self.subTest(file=name):
                    result = self.map("class kept_api Store {\n  int size;\n  void close();\n};\n", name)
                    self.assertIn("void close();", result.text)
                    self.assertTrue(result.partial)

        def test_a_struct_of_c_with_a_macro(self):
            source = "struct API s {\n  int a;\n};\nstatic int f(int x) { return hidden(x); }\n"
            for name in ("a.h", "a.c"):
                with self.subTest(file=name):
                    result = self.map(source, name)
                    self.assertEqual(result.text, source.replace("{ return hidden(x); }", "{ /* ... */ }"))
                    self.assertFalse(result.partial)

        def test_a_body_that_is_never_closed_takes_nothing_with_it(self):
            """It went to the end of the file, with the functions that follow."""
            for name, start in (("a.c", "int f(int a)"), ("a.js", "function f(a)")):
                with self.subTest(file=name):
                    following = start.replace("f(", "g(") + " {\n  return hidden;\n}\n"
                    result = self.map(f"{start} {{\n  if (a) {{\n  return 1;\n}}\n\n{following}", name)
                    self.assertIn(start.replace("f(", "g("), result.text)
                    self.assertNotIn("hidden", result.text)
                    self.assertTrue(result.partial)

        def test_a_function_made_by_a_macro_is_emptied(self):
            """C sees no parameters in `TEST_IMPL(ref)`, and its body stayed (AUD-053)."""
            source = ("TEST_IMPL(ref) { hidden(); }\nstatic PHP_FUNCTION(name)\n{\n  hidden();\n}\n"
                      "namespace n {\nPY_METHOD(x) { hidden(); }\n}\n")
            for name in ("a.c", "a.h", "a.cpp"):
                with self.subTest(file=name):
                    result = self.map(source, name)
                    self.assertNotIn("hidden", result.text)
                    self.assertIn("PY_METHOD(x)", result.text)

        def test_a_macro_followed_by_a_semicolon_is_not_a_function(self):
            for name in ("a.c", "a.cpp"):
                for source in ("DEFINE_STRUCT(foo) { int a; };\n",
                               "#ifdef X\nDEFINE_STRUCT(foo) {\n  int a;\n};\n#endif\n"):
                    with self.subTest(file=name, source=source):
                        result = self.map(source, name)
                        self.assertEqual(result.text, source)
                        self.assertTrue(result.partial)

        def test_a_constructor_followed_by_a_semicolon_is_emptied(self):
            source = "class A {\n#ifdef X\n  A() { hidden(); };\n#endif\n};\n"
            self.assertNotIn("hidden", self.map(source, "a.cpp").text)

        def test_a_body_that_is_closed_too_late_takes_nothing_with_it(self):
            """The parser miscounts the braces: the `}` of the function is in its body."""
            source = "void f(void) {\n  M(x, {\n}\n\nvoid g(int a) { hidden(); }\n}\n"
            result = self.map(source, "a.c")
            self.assertIn("M(x, {", result.text)
            self.assertIn("void g(int a) { /* ... */ }", result.text)
            self.assertTrue(result.partial)

        def test_an_expression_cut_by_a_directive_stays(self):
            """It was replaced with its `;`, or in part: no map (AUD-051)."""
            kept = "    static H? F() =>\n#if NET\n        new H { P = null };\n#else\n        null;\n#endif\n"
            result = self.map("class A {\n" + kept + "    static int G() => hidden();\n}\n", "a.cs")
            self.assertEqual(result.text, "class A {\n" + kept + "    static int G() => default;\n}\n")
            self.assertTrue(result.partial)

        def test_mts_and_cts(self):
            for name in ("a.mts", "a.cts"):
                with self.subTest(file=name):
                    result = self.map("export function f(x: number): number { return hidden(x); }\n", name)
                    self.assertEqual(result.text, "export function f(x: number): number { /* ... */ }\n")


if __name__ == "__main__":
    unittest.main()
