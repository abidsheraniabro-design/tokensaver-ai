"""Heuristic parser used when tree-sitter is unavailable.

It is intentionally conservative: it extracts declarations it can see verbatim
(names, line ranges, signatures, leading comments) and never fabricates a
symbol. Files whose language is not recognised still get a ``module`` symbol
carrying the real file content so they remain searchable.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from ..models import ParsedFile, ParsedImport, ParsedSymbol
from .base import ParseContext, ParseResult

MAX_MODULE_BODY_CHARS = 200_000

# ---------------------------------------------------------------------------
# Import patterns
# ---------------------------------------------------------------------------

_JS_IMPORT = re.compile(
    r"""^\s*import\s+(?:type\s+)?(?:[\w*\s{},$]*?\s+from\s+)?['"]([^'"]+)['"]"""
)
_JS_EXPORT_FROM = re.compile(
    r"""^\s*export\s+(?:\*|\{[^}]*\})\s+from\s+['"]([^'"]+)['"]"""
)
_JS_REQUIRE = re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)""")
_GO_IMPORT_ONE = re.compile(r'^\s*import\s+(?:[\w.]+\s+)?"([^"]+)"')
_GO_IMPORT_LINE = re.compile(r'^\s*(?:[\w.]+\s+)?"([^"]+)"')
_RUST_USE = re.compile(r"^\s*(?:pub\s+)?use\s+([^;]+);")
_RUST_MOD = re.compile(r"^\s*(?:pub\s+)?mod\s+([A-Za-z_]\w*)\s*;")
_JVM_IMPORT = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+)")
_RUBY_REQUIRE = re.compile(r"""^\s*require(?:_relative)?\s+['"]([^'"]+)['"]""")
_PHP_USE = re.compile(r"^\s*use\s+([\w\\]+)")
_CS_USING = re.compile(r"^\s*using\s+([\w.]+)\s*;")
_SWIFT_IMPORT = re.compile(r"^\s*import\s+(\w+)")
_LUA_REQUIRE = re.compile(r"""require\s*\(?\s*['"]([^'"]+)['"]""")
_ELIXIR_ALIAS = re.compile(r"^\s*(?:alias|import|use|require)\s+([\w.]+)")
_C_INCLUDE = re.compile(r'^\s*#\s*include\s+[<"]([^>"]+)[>"]')
_BASH_SOURCE = re.compile(r"^\s*(?:source|\.)\s+(\S+)")
_PY_FROM = re.compile(r"^\s*from\s+([\w.]+)\s+import\b")
_PY_IMPORT = re.compile(r"^\s*import\s+([\w.]+)")


def _import(raw: str, module: str, line: int) -> ParsedImport:
    clean = raw.strip()
    name = module.split("::")[-1].split("/")[-1].split(".")[-1].strip("{} ")
    return ParsedImport(raw=clean[:300], module=module, name=name, line=line)


def extract_imports(language: str, lines: list[str]) -> list[ParsedImport]:
    imports: list[ParsedImport] = []
    if language in {"javascript", "typescript", "tsx", "vue", "svelte", "astro"}:
        imports = _js_imports(lines)
    elif language == "go":
        imports = _go_imports(lines)
    elif language == "rust":
        imports = _rust_imports(lines)
    elif language in {"java", "kotlin", "scala"}:
        imports = _jvm_imports(lines)
    elif language == "ruby":
        imports = _simple_imports(lines, [_RUBY_REQUIRE])
    elif language == "php":
        imports = _simple_imports(lines, [_PHP_USE])
    elif language == "csharp":
        imports = _simple_imports(lines, [_CS_USING])
    elif language == "swift":
        imports = _simple_imports(lines, [_SWIFT_IMPORT])
    elif language == "lua":
        imports = _simple_imports(lines, [_LUA_REQUIRE])
    elif language == "elixir":
        imports = _simple_imports(lines, [_ELIXIR_ALIAS])
    elif language in {"c", "cpp", "objc"}:
        imports = _simple_imports(lines, [_C_INCLUDE])
    elif language == "bash":
        imports = _simple_imports(lines, [_BASH_SOURCE])
    elif language == "python":
        imports = _python_imports(lines)
    return imports


