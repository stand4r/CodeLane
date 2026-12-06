"""Semantic, single-file Python rename preview using Jedi."""

from __future__ import annotations

from pathlib import Path


class RenameUnavailable(ValueError):
    pass


def preview_python_rename(source: str, path: str, line: int, column: int, new_name: str):
    import jedi

    if not new_name.isidentifier():
        raise RenameUnavailable("Введите корректное имя Python.")
    try:
        refactoring = jedi.Script(code=source, path=path).rename(
            line=line, column=column, new_name=new_name
        )
        changed = refactoring.get_changed_files()
    except Exception as exc:
        raise RenameUnavailable(f"Не удалось определить символ: {exc}") from exc
    if not changed:
        raise RenameUnavailable("Ссылки на символ не найдены.")
    target = Path(path).resolve()
    if len(changed) != 1 or any(
        key is None or Path(key).resolve() != target for key in changed
    ):
        raise RenameUnavailable(
            "Символ используется в других файлах. Переименование нескольких файлов пока недоступно."
        )
    updated = next(iter(changed.values())).get_new_code()
    if updated == source:
        raise RenameUnavailable("Изменений нет.")
    return updated, refactoring.get_diff()
