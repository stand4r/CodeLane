"""Разбор вывода ``git diff --shortstat`` для сводки в панели Git."""

import re


SHORTSTAT_RE = re.compile(r"(\d+) files? changed")
INSERTIONS_RE = re.compile(r"(\d+) insertions?\(\+\)")
DELETIONS_RE = re.compile(r"(\d+) deletions?\(-\)")


def parse_shortstat(text):
    """``(files, added, removed)`` from ``git diff --shortstat`` output."""
    text = text or ""
    files = SHORTSTAT_RE.search(text)
    added = INSERTIONS_RE.search(text)
    removed = DELETIONS_RE.search(text)
    return (int(files.group(1)) if files else 0,
            int(added.group(1)) if added else 0,
            int(removed.group(1)) if removed else 0)