def _js_imports(lines: list[str]) -> list[ParsedImport]:
    found: list[ParsedImport] = []
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("//"):
            continue
        match = _JS_IMPORT.match(line) or _JS_EXPORT_FROM.match(line)
        if match:
            found.append(_import(stripped, match.group(1), number))
            continue
        for match in _JS_REQUIRE.finditer(line):
            found.append(_import(stripped, match.group(1), number))
    return found


def _go_imports(lines: list[str]) -> list[ParsedImport]:
    found: list[ParsedImport] = []
    in_block = False
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not in_block:
            match = _GO_IMPORT_ONE.match(line)
            if match:
                found.append(_import(stripped, match.group(1), number))
                continue
            if re.match(r"^\s*import\s*\(", line):
                in_block = True
            continue
        if stripped.startswith(")"):
            in_block = False
            continue
        match = _GO_IMPORT_LINE.match(line)
        if match and not stripped.startswith("//"):
            found.append(_import(stripped, match.group(1), number))
    return found


def _rust_imports(lines: list[str]) -> list[ParsedImport]:
    found: list[ParsedImport] = []
    for number, line in enumerate(lines, 1):
        match = _RUST_USE.match(line)
        if match:
            found.append(_import(line, match.group(1).strip(), number))
            continue
        match = _RUST_MOD.match(line)
        if match:
            found.append(_import(line, match.group(1), number))
    return found


def _jvm_imports(lines: list[str]) -> list[ParsedImport]:
    found: list[ParsedImport] = []
    for number, line in enumerate(lines, 1):
        match = _JVM_IMPORT.match(line)
        if match:
            found.append(_import(line, match.group(1), number))
    return found


def _simple_imports(lines: list[str], patterns: list[re.Pattern[str]]) -> list[ParsedImport]:
    found: list[ParsedImport] = []
    for number, line in enumerate(lines, 1):
        for pattern in patterns:
            match = pattern.search(line)
            if match:
                found.append(_import(line, match.group(1), number))
                break
    return found


def _python_imports(lines: list[str]) -> list[ParsedImport]:
    found: list[ParsedImport] = []
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        match = _PY_FROM.match(line)
        if match:
            module = match.group(1)
            rest = line[match.end() :].strip()
            if rest.startswith("import"):
                rest = rest[len("import") :].strip()
            names = [part.strip() for part in rest.split(",") if part.strip()] or [""]
            for part in names:
                bits = part.split()
                name = bits[0] if bits else ""
                alias = bits[2] if len(bits) >= 3 and bits[1] == "as" else ""
                found.append(
                    ParsedImport(
                        raw=stripped[:300],
                        module=module,
                        name=name,
                        alias=alias,
                        line=number,
                    )
                )
            continue
        match = _PY_IMPORT.match(line)
        if match:
            module = match.group(1)
            rest = line[match.end() :].strip()
            alias = rest[3:].strip() if rest.startswith("as ") else ""
            found.append(
                ParsedImport(
                    raw=stripped[:300],
                    module=module,
                    name=module.split(".")[-1],
                    alias=alias,
                    line=number,
                )
            )
    return found


# ---------------------------------------------------------------------------
# Symbol patterns
# ---------------------------------------------------------------------------

_JS_FUNCTION = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\("
)
_JS_CLASS = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)"
)
_JS_INTERFACE = re.compile(
    r"^\s*(?:export\s+)?(?:declare\s+)?interface\s+([A-Za-z_$][\w$]*)"
)
_JS_ENUM = re.compile(
    r"^\s*(?:export\s+)?(?:declare\s+)?(?:const\s+)?enum\s+([A-Za-z_$][\w$]*)"
)
_JS_TYPE = re.compile(r"^\s*(?:export\s+)?type\s+([A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*=")
_JS_ARROW = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*"
    r"(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"
)
_JS_FUNC_EXPR = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*"
    r"(?:async\s+)?function\b"
)
_JS_METHOD = re.compile(
    r"^\s+(?:public\s+|private\s+|protected\s+|static\s+|async\s+|get\s+|set\s+|"
    r"readonly\s+|override\s+|abstract\s+|\*\s*)*([A-Za-z_$][\w$]*)\s*\("
)
_JS_RESERVED = {
    "if", "for", "while", "switch", "catch", "return", "function", "constructor",
    "super", "this", "new", "typeof", "await", "yield", "do", "else", "try",
}

