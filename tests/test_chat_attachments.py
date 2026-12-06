import base64
import json
import os
from pathlib import Path

import pymupdf
import pytest
from docx import Document
from openpyxl import Workbook
from PyQt6 import QtCore, QtGui, QtWidgets

from services.ai_service import AIService
from services.chat_attachments import build_attachment_content
from services.local_evidence import LocalEvidence
from utils.settings_manager import init_settings_manager
from widgets.AIAgentPanel import AIAgentPanel

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_drop_attaches_a_file_and_sends_it_without_message_text(tmp_path, monkeypatch):
    init_settings_manager(str(Path(__file__).resolve().parents[1]))
    panel = AIAgentPanel()
    monkeypatch.setattr(panel, "_access_mode", lambda: "full")
    requests = []
    monkeypatch.setattr(panel, "_send", lambda prompt, context, **options: requests.append((prompt, options)))
    path = tmp_path / "заметка.md"
    path.write_text("# Text", encoding="utf-8")
    mime = QtCore.QMimeData()
    mime.setUrls([QtCore.QUrl.fromLocalFile(str(path))])
    viewport = panel.input.viewport()
    actions = QtCore.Qt.DropAction.CopyAction | QtCore.Qt.DropAction.MoveAction
    buttons = QtCore.Qt.MouseButton.LeftButton
    modifiers = QtCore.Qt.KeyboardModifier.NoModifier
    APP.sendEvent(viewport, QtGui.QDragEnterEvent(QtCore.QPoint(5, 5), actions, mime, buttons, modifiers))
    drop = QtGui.QDropEvent(QtCore.QPointF(5, 5), actions, mime, buttons, modifiers)
    drop.setDropAction(QtCore.Qt.DropAction.MoveAction)
    APP.sendEvent(viewport, drop)
    assert drop.dropAction() == QtCore.Qt.DropAction.CopyAction
    assert not panel.input.toPlainText()
    panel.send_message()
    assert path.name in requests[0][0]
    assert requests[0][1]["attachment_paths"] == (path.resolve(),)
    assert not panel._attachments
    panel.deleteLater()
    APP.processEvents()


@pytest.mark.parametrize("anthropic", [False, True])
def test_documents_and_photo_reach_the_provider_payload(tmp_path, monkeypatch, anthropic):
    markdown = tmp_path / "notes.md"
    original = "# Notes\n" + "Строка 🙂\n" * 15_000
    markdown.write_bytes(original.encode("utf-8"))
    word = tmp_path / "brief.docx"
    doc = Document()
    doc.add_paragraph("Text from Word")
    doc.save(word)
    spreadsheet = tmp_path / "table.xlsx"
    book = Workbook()
    book.active.title = "Revenue"
    book.active.append(["January", 42])
    book.create_sheet("Expenses").append(["Rent", 7])
    book.save(spreadsheet)
    pdf = tmp_path / "paper.pdf"
    with pymupdf.open() as source:
        source.new_page().insert_text((30, 30), "Text from PDF")
        source.save(pdf)
    photo = tmp_path / "photo.png"
    image = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 2, 2), 0)
    image.clear_with(255)
    photo.write_bytes(image.tobytes("png"))

    service = AIService(config={"ai_provider": "anthropic" if anthropic else "openai",
                                "ai_model": "claude-sonnet-4-5" if anthropic else "gpt-4.1"})
    monkeypatch.setattr(service, "configuration_problem", lambda: None)
    seen = []

    def stream(_endpoint, payload):
        seen.append(payload["messages"][-1]["content"])
        if anthropic:
            yield {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "OK"}}
        else:
            yield {"choices": [{"delta": {"content": "OK"}}]}

    monkeypatch.setattr(service, "_stream_json", stream)
    assert service.converse("Summarize", attachment_paths=[markdown, word, spreadsheet, pdf, photo]) == "OK"
    blocks = seen[0]
    docs = {item["name"]: item["text"] for item in json.loads(blocks[0]["text"].split("\n", 3)[-1])}
    assert "Полный результат сохранён на ПК" in docs["notes.md"]
    assert len(docs["notes.md"]) < 7_000
    assert "Text from Word" in docs["brief.docx"]
    assert "Revenue" in docs["table.xlsx"] and "January\t42" in docs["table.xlsx"]
    assert "Expenses" in docs["table.xlsx"] and "Rent\t7" in docs["table.xlsx"]
    assert "Text from PDF" in docs["paper.pdf"]
    if anthropic:
        assert blocks[-1]["source"]["media_type"] == "image/jpeg"
        encoded = blocks[-1]["source"]["data"]
    else:
        url = blocks[-1]["image_url"]["url"]
        assert url.startswith("data:image/jpeg;base64,")
        encoded = url.split(",", 1)[1]
    optimized = pymupdf.open(stream=base64.b64decode(encoded), filetype="jpeg")
    assert optimized.page_count == 1
    optimized.close()


