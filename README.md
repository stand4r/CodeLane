# CodeLane

**CodeLane** — десктопная IDE для Windows и Linux на **Python 3.15** и **PyQt6**: тёмный workbench в духе VS Code, встроенный терминал, Git, ИИ-агент и анализ проекта — в одном окне.

Текущая версия: **1.3.31**

Подробные сценарии и все горячие клавиши — в [USER_GUIDE.md](USER_GUIDE.md).

---

## Зачем CodeLane

| Направление | Что даёт |
| --- | --- |
| Редактор | Подсветка 20+ языков, split, поиск, символы по проекту, автосохранение |
| Запуск | Автопоиск toolchain, `F5`, профили в `.codelane/run.json`, pytest в панели |
| Проект | Explorer, шаблоны файлов, задачи в `.codelane/tasks.json`, анализ графа |
| Git | Ветки, индекс, коммиты, GitHub с токеном |
| ИИ | Чат-агент с инструментами, журнал правок и откат по сессии |
| Документы | Markdown, PDF, Hex, таблицы, офисные форматы |

---

## Снимок интерфейса

Слева — панель активности (файлы, поиск, Git, задачи, анализ). По центру — редактор с вкладками. Снизу — терминал и тесты. Справа или во второй колонке — агент, браузер, настройки — без переключения в отдельные программы.

---

## Быстрый старт

**Нужно:** 64-bit Windows, **Python 3.15.2** (для сборки и разработки).

```powershell
git clone https://github.com/stand4r/CodeLane.git
cd CodeLane
py -3.15-64 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

Тихий запуск без консоли: `CodeLane.vbs`.

При открытии папки проекта CodeLane создаёт каталог `.codelane` (сессии, задачи, чаты, шаблоны, профили запуска).

---

## Избранные сочетания клавиш

| Клавиши | Действие |
| --- | --- |
| `Ctrl+P` | Быстрое открытие файла |
| `Ctrl+Shift+P` | Палитра команд |
| `Ctrl+T` | Перейти к символу в проекте |
| `Ctrl+\` | Разделить редактор |
| `Ctrl+`` ` | Терминал |
| `Ctrl+S` / `Ctrl+Shift+S` | Сохранить / сохранить как |
| `F5` / `Shift+F5` | Запуск / отладка по профилю |

Полный список — в [USER_GUIDE.md](USER_GUIDE.md) и диалоге «Горячие клавиши».

---

## Тесты

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Для UI-тестов нужны `pytest-qt` и offscreen-платформа (настроено в `tests/conftest.py`).

---

## Сборка `.exe` и установщика

Портативная сборка:

```cmd
build_exe.bat
```

Результат: `dist\CodeLane\CodeLane.exe`.

Установщик (Inno Setup 6):

```cmd
installer\build_installer.bat
```

Артефакт: `installer_output\CodeLane-Setup-v<версия>.exe` (версия из файла `VERSION`).

---

## Linux

Та же кодовая база, с отдельной установкой под Linux: настройки в `~/.config/CodeLane`, меню приложений, пункт «Открыть в CodeLane» для Nautilus и KDE, оболочка агента — bash.

На Linux, из каталога исходников:

```bash
chmod +x installer/linux/install.sh installer/linux/uninstall.sh
./installer/linux/install.sh
codelane
```

Системная установка: `sudo ./installer/linux/install.sh --system` (файлы в `/opt/codelane`, команда `/usr/bin/codelane`). Удаление: `./installer/linux/uninstall.sh` или `sudo ./installer/linux/uninstall.sh --system`.

Пакет Debian собирается там, где лежат исходники, и ставится на Linux:

```bash
python3 installer/linux/build_deb.py
sudo dpkg -i installer_output/codelane_<версия>_all.deb
```

`postinst` создаёт виртуальное окружение в `/opt/codelane/.venv` и ставит зависимости из `requirements.txt`. Нужны `python3`, `python3-venv` и `python3-pip`. Пункт в файловом менеджере включается в настройках CodeLane, раздел «Система».

---

## Структура репозитория

```text
CodeLane/
├── app/            # Окно, жизненный цикл, раннер, стили
├── widgets/        # Редактор, терминал, Git, агент, браузер…
├── services/       # ИИ, MCP, браузер, GitHub
├── core/           # Индексация, анализ, задачи, git, шаблоны
├── design/         # Темы, иконки, обои браузера
├── config/         # Пример auth (реальные секреты в .gitignore)
├── tests/          # pytest
├── main.py         # Точка входа
└── requirements.txt
```

---

## GitHub и секреты

Токен для GitHub задаётся в панели Git и хранится локально в `config/github_auth.json` (файл в `.gitignore`). Не добавляйте токен в URL remote и не коммитьте `github_auth.json`. Для push из терминала: `python tools/push_github.py`.

---

## Лицензия

Проект распространяется на условиях **MIT**.