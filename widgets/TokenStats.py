"""One-line alternatives for the chat footer, plus the unabridged tooltip."""


def _number(value):
    return "—" if value is None else f"{value:,}".replace(",", "\u202f")


def _short(value):
    if value is None or value < 10_000:
        return _number(value)
    scale, suffix = (1_000, " тыс.") if value < 1_000_000 else (1_000_000, " млн")
    return f"{value / scale:.1f}".replace(".", ",").removesuffix(",0") + suffix


def token_lines(stats, live=None, draft=0):
    stats = stats or {}
    if draft and not live:
        prompt = f"ввод ≈{_short(draft)}"
        text = f"Черновик · ≈{_number(draft)} ток.\nТолько набранный текст, без контекста и вложений."
        options = []
        if stats:
            session = _short(stats["total"]) if stats["measured"] else "—"
            if stats["measured"] and stats["unreported"]:
                session += "+"
            options.append(f"{prompt} · диалог {session}")
            text += "\n\n" + token_lines(stats)[1]
        return options + [prompt], text

    row = live or stats["last"]
    estimated = bool(row.get("estimated") or row.get("estimate"))
    mark = "≈" if estimated else ""
    incoming = row.get("input")
    outgoing = row.get("output")
    if incoming is None:
        incoming = row.get("estimated_input")
    if outgoing is None:
        outgoing = row.get("estimated_output")
    current = row.get("total")
    if current is None:
        current = row.get("estimate")
    known = stats.get("total", 0) if stats.get("measured") else None
    running = (known or 0) + current if live and current is not None else known
    missing = stats.get("unreported", 0)
    suffix = "+" if missing and running is not None else ""
    session = (mark if live else "") + _short(running) + suffix
    request = mark + _short(current)
    cached, uncached = row.get("cached"), row.get("uncached")
    hit = f"{min(100, round(100 * cached / incoming))}%" if cached is not None and incoming else ""
    seconds = (row.get("generation_ms") or 0) / 1000
    rate = ""
    if outgoing and seconds >= .5:
        rate = f"{outgoing / seconds:.1f}".replace(".", ",").removesuffix(",0") + " ток/с"

    if live:
        flow = f"↓ {mark if outgoing else ''}{_short(outgoing)}"
        if incoming is not None:
            flow = f"↑ {mark}{_short(incoming)}  {flow}"
        options = [f"{flow}  ·  {mark}{rate}  ·  диалог {session}"] if rate else []
        options.extend([f"{flow}  ·  диалог {session}", f"{flow}  ·  Σ {session}", flow])
    else:
        main = f"запрос {request} · диалог {session}"
        extra = "кэш " + hit if hit and cached else rate
        options = [f"{main} · {extra}"] if extra else []
        options.extend([f"Токены · {main}", main, f"{request} · Σ {session}"])
    options.append(f"Σ {session}" if running is not None else f"{request} ток.")

    heading = "Сейчас" if live else "Последний запрос"
    detail = [f"{heading} · {mark}{_number(current)} ток.",
              f"вход {mark if incoming else ''}{_number(incoming)} · выход {mark if outgoing else ''}{_number(outgoing)}"]
    if cached is not None:
        cache = f"из кэша {_number(cached)}" + (f" ({hit})" if hit else "")
        if uncached is not None:
            cache += f" · без кэша {_number(uncached)}"
        detail.append(cache)
    if row.get("reasoning"):
        detail.append(f"Из них на рассуждения {mark}{_number(row['reasoning'])}")
    timing = []
    if row.get("calls"):
        timing.append(f"Вызовов модели — {row['calls']}")
    if row.get("elapsed_ms"):
        timing.append(f"{row['elapsed_ms'] / 1000:.1f} с".replace(".", ","))
    if rate:
        timing.append(mark + rate)
    if timing:
        detail.append(" · ".join(timing))
    detail.append(f"Диалог · подтверждено {_number(known)} ток." if known is not None else
                  "Диалог · пока нет подтверждённых данных")
    if missing:
        detail.append(f"Без полного отчёта — {missing}. Эти запросы не включены в итог.")
    if estimated:
        detail.append("≈ приблизительная оценка до получения отчёта модели" if live else
                      "≈ оценка по объёму текста. Модель не передала полный расход.")
    return options, "\n".join(detail)