def test_pdf_pages_are_sent_as_one_offline_4k_image(tmp_path):
    pdf = tmp_path / "scan.pdf"
    with pymupdf.open() as doc:
        for _ in range(5):
            doc.new_page(width=72, height=72)
        doc.save(pdf)
    content = build_attachment_content("Read", [pdf])
    assert len(content) == 3
    assert "страницы 1, 2, 3 из 5" in content[1]["text"]
    assert "offset=4" in content[1]["text"]
    assert content[2]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    image = QtGui.QImage.fromData(base64.b64decode(content[2]["image_url"]["url"].split(",", 1)[1]))
    assert (image.width(), image.height()) == (3840, 2160)


def test_agent_can_request_next_pdf_group_and_word_pages(tmp_path, monkeypatch):
    from services.agent_tools import LocalToolbox
    from services import document_montage

    pdf = tmp_path / "long.pdf"
    with pymupdf.open() as doc:
        for number in range(5):
            doc.new_page().insert_text((30, 30), f"Page {number + 1}")
        doc.save(pdf)
    box = LocalToolbox(str(tmp_path), access_mode="read_only")
    first = box.view_document_pages("long.pdf")
    assert first["media_type"] == "image/jpeg"
    assert json.loads(first["description"])["next_offset"] == 4
    later = box.view_document_pages("long.pdf", offset=4)
    assert json.loads(later["description"])["pages"] == [4, 5]

    monkeypatch.setattr(document_montage.shutil, "which", lambda _: None)
    word = tmp_path / "local.docx"
    doc = Document()
    doc.add_paragraph("Offline Word page")
    doc.save(word)
    result = box.view_document_pages("local.docx")
    assert json.loads(result["description"])["pages"] == [1]
    assert QtGui.QImage.fromData(base64.b64decode(result["__image__"])).width() == 3840


def test_montage_keeps_page_order_left_to_right(tmp_path):
    from services.document_montage import render_document_pages

    pdf = tmp_path / "colors.pdf"
    with pymupdf.open() as doc:
        for color in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            page = doc.new_page(width=100, height=100)
            page.draw_rect(page.rect, color=color, fill=color)
        doc.save(pdf)
    result = render_document_pages(pdf)
    image = QtGui.QImage.fromData(result["jpeg"])
    centers = [image.pixelColor(x, 1000) for x in (650, 1900, 3170)]
    assert centers[0].red() > 200 and centers[0].green() < 50
    assert centers[1].green() > 200 and centers[1].blue() < 50
    assert centers[2].blue() > 200 and centers[2].red() < 50


def test_word_montage_preserves_embedded_images(tmp_path, monkeypatch):
    from services import document_montage

    monkeypatch.setattr(document_montage.shutil, "which", lambda _: None)
    picture = tmp_path / "red.png"
    source = QtGui.QImage(80, 80, QtGui.QImage.Format.Format_RGB32)
    source.fill(QtGui.QColor("red"))
    assert source.save(str(picture))
    word = tmp_path / "illustrated.docx"
    doc = Document()
    doc.add_paragraph("Illustration")
    doc.add_picture(str(picture))
    doc.save(word)
    result = document_montage.render_document_pages(word)
    image = QtGui.QImage.fromData(result["jpeg"])
    assert any((pixel := image.pixelColor(x, y)).red() > 180 and pixel.green() < 80
               for y in range(100, 1200, 40) for x in range(100, 1900, 40))


def test_large_document_is_locally_retrievable_without_repeating_it_in_prompt(tmp_path):
    path = tmp_path / "method.md"
    original = "Introduction\n" + ("Background\n" * 12_000) + "Critical finding\n"
    path.write_text(original, encoding="utf-8")
    evidence = LocalEvidence()
    content = build_attachment_content("Find the result", [path], evidence=evidence)
    preview = json.loads(content.split("\n", 3)[-1])[0]["text"]
    assert len(preview) < 7_000
    assert original not in content
    assert evidence.read(next(iter(evidence.values))).replace("\r\n", "\n") == original
    assert "Critical finding" in evidence.read(next(iter(evidence.values)), query="Critical finding")


