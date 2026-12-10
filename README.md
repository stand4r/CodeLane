# Kvelyra

**Kvelyra** — десктопная IDE для Windows и Linux на **Python 3.15** и **PyQt6**: тёмный workbench в духе VS Code, встроенный терминал, Git, ИИ-агент и анализ проекта — в одном окне.

Текущая версия: **1.3.35**

Подробные сценарии и все горячие клавиши — в [USER_GUIDE.md](USER_GUIDE.md).

---

## Зачем Kvelyra_

| Направление | Что даёт |
| --- | --- |
| Редактор | Подсветка 20+ языков, split, поиск, символы по проекту, автосохранение; безопасное переименование в текущем Python-файле |
| Запуск | Автопоиск toolchain, `F5`, профили в `.kvelyra/run.json`, pytest в панели; интерактивная отладка Python-файла |
| Проект | Explorer, шаблоны файлов, задачи в `.kvelyra/tasks.json`, анализ графа |
| Git | Ветки, индекс, коммиты, GitHub с токеном |
| ИИ | Чат-агент с инструментами, журнал правок и откат по сессии |
| Документы | Markdown и Hex; PDF, таблицы и офисные форматы после установки дополнительных зависимостей |

---

## Снимок интерфейса

Слева — панель активности (файлы, поиск, Git, задачи, анализ). По центру — редактор с вкладками. Снизу — терминал и тесты. Справа или во второй колонке — агент, браузер, настройки — без переключения в отдельные программы.

---

## Быстрый старт

**Нужно:** 64-bit Windows, **Python 3.15.2** (для сборки и разработки).

```powershell
git clone https://github.com/stand4r/Kvelyra.git
cd Kvelyra
py -3.15-64 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

`requirements.txt` содержит базовые зависимости. Для PDF, Office, баз данных и расширенного анализа установите `requirements-optional.txt`; для разработки и полного набора тестов — `requirements-dev.txt`.

Тихий запуск без консоли: `Kvelyra.vbs`.

При открытии папки проекта Kvelyra создаёт каталог `.kvelyra` (сессии, задачи, шаблоны, профили запуска). Старые `.codelane` и `.pyscribe` подхватываются автоматически.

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
| `F5` / `Shift+F5` | Запуск / команда отладки по профилю |
| `F9` | Добавить или убрать точку останова в Python-файле |

Отладка Python-файла с кнопками продолжения, шагов и остановки доступна в контекстном меню редактора и в панели «Отладка Python». Профили `.kvelyra/run.json` выполняют указанную в них команду отладки в терминале.

Состояние языкового сервера и доступные виды навигации показаны в пункте контекстного меню редактора «Возможности языка и LSP…». Серверы LSP устанавливаются отдельно; без них доступен синтаксический или текстовый поиск.

Полный список — в [USER_GUIDE.md](USER_GUIDE.md) и диалоге «Горячие клавиши».

---

## Тесты

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Перед полным прогоном установите `requirements-dev.txt`. Для UI-тестов нужны `pytest-qt` и offscreen-платформа (настроено в `tests/conftest.py`).

---

## Сборка `.exe` и установщика

Портативная сборка:

```cmd
build_exe.bat
```

Результат: `dist\Kvelyra\Kvelyra.exe`.

Установщик (Inno Setup 6):

```cmd
installer\build_installer.bat
```

Артефакт: `installer_output\Kvelyra-Setup-v<версия>.exe` (версия из файла `VERSION`).

Перед установкой Kvelyra установщик находит зарегистрированные копии PyScribe и CodeLane, запускает их деинсталляторы и удаляет старые пункты проводника. Пользовательские настройки и данные проектов сохраняются.

---

## Linux

Та же кодовая база, с отдельной установкой под Linux: настройки в `~/.config/Kvelyra`, меню приложений, пункт «Открыть в Kvelyra» для Nautilus и KDE, оболочка агента — bash.

На Linux, из каталога исходников:

```bash
chmod +x installer/linux/install.sh installer/linux/uninstall.sh
./installer/linux/install.sh
kvelyra
```

Системная установка: `sudo ./installer/linux/install.sh --system` (файлы в `/opt/kvelyra`, команда `/usr/bin/kvelyra`). Удаление: `./installer/linux/uninstall.sh` или `sudo ./installer/linux/uninstall.sh --system`.

Пакет Debian собирается там, где лежат исходники, и ставится на Linux:

```bash
python3 installer/linux/build_deb.py
sudo dpkg -i installer_output/kvelyra_<версия>_all.deb
```

`postinst` создаёт виртуальное окружение в `/opt/kvelyra/.venv` и ставит базовые зависимости из `requirements.txt`. Дополнительные возможности включаются установкой `requirements-optional.txt` в это окружение. Нужны `python3`, `python3-venv` и `python3-pip`. Пункт в файловом менеджере включается в настройках Kvelyra, раздел «Система».

---

## Структура репозитория

```text
Kvelyra/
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

## Визуальное редактирование интерфейса

Откройте `Kvelyra-ui.creator` в Qt Creator и выберите нужную форму в `ui/forms`.
Сохранённые изменения применяются при следующем открытии окна приложения.
Подробности: [работа с Qt Designer](docs/QT_DESIGNER.md).

## Лицензия

Проект распространяется на условиях **MIT**.
