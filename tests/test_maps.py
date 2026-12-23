"""
The map of a file: what `--compress` keeps of it. Only the bodies are replaced,
exactly (AUD-035). The same checks run on the standard library, and on a sample
of each other language: see .github/scripts/check_maps.py.
"""
import ast
import sys
import unittest
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from code_assembler.compressor import CodeCompressor, Compressed


class TestPythonMap(unittest.TestCase):

    def map(self, source):
        compressor = CodeCompressor([".py"])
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

    def test_a_missing_parser_is_a_reason(self):
        compressor = CodeCompressor([".py"])  # so no other parser is loaded
        for name, reason in {
            "a.js": "needs tree-sitter and tree-sitter-javascript",
            "a.cs": "needs tree-sitter and tree-sitter-c-sharp",
            "a.r": "no compression for r", "a.rare": "no compression for .rare",
            "Makefile": "no compression for this sort of file",
        }.items():
            with self.subTest(file=name):
                self.assertEqual(compressor.map("f() {}\n", name), Compressed("f() {}\n", reason))


if __name__ == "__main__":
    unittest.main()
