"""Render a captioned Kvelyra overview from captured application screens."""
from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FRAMES = ROOT / "media" / "overview_frames_windows"
OUTPUT = ROOT / "media" / "Kvelyra-overview.mp4"
W, H, FPS = 1280, 720, 16
BLUE = (91, 174, 255)
WHITE = (244, 247, 252)
MUTED = (190, 202, 216)


def font(size: int, bold=False):
    filename = "segoeuib.ttf" if bold else "segoeui.ttf"
    path = Path("C:/Windows/Fonts") / filename
    if not path.exists():
        path = Path("C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf")
    return ImageFont.truetype(str(path), size)


TITLE = font(45, True)
SUBTITLE = font(23)
SMALL = font(18, True)
BRAND = font(90, True)
CARD_TITLE = font(49, True)
CARD_SUB = font(28)


SCENES = [
    ("intro", 2.5, None, None),
    ("welcome", 3.2, "Рабочее пространство", "Редактор, терминал и инструменты проекта"),
    ("editor", 4.0, "Пишите код", "Подсветка, поиск и запуск прямо в IDE"),
    ("terminal", 3.8, "Запускайте команды", "Встроенный терминал всегда под рукой"),
    ("markdown", 4.2, "Markdown рядом с кодом", "Предпросмотр обновляется в той же вкладке"),
    ("settings", 3.7, "Настройте интерфейс", "Тема, шрифты и скорость анимаций"),
    ("agent", 3.7, "Агент в рабочем окне", "Файлы и команды доступны из чата"),
    ("outro", 2.8, None, None),
]


def card(outro=False):
    im = Image.new("RGB", (W, H), (15, 20, 27))
    draw = ImageDraw.Draw(im)
    for y in range(H):
        fraction = y / H
        draw.line((0, y, W, y), fill=(15 + round(7 * fraction), 20 + round(9 * fraction), 27 + round(13 * fraction)))
    draw.rounded_rectangle((90, 110, 1190, 610), radius=28, fill=(23, 30, 39), outline=(46, 61, 76), width=2)
    draw.text((142, 165), "//", font=BRAND, fill=BLUE)
    draw.text((255, 181), "Kvelyra", font=font(65, True), fill=WHITE)
    draw.rounded_rectangle((143, 302, 209, 309), radius=3, fill=BLUE)
    headline = "Код. Проект. Результат." if outro else "Короткий обзор"
    detail = "Kvelyra" if outro else "Все основные инструменты в одном окне"
    draw.text((143, 345), headline, font=CARD_TITLE, fill=WHITE)
    draw.text((145, 423), detail, font=CARD_SUB, fill=MUTED)
    draw.text((145, 550), "CODELANE  •  IDE ДЛЯ WINDOWS И LINUX", font=SMALL, fill=(116, 153, 183))
    return im


def screenshot_frame(source: Image.Image, title: str, subtitle: str, progress: float):
    # A gentle zoom gives still screenshots motion without changing the UI.
    zoom = 1.012 + 0.025 * progress
    width, height = round(W * zoom), round(H * zoom)
    enlarged = source.resize((width, height), Image.Resampling.BICUBIC)
    x = round((width - W) * (0.32 + 0.20 * progress))
    y = round((height - H) * 0.45)
    im = enlarged.crop((x, y, x + W, y + H)).convert("RGBA")

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rectangle((0, 547, W, H), fill=(10, 15, 21, 222))
    draw.rounded_rectangle((60, 574, 67, 672), radius=3, fill=BLUE)
    draw.text((88, 568), "CODELANE  /  ОБЗОР", font=SMALL, fill=BLUE)
    draw.text((88, 597), title, font=TITLE, fill=WHITE)
    draw.text((90, 657), subtitle, font=SUBTITLE, fill=MUTED)
    return Image.alpha_composite(im, overlay).convert("RGB")


def render_scene(name, title, subtitle, progress, sources):
    if name == "intro":
        return card()
    if name == "outro":
        return card(True)
    return screenshot_frame(sources[name], title, subtitle, progress)


def main():
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    sources = {}
    for name, *_ in SCENES:
        if name not in {"intro", "outro"}:
            sources[name] = Image.open(FRAMES / f"{name}.png").convert("RGB").resize((W, H), Image.Resampling.LANCZOS)

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    command = [ffmpeg, "-y", "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{W}x{H}",
               "-framerate", str(FPS), "-i", "-", "-an", "-c:v", "libx264", "-preset", "medium",
               "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(OUTPUT)]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        previous = None
        for scene_index, (name, seconds, title, subtitle) in enumerate(SCENES):
            count = round(seconds * FPS)
            for frame_index in range(count):
                progress = frame_index / max(1, count - 1)
                frame = render_scene(name, title, subtitle, progress, sources)
                # Blend the first frames of each scene into the preceding scene.
                if previous is not None and frame_index < 8:
                    frame = Image.blend(previous, frame, (frame_index + 1) / 9)
                process.stdin.write(frame.tobytes())
                if frame_index == count - 1:
                    previous = frame
            print(f"rendered {name}", flush=True)
    finally:
        process.stdin.close()
    error = process.stderr.read().decode("utf-8", errors="replace")
    if process.wait() != 0:
        raise RuntimeError(error[-3000:])
    print(f"saved {OUTPUT} ({OUTPUT.stat().st_size / 1024 / 1024:.1f} MB)")


if __name__ == "__main__":
    main()
