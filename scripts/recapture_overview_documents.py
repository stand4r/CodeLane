"""Replace document scenes after correcting the UTF-8 demo text.

Reuses the isolated capture setup, without calling the model again.
"""
import json
import os
import subprocess
import time
from pathlib import Path

import imageio_ffmpeg


def main():
    root = Path(__file__).resolve().parents[1]
    capture = root / "scripts" / "capture_overview_scenes.py"
    source = capture.read_text(encoding="utf-8-sig")
    prefix = source[:source.index("record_log=open")]
    namespace = {"__file__": str(capture), "__name__": "capture_documents"}
    # This capture needs no credential and must not invoke the agent.
    os.environ.pop("KVELYRA_DEMO_DEEPSEEK_KEY", None)
    exec(compile(prefix, str(capture), "exec"), namespace)
    app, window = namespace["app"], namespace["w"]
    qt_test = namespace["QtTest"].QTest
    output = root / "media" / "interactive-overview" / "scenes"
    info = json.loads((output / "capture-info.json").read_text(encoding="utf-8"))
    demo = Path(info["workspace"])
    corrected = (namespace["DEMO"] / "README.md").read_text(encoding="utf-8")
    (demo / "README.md").write_text(corrected, encoding="utf-8")
    from widgets.ProjectManager import ProjectConfig

    window.project_handler.on_project_opened(ProjectConfig("Launchpad", str(demo)))
    qt_test.qWait(1800)
    window.show_project_center()
    qt_test.qWait(400)
    target = root / "assets" / "kvelyra-documents-live.mp4"
    log = open(output / "documents-capture.log", "wb")
    began = time.monotonic()
    recorder = subprocess.Popen([
        imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
        "-f", "gdigrab", "-framerate", "24", "-draw_mouse", "0",
        "-i", f"hwnd=0x{int(window.winId()):x}", "-c:v", "libx264",
        "-preset", "veryfast", "-threads", "2", "-crf", "16",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target),
    ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log,
        creationflags=subprocess.CREATE_NO_WINDOW)
    clips = json.loads((output / "live-clips.json").read_text(encoding="utf-8"))
    qt_test.qWait(2800)
    window.grab().save(str(output / "project.png"))
    center_end = max(0, time.monotonic() - began - .15)
    clips["project"] = {"start": 0, "end": center_end, "video": target.name}
    window.file_manager.open_markdown_file(str(demo / "README.md"))
    qt_test.qWait(250)
    for group in window.editor_groups():
        for index in range(group.count()):
            tab = group.widget(index)
            editor = getattr(tab, "editor", None)
            if editor is not None and str(getattr(tab, "file_path", "")).endswith("README.md"):
                cursor = editor.textCursor()
                cursor.movePosition(namespace["QtGui"].QTextCursor.MoveOperation.Start)
                editor.setTextCursor(cursor)
                editor.horizontalScrollBar().setValue(0)
    qt_test.qWait(250)
    markdown_start = max(0, time.monotonic() - began - .15)
    qt_test.qWait(2800)
    app.processEvents()
    window.grab().save(str(output / "markdown.png"))
    clips["markdown"] = {"start": markdown_start,
                         "end": max(0, time.monotonic() - began - .15), "video": target.name}
    recorder.communicate(input=b"q", timeout=30)
    log.close()
    if recorder.returncode:
        raise RuntimeError("Document capture failed; see documents-capture.log")
    (output / "live-clips.json").write_text(json.dumps(clips, indent=2), encoding="utf-8")
    print("Correct UTF-8 document scenes captured", flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
