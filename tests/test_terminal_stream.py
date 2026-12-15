"""Regression coverage for split writes, independent output channels and message roles."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from widgets.TerminalWidget import TerminalTab
from widgets.terminal_stream import TerminalStream, line_role


def test_terminal_message_roles():
    examples = {
        "success": ["Готово без ошибок", "✓ 12 passed, 0 failed", "Успешно", "Завершено за 0.4 с"],
        "error": ["Выполнено с ошибками", "ValueError: x", "1 failed, 3 passed", "Код выхода 2",
                  "Ошибок: 2", "Не удалось открыть файл", "❌ Сбой"],
        "warning": ["WARNING: stop", "Предупреждение", "UserWarning: please check"],
        "output": ["[INFO] error handler ready", "0 errors, 0 warnings", "обычный текст", "error.log"],
    }
    for role, lines in examples.items():
        for line in lines:
            assert line_role(line) == role, line


def test_terminal_fragments_and_progress(qtbot):
    tab = TerminalTab(91)
    tab._start_timer.stop()
    qtbot.addWidget(tab)
    out, err = TerminalStream(), TerminalStream()

    def emit(stream, data):
        tab._append_colored(stream.decode(data), stream=stream)

    raw = "Ошибка".encode()
    emit(out, raw[:5])
    emit(err, b"[INFO] ready\n")
    emit(out, raw[5:] + b"\r")
    emit(out, b"\n\x1b[3")
    emit(out, b"2mgreen\x1b[39m\n10%\r")
    emit(out, b"100%\nrepeat\nrepeat\n")
    emit(err, "Успешно".encode())
    tab.append_system_line("Код выхода 4", "error")
    lines = tab.screen.toPlainText().splitlines()
    assert lines == ["Ошибка", "[INFO] ready", "green", "100%", "repeat", "repeat", "Успешно", "Код выхода 4"]
    theme = tab._theme_palette()
    for i, role in enumerate(("error", "output", None, "output", "output", "output", "success", "error")):
        block = tab.screen.document().findBlockByNumber(i)
        assert block.isVisible()
        color = block.begin().fragment().charFormat().foreground().color().name()
        assert color == (theme[role].lower() if role else "#89d185")


def test_terminal_output_preserves_draft_and_split_marker(qtbot, monkeypatch):
    tab = TerminalTab(92)
    tab._start_timer.stop()
    qtbot.addWidget(tab)
    monkeypatch.setattr(tab, "_shell_running", lambda: True)
    tab._command_marker = "__Kvelyra_done_test__"
    tab._command_echo = "$global:LASTEXITCODE=0; $__cl_status=0; echo 'пример'; __Kvelyra_done_test__"
    stream = TerminalStream()
    tab._consume_shell_output(tab._command_echo.replace("пример", "???") + "\r\nresult__Kvel", "output", stream)
    with qtbot.waitSignal(tab.command_finished, timeout=500) as signal:
        tab._consume_shell_output("yra_done_test__[0]\r\n", "output", stream)
    assert signal.args == [0]
    tab.screen._set_input_text("черновик")
    tab.append_system_line("late message")
    assert tab.screen.toPlainText().startswith("result\nlate message\n")
    assert tab.screen.get_current_command() == "черновик"
