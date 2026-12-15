"""Lightweight, file-local symbol extraction. Works with unfinished source."""
from dataclasses import dataclass, field
import re

from core.completion_catalog import FAMILY

DECLARATIONS = (
    (r"\b(?:class|struct|interface|trait|enum|record|contract|object|protocol|type|defmodule)\s+(\w+)", "class"),
    (r"\b(?:defp?|func|fun|fn|function|sub|proc|defn|macro|method|iterator)\s+([\w$]+)", "function"),
    (r"\b(?:val|var|const|let|auto|local|final|dim|wire|reg|logic|my|our|static|export)\s+(?:mut\s+)?([$@%]?\w+)", "local"),
    (r"(?m)^\s*([^\W\d]\w*)\s*(?:=|:=|<-)(?!=|>)", "local"),
)
SPECIAL = {
    "hs": (r"(?m)^([a-z]\w*)\b[^=\n]*?(?:::|=)", "local"),
    "clj": (r"\((?:defn-?|def|defmacro|defonce)\s+([\w?!-]+)", "local"),
    "erl": (r"(?m)^([a-z]\w*)\s*\([^)\n]*\)\s*(?:when\b[^\n]*)?->", "function"),
    "ml": (r"\blet\s+(?:rec\s+)?(\w+)", "local"),
    "fs": (r"\blet\s+(?:rec\s+|mutable\s+)?(\w+)", "local"),
    "asm": (r"(?m)^\s*([.$\w]+)\s*(?::|\s+(?:db|dw|dd|dq|equ)\b)", "local"),
    "v": (r"\b(?:module|wire|reg|input|output|logic)\s+(?:\[[^\]]+\]\s*)?(\w+)", "local"),
    "r": (r"(?m)^\s*([\w.]+)\s*(?:<-|=)", "local"),
    "sh": (r"(?m)^\s*(?:function\s+)?(\w+)\s*(?:\(\)|=)", "local"),
    "dockerfile": (r"(?im)^\s*(?:ARG|ENV|FROM\s+\S+\s+AS)\s+([\w-]+)", "local"),
    "sql": (r"(?i)\b(?:from|join|into|update|table|view)\s+([\w.]+)", "table"),
}
TYPED = {"java", "csharp", "cpp", "c", "m", "mm", "dart", "sol"}
FIELD = re.compile(r"\b(?:public|internal|private|protected|static|readonly|const|final|virtual|override|async|abstract|sealed|volatile|mut|val|var|let|function|def|fn|fun|func|pub)\b\s*")
TYPE_MAP = {"string": "String", "str": "String", "ArrayList": "List", "HashMap": "Map",
            "IList": "List", "IEnumerable": "List", "MutableList": "List"}


@dataclass
class Symbols:
    kinds: dict = field(default_factory=dict)
    types: dict = field(default_factory=dict)
    members: dict = field(default_factory=dict)
    tags: set = field(default_factory=set)
    attributes: set = field(default_factory=set)
    keys: set = field(default_factory=set)


def _tables(source, symbols):
    for table, body in re.findall(r"(?is)\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?([\w.]+)\s*\(((?:[^()]|\([^()]*\))*)\)", source):
        columns = symbols.members.setdefault(table.split(".")[-1].lower(), {})
        for col in re.findall(r'(?:^|,)\s*["\x60\[]?(\w+)', body):
            if col.lower() not in {"foreign", "primary", "constraint", "check", "unique"}:
                columns[col] = "column"
                symbols.kinds[col] = "column"
        symbols.kinds[table] = "table"
    for table, alias in re.findall(r"(?i)\b(?:from|join)\s+([\w.]+)\s+(?:as\s+)?(\w+)", source):
        if alias.lower() not in {"where", "on", "join", "left", "right", "inner", "group", "order", "limit"}:
            symbols.types[alias.lower()] = table.split(".")[-1].lower()


