"""Incremental terminal decoding, SGR foregrounds and log line classification."""
import codecs
import re

from core.subprocess_utils import decode_console_output


ANSI_COLORS = {
    30: "#5C6370", 31: "#F14C4C", 32: "#89D185", 33: "#CCA700", 34: "#75BEFF",
    35: "#C586C0", 36: "#29B8DB", 37: "#D4D4D4", 90: "#6E7681", 91: "#FF7B72",
    92: "#56D364", 93: "#E3B341", 94: "#79C0FF", 95: "#D2A8FF", 96: "#56D4DD",
    97: "#FFFFFF",
}

_SGR = re.compile(r"\x1b\[([0-9;:]*)m")
_CONTROL = re.compile(
    r"\x1b\][^\x07\x1b\r\n]*(?:\x07|\x1b\\|(?=[\r\n]))"
    r"|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[()][a-zA-Z0-9]|[\x00-\x07\x0b\x0c\x0e-\x1a\x1c-\x1f\x7f]"
)
_PARTIAL = re.compile(r"\x1b(?:\[[0-?]*[ -/]*|\][^\x07\x1b\r\n]*\x1b?|[()])?\Z")


def strip_ansi(text):
    return _CONTROL.sub("", text) if "\x1b" in text or "\x07" in text else text


class TerminalStream:
    """One decoder per pipe. A readyRead signal need not end on a character boundary."""
    def __init__(self):
        self.decoder = codecs.getincrementaldecoder("utf-8-sig")()
        self.escape = ""
        self.color = None
        self.tail = None

    def decode(self, data, final=False):
        raw = bytes(data)
        pending = self.decoder.getstate()[0]
        try:
            text = self.decoder.decode(raw, final=final)
        except UnicodeDecodeError:
            self.decoder.reset()
            text = decode_console_output(pending + raw)
        text = self.escape + text
        self.escape = ""
        if "\x1b" in text:
            tail = _PARTIAL.search(text)
            if tail:
                if not final and len(tail[0]) <= 8192:
                    self.escape = tail[0]
                text = text[:tail.start()]
        # Keep SGR until painting. Strip cursor movement, titles and OSC link targets.
        if text.isprintable():
            return text
        return _CONTROL.sub(lambda m: m[0] if _SGR.fullmatch(m[0]) else "", text)