def test_agent_reads_large_attachment_on_demand(tmp_path, monkeypatch):
    import re
    from services.ai_service import ToolCall

    path = tmp_path / "manual.md"
    original = "Start\n" + ("Background\n" * 10_000) + "Required answer\n"
    path.write_text(original, encoding="utf-8")
    service = AIService(config={"ai_provider": "openai", "ai_model": "gpt-4.1"})
    monkeypatch.setattr(service, "configuration_problem", lambda: None)
    seen = []

    def model_round(messages, tools, *_callbacks):
        seen.append(messages)
        names = {tool["function"]["name"] for tool in tools}
        assert "read_local_evidence" in names
        if len(seen) == 1:
            prompt = messages[-1]["content"]
            assert len(prompt) < 8_000
            key = re.search(r"id=([0-9a-f]{64})", prompt).group(1)
            return "", [ToolCall("read", "read_local_evidence", {"id": key, "query": "Required answer"})]
        assert "Required answer" in messages[-1]["content"]
        assert len(messages[1]["content"]) < 8_000
        return "Found it", []

    monkeypatch.setattr(service, "_openai_tool_round", model_round)
    assert service.converse("Find the answer", attachment_paths=[path]) == "Found it"
    assert len(seen) == 2


def test_cursor_turn_keeps_text_and_one_photo(tmp_path):
    from services.chat_attachments import cursor_turn

    image = QtGui.QImage(8, 8, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("red"))
    photo = tmp_path / "shot.jpg"
    assert image.save(str(photo), "JPEG")
    note = tmp_path / "note.txt"
    note.write_text("hello file", encoding="utf-8")
    extra = []
    for index in range(5):
        path = tmp_path / f"more{index}.jpg"
        assert image.save(str(path), "JPEG")
        extra.append(path)
    text, images = cursor_turn("посмотри фото", [photo, note, *extra])
    assert text.startswith("посмотри фото")
    assert "hello file" in text
    assert "more4.jpg" in text
    assert len(images) == 5
    assert images[0]["mimeType"] == "image/jpeg"
    assert images[0]["data"]


def test_cursor_provider_sends_text_and_photo(monkeypatch):
    from services.ai_providers import get_provider
    from services.cursor_api import prompt_body

    spec = get_provider("cursor")
    assert spec.kind == "cursor"
    assert spec.base_url == "https://api.cursor.com"
    assert spec.default_model == "composer-2.5"
    assert "ollama" not in __import__("services.ai_providers", fromlist=["PROVIDERS"]).PROVIDERS
    assert "lmstudio" not in __import__("services.ai_providers", fromlist=["PROVIDERS"]).PROVIDERS

    service = AIService({
        "ai_provider": "cursor",
        "ai_model": "composer-2.5",
        "ai_api_key": "cursor-test-key",
    })
    assert service._headers()["Authorization"].startswith("Basic ")
    assert service.key_format_problem() is None
    rejected = AIService({
        "ai_provider": "cursor", "ai_model": "composer-2.5", "ai_api_key": "xai-not-cursor",
    })
    assert "Grok" in (rejected.key_format_problem() or "")
    grok = AIService({
        "ai_provider": "grok", "ai_model": "grok-4.7", "ai_api_key": "xai-test-key",
    })
    assert grok.base_url == "https://api.x.ai/v1"
    assert grok.model == "grok-4.7"
    assert grok.key_format_problem() is None
    assert grok._headers()["Authorization"] == "Bearer xai-test-key"

    posted = []

    def post(path, payload):
        posted.append((path, payload))
        return {"agent": {"id": "bc-1", "latestRunId": "run-1"}, "run": {"id": "run-1", "agentId": "bc-1"}}

    class _Stream:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def __iter__(self):
            payload = json.dumps({"text": "Вижу красный квадрат."}, ensure_ascii=True)
            yield "event: assistant\n"
            yield f"data: {payload}\n"
            yield "\n"
            yield "event: done\n"
            yield "data: {}\n"
            yield "\n"

    monkeypatch.setattr(service, "_post_json", post)
    monkeypatch.setattr(service, "_open", lambda _req: _Stream())
    answer = service.converse("что на фото", attachment_paths=[])
    assert answer == "Вижу красный квадрат."
    path, body = posted[0]
    assert path == "/v1/agents"
    assert body["model"]["id"] == "composer-2.5"
    assert "что на фото" in body["prompt"]["text"]
    assert "images" not in body["prompt"]
    assert prompt_body("текст", [{"data": "aa", "mimeType": "image/jpeg"}], "composer-2.5")["prompt"]["images"]
