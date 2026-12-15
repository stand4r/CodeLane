"""Shared search over the tools actually offered to an agent role."""
from __future__ import annotations

import json
import re

ALIASES = {
    "скриншот": ("screenshot", "capture_screen", "computer_control"),
    "скриншоты": ("screenshot", "capture_screen", "computer_control"),
    "клики": ("computer_control",),
    "кликнуть": ("computer_control",),
    "окнами": ("desktop_state", "computer_control"),
    "страницы": ("view_document_pages", "read_document"),
    "документ": ("view_document_pages", "read_document"),
    "git": ("git_read", "git_change", "git"),
    "гит": ("git_read", "git_change", "git"),
    "коммит": ("git_read", "git_change"),
    "тесты": ("run_project_tests", "test_results", "pytest"),
    "вкладки": ("editor_state", "editor_control"),
    "файлы": ("find_files", "list_directory", "read_file"),
    "память": ("memory__memory_search", "memory__memory_read", "memory__memory_write"),
    "терминал": ("terminal_execute", "terminal_output", "terminal_control"),
    "сценарии": ("scenario__scenario_list", "scenario__scenario_read", "scenario__scenario_write"),
    "ресурсы": ("mcp_list_resources", "mcp_read_resource"),
    "шаблоны": ("mcp_list_prompts", "mcp_get_prompt"),
}


# The catalogue stays complete. Choose the provider's direct schemas once per
# request, from the user's own text only, so tool results cannot change its prefix.
CORE = frozenset("""
    read_file search_in_project find_files list_directory edit_file write_file apply_patch
    exec_command write_stdin read_local_evidence assign_team ask_user accept_proposal
    optimize_team finish_stage discover_tools read_previous_result
""".split())

GROUPS = (
    (r"документ|таблиц|скан|страниц|\b(?:pdf|docx?|odt|xlsx?|word|excel)\b", "read_document view_document_pages"),
    (r"изображ|картин|фото|\b(?:png|jpe?g|webp|image)\b", "view_image"),
    (r"экран|скрин|мыш[ьи]|рабоч.*стол|desktop|screenshot", "computer_control desktop_state capture_screen screenshot"),
    (r"терминал|terminal|консол", "terminal_execute terminal_output terminal_control"),
    (r"тест|pytest|\btests?\b", "run_project_tests test_results"),
    (r"\bgit\b|\bгит\b|коммит|ветк|дифф|\bdiff\b", "git_read git_change"),
    (r"архитектур|структур|обзор|карт[ау] проекта|project.map", "project_map"),
    (r"вкладк|курсор|выделен|открыт.*файл", "editor_state editor_control editor_save"),
    (r"субагент|делегир|подзадач|subagent|delegate", "delegate_task"),
    (r"https?://|сайт|веб|ссылк|\bweb\b", "web__fetch_page"),
    (r"памят|запомни|вспомни|memory|забудь", "memory__memory_search memory__memory_write memory__memory_read memory__memory_delete"),
    (r"сценари|scenario", "scenario__scenario_list scenario__scenario_read scenario__scenario_write"),
    (r"ресурс|resource|\bmcp\b", "mcp_list_resources mcp_read_resource"),
    (r"шаблон|prompt|\bmcp\b", "mcp_list_prompts mcp_get_prompt"),
)


def direct_names(catalog, task):
    names = set(CORE)
    for pattern, group in GROUPS:
        if task is None or re.search(pattern, task, re.I):
            names.update(group.split())
    if task is None:
        names.add("run_terminal_command")
    else:
        # A tool explicitly requested by name needs no discovery round.
        identifiers = set(re.findall(r"[\w-]+", task.casefold()))
        names.update(name for name in catalog if "_" in name and name.casefold() in identifiers)
    return names



def match_tools(catalog: dict, query: str) -> list[str]:
    """Rank exact names and aliases before partial name and description matches."""
    query = str(query or "").strip().casefold()
    if not query or query in {"*", "all", "все"}:
        return list(catalog)
    if query == "mcp":
        return [name for name in catalog if "__" in name or name.startswith("mcp_")]
    exact = [name for name in catalog if name.casefold() == query]
    if exact:
        return exact
    words = {w for w in re.findall(r"[\w-]+", query) if len(w) >= 3}
    aliases = {name for word in words for name in ALIASES.get(word, ())}
    ranked = {}
    for name, tool in catalog.items():
        key = name.casefold()
        description = str(tool.get("function", {}).get("description", "")).casefold()
        score = 100 if key in words else 0
        if name in aliases:
            score += 50
        if query in key:
            score += 30
        if query in description:
            score += 4
        score += sum(10 if word in key else 1 if len(word) > 3 and word in description else 0
                     for word in words)
        if score:
            ranked[name] = score
    return sorted(ranked, key=ranked.get, reverse=True)


def lookup_tools(catalog, args):
    """Return exact schemas or a bounded page of candidates, never an entire large server."""
    query = str(args.get("query") or "").strip()
    offset = args.get("offset", 0)
    if type(offset) is not int or offset < 0:
        return "offset должен быть целым числом от 0.", False
    matches = match_tools(catalog, query)
    if not matches:
        return "Совпадений нет. Попробуй другое слово или имя сервера.", False
    page = matches[offset:offset + 12]
    if not page:
        return "Больше инструментов нет.", False
    if query and len(matches) <= 3:
        schemas = [catalog[name]["function"] for name in page]
        data = json.dumps(schemas, ensure_ascii=False, separators=(",", ":"))
        if len(schemas) == 1 or len(data) <= 4500:
            return data, True
    result = {"tools": page}
    if offset + len(page) < len(matches):
        result["next_offset"] = offset + len(page)
    return json.dumps(result, ensure_ascii=False, separators=(",", ":")), True
