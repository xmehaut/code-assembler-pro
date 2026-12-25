"""
Code compression module for Code Assembler Pro.

Reduces source files to a map: what they offer, without the bodies of the
functions. Signatures, docstrings, imports, constants and the code at the level
of the module stay.

Architecture:
    * Python files  → stdlib `ast`  (always available, no install needed)
    * Other languages → tree-sitter with per-language packages (optional)
        pip install tree-sitter tree-sitter-javascript tree-sitter-rust ...

One rule for all the languages: the exact extent of the body is replaced, and
nothing else is touched. So a change in a body, a comment included, does not
change the map by a byte, and a map can be parsed again. Both are checked on
real code by `.github/scripts/check_maps.py`.

The compressor is initialised once by CodebaseAssembler with the list of
extensions configured by the user. It resolves and loads only the parsers
that are actually needed, then reports which ones are missing so the user
can install them selectively.
"""

import ast
import importlib
import inspect
import io
import re
import tokenize
import warnings
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, FrozenSet, Iterator, List, Optional, Set, Tuple

from .constants import DATA_LANGUAGES, EMOJI, LANGUAGE_MAP

# (start, end, replacement), in bytes. They never overlap.
_Edit = Tuple[int, int, bytes]


@dataclass(frozen=True)
class Compressed:
    """
    The map of a file. `whole` says why, if the file was left as it is.
    `partial` means that the parser did not understand everything: some bodies
    may be left.
    """
    text: str
    whole: Optional[str] = None
    partial: bool = False


@dataclass(frozen=True)
class Grammar:
    """
    What tree-sitter calls the functions of a language.

    `functions` gives, for each type of node, where its body is: a field, a type
    of child, or "" if the node is the body itself, from its opening brace on.
    A node that has no such body is not a function, or an abstract one.
    """
    package: str
    functions: Dict[str, str]
    entry: str = "language"  # the function of the package that gives the grammar
    # What replaces a body is valid code, so that a map can be parsed again:
    # inside its braces, and instead of one that is a mere expression. It is then
    # a block too, where the language allows it: `x => x * 2` may become
    # `x => { ... }` without any change in what the file offers.
    block: str = " /* ... */ "
    expression: str = "{ /* ... */ }"
    # The same, for the bodies of some type that can't be a block
    expressions: Dict[str, str] = field(default_factory=dict)
    # Where the body starts, if there are no braces but a final "end"
    header: Tuple[str, ...] = ()
    # The parameters of a lambda are inside its braces: they end here
    arrows: FrozenSet[str] = frozenset()
    # {node: children that hold the bodies}: it is then not a body itself
    accessors: Dict[str, FrozenSet[str]] = field(default_factory=dict)
    # C and C++: what the parser takes for a definition may be none (see
    # `_is_definition`), and it may miscount braces (see `_is_closed_too_late`)
    needs_parameters: bool = False
    # An `#if` may cut an expression in two: see `_is_cut`
    may_be_cut: bool = False

    @property
    def pip_name(self) -> str:
        return self.package.replace("_", "-")


def _with_body(*types: str) -> Dict[str, str]:
    return dict.fromkeys(types, "body")


_JAVASCRIPT = Grammar("tree_sitter_javascript", _with_body(
    "function_declaration", "generator_function_declaration", "function_expression",
    "generator_function", "arrow_function", "method_definition", "class_static_block"))
_TYPESCRIPT = Grammar(
    "tree_sitter_typescript", _JAVASCRIPT.functions, entry="language_typescript")