def _class_members(source, symbols):
    # Limit scanning to a class body and its immediate depth. Locals inside
    # method bodies must not become candidates on unrelated instances.
    for match in re.finditer(r"\b(?:class|struct|interface|record|object|contract|impl|type)\s+(\w+)[^;{}\n]*(?:\n\s*)?\{", source):
        owner = match[1]
        fields = symbols.members.setdefault(owner, {})
        depth = 1
        start = match.end()
        for token in re.finditer(r"[{};\n]", source[start:start + 32000]):
            if depth == 1:
                part = FIELD.sub("", source[start:match.end() + token.start()]).strip()
                found = re.match(r"(?:[\w.]+(?:<[^<>]+>)?[\[\]*&?]*\s+)?(\w+)\s*(\(|:|=|$)", part)
                if found:
                    name, punctuation = found.groups()
                    if name != owner and name not in {"public", "private", "protected", "return"}:
                        fields[name] = "method" if punctuation == "(" else "member"
            depth += (token[0] == "{") - (token[0] == "}")
            start = match.end() + token.end()
            if depth == 0:
                break


def index_source(source, language):
    result = Symbols()
    family = FAMILY.get(language, language)
    if language in {"html", "xml", "tsx", "jsx"}:
        result.tags.update(re.findall(r"<([A-Za-z_][\w:.-]*)", source))
        result.attributes.update(re.findall(r"\s([\w:.-]+)\s*=\s*['\"]", source))
        if language in {"html", "xml"}:
            return result
    if language in {"yaml", "json"}:
        result.keys.update(re.findall(r'"([^"\n]+)"\s*:', source))
        if language == "yaml":
            result.keys.update(re.findall(r"(?m)^\s*(?:-\s+)?([\w.-]+)\s*:", source))
        return result
    if language == "css":
        result.keys.update(re.findall(r"(--[\w-]+)\s*:", source))
        return result
    if language == "md":
        result.keys.update(re.findall(r"(?m)^\[([^\]]+)\]:", source))
        return result
    patterns = list(DECLARATIONS)
    if language in SPECIAL:
        patterns.append(SPECIAL[language])
    if language in TYPED:
        patterns.append((r"\b(?:void|bool|char|int|long|float|double|string|[A-Z]\w*)[\s*&]+(\w+)\s*\(", "function"))
    for regex, kind in patterns:
        for name in re.findall(regex, source):
            result.kinds[name] = kind
    if language == "sql":
        _tables(source, result)
        return result
    if language in {"php", "pl"}:
        for name in re.findall(r"[$@%][^\W\d]\w*", source):
            result.kinds[name] = "local"
    if language in TYPED or family == "javascript" or language in {"kt", "go", "swift", "rs", "scala", "zig", "php"}:
        _class_members(source, result)
    if language in TYPED:
        for typename, name in re.findall(r"\b([A-Z]\w*|string|int|float|bool|double|char|vector)(?:<[^<>\n]+>)?(?:\[\])?[\s*&]+(\w+)\s*(?=[;,)=\{])", source):
            result.types[name] = TYPE_MAP.get(typename, typename)
    if language in {"ts", "tsx", "kt", "swift", "scala", "rs", "zig"}:
        for name, typename, array in re.findall(r"\b(\w+)\??\s*:\s*([A-Za-z_]\w*)(\[\])?", source):
            result.types[name] = "Array" if array else TYPE_MAP.get(typename, typename)
    if language == "go":
        for name, typename in re.findall(r"\b(?:var\s+)?(\w+)\s+\*?([A-Z]\w*)\s*(?=[,)=\n])", source):
            result.types[name] = typename
    for name, typename in re.findall(r"\b(\w+)\s*(?::=|=)\s*(?:new\s+|&)?(\w+)\s*(?:::|[({])", source):
        result.types[name] = TYPE_MAP.get(typename, typename)
    for name, opener in re.findall(r"""\b(\w+)\s*(?::=|=)\s*(["'\[])""", source):
        if opener == "[":
            result.types[name] = "List" if language in {"dart", "kt", "scala"} else "Array"
        else:
            result.types[name] = "string" if language in {"cpp", "lua"} else "String"
    if language not in {"php", "pl"}:
        for name in result.types:
            result.kinds.setdefault(name, "local")
    return result
