"""Tests for project-wide replacement with preview."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.regex_replace import (  # noqa: E402
    LinePreview,
    ReplacementError,
    apply_plan,
    build_substitute,
    compile_search,
    iter_text_files,
    plan_replacements,
    translate_dollar_refs,
)


def _project(tmp_path, files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
    return tmp_path


def _sync_run(work, on_done=None, on_error=None):
    """Drop-in for services.background.run_async that runs inline."""
    try:
        value = work()
    except Exception as exc:  # noqa: BLE001 - mirrors run_async contract
        if on_error is not None:
            on_error(exc)
        return
    if on_done is not None:
        on_done(value)


# ---------------------------------------------------------------------------
# Replacement syntax
# ---------------------------------------------------------------------------
def test_dollar_group_refs_are_translated():
    assert translate_dollar_refs(r'$1-$2') == r'\g<1>-\g<2>'
    assert translate_dollar_refs(r'${name}') == r'\g<name>'
    assert translate_dollar_refs(r'$$') == '$'
    assert translate_dollar_refs('100$ и $x') == '100$ и $x'


def test_literal_replacement_keeps_backslashes():
    substitute = build_substitute(r'C:\temp\1', regex=False)
    assert substitute(None) == r'C:\temp\1'
    pattern = compile_search('old', regex=False, case_sensitive=True)
    assert pattern.sub(substitute, 'old') == r'C:\temp\1'


def test_regex_replacement_uses_groups():
    pattern = compile_search(r'(\w+)\s*=\s*(\d+)', regex=True, case_sensitive=True)
    substitute = build_substitute(r'$2 <- $1')
    assert pattern.sub(substitute, 'x = 42') == '42 <- x'


def test_compile_search_flags():
    literal = compile_search('foo', regex=False, case_sensitive=False)
    assert literal.search('FOO')
    spaced = compile_search('foo bar', regex=False, case_sensitive=True)
    assert spaced.search('foo bar') and not spaced.search('foo  bar')
    whole = compile_search('cat', regex=False, whole_word=True, case_sensitive=True)
    assert whole.search('a cat here') and not whole.search('concatenate')


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------
def test_plan_reports_files_lines_and_counts(tmp_path):
    root = _project(tmp_path, {
        'a.py': 'value = 1\nkeep = 0\nvalue = 2\n',
        'b/c.py': 'value = 3\n',
        'notes.txt': 'ничего\n',
    })
    plan = plan_replacements(root, r'value = (\d)', r'value = \1 # c')

    assert plan.total_files == 2
    assert plan.total_matches == 3
    assert plan.is_empty is False
    assert plan.summary() == 'Совпадений: 3 в файлах: 2'

    by_rel = {f.rel: f for f in plan.files}
    assert set(by_rel) == {'a.py', 'b/c.py'}
    assert by_rel['a.py'].count == 2
    assert isinstance(by_rel['a.py'].samples[0], LinePreview)
    assert by_rel['a.py'].samples[0].line == 1
    assert by_rel['a.py'].samples[0].before == 'value = 1'
    assert by_rel['a.py'].samples[0].after == 'value = 1 # c'
    assert [s.line for s in by_rel['a.py'].samples] == [1, 3]
    assert by_rel['b/c.py'].samples[0].after == 'value = 3 # c'
    # prepared payload is exactly what will be written
    assert by_rel['a.py'].updated == b'value = 1 # c\nkeep = 0\nvalue = 2 # c\n'


def test_plan_is_empty_without_matches(tmp_path):
    root = _project(tmp_path, {'a.py': 'x = 1\n'})
    plan = plan_replacements(root, 'zzz', 'y')
    assert plan.is_empty is True
    assert plan.total_matches == 0
    assert plan.summary() == 'Нет совпадений для замены'


def test_plan_respects_case_and_literal_modes(tmp_path):
    root = _project(tmp_path, {'a.py': 'Foo\nfoo\n.foo\n'})
    sensitive = plan_replacements(root, 'foo', 'bar', regex=False, case_sensitive=True)
    assert sensitive.total_matches == 2  # 'foo' и '.foo'

    literal = plan_replacements(root, '.foo', 'lit', regex=False)
    assert literal.total_matches == 1
    assert literal.files[0].updated == b'Foo\nfoo\nlit\n'

    as_regex = plan_replacements(root, '.foo', 're', regex=True, case_sensitive=True)
    assert as_regex.total_matches == 1
    assert as_regex.files[0].updated == b'Foo\nfoo\nre\n'


def test_plan_truncates_long_file_lists(tmp_path):
    files = {f'f{i}.py': 'needle\n' for i in range(5)}
    root = _project(tmp_path, files)
    plan = plan_replacements(root, 'needle', 'x', max_files=2)
    assert plan.total_files == 2
    assert plan.truncated is True


def test_bad_group_reference_is_reported(tmp_path):
    root = _project(tmp_path, {'a.py': 'x\n'})
    with pytest.raises(ReplacementError):
        plan_replacements(root, r'(\d)', r'\2')


def test_invalid_pattern_is_reported(tmp_path):
    root = _project(tmp_path, {'a.py': 'x\n'})
    with pytest.raises(ReplacementError):
        plan_replacements(root, '(', 'x')


def test_plan_skips_binary_and_unreadable_files(tmp_path):
    root = _project(tmp_path, {'a.py': 'needle\n'})
    (root / 'blob.bin').write_bytes(b'needle\x00\x01')
    (root / 'latin.py').write_bytes(b'needle \xe9\n')
    plan = plan_replacements(root, 'needle', 'x')
    assert [f.rel for f in plan.files] == ['a.py']


def test_utf16_file_keeps_bom_and_encoding(tmp_path):
    path = tmp_path / 'u16.py'
    payload = b'\xff\xfe' + 'needle\n'.encode('utf-16-le')
    path.write_bytes(payload)

    plan = plan_replacements(tmp_path, 'needle', 'pin')
    assert plan.total_matches == 1
    item = plan.files[0]
    assert item.encoding == 'utf-16-le'
    assert item.original == payload
    assert item.updated == b'\xff\xfe' + 'pin\n'.encode('utf-16-le')


def test_iter_text_files_does_not_descend_into_venv(tmp_path):
    root = _project(tmp_path, {'a.py': 'x\n'})
    (root / '.venv' / 'lib').mkdir(parents=True)
    (root / '.venv' / 'lib' / 'hidden.py').write_text('x\n', encoding='utf-8')
    names = [p.name for p, *_ in iter_text_files(root)]
    assert names == ['a.py']


# ---------------------------------------------------------------------------
# Applying
# ---------------------------------------------------------------------------
def test_apply_plan_writes_prepared_payload(tmp_path):
    root = _project(tmp_path, {'a.py': 'value = 1\n', 'b.py': 'value = 2\n'})
    plan = plan_replacements(root, r'value = (\d)', r'val = \1')
    result = apply_plan(plan)

    assert result.written == 2
    assert result.changes == 2
    assert (root / 'a.py').read_bytes() == b'val = 1\n'
    assert (root / 'b.py').read_bytes() == b'val = 2\n'
    assert result.message().startswith('Заменено совпадений: 2. Изменено файлов: 2.')


def test_apply_plan_skips_files_open_in_editor(tmp_path):
    root = _project(tmp_path, {'a.py': 'needle\n', 'b.py': 'needle\n'})
    plan = plan_replacements(root, 'needle', 'pin')
    protected = [str(root / 'a.py')]

    result = apply_plan(plan, protected=protected)
    assert result.written == 1
    assert result.changes == 1
    assert result.skipped_open_files == ['a.py']
    assert (root / 'a.py').read_bytes() == b'needle\n'
    assert (root / 'b.py').read_bytes() == b'pin\n'
    assert 'Пропущено файлов, открытых в редакторе: 1' in result.message()


def test_apply_plan_refuses_file_changed_after_preview(tmp_path):
    root = _project(tmp_path, {'a.py': 'needle\n'})
    plan = plan_replacements(root, 'needle', 'pin')
    (root / 'a.py').write_bytes('needle\nвнешняя правка\n'.encode('utf-8'))

    result = apply_plan(plan)
    assert result.written == 0
    assert result.failed and 'изменился после предпросмотра' in result.failed[0]
    assert 'внешняя правка' in (root / 'a.py').read_bytes().decode('utf-8')


# ---------------------------------------------------------------------------
# Panel + dialog
# ---------------------------------------------------------------------------
@pytest.fixture
def panel(qapp, tmp_path):
    from widgets.SearchPanel import SearchPanel

    _project(tmp_path, {'a.py': 'value = 1\nvalue = 2\n'})
    widget = SearchPanel()
    widget.set_root(tmp_path)
    yield widget
    widget.deleteLater()


def test_panel_has_preview_button(panel):
    assert panel.preview_button.text() == 'Предпросмотр…'
    assert 'замен' in panel.preview_button.toolTip()


def test_preview_dialog_lists_files_and_lines(qapp, tmp_path):
    from widgets.replace_preview_dialog import ReplacePreviewDialog

    root = _project(tmp_path, {'a.py': 'value = 1\n'})
    plan = plan_replacements(root, r'(\d)', r'\1 + 1')
    dialog = ReplacePreviewDialog(plan)
    try:
        assert dialog.windowTitle() == 'Предпросмотр замены'
        assert dialog.tree.topLevelItemCount() == 1
        node = dialog.tree.topLevelItem(0)
        assert node.text(0).startswith('a.py')
        assert node.childCount() == 1
        child = node.child(0)
        assert child.text(1) == 'value = 1'
        assert child.text(2) == 'value = 1 + 1'
        assert dialog.confirm_button.text() == 'Заменить 1'
        assert dialog.confirm_button.isEnabled() is True
        assert dialog.accepted_plan() is plan
    finally:
        dialog.deleteLater()


def test_empty_plan_disables_confirm(qapp, tmp_path):
    from widgets.replace_preview_dialog import ReplacePreviewDialog

    plan = plan_replacements(tmp_path, 'absent', 'x')
    dialog = ReplacePreviewDialog(plan)
    try:
        assert dialog.confirm_button.isEnabled() is False
        assert dialog.tree.topLevelItemCount() == 0
    finally:
        dialog.deleteLater()


def test_panel_preview_then_apply_rewrites_file(monkeypatch, panel, tmp_path):
    import services.background as background
    import widgets.SearchPanel as search_module

    captured = {}

    class AutoAcceptDialog:
        def __init__(self, plan, parent=None):
            captured['plan'] = plan

        def exec(self):
            return 1

    monkeypatch.setattr(background, 'run_async', _sync_run)
    monkeypatch.setattr(search_module, 'ReplacePreviewDialog', AutoAcceptDialog)
    infos = []
    monkeypatch.setattr(
        search_module.QtWidgets.QMessageBox, 'information',
        staticmethod(lambda *args, **kwargs: infos.append(args)),
    )

    panel.query.setText(r'value = (\d)')
    panel.regex.setChecked(True)
    panel.replace.setText(r'val = \1')
    panel.preview_replace()

    plan = captured['plan']
    assert plan.total_matches == 2
    assert b'val = 1' in plan.files[0].updated

    assert (tmp_path / 'a.py').read_bytes() == b'val = 1\nval = 2\n'
    assert infos, 'пользователь получает отчёт о замене'
    assert panel.preview_button.isEnabled() is True


def test_panel_preview_without_matches_does_not_touch_files(monkeypatch, panel, tmp_path):
    import services.background as background
    import widgets.SearchPanel as search_module

    monkeypatch.setattr(background, 'run_async', _sync_run)
    infos = []
    monkeypatch.setattr(
        search_module.QtWidgets.QMessageBox, 'information',
        staticmethod(lambda *args, **kwargs: infos.append(args)),
    )

    panel.query.setText('absent-text')
    panel.replace.setText('x')
    panel.preview_replace()

    assert infos and 'не найдено' in infos[0][2].lower()
    assert (tmp_path / 'a.py').read_bytes() == b'value = 1\nvalue = 2\n'


def test_panel_reports_bad_replacement(monkeypatch, panel):
    import services.background as background
    import widgets.SearchPanel as search_module

    monkeypatch.setattr(background, 'run_async', _sync_run)
    warnings = []
    monkeypatch.setattr(
        search_module.QtWidgets.QMessageBox, 'warning',
        staticmethod(lambda *args, **kwargs: warnings.append(args)),
    )

    panel.query.setText(r'(\d)')
    panel.regex.setChecked(True)
    panel.replace.setText(r'\2')
    panel.preview_replace()

    assert warnings, 'неверная ссылка на группу показывает предупреждение'
    assert panel.preview_button.isEnabled() is True
