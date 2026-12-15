"""Context and ranking shared by the editor and its background providers."""
import builtins
import re
from dataclasses import dataclass
from html import escape
from threading import Lock

from extensions.api import CompletionItem
from core.completion_catalog import FAMILY, globals_for, members_for
from core.completion_symbols import Symbols
from core.markup_completion import markup_items, mode_for

_JEDI_LOCK = Lock()
_PYTHON_BUILTINS = tuple(
    CompletionItem(name, "class" if isinstance(value, type) else "function" if callable(value) else "builtin")
    for name, value in vars(builtins).items() if not name.startswith("_")
)


@dataclass(frozen=True)
class Context:
    prefix: str
    suffix: str
    receiver: str
    member: bool
    importing: bool
    before: str
    mode: str = ""
    rest: str = ""


_WORDS = {
    "css": r"[\w-]", "xml": r"[\w:.-]", "html": r"[\w:-]", "yaml": r"[\w.-]",
    "json": r"[\w.-]", "md": r"[\w+-]", "clj": r"[\w?!-]", "r": r"[\w.]",
    "rb": r"[\w!?]", "jl": r"[\w!]", "rs": r"[\w!]", "hs": r"[\w']",
    "pl": r"[\w$@%]", "zig": r"[\w@]", "m": r"[\w@]", "mm": r"[\w@]",
    "php": r"[\w$]", "javascript": r"[\w$]", "ts": r"[\w$]", "tsx": r"[\w$]",
    "jsx": r"[\w$]", "v": r"[\w$]",
}
_OPS = {
    "python": r"\.", "py": r"\.", "lua": r"[.:]", "erl": ":", "r": r"::|\$",
    "clj": "/", "rb": r"\.|::|&\.", "pl": r"->|::", "php": r"\?->|->|::",
}


def context_at(before, after, language):
    pattern = _WORDS.get(language, r"\w")
    if language in {"tsx", "jsx"} and re.search(r"<[^<>{}]*$", before):
        pattern = r"[\w$-]"
    prefix = re.match(pattern + "*", before[::-1])[0][::-1]
    suffix = re.match(pattern + "*", after)[0]
    base = before[:len(before) - len(prefix)]
    mode = mode_for(language, base)
    operators = _OPS.get(language, r"\?\.|\.|->|::")
    member = not mode and re.search(r"(?:" + operators + r")$", base)
    receiver = re.match(r"\w*", base[:member.start()][::-1])[0][::-1] if member else ""
    if member and not receiver:
        owner = base[:member.start()]
        if owner.endswith(("'", '"')):
            receiver = "string" if language in {"lua", "cpp"} else "String"
        elif owner.endswith("]") and FAMILY.get(language, language) == "javascript":
            receiver = "Array"
    importing = language in {"python", "py"} and bool(re.match(r"\s*(?:from|import)\s+", before))
    return Context(prefix, suffix, receiver, bool(member), importing, base, mode, after[len(suffix):])


def local_members(code):
    result = {}
    for match in re.finditer(r"\b(\w+)(?:\?\.|\.|->|::)([^\W\d]\w*)\b([ \t]*\()?", code):
        receiver, name, call = match.groups()
        names = result.setdefault(receiver, {})
        if call or name not in names:
            names[name] = "method" if call else "member"
    return result


def quick_items(context, language, members, symbols=None):
    if context.importing:
        return
    symbols = symbols or Symbols()
    if context.mode:
        yield from markup_items(context, language, symbols)
    elif context.member:
        name = context.receiver.lower() if language == "sql" else context.receiver
        owner = symbols.types.get(name, name)
        if name in {"this", "self", "Self"} and len(symbols.members) == 1:
            owner = next(iter(symbols.members))
        for word, kind in members.get(name, {}).items():
            yield CompletionItem(word, kind)
        yield from members_for(language, owner)
        for word, kind in symbols.members.get(owner, {}).items():
            yield CompletionItem(word, kind)
    elif language in {"python", "py"}:
        yield from _PYTHON_BUILTINS
    elif language == "dockerfile" and context.before.strip():
        if context.before.lstrip().upper().startswith("RUN "):
            yield from globals_for("sh")
        elif context.before.lstrip().upper().startswith("FROM "):
            yield CompletionItem("AS", "keyword")
    else:
        yield from globals_for(language)


