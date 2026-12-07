"""Record the live Kvelyra window while walking through the open project."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np
from PIL import ImageGrab
from imageio.v2 import get_writer

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "kvelyra-interface.mp4"
FPS = 12
SECONDS = 36

user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    user32.SetProcessDPIAware()

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
VK_PRIOR = 0x21
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT)]

    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def send_vk(vk, down):
    extra = ctypes.pointer(ctypes.c_ulong(0))
    flags = 0 if down else KEYEVENTF_KEYUP
    inp = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, 0, flags, 0, extra))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def hotkey(*vks):
    for vk in vks:
        send_vk(vk, True)
    for vk in reversed(vks):
        send_vk(vk, False)
    time.sleep(0.15)


def type_text(text):
    extra = ctypes.pointer(ctypes.c_ulong(0))
    for char in text:
        scan = ord(char)
        down = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0, scan, KEYEVENTF_UNICODE, 0, extra))
        up = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0, scan, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, extra))
        user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(INPUT))
        user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))
        time.sleep(0.02)


def find_hwnd(pid):
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid:
            return True
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        area = (rect.right - rect.left) * (rect.bottom - rect.top)
        if area > 400 * 300:
            found.append((area, hwnd, rect))
        return True

    user32.EnumWindows(visit, 0)
    if not found:
        return None, None
    found.sort(reverse=True)
    return found[0][1], found[0][2]


def focus(hwnd):
    user32.ShowWindow(hwnd, 3)
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    target = user32.GetWindowThreadProcessId(hwnd, None)
    current = ctypes.windll.kernel32.GetCurrentThreadId()
    user32.AttachThreadInput(current, fg_thread, True)
    user32.AttachThreadInput(current, target, True)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    user32.AttachThreadInput(current, target, False)
    user32.AttachThreadInput(current, fg_thread, False)


def click(x, y):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    time.sleep(0.2)


def activity_click(rect, index):
    x = rect.left + 26
    y = rect.top + 40 + 6 + 19 + 41 + index * 41
    click(x, y)


def bottom_click(rect, from_bottom):
    x = rect.left + 26
    y = rect.bottom - 6 - 19 - from_bottom * 41
    click(x, y)


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    env = dict(**os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    env.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "main.py"), str(ROOT)],
        cwd=str(ROOT),
        env=env,
    )
    hwnd = None
    rect = None
    deadline = time.time() + 40
    while time.time() < deadline:
        hwnd, rect = find_hwnd(proc.pid)
        if hwnd:
            break
        time.sleep(0.4)
    if hwnd is None:
        proc.kill()
        raise SystemExit("Окно Kvelyra не появилось")
    focus(hwnd)
    time.sleep(2.5)

    actions = {
        3.5: lambda: activity_click(rect, 1),
        7.0: lambda: activity_click(rect, 2),
        10.5: lambda: activity_click(rect, 3),
        14.0: lambda: activity_click(rect, 4),
        17.5: lambda: hotkey(VK_CONTROL, 0x50),
        18.2: lambda: type_text("ProjectCenter.py"),
        19.4: lambda: hotkey(VK_RETURN),
        23.0: lambda: hotkey(VK_CONTROL, 0xC0),
        26.5: lambda: hotkey(VK_CONTROL, VK_SHIFT, 0x49),
        30.5: lambda: bottom_click(rect, 2),
        33.5: lambda: activity_click(rect, 0),
    }
    fired = set()
    frames = []
    started = time.time()
    next_frame = started
    while time.time() - started < SECONDS:
        now = time.time() - started
        for mark, action in actions.items():
            if mark <= now and mark not in fired:
                fired.add(mark)
                focus(hwnd)
                action()
        if time.time() >= next_frame:
            focus(hwnd)
            _hwnd, rect = find_hwnd(proc.pid)
            if rect is not None:
                box = (rect.left, rect.top, rect.right, rect.bottom)
                shot = ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")
                frames.append(np.asarray(shot))
            next_frame += 1 / FPS
        time.sleep(0.01)

    if len(frames) < FPS:
        proc.terminate()
        raise SystemExit("Слишком мало кадров")
    height, width = frames[0].shape[:2]
    even = [(frame[: height - height % 2, : width - width % 2]) for frame in frames]
    with get_writer(
        str(OUT),
        fps=FPS,
        codec="libx264",
        quality=8,
        pixelformat="yuv420p",
        macro_block_size=1,
    ) as writer:
        for frame in even:
            writer.append_data(frame)
    print(OUT)
    print("frames", len(even), "pid", proc.pid)


if __name__ == "__main__":
    main()
