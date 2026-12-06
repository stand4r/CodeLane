"""Render a silent, caption-first Kvelyra promo from real UI captures.

Usage: python tools/render_promo.py [--preview]
The video is intentionally understandable with the sound off.
"""
from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "media"
CAPTURES = MEDIA / "overview_frames_windows"
OUTPUT = MEDIA / "Kvelyra-promo.mp4"
POSTER = MEDIA / "Kvelyra-promo-preview.png"
SIZE = (1280, 720)
FPS = 20
BG = (11, 17, 26)
PANEL = (22, 31, 44)
WHITE = (244, 249, 255)
MUTED = (167, 187, 209)
BLUE = (91, 174, 255)
CYAN = (101, 225, 219)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    folder = Path("C:/Windows/Fonts")
    candidates = ["segoeuib.ttf", "arialbd.ttf"] if bold else ["segoeui.ttf", "arial.ttf"]
    for candidate in candidates:
        path = folder / candidate
        if path.exists():
            return ImageFont.truetype(str(path), size)
    raise FileNotFoundError("A Windows UI font is required to render the Russian captions")


F = {
    "brand": font(64, True),
    "hero": font(61, True),
    "title": font(47, True),
    "body": font(23),
    "bullet": font(24),
    "small": font(17, True),
    "feature": font(29, True),
    "feature_body": font(19),
}

SCENES = [
    {"kind": "hero", "seconds": 3.2},
    {"kind": "screen", "seconds": 4.5, "shot": "welcome", "eyebrow": "01 / ПЕРВЫЙ ШАГ",
     "title": ["Начать", "просто"], "body": ["Откройте папку проекта", "или создайте новый файл.", "Всё нужное уже рядом."]},
    {"kind": "screen", "seconds": 5.0, "shot": "editor", "eyebrow": "02 / КОД",
     "title": ["Пишите", "с комфортом"], "body": ["Подсветка языков, поиск", "и подсказки помогают", "сосредоточиться на идее."]},
    {"kind": "screen", "seconds": 4.5, "shot": "terminal", "eyebrow": "03 / РЕЗУЛЬТАТ",
     "title": ["Запускайте", "сразу"], "body": ["F5 — запуск кода.", "Терминал и тесты", "открываются в том же окне."]},
    {"kind": "screen", "seconds": 4.5, "shot": "agent", "eyebrow": "04 / ИИ-ПОМОЩНИК",
     "title": ["Помощь", "по задаче"], "body": ["Задайте вопрос о коде.", "Агент работает с файлами", "и командами проекта."]},
    {"kind": "screen", "seconds": 4.5, "shot": "markdown", "eyebrow": "05 / ДОКУМЕНТЫ",
     "title": ["Смотрите", "готовый вид"], "body": ["Markdown рядом с текстом.", "Просмотр PDF, таблиц", "и других файлов в IDE."]},
    {"kind": "features", "seconds": 6.0},
    {"kind": "screen", "seconds": 4.5, "shot": "settings", "eyebrow": "07 / ВАШЕ ПРОСТРАНСТВО",
     "title": ["Настройте", "под себя"], "body": ["Тема, шрифт и масштаб.", "Разделение редактора", "и расширения под задачи."]},
    {"kind": "outro", "seconds": 4.0},
]


def ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def background() -> Image.Image:
    im = Image.new("RGB", SIZE, BG)
    d = ImageDraw.Draw(im)
    for y in range(SIZE[1]):
        t = y / SIZE[1]
        d.line((0, y, SIZE[0], y), fill=(11 + int(5*t), 17 + int(8*t), 26 + int(12*t)))
    d.ellipse((775, -350, 1510, 385), outline=(30, 65, 87), width=2)
    d.ellipse((840, -285, 1445, 320), outline=(26, 53, 78), width=2)
    d.ellipse((-380, 530, 330, 1240), outline=(22, 49, 72), width=2)
    return im


BASE = background()


def brand(d: ImageDraw.ImageDraw, x: int = 72, y: int = 42) -> None:
    d.text((x, y-3), "//", font=font(29, True), fill=BLUE)
    d.text((x+44, y), "Kvelyra", font=font(24, True), fill=WHITE)