def _indexed(index):
    if index < 16:
        return ANSI_COLORS[(30 if index < 8 else 90) + index % 8]
    if index < 232:
        levels = (0, 95, 135, 175, 215, 255)
        n = index - 16
        return "#%02x%02x%02x" % (levels[n // 36], levels[(n // 6) % 6], levels[n % 6])
    return "#%02x%02x%02x" % ((8 + 10 * (index - 232),) * 3)


def split_ansi(text, color=None):
    """Return styled spans and the foreground that carries over to the next line."""
    spans = []
    pos = 0
    for match in _SGR.finditer(text):
        if match.start() > pos:
            piece = text[pos:match.start()]
            spans.append((color, piece) if color else piece)
        params = match[1].replace("::", ":").replace(":", ";")
        codes = iter(int(p) if p and len(p) < 5 else 0 for p in params.split(";"))
        for code in codes:
            if code in (0, 39):
                color = None
            elif code in ANSI_COLORS:
                color = ANSI_COLORS[code]
            elif code in (38, 48, 58):
                mode = next(codes, 0)
                if mode == 5:
                    index = next(codes, -1)
                    if code == 38 and 0 <= index < 256:
                        color = _indexed(index)
                elif mode == 2:
                    rgb = tuple(next(codes, -1) for _ in range(3))
                    if code == 38 and all(0 <= v <= 255 for v in rgb):
                        color = "#%02x%02x%02x" % rgb
        pos = match.end()
    if pos < len(text):
        piece = text[pos:]
        spans.append((color, piece) if color else piece)
    return spans, color


# Prefer an explicit log level to individual words in its message.
_LEVEL = re.compile(
    r"(?:^|[\s|:])(?:\[\s*|<)?"
    r"(ERROR|FATAL|CRITICAL|FAIL(?:ED|URE)?|WARN(?:ING)?|SUCCESS|PASSED|OK|INFO|DEBUG|TRACE|"
    r"ОШИБКА|СБОЙ|ПРЕДУПРЕЖДЕНИЕ|УСПЕХ|ИНФО|ОТЛАДКА)(?=[\]>:|\s]|$)", re.I)
_ZERO = re.compile(
    r"\b(?:no|0|без|нет)\s+(?:errors?|warnings?|fail(?:ed|ures?)?|ошибок|ошибки|предупреждений)\b"
    r"|\b(?:errors?|warnings?|failures?|ошибок|ошибки|предупреждений)\s*[:=]\s*0\b"
    r"|\b(?:ошибок|предупреждений)\s+нет\b", re.I)
_EXIT = re.compile(r"\b(?:exit(?:ed with)? (?:code|status)|код(?:ом)? (?:выхода|возврата)|заверш\w* с кодом)\s*[:=]?\s*(-?\d+)\b", re.I)
_FAILURE = re.compile(
    r"❌|✗|✘|🔴|\b(?:[a-z_]\w*(?:error|exception)|exception|traceback|fatal|critical|failed|failure|fail|"
    r"unsuccessful(?:ly)?|not (?:ok|successful|found|recognized)|cannot|could not|access denied|"
    r"permission denied|no such file|command not found|is not recognized|ошибк(?:а|и|ой|у|е|ами|ах)|сбой|"
    r"не удалось|неуспешно|не найден[аоы]?|не выполнен[аоы]?|отказано в доступе|аварийно|"
    r"исключение|провален[аоы]?|не прош[её]л|неуспех|[1-9]\d* (?:errors?|failures?|ошибок)|"
    r"(?:errors?|failures?|ошибок)\s*[:=]\s*[1-9]\d*)\b(?!\.\w)", re.I)
_WARNING = re.compile(r"⚠|🟡|\b(?:\w*warning|warn|deprecated|предупреждени[еяй]|внимание|прерван[аоы]?)\b", re.I)
_SUCCESS = re.compile(
    r"✅|✔|✓|🟢|\b(?:success(?:ful(?:ly)?)?|succeeded|done|passed|completed|"
    r"успех|успешн(?:о|ый|ая|ые)|готово|выполнен[аоы]?|завершен[аоы]?|завершён|пройден[аоы]?)\b", re.I)
_PATH = re.compile(r"^\s*(?:[A-Za-z]:[\\/]|/[\w./-]+$)")


def line_role(line):
    text = _ZERO.sub("", line).strip()
    # Level tags may follow a timestamp, logger name or build-tool prefix.
    if re.match(r"(?:success|ok|успех)\s*[:=]\s*(?:false|нет|0)\b", text, re.I):
        return "error"
    level = _LEVEL.search(text)
    if level:
        prefix = text[:level.start()].rstrip()
        token = level[1].upper()
        if (not prefix or prefix.endswith(("-", "|", ":", "]")) or level[0].strip().startswith(("[", "<"))
                or prefix[-1:].isdigit() or level[1].isupper()):
            if token in {"DEBUG", "TRACE", "INFO", "ИНФО", "ОТЛАДКА"}:
                return "output"
            if token in {"WARNING", "WARN", "ПРЕДУПРЕЖДЕНИЕ"}:
                return "warning"
            if token not in {"SUCCESS", "PASSED", "OK", "УСПЕХ"}:
                return "error"
            if not prefix or level[0].strip().startswith(("[", "<")):
                return "success"
    exit_code = _EXIT.search(text)
    if exit_code:
        return "success" if not exit_code[1].strip("-0") else "error"
    if _FAILURE.search(text) or re.search(r"\berror\b(?:\s*[:!]|$)", text, re.I):
        return "error"
    if _WARNING.search(text):
        return "warning"
    if _SUCCESS.search(text) or re.search(r"\bok[.!]?$", text, re.I):
        return "success"
    return "path" if _PATH.match(text) else "output"