GRAMMARS: Dict[str, Grammar] = {
    "javascript": _JAVASCRIPT,
    "jsx": _JAVASCRIPT,
    "typescript": _TYPESCRIPT,
    "tsx": Grammar("tree_sitter_typescript", _JAVASCRIPT.functions, entry="language_tsx"),
    "rust": Grammar("tree_sitter_rust", _with_body("function_item", "closure_expression")),
    "go": Grammar("tree_sitter_go", _with_body(
        "function_declaration", "method_declaration", "func_literal")),
    "java": Grammar("tree_sitter_java", {
        **_with_body("method_declaration", "constructor_declaration",
                     "compact_constructor_declaration", "lambda_expression"),
        # The only blocks that are not in a function are those that initialize
        "block": "",
    }),
    "c": Grammar("tree_sitter_c", _with_body("function_definition"), needs_parameters=True),
    "cpp": Grammar("tree_sitter_cpp", _with_body("function_definition", "lambda_expression"),
                   needs_parameters=True),
    "csharp": Grammar("tree_sitter_c_sharp", {
        **_with_body("method_declaration", "constructor_declaration", "destructor_declaration",
                     "operator_declaration", "conversion_operator_declaration",
                     "local_function_statement", "accessor_declaration", "lambda_expression"),
        "anonymous_method_expression": "block",
        "property_declaration": "arrow_expression_clause",
        "indexer_declaration": "arrow_expression_clause",
    }, expressions={"arrow_expression_clause": "default"},  # a member: `int F() => 1`
        may_be_cut=True),
    "php": Grammar("tree_sitter_php", _with_body(
        "function_definition", "method_declaration", "anonymous_function",
        "anonymous_function_creation_expression", "arrow_function", "property_hook"),
        entry="language_php", expression="null"),
    "ruby": Grammar("tree_sitter_ruby", _with_body("method", "singleton_method", "lambda"),
                    block=" # ...\n", expression="nil", header=("parameters", "name")),
    "lua": Grammar("tree_sitter_lua", _with_body("function_declaration", "function_definition"),
                   block=" --[[ ... ]] ", header=("parameters",)),
    "swift": Grammar("tree_sitter_swift", {
        **_with_body("function_declaration", "init_declaration", "deinit_declaration"),
        **dict.fromkeys(("computed_property", "computed_getter", "computed_setter",
                         "computed_modify", "willset_clause", "didset_clause", "lambda_literal"), ""),
    }, arrows=frozenset({"in"}), accessors={
        "computed_property": frozenset({"computed_getter", "computed_setter", "computed_modify"})}),
    "kotlin": Grammar("tree_sitter_kotlin", {
        **dict.fromkeys(("function_declaration", "anonymous_function", "getter", "setter"),
                        "function_body"),
        "anonymous_initializer": "block", "secondary_constructor": "block", "lambda_literal": "",
    }, arrows=frozenset({"->"})),
    "scala": Grammar("tree_sitter_scala", {"function_definition": "body", "lambda_expression": "=>"}),
}


@dataclass(frozen=True)
class Reading:
    """What tree-sitter found in a file."""
    language: str  # of the grammar that read it: a `.h` file may be C++
    root: Any
    functions: List[Tuple[Any, Any]]  # (node, body)
    left: List[Any]  # what looks like a function, but stays in the map

    @property
    def partial(self) -> bool:
        return self.root.has_error or bool(self.left)

    @property
    def doubts(self) -> int:
        return len(self.left) + _errors(self.root)


