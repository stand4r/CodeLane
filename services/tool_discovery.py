"""Shared search over the tools actually offered to an agent role."""
from __future__ import annotations

import re

ALIASES = {
    "скриншот": ("screenshot", "capture_screen", "computer_control"),
    "скриншоты": ("screenshot", "capture_screen", "computer_control"),
    "клики": ("computer_control",),
    "кликнуть": ("computer_control",),
    "окнами": ("desktop_state", "computer_control"),
    "страницы": ("view_document_pages", "read_document"),
    "документ": ("view_document_pages", "read_document"),
    "mcp": (),
}


def match_tools(catalog: dict, query: str) -> list[str]:
    """Find exact names first, then names/descriptions matching any useful word."""
    query = str(query or "").strip().casefold()
    if not query or query in {"*", "all", "все", "mcp"}:
        return list(catalog)
    exact = [name for name in catalog if name.casefold() == query]
    if exact:
        return exact
    words = [word for word in re.findall(r"[\w]+", query) if len(word) >= 4]
    matches = []
    for name, tool in catalog.items():
        function = tool.get("function", {})
        haystack = (name + " " + str(function.get("description", ""))).casefold()
        if (query in haystack or any(word in haystack for word in words)
                or any(name in ALIASES.get(word, ()) for word in words)):
            matches.append(name)
    return matches