_GO_FUNC = re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\(")
_GO_TYPE = re.compile(r"^\s*type\s+([A-Za-z_]\w*)\s+(struct|interface)\b")
_GO_TYPE_ALIAS = re.compile(r"^\s*type\s+([A-Za-z_]\w*)\s+[^=(\s]")

_RUST_FN = re.compile(
    r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?"
    r"(?:extern\s+\"[^\"]*\"\s+)?fn\s+([A-Za-z_]\w*)"
)
_RUST_TYPE = re.compile(
    r"^\s*(?:pub(?:\([^)]*\))?\s+)?(struct|enum|trait|union)\s+([A-Za-z_]\w*)"
)
_RUST_IMPL = re.compile(
    r"^\s*(?:unsafe\s+)?impl(?:<[^>]*>)?\s+(?:[\w:<>]+\s+for\s+)?([A-Za-z_]\w*)"
)
_RUST_MOD_BLOCK = re.compile(r"^\s*(?:pub\s+)?mod\s+([A-Za-z_]\w*)\s*\{")

_JAVA_TYPE = re.compile(
    r"^\s*(?:(?:public|private|protected|static|final|abstract|sealed|"
    r"non-sealed|strictfp)\s+)*(?:class|interface|enum|record|@interface)\s+"
    r"([A-Za-z_]\w*)"
)
_JAVA_METHOD = re.compile(
    r"^\s*(?:(?:public|private|protected|static|final|abstract|synchronized|"
    r"native|default|strictfp)\s+)+[\w<>\[\],.?\s]+?\s+([A-Za-z_]\w*)\s*"
    r"\([^;]*\)\s*(?:throws\s+[\w,\s.]+)?\{"
)
_KOTLIN_TYPE = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|open|abstract|sealed|data|"
    r"enum|annotation|value|inline)\s+)*(?:class|interface|object)\s+([A-Za-z_]\w*)"
)
_KOTLIN_FUN = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|override|suspend|inline|"
    r"operator|infix|tailrec|external)\s+)*fun\s+(?:<[^>]+>\s*)?"
    r"(?:[\w.]+\.)?([A-Za-z_]\w*)\s*\("
)

_RUBY_DEF = re.compile(r"^\s*def\s+(?:self\.)?([A-Za-z_]\w*[?!=]?)")
_RUBY_CLASS = re.compile(r"^\s*(?:class|module)\s+([A-Z]\w*)")

_PHP_TYPE = re.compile(r"^\s*(?:abstract\s+|final\s+)?(?:class|interface|trait|enum)\s+(\w+)")
_PHP_FUNC = re.compile(
    r"^\s*(?:(?:public|private|protected|static|final|abstract)\s+)*function\s+(\w+)\s*\("
)

_C_TYPE = re.compile(r"^\s*(?:typedef\s+)?(?:class|struct|union|enum)\s+([A-Za-z_]\w*)")
_C_FUNC = re.compile(
    r"^\s*(?:static\s+|inline\s+|extern\s+|const\s+|unsigned\s+|signed\s+|"
    r"long\s+|short\s+)*[A-Za-z_][\w:<>,\s\*&]*?\b([A-Za-z_]\w*)\s*"
    r"\([^;{}]*\)\s*(?:const\s*)?\{"
)
_C_RESERVED = {"if", "for", "while", "switch", "return", "sizeof", "do", "else"}