class CodeCompressor:
    """
    Compresses source files to maps.

    Python files are always handled via stdlib ``ast`` (zero external deps).
    All other languages require the corresponding ``tree-sitter-<lang>``
    package to be installed. Missing packages are reported once at startup.
    """

    def __init__(self, extensions: List[str], level: str = "signatures"):
        """
        Initialise the compressor and load only the parsers needed.

        Args:
            extensions: Normalised extensions from AssemblerConfig
                        (e.g. ['.py', '.js', '.ts']).
            level: "signatures", or "summaries" to keep only the first line of
                   the docstrings (Python).
        """
        self.level = level
        self.parsers: Dict[str, object] = {}
        self._missing_packages: List[str] = []
        self._load_parsers(extensions)

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def _ext_to_lang(self, ext: str) -> Optional[str]:
        """Resolve an extension to a language name via LANGUAGE_MAP."""
        return LANGUAGE_MAP.get(ext.lower())

    def _load_parsers(self, extensions: List[str]) -> None:
        """Dynamically import tree-sitter parsers for non-Python extensions."""
        langs_needed: Set[str] = {
            lang for lang in map(self._ext_to_lang, extensions) if lang in GRAMMARS}
        if not langs_needed:
            return
        # A `.h` file may be C++. Without that parser, the one of C does alone
        optional = {"cpp"} - langs_needed if ".h" in map(str.lower, extensions) else set()

        # Check tree-sitter core first
        try:
            from tree_sitter import Language, Parser
        except ImportError:
            print(
                f"  {EMOJI['warning']} tree-sitter core not found. "
                "Run: pip install tree-sitter"
            )
            return

        for lang in sorted(langs_needed | optional):
            grammar = GRAMMARS[lang]
            try:
                module = importlib.import_module(grammar.package)
                self.parsers[lang] = Parser(Language(getattr(module, grammar.entry)()))
            except ImportError:
                if lang not in optional and grammar.pip_name not in self._missing_packages:
                    self._missing_packages.append(grammar.pip_name)
            except Exception as exc:
                print(f"  {EMOJI['warning']} Parser load failed for {lang}: {exc}")

        if self._missing_packages:
            pkgs = " ".join(self._missing_packages)
            print(
                f"  {EMOJI['warning']} Some tree-sitter parsers are missing.\n"
                f"    Install them with: pip install {pkgs}"
            )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @staticmethod
    def is_data(content: str, file_path: str) -> bool:
        """Whether a file has no map by nature: see DATA_LANGUAGES."""
        name = Path(file_path).name.lower()
        extension = Path(name).suffix
        if name.startswith(".env") or extension == ".env":  # shown as a shell script
            return True
        language = LANGUAGE_MAP.get(extension or name)
        if language is None and not extension:  # LICENSE, Dockerfile… or a script
            return not content.startswith("#!")
        return language in DATA_LANGUAGES

    def compress(self, content: str, file_path: str) -> str:
        """The map of a file, or its content if it has none: see `map`."""
        return self.map(content, file_path).text

    def map(self, content: str, file_path: str) -> Compressed:
        """
        Compress *content* to its map.

        Args:
            content:   Raw source code.
            file_path: Original file path (used to detect language).
        """
        extension = Path(file_path).suffix.lower()
        lang = self._ext_to_lang(extension)
        try:
            if lang == "python":
                return Compressed(_python_map(content, self.level == "summaries"))
            if lang in self.parsers:
                return self._treesitter_map(content, file_path)
        except SyntaxError as error:
            line = f" on line {error.lineno}" if error.lineno else ""
            return Compressed(content, f"syntax error{line}")
        except Exception as error:  # Never crash the assembly
            return Compressed(content, f"it could not be parsed ({type(error).__name__})")
        if lang in GRAMMARS:
            return Compressed(content, f"needs tree-sitter 0.25 or later and {GRAMMARS[lang].pip_name}")
        return Compressed(content, f"no compression for {lang or extension or 'this sort of file'}")

    def read(self, content: str, file_path: str) -> Reading:
        """The functions of a file whose language has a parser."""
        extension = Path(file_path).suffix.lower()
        language = self._ext_to_lang(extension)
        source = content.encode("utf-8")
        if language in ("c", "cpp"):
            source = _hide_macros(source)
        reading = self._read(source, language)
        # A `.h` file may be C or C++: the grammar that has the fewest doubts wins
        if extension == ".h" and "cpp" in self.parsers and reading.partial:
            other = self._read(source, "cpp")
            if other.doubts < reading.doubts:
                return other
        return reading

    def _read(self, source: bytes, language: str) -> Reading:
        root = self.parsers[language].parse(source).root_node
        left: List[Any] = []
        functions = list(treesitter_functions(source, root, GRAMMARS[language], left))
        return Reading(language, root, functions, left)

    def _treesitter_map(self, content: str, file_path: str) -> Compressed:
        reading = self.read(content, file_path)
        # The positions are those of the content: the parser may have been shown
        # less of it, but not moved
        source = content.encode("utf-8")
        grammar = GRAMMARS[reading.language]
        edits = [_body_edit(node, body, source, grammar) for node, body in reading.functions]
        return Compressed(_apply(source, edits), partial=reading.partial)


def _apply(source: bytes, edits: List[_Edit]) -> str:
    parts, position = [], 0
    for start, end, replacement in sorted(edits):
        parts += [source[position:start], replacement]
        position = end
    return b"".join([*parts, source[position:]]).decode("utf-8")


# ----------------------------------------------------------------------
# Python — stdlib ast (no external dependency)
# ----------------------------------------------------------------------

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
# What the parser takes for the end of a line. `str.splitlines` knows others: a
# form feed, U+2028… and shifts all the lines after one of them.
_LINE_END_RE = re.compile(rb"\r\n|\r|\n")