def footer(d: ImageDraw.ImageDraw, number: int, progress: float) -> None:
    d.rounded_rectangle((72, 674, 1208, 677), radius=2, fill=(49, 65, 82))
    d.rounded_rectangle((72, 674, 72 + round(1136*progress), 677), radius=2, fill=BLUE)
    d.text((1138, 42), f"{number:02d} / {len(SCENES):02d}", font=F["small"], fill=MUTED)


def text_layer(im: Image.Image, alpha: int, draw_function) -> None:
    layer = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    draw_function(ImageDraw.Draw(layer))
    layer.putalpha(layer.getchannel("A").point(lambda x: x * alpha // 255))
    im.paste(layer, (0, 0), layer)


def hero(t: float, outro: bool = False) -> Image.Image:
    im = BASE.copy().convert("RGBA")
    d = ImageDraw.Draw(im)
    slide = round((1-ease(min(1, t*3))) * 32)
    d.rounded_rectangle((736, 164, 1158, 550), radius=30,
                        fill=PANEL, outline=(49, 77, 102), width=2)
    d.rounded_rectangle((762, 197, 1132, 494), radius=18,
                        fill=(16, 23, 33), outline=(43, 61, 80), width=2)
    d.ellipse((797, 221, 807, 231), fill=(250, 116, 117))
    d.ellipse((817, 221, 827, 231), fill=(255, 201, 111))
    d.ellipse((837, 221, 847, 231), fill=(108, 214, 159))
    for index, (width, color) in enumerate([(245, BLUE), (177, CYAN), (288, (115, 137, 171)),
                                             (228, BLUE), (144, CYAN)]):
        yy = 285 + index*38
        d.rounded_rectangle((811, yy, 811+round(width*ease(min(1, t*2.5-index*.13))), yy+10),
                            radius=5, fill=color)
    d.rounded_rectangle((804, 516, 1097, 574), radius=16, fill=(30, 65, 87))
    d.text((824, 528), "Код → результат", font=font(22, True), fill=WHITE)

    def copy(draw: ImageDraw.ImageDraw) -> None:
        brand(draw)
        draw.rounded_rectangle((72, 170+slide, 238, 204+slide), radius=16, fill=(34, 69, 92))
        draw.text((91, 177+slide), "IDE ДЛЯ ИДЕЙ", font=F["small"], fill=CYAN)
        lines = ["Код. Проект.", "Результат."] if outro else ["Разработка", "в одном окне"]
        for i, line in enumerate(lines):
            draw.text((70, 231+i*76+slide), line, font=F["hero"], fill=WHITE)
        detail = ["Kvelyra собирает инструменты", "в удобное рабочее пространство."] if outro else [
            "Понятный старт. Красивый интерфейс.", "Все основные инструменты под рукой."]
        for i, line in enumerate(detail):
            draw.text((74, 430+i*38+slide), line, font=F["body"], fill=MUTED)
        draw.rounded_rectangle((73, 563+slide, 375, 619+slide), radius=15, fill=BLUE)
        draw.text((99, 575+slide), "Откройте Kvelyra  →", font=font(21, True), fill=(10, 23, 38))
    text_layer(im, round(255*ease(min(1, t*3))), copy)
    return im.convert("RGB")


def screen(scene: dict, t: float, captures: dict[str, Image.Image]) -> Image.Image:
    im = BASE.copy().convert("RGBA")
    arrival = ease(min(1, t*3))
    y = 131 + round((1-arrival)*34)
    shot = captures[scene["shot"]]
    im.paste(shot, (497, y), shot if shot.mode == "RGBA" else None)

    def copy(draw: ImageDraw.ImageDraw) -> None:
        brand(draw)
        draw.text((74, 164), scene["eyebrow"], font=F["small"], fill=CYAN)
        for i, line in enumerate(scene["title"]):
            draw.text((70, 215+i*63), line, font=F["title"], fill=WHITE)
        draw.rounded_rectangle((73, 365, 140, 370), radius=2, fill=BLUE)
        for i, line in enumerate(scene["body"]):
            draw.text((74, 407+i*38), line, font=F["body"], fill=MUTED)
    text_layer(im, round(255*arrival), copy)
    return im.convert("RGB")


FEATURES = [
    ("Поиск", "Файлы и команды", "за пару нажатий", "01"),
    ("Git", "Изменения, ветки", "и коммиты рядом", "02"),
    ("Задачи", "План работы", "внутри проекта", "03"),
    ("Анализ", "Карта проекта", "и качество кода", "04"),
]


def features(t: float) -> Image.Image:
    im = BASE.copy().convert("RGBA")
    d = ImageDraw.Draw(im)
    brand(d)
    d.text((73, 128), "06 / ОРИЕНТАЦИЯ В ПРОЕКТЕ", font=F["small"], fill=CYAN)
    d.text((69, 174), "Держите всё под контролем", font=F["title"], fill=WHITE)
    d.text((73, 245), "От идеи до готовой версии — без лишних окон.", font=F["body"], fill=MUTED)
    positions = [(72, 323), (655, 323), (72, 482), (655, 482)]
    for index, ((title, line1, line2, symbol), (x, y)) in enumerate(zip(FEATURES, positions)):
        reveal = ease(min(1, max(0, t*2.5-index*.14)))
        if reveal <= 0:
            continue
        yy = y + round((1-reveal)*22)
        d.rounded_rectangle((x, yy, x+552, yy+136), radius=19, fill=PANEL,
                            outline=(46, 71, 94), width=2)
        d.rounded_rectangle((x+22, yy+24, x+87, yy+89), radius=16, fill=(34, 69, 92))
        d.text((x+38, yy+43), symbol, font=font(19, True), fill=CYAN)
        d.text((x+112, yy+24), title, font=F["feature"], fill=WHITE)
        d.text((x+113, yy+66), line1, font=F["feature_body"], fill=MUTED)
        d.text((x+113, yy+91), line2, font=F["feature_body"], fill=MUTED)
    return im.convert("RGB")


def render(index: int, t: float, captures: dict[str, Image.Image], total_progress: float) -> Image.Image:
    scene = SCENES[index]
    kind = scene["kind"]
    if kind == "hero":
        im = hero(t)
    elif kind == "outro":
        im = hero(t, True)
    elif kind == "features":
        im = features(t)
    else:
        im = screen(scene, t, captures)
    footer(ImageDraw.Draw(im), index+1, total_progress)
    return im


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="make only a contact sheet of scene midpoints")
    args = parser.parse_args()
    captures = {}
    for scene in SCENES:
        if scene["kind"] == "screen":
            name = scene["shot"]
            if name not in captures:
                path = CAPTURES / f"{name}.png"
                captures[name] = Image.open(path).convert("RGB").resize((710, 399), Image.Resampling.LANCZOS)

    frames_per_scene = [round(scene["seconds"] * FPS) for scene in SCENES]
    total = sum(frames_per_scene)
    if args.preview:
        sheet = Image.new("RGB", (960, 540), BG)
        for index in range(len(SCENES)):
            frame = render(index, .5, captures, (sum(frames_per_scene[:index]) + frames_per_scene[index]/2)/total)
            frame = frame.resize((320, 180), Image.Resampling.LANCZOS)
            sheet.paste(frame, ((index%3)*320, (index//3)*180))
        sheet.save(MEDIA / "Kvelyra-promo-storyboard.png")
        print("Saved storyboard")
        return

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    command = [ffmpeg, "-y", "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", "1280x720",
               "-framerate", str(FPS), "-i", "-", "-an", "-c:v", "libx264", "-preset", "medium",
               "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(OUTPUT)]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    absolute = 0
    previous = None
    try:
        for index, count in enumerate(frames_per_scene):
            for frame_index in range(count):
                t = frame_index / max(1, count-1)
                frame = render(index, t, captures, (absolute+frame_index+1)/total)
                if previous is not None and frame_index < 8:
                    frame = Image.blend(previous, frame, (frame_index+1)/9)
                if index == 2 and frame_index == count//2:
                    frame.save(POSTER)
                try:
                    process.stdin.write(frame.tobytes())
                except BrokenPipeError as exc:
                    error = process.stderr.read().decode("utf-8", errors="replace")
                    raise RuntimeError(f"ffmpeg stopped while rendering: {error[-3000:]}") from exc
                if frame_index == count-1:
                    previous = frame
            absolute += count
            print(f"Rendered {index+1}/{len(SCENES)}: {SCENES[index]['kind']}", flush=True)
    finally:
        process.stdin.close()
    error = process.stderr.read().decode("utf-8", errors="replace")
    if process.wait() != 0:
        raise RuntimeError(error[-3000:])
    print(f"Saved {OUTPUT} ({OUTPUT.stat().st_size/1024/1024:.1f} MiB)")


if __name__ == "__main__":
    main()