_BASH_FUNC = re.compile(r"^\s*(?:function\s+)?([A-Za-z_]\w*)\s*\(\)\s*\{")
_LUA_FUNC = re.compile(r"^\s*(?:local\s+)?function\s+([\w.:]+)")
_ELIXIR_DEF = re.compile(r"^\s*(?:def|defp|defmacro|defmacrop)\s+([A-Za-z_]\w*[?!]?)")
_SWIFT_FUNC = re.compile(
    r"^\s*(?:(?:public|private|internal|fileprivate|open|static|class|override|"
    r"mutating|nonmutating|async|throws)\s+)*func\s+([A-Za-z_]\w*)"
)
_SWIFT_TYPE = re.compile(
    r"^\s*(?:(?:public|private|internal|fileprivate|open|final)\s+)*"
    r"(?:class|struct|enum|protocol|extension)\s+([A-Za-z_]\w*)"
)
_GENERIC_FUNCTION = re.compile(
    r"^\s*(?:async\s+)?(?:def|function|func|fn|fun|sub|proc)\s+([A-Za-z_]\w*)"
)
_GENERIC_TYPE = re.compile(r"^\s*(?:class|struct|interface|enum|trait|type)\s+([A-Za-z_]\w*)")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _indent(line: str) -> int:
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip())


def _brace_end(lines: list[str], start: int) -> int:
    depth = 0
    started = False
    state = "normal"
    index = start
    while index < len(lines):
        line = lines[index]
        position = 0
        while position < len(line):
            char = line[position]
            following = line[position + 1] if position + 1 < len(line) else ""
            if state == "normal":
                if char == "/" and following == "/":
                    state = "line"
                    position += 2
                    continue
                if char == "/" and following == "*":
                    state = "block"
                    position += 2
                    continue
                if char in "\"'`":
                    state = char
                    position += 1
                    continue
                if char == "{":
                    depth += 1
                    started = True
                elif char == "}":
                    depth -= 1
                    if started and depth <= 0:
                        return index
            elif state == "line":
                break
            elif state == "block":
                if char == "*" and following == "/":
                    state = "normal"
                    position += 2
                    continue
            elif state in "\"'":
                if char == "\\":
                    position += 2
                    continue
                if char == state:
                    state = "normal"
            elif state == "`":
                if char == "\\":
                    position += 2
                    continue
                if char == "`":
                    state = "normal"
            position += 1
        if state == "line":
            state = "normal"
        index += 1
    return max(start, len(lines) - 1)


def _indent_end(lines: list[str], start: int) -> int:
    base = _indent(lines[start])
    last = start
    for index in range(start + 1, len(lines)):
        stripped = lines[index].strip()
        if not stripped:
            continue
        if _indent(lines[index]) <= base:
            return last
        last = index
    return last


def _keyword_end(lines: list[str], start: int, keyword: str = "end") -> int:
    base = _indent(lines[start])
    for index in range(start + 1, len(lines)):
        stripped = lines[index].strip()
        if stripped.startswith(keyword) and _indent(lines[index]) <= base:
            return max(start, index - 1)
    return len(lines) - 1


def _statement_end(lines: list[str], start: int) -> int:
    depth = 0
    for index in range(start, len(lines)):
        line = lines[index]
        depth += line.count("{") - line.count("}")
        if depth <= 0 and (";" in line or line.rstrip().endswith(("}", ")"))):
            return index
    return max(start, len(lines) - 1)