class _Lines:
    """The lines of a source, as `ast` counts them: from 1, columns in bytes."""

    def __init__(self, source: bytes):
        self.source = source
        ends = [(m.start(), m.end()) for m in _LINE_END_RE.finditer(source)]
        self._starts = [0] + [end for _, end in ends]
        self._ends = [start for start, _ in ends] + [len(source)]

    def __len__(self) -> int:
        return len(self._starts)

    def __getitem__(self, line: int) -> bytes:
        return self.source[self.start(line):self.end(line)]

    def start(self, line: int) -> int:
        return self._starts[line - 1]

    def end(self, line: int) -> int:
        """Without its line break."""
        return self._ends[line - 1]

    def is_blank_or_comment(self, line: int) -> bool:
        text = self[line].strip()
        return not text or text.startswith(b"#")

    def is_continued(self, first: int, line: int) -> bool:
        """Whether the statement that starts on the line `first`, a `def`, goes on
        after `line`, because of a backslash that is not in a comment."""
        if not self[line].endswith(b"\\"):
            return False
        text = "\n".join(self[i].decode("utf-8") for i in range(first, line + 1))
        tokens = tokenize.generate_tokens(io.StringIO(text + "\nx").readline)
        return all(token.type != tokenize.NEWLINE for token in tokens if token.start[0] <= line - first + 1)

    def indent(self, line: int) -> int:
        text = self[line]
        return len(text[:len(text) - len(text.lstrip())].replace(b"\f", b"").expandtabs(8))


def parse_python(source: str) -> ast.Module:
    """`ast.parse`, without its warnings: they are about the code of the user."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(source)


def python_definitions(tree: ast.AST) -> Iterator[ast.stmt]:
    """The functions and the classes that are not in a function. Those under an
    `if` or a `try` are part of what a module offers, too."""
    nodes = [tree]
    while nodes:
        for child in ast.iter_child_nodes(nodes.pop()):
            if isinstance(child, (*_FUNCTIONS, ast.ClassDef)):
                yield child
            if (isinstance(child, (ast.stmt, ast.excepthandler, ast.match_case))
                    and not isinstance(child, _FUNCTIONS)):
                nodes.append(child)


def _python_map(source: str, summaries: bool = False) -> str:
    tree = parse_python(source)
    lines = _Lines(source.encode("utf-8"))
    edits: List[_Edit] = []
    for node in [tree, *python_definitions(tree)]:
        docstring = node.body[0] if ast.get_docstring(node, clean=False) is not None else None
        if isinstance(node, _FUNCTIONS):
            edits.append(_python_body_edit(node, docstring, lines))
        if summaries and docstring is not None:
            summary = _summary(docstring.value.value)
            if summary is not None:
                edits.append((lines.start(docstring.lineno) + docstring.col_offset,
                              lines.start(docstring.end_lineno) + docstring.end_col_offset,
                              summary.encode("utf-8")))
    return _apply(lines.source, edits)


def _python_body_edit(
        node: ast.FunctionDef, docstring: Optional[ast.Expr], lines: _Lines) -> _Edit:
    """
    From the end of the docstring, or of the line of the `def`, to the end of the
    last line of the body.

    Even if there is nothing but a docstring, `...` is written: the map must not
    change when the function gets a body. The comments before a docstring stay,
    since they may give the types: `# type: (int) -> str`.
    """
    first = docstring or node.body[0]
    line = min([first.lineno] + [d.lineno for d in getattr(first, "decorator_list", ())])
    before = lines.source[lines.start(line):lines.start(first.lineno) + first.col_offset]
    on_same_line = first.lineno == line and before.strip() != b""
    # A lone CR or a CRLF is one line break here, and stays one
    line_break = _LINE_END_RE.search(lines.source)
    line_break = line_break.group() if line_break else b"\n"

    if docstring is not None:
        start = lines.start(docstring.end_lineno) + docstring.end_col_offset
        on_same_line = on_same_line or lines.is_continued(node.lineno, line - 1)
        replacement = b"; ..." if on_same_line else line_break + before + b"..."
    elif on_same_line:
        start = lines.start(line) + first.col_offset
        replacement = b"..."
    else:
        while lines.is_blank_or_comment(line - 1):
            line -= 1
        start = lines.start(line)
        indent = lines[node.lineno][:node.col_offset].replace(b"\f", b"")
        replacement = indent + b"    ..."

    # The comment after the last statement, then those that are more indented
    # than the `def`
    last = node.end_lineno
    for following in range(last + 1, len(lines) + 1):
        if not lines.is_blank_or_comment(following):
            break
        if lines[following].strip():
            if lines.indent(following) <= lines.indent(node.lineno):
                break
            last = following
    return start, lines.end(last), replacement


def _summary(docstring: str) -> Optional[str]:
    """The first line of a docstring, as a literal. None if there is no other."""
    first, _, rest = inspect.cleandoc(docstring).partition("\n")
    if not rest.strip():
        return None
    text = first.strip() + " ..."
    if not text.isprintable():
        return repr(text)
    return '"""' + text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"') + '"""'