def is_trigger(language, text, before):
    if language == "md" and before.endswith((chr(96) * 3, "~~~")):
        return True
    if text == " ":
        if language in {"html", "xml", "jsx", "tsx"}:
            return bool(re.search(r"<[\w:.-]+[^<>]*\s$", before))
        if language in {"css", "yaml"}:
            return before.rstrip().endswith(":")
        if language == "sql":
            return bool(re.search(r"(?i)\b(?:from|into|join|update|select|where)\s+$", before))
        return bool(re.match(r"^\s*(?:from|import|from\s+\S+\s+import)\s+$", before))
    if text == "<" or before.endswith("</"):
        return language in {"html", "xml", "jsx", "tsx"}
    if text == ":" and language in {"lua", "erl", "css"}:
        return True
    if text == "/" and language == "clj":
        return True
    if text == "$" and language in {"php", "pl", "v", "sh", "r"}:
        return True
    if text == "@" and language in {"zig", "m", "mm", "pl"}:
        return True
    if text == "-" and language in {"css", "html", "xml", "clj", "yaml", "jsx", "tsx"}:
        return True
    return before.endswith(("->", "::"))


def match_score(name, prefix):
    """Prefer literal prefixes, then initials of camelCase and snake_case, then substrings."""
    if name.startswith(prefix):
        return 0
    if name.lower().startswith(prefix.lower()):
        return 1
    if len(prefix) >= 2:
        initials = "".join(c for i, c in enumerate(name) if i == 0 or c.isupper() or name[i - 1] == "_")
        if initials.lower().startswith(prefix.lower()):
            return 2
        if len(prefix) >= 3 and prefix.lower() in name.lower():
            return 3
    return None


def ranked(items, context, recent, limit=80):
    prefix = context.prefix
    ranks = {"builtin": 2, "keyword": 2, "workspace": 3}
    choices = []
    for name, item in items.items():
        if not name or (name == prefix and not context.suffix and not item.insert_text):
            continue
        if name.startswith("_") and not prefix.startswith("_"):
            continue
        score = match_score(name, prefix)
        if score is None:
            continue
        priority = -1 if name in recent else ranks.get(item.kind, 1)
        choices.append(((score, priority, item.sort_text or name.lower(), name), item))
    choices.sort(key=lambda pair: pair[0])
    return [item for _, item in choices[:limit]]


def from_provider(value):
    if isinstance(value, str):
        label, _, detail = value.partition("\t")
        return CompletionItem(label, detail=detail)
    get = value.get if isinstance(value, dict) else lambda key, default: getattr(value, key, default)
    return CompletionItem(str(get("label", "")), str(get("kind", "symbol")),
                          str(get("detail", "") or ""), str(get("sort_text", "") or ""),
                          str(get("insert_text", "") or ""))


def server_items(values, line, column, prefix, suffix):
    """Accept edits confined to the token the editor will actually replace."""
    kinds = {2: "method", 3: "function", 4: "class", 5: "member", 6: "local", 7: "class",
             8: "class", 9: "module", 10: "property", 12: "value", 13: "class", 14: "keyword",
             17: "module", 20: "member", 21: "value", 22: "class", 25: "param"}
    start = column - len(prefix.encode("utf-16-le")) // 2
    end = column + len(suffix.encode("utf-16-le")) // 2
    items = {}
    for value in values:
        if not isinstance(value, dict) or value.get("additionalTextEdits"):
            continue
        label = value.get("label", "")
        edit = value.get("textEdit") or {}
        span = edit.get("range") or edit.get("replace")
        if span:
            first, last = span.get("start", {}), span.get("end", {})
            if (first.get("line") != line or last.get("line") != line or first.get("character") != start
                    or last.get("character") not in {column, end}):
                continue
        text = edit.get("newText") or value.get("insertText") or label
        if not label or "\n" in text or value.get("insertTextFormat") == 2:
            continue
        items.setdefault(label, CompletionItem(label, kinds.get(value.get("kind"), "symbol"),
                                               value.get("detail") or "", value.get("sortText") or "",
                                               text if text != label else ""))
    return items


def python_hints(source, path, line, column, names, signature, fuzzy, member=False):
    """Only primitive data crosses the worker boundary. Jedi shares parser caches."""
    import jedi

    items, hint = {}, ""
    with _JEDI_LOCK:
        script = jedi.Script(code=source, path=path)
        if names:
            for entry in script.complete(line, column, fuzzy=fuzzy):
                name = entry.name
                kind = entry.type
                if kind == "function" and member:
                    kind = "method"
                if kind == "param" and entry.complete.endswith("=") and not name.endswith("="):
                    name += "="
                items[name] = CompletionItem(name, kind)
        if signature:
            signatures = script.get_signatures(line, column)
            if signatures:
                sig = signatures[0]
                params = []
                for i, param in enumerate(sig.params):
                    text = escape(param.to_string())
                    params.append(f"<b><u>{text}</u></b>" if i == sig.index else text)
                hint = f"{escape(sig.name)}({', '.join(params)})"
    return items, hint