def _clean_signature(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = text.rstrip("{").strip()
    return text[:300]


def _signature(lines: list[str], start: int, end: int) -> str:
    buffer: list[str] = []
    parens = 0
    for index in range(start, min(end + 1, start + 8)):
        stripped = lines[index].strip()
        if not stripped:
            continue
        buffer.append(stripped)
        parens += stripped.count("(") - stripped.count(")")
        if "{" in stripped and parens <= 0:
            return _clean_signature(" ".join(buffer).split("{")[0])
        if parens <= 0 and stripped.endswith((":", ";", "=>")):
            break
        if parens <= 0 and index > start and stripped.endswith(")"):
            break
    joined = " ".join(buffer)
    for separator in ("{", " =>"):
        position = joined.find(separator)
        if position > 0:
            return _clean_signature(joined[:position])
    if joined.rstrip().endswith(":"):
        joined = joined.rstrip()[:-1]
    return _clean_signature(joined)


def leading_comment(lines: list[str], start: int) -> str:
    parts: list[str] = []
    index = start - 1
    while index >= 0 and len(parts) < 8:
        stripped = lines[index].strip()
        if not stripped:
            break
        if stripped.startswith(("//", "#", "/*", "*", "--")) or stripped.endswith("*/"):
            cleaned = re.sub(r"^[/#*\-]+\s*|\s*[/#*\-]+$", "", stripped)
            if cleaned:
                parts.append(cleaned)
            index -= 1
            continue
        break
    return "\n".join(reversed(parts)).strip()[:600]


def _make_symbol(
    kind: str,
    name: str,
    qualified: str,
    start: int,
    end: int,
    lines: list[str],
    parent: str = "",
) -> ParsedSymbol:
    return ParsedSymbol(
        kind=kind,
        name=name,
        qualified_name=qualified,
        start_line=start + 1,
        end_line=end + 1,
        signature=_signature(lines, start, end),
        docstring=leading_comment(lines, start),
        parent_qualified=parent,
        body="\n".join(lines[start : end + 1]),
    )


def _dedup(symbols: list[ParsedSymbol]) -> list[ParsedSymbol]:
    seen: set[tuple[str, int, str]] = set()
    result: list[ParsedSymbol] = []
    for symbol in symbols:
        key = (symbol.qualified_name, symbol.start_line, symbol.kind)
        if key in seen:
            continue
        seen.add(key)
        result.append(symbol)
    result.sort(key=lambda item: (item.start_line, item.end_line))
    return result


# ---------------------------------------------------------------------------
# Per-language symbol extraction
# ---------------------------------------------------------------------------


def extract_symbols(language: str, lines: list[str], rel: str = "") -> list[ParsedSymbol]:
    if language in {"javascript", "typescript", "tsx", "vue", "svelte", "astro"}:
        return _js_symbols(lines)
    if language == "go":
        return _go_symbols(lines)
    if language == "rust":
        return _rust_symbols(lines)
    if language == "java":
        return _java_symbols(lines)
    if language == "kotlin":
        return _kotlin_symbols(lines)
    if language == "ruby":
        return _ruby_symbols(lines)
    if language == "php":
        return _php_symbols(lines)
    if language in {"c", "cpp", "objc"}:
        return _c_symbols(lines)
    if language == "bash":
        return _bash_symbols(lines)
    if language == "lua":
        return _lua_symbols(lines)
    if language == "elixir":
        return _elixir_symbols(lines)
    if language == "swift":
        return _swift_symbols(lines)
    if language == "scala":
        return _scala_symbols(lines)
    return _generic_symbols(lines)


def _js_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    classes: list[tuple[int, int, int, str]] = []
    index = 0
    total = len(lines)
    while index < total:
        line = lines[index]
        match = _JS_CLASS.match(line)
        if match:
            name = match.group(1)
            end = _brace_end(lines, index)
            symbols.append(_make_symbol("class", name, name, index, end, lines))
            classes.append((index, end, _indent(line), name))
            index = end + 1
            continue
        match = _JS_FUNCTION.match(line)
        if match:
            name = match.group(1)
            end = _brace_end(lines, index)
            symbols.append(_make_symbol("function", name, name, index, end, lines))
            index = end + 1
            continue
        match = _JS_ARROW.match(line) or _JS_FUNC_EXPR.match(line)
        if match:
            name = match.group(1)
            end = _brace_end(lines, index) if "{" in line else index
            symbols.append(_make_symbol("function", name, name, index, end, lines))
            index = end + 1
            continue
        match = _JS_INTERFACE.match(line)
        if match:
            name = match.group(1)
            end = _brace_end(lines, index)
            symbols.append(_make_symbol("interface", name, name, index, end, lines))
            index = end + 1
            continue
        match = _JS_ENUM.match(line)
        if match:
            name = match.group(1)
            end = _brace_end(lines, index)
            symbols.append(_make_symbol("enum", name, name, index, end, lines))
            index = end + 1
            continue
        match = _JS_TYPE.match(line)
        if match:
            name = match.group(1)
            end = _statement_end(lines, index)
            symbols.append(_make_symbol("type", name, name, index, end, lines))
            index = end + 1
            continue
        index += 1

    for start, end, base_indent, class_name in classes:
        for position in range(start + 1, end + 1):
            line = lines[position]
            if not line.strip() or _indent(line) <= base_indent:
                continue
            match = _JS_METHOD.match(line)
            if not match:
                continue
            name = match.group(1)
            if name in _JS_RESERVED:
                continue
            if not re.search(r"\)\s*(?::\s*[^{]+)?\{\s*$", line):
                continue
            method_end = _brace_end(lines, position)
            symbols.append(
                _make_symbol(
                    "method", name, f"{class_name}.{name}", position, method_end, lines, class_name
                )
            )
    return _dedup(symbols)


def _go_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _GO_FUNC.match(line)
        if match:
            name = match.group(1)
            kind = "method" if re.match(r"^\s*func\s*\(", line) else "function"
            symbols.append(_make_symbol(kind, name, name, index, _brace_end(lines, index), lines))
            continue
        match = _GO_TYPE.match(line)
        if match:
            name, kindword = match.group(1), match.group(2)
            symbols.append(
                _make_symbol(kindword, name, name, index, _brace_end(lines, index), lines)
            )
            continue
        match = _GO_TYPE_ALIAS.match(line)
        if match and not _GO_FUNC.match(line):
            name = match.group(1)
            symbols.append(_make_symbol("type", name, name, index, _statement_end(lines, index), lines))
    return _dedup(symbols)


def _rust_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _RUST_FN.match(line)
        if match:
            name = match.group(1)
            symbols.append(
                _make_symbol("function", name, name, index, _brace_end(lines, index), lines)
            )
            continue
        match = _RUST_TYPE.match(line)
        if match:
            kind, name = match.group(1), match.group(2)
            symbols.append(_make_symbol(kind, name, name, index, _brace_end(lines, index), lines))
            continue
        match = _RUST_IMPL.match(line)
        if match:
            name = match.group(1)
            symbols.append(_make_symbol("impl", name, name, index, _brace_end(lines, index), lines))
            continue
        match = _RUST_MOD_BLOCK.match(line)
        if match:
            name = match.group(1)
            symbols.append(_make_symbol("module", name, name, index, _brace_end(lines, index), lines))
    return _dedup(symbols)


def _java_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _JAVA_TYPE.match(line)
        if match:
            name = match.group(1)
            symbols.append(_make_symbol("class", name, name, index, _brace_end(lines, index), lines))
            continue
        match = _JAVA_METHOD.match(line)
        if match:
            name = match.group(1)
            symbols.append(
                _make_symbol("method", name, name, index, _brace_end(lines, index), lines)
            )
    return _dedup(symbols)


def _kotlin_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _KOTLIN_TYPE.match(line)
        if match:
            name = match.group(1)
            symbols.append(_make_symbol("class", name, name, index, _brace_end(lines, index), lines))
            continue
        match = _KOTLIN_FUN.match(line)
        if match:
            name = match.group(1)
            symbols.append(
                _make_symbol("function", name, name, index, _brace_end(lines, index), lines)
            )
    return _dedup(symbols)


def _ruby_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _RUBY_CLASS.match(line)
        if match:
            name = match.group(1)
            symbols.append(
                _make_symbol("class", name, name, index, _keyword_end(lines, index), lines)
            )
            continue
        match = _RUBY_DEF.match(line)
        if match:
            name = match.group(1)
            symbols.append(
                _make_symbol("method", name, name, index, _keyword_end(lines, index), lines)
            )
    return _dedup(symbols)


def _php_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _PHP_TYPE.match(line)
        if match:
            name = match.group(1)
            symbols.append(_make_symbol("class", name, name, index, _brace_end(lines, index), lines))
            continue
        match = _PHP_FUNC.match(line)
        if match:
            name = match.group(1)
            symbols.append(
                _make_symbol("function", name, name, index, _brace_end(lines, index), lines)
            )
    return _dedup(symbols)


def _c_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _C_TYPE.match(line)
        if match:
            name = match.group(1)
            symbols.append(_make_symbol("class", name, name, index, _brace_end(lines, index), lines))
            continue
        match = _C_FUNC.match(line)
        if match:
            name = match.group(1)
            if name in _C_RESERVED:
                continue
            symbols.append(
                _make_symbol("function", name, name, index, _brace_end(lines, index), lines)
            )
    return _dedup(symbols)


def _bash_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _BASH_FUNC.match(line)
        if match:
            name = match.group(1)
            symbols.append(
                _make_symbol("function", name, name, index, _brace_end(lines, index), lines)
            )
    return _dedup(symbols)


def _lua_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _LUA_FUNC.match(line)
        if match:
            name = match.group(1)
            symbols.append(
                _make_symbol("function", name, name, index, _keyword_end(lines, index), lines)
            )
    return _dedup(symbols)


def _elixir_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _ELIXIR_DEF.match(line)
        if match:
            name = match.group(1)
            symbols.append(
                _make_symbol("function", name, name, index, _keyword_end(lines, index), lines)
            )
    return _dedup(symbols)


def _swift_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _SWIFT_TYPE.match(line)
        if match:
            name = match.group(1)
            symbols.append(_make_symbol("class", name, name, index, _brace_end(lines, index), lines))
            continue
        match = _SWIFT_FUNC.match(line)
        if match:
            name = match.group(1)
            symbols.append(
                _make_symbol("function", name, name, index, _brace_end(lines, index), lines)
            )
    return _dedup(symbols)


def _scala_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _KOTLIN_TYPE.match(line)
        if match:
            name = match.group(1)
            symbols.append(_make_symbol("class", name, name, index, _brace_end(lines, index), lines))
            continue
        match = re.match(r"^\s*(?:override\s+|private\s+|protected\s+)*def\s+([A-Za-z_]\w*)", line)
        if match:
            name = match.group(1)
            symbols.append(
                _make_symbol("function", name, name, index, _brace_end(lines, index), lines)
            )
    return _dedup(symbols)


def _generic_symbols(lines: list[str]) -> list[ParsedSymbol]:
    symbols: list[ParsedSymbol] = []
    for index, line in enumerate(lines):
        match = _GENERIC_TYPE.match(line)
        if match:
            name = match.group(1)
            end = _brace_end(lines, index) if "{" in line else _indent_end(lines, index)
            symbols.append(_make_symbol("class", name, name, index, end, lines))
            continue
        match = _GENERIC_FUNCTION.match(line)
        if match:
            name = match.group(1)
            end = _brace_end(lines, index) if "{" in line else _indent_end(lines, index)
            symbols.append(_make_symbol("function", name, name, index, end, lines))
    return _dedup(symbols)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def parse_regex(context: ParseContext) -> ParseResult:
    lines = context.text.splitlines()
    parsed = ParsedFile(path=context.rel, language=context.language, parser="regex")
    if not context.text.strip():
        return ParseResult(parsed=parsed)
    try:
        parsed.imports = extract_imports(context.language, lines)
        parsed.symbols = extract_symbols(context.language, lines, context.rel)
    except Exception as exc:  # pragma: no cover - defensive
        parsed.errors.append(f"regex parser error: {exc.__class__.__name__}")
    if not parsed.symbols:
        body = context.text
        if len(body) > MAX_MODULE_BODY_CHARS:
            body = body[:MAX_MODULE_BODY_CHARS]
            parsed.errors.append(
                f"file body truncated at {MAX_MODULE_BODY_CHARS} characters for indexing"
            )
        parsed.symbols.append(
            ParsedSymbol(
                kind="module",
                name=PurePosixPath(context.rel).name,
                qualified_name=context.rel,
                start_line=1,
                end_line=max(1, len(lines)),
                signature=f"file {context.rel}",
                body=body,
            )
        )
    return ParseResult(parsed=parsed)