# ----------------------------------------------------------------------
# Other languages — tree-sitter
# ----------------------------------------------------------------------

# The macros of `class EXPORT Name {`, `struct EXPORT(x) Name : Base {`… in C and
# C++. The parser reads such a class as a function, and its members as the body.
_EXPORT_MACROS_RE = re.compile(
    rb"\b((?:class|struct|union|enum)\s+)"
    rb"((?:[A-Z_][A-Z0-9_]*(?:\([^()\r\n]*\))?\s+)+)"
    # the name, which is not the `final` of `class URL final`, and what follows
    # it: not the width of a bit field, as in `struct TAG field : 3;`
    rb"(?=(?!final\b)[A-Za-z_]\w*\s*(?:final\b\s*)?(?:[{;<]|:(?!:)(?!\s*\d)))")


def _hide_macros(source: bytes) -> bytes:
    """Spaces instead of them: the parser sees as many bytes and lines."""
    return _EXPORT_MACROS_RE.sub(lambda m: m[1] + re.sub(rb"[^\r\n]", b" ", m[2]), source)


def treesitter_functions(
        source: bytes, root: Any, grammar: Grammar, left: List[Any]) -> Iterator[Tuple[Any, Any]]:
    """
    (node, body) of the functions that are not in the body of another one.

    What looks like a function but must stay in the map is added to `left`.
    """
    nodes = [root]
    while nodes:
        node = nodes.pop()
        body = _body_of(node, grammar)
        is_c_definition = grammar.needs_parameters and node.type == "function_definition"
        if body is not None and is_c_definition and not _is_definition(node):
            left.append(node)
            body = None  # what it holds is not the body of a function
        elif body is not None and is_c_definition and _is_closed_too_late(source, node, body):
            left.append(node)
            body = None  # it holds what follows the function
        elif body is not None and _is_unclosed(body):
            left.append(node)
            body = None  # it goes to the end of the file, with what follows
        elif body is not None and grammar.may_be_cut and _is_cut(body):
            left.append(node)
        elif body is not None:
            yield node, body
        if body is not node:
            nodes += [child for child in node.children if child != body]


# Before a name in parentheses, they don't make a function
_NOT_MACROS = (b"namespace", b"class", b"struct", b"union", b"enum")


def _is_definition(node: Any) -> bool:
    """
    Whether a `function_definition` of C or C++ is one. It declares parameters,
    or it is made by a macro: in `TEST_IMPL(ref) {`, C sees a type and a name in
    parentheses, and C++ a function without a type. Such a macro followed by
    `;`, as in `DEFINE_STRUCT(foo) { int a; };`, declares something else.
    """
    declarator = node.child_by_field_name("declarator")
    kind = node.child_by_field_name("type")
    in_c = (declarator is not None and declarator.type == "parenthesized_declarator"
            and kind is not None and kind.type == "type_identifier" and kind.text not in _NOT_MACROS)
    in_cpp = (kind is None and declarator is not None and declarator.type == "function_declarator"
              and declarator.child_by_field_name("declarator").type == "identifier")
    outer = node.parent
    while outer.type.startswith("preproc"):
        outer = outer.parent
    if outer.type == "field_declaration_list":
        in_cpp = False  # a constructor, then a stray `;`
    after = node.next_sibling
    if (in_c or in_cpp) and after is not None and after.start_byte == node.end_byte and after.text[:1] == b";":
        return False
    return in_c or _has_parameters(node)


def _is_closed_too_late(source: bytes, node: Any, body: Any) -> bool:
    """
    A body that the parser did not understand, with a `}` alone on its line, at
    the indentation of the function, before its end: that was the end. An `#if`
    that opens a brace in each branch does this.
    """
    if not body.has_error:
        return False
    line = source[source.rfind(b"\n", 0, node.start_byte) + 1:node.start_byte + 1]
    closing = line[:len(line) - len(line.lstrip(b" \t"))] + b"}"
    return any(inner.rstrip() == closing for inner in body.text.split(b"\n")[1:-1])


def _has_parameters(node: Any) -> bool:
    """
    `int f(void) {` declares parameters, and `operator bool() {` too. `namespace
    a {` and `class foo_api Name {`, which the parser may take for definitions,
    do not.
    """
    declarator = node.child_by_field_name("declarator")
    while declarator is not None and not declarator.type.endswith("function_declarator"):
        declarator = (declarator.child_by_field_name("declarator")
                      or declarator.child_by_field_name("name")  # `S::operator bool`
                      or next((child for child in declarator.named_children
                               if child.type.endswith(("declarator", "operator_cast"))), None))
    return declarator is not None


def _is_unclosed(body: Any) -> bool:
    """A body that opens a brace, and whose closing one the parser did not find."""
    # Kotlin and C# may put the braces in a node of their own
    while body.children and body.children[0].type != "{" and body.children[0].start_byte == body.start_byte:
        body = body.children[0]
    if not body.children or body.children[0].type != "{":
        return False
    last = body.children[-1]
    return last.type != "}" or last.is_missing


def _is_cut(body: Any) -> bool:
    """
    An expression with an `#if` in it: `=>`, `#if`, `a;`, `#else`, `b;`, `#endif`.
    There is no saying which part is the body.
    """
    if body.children and body.children[-1].type == "}":
        return False  # braces hold it all
    nodes = [body]
    while nodes:
        node = nodes.pop()
        if node.type.startswith("preproc"):
            return True
        nodes += node.children
    return False


def _errors(root: Any) -> int:
    """How many areas the parser did not understand."""
    count, nodes = 0, [root]
    while nodes:
        node = nodes.pop()
        count += node.type == "ERROR" or node.is_missing
        nodes += [child for child in node.children if child.has_error or child.is_missing]
    return count


def _body_of(node: Any, grammar: Grammar) -> Optional[Any]:
    where = grammar.functions.get(node.type)
    if where is None or not node.is_named:
        return None
    if where == "":
        holders = grammar.accessors.get(node.type, frozenset())
        return None if any(child.type in holders for child in node.children) else node
    if where == "=>":  # the body is not named: it comes last
        return node.children[-1]
    body = node.child_by_field_name(where) or next(
        (child for child in node.children if child.type == where), None)
    if body is None and grammar.header and node.children[-1].type == "end":
        return node.children[-1]  # an empty function
    return body


def _body_edit(node: Any, body: Any, source: bytes, grammar: Grammar) -> _Edit:
    """The exact extent of a body. The braces stay, or the final "end"."""
    # Kotlin and C# put the `=` of an expression in the body, or a block in a
    # node of its own
    while body != node and len(body.named_children) == 1 and body.children[0].type in ("block",):
        body = body.children[0]

    # Not those of an object, or of a C# `switch`
    has_braces = bool(body.children) and body.children[-1].type == "}" and (
        body == node or body.children[0].type == "{" and body.type != "hash")

    if grammar.header:
        last = (body if has_braces or body.type == "do_block" else node).children[-1]
        if last.type in ("end", "}"):
            if last.parent != node or node.type == "lambda":
                start = body.children[0].end_byte
            else:
                start = next(child.end_byte for name in grammar.header
                             if (child := node.child_by_field_name(name)) is not None)
            replacement = grammar.block
            if replacement.endswith("\n"):
                line = source.rfind(b"\n", 0, node.start_byte) + 1
                text = source[line:node.start_byte]
                replacement += text[:len(text) - len(text.lstrip())].decode("utf-8")
            return start, last.start_byte, replacement.encode("utf-8")

    if has_braces:
        opening = next(child for child in body.children if child.type == "{")
        arrow = next((child for child in body.children if child.type in grammar.arrows), opening)
        return arrow.end_byte, body.children[-1].start_byte, grammar.block.encode("utf-8")

    first = body.children[0] if body.children else body
    if first.type in ("=", "=>"):
        start = first.end_byte
    else:
        before = body.prev_sibling
        while before is not None and before.is_extra:  # a comment
            before = before.prev_sibling
        start = before.end_byte if before is not None else body.start_byte
    # In Scala, a body without braces goes to the end of the line, and further
    end = body.start_byte + len(source[body.start_byte:body.end_byte].rstrip())
    replacement = grammar.expressions.get(body.type, grammar.expression)
    return start, end, f" {replacement}".encode("utf-8")
