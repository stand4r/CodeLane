"""Open addresses in the operating system's default browser.

Windows uses the registered https handler (the browser the user set as
default). This module never imports Qt WebEngine.
"""

from __future__ import annotations

import os
import sys
from urllib.parse import quote_plus


def search_url(query: str) -> str:
    """DuckDuckGo search address for a plain-text query."""
    return "https://duckduckgo.com/?q=" + quote_plus(query.strip())


def open_default_browser(url: str = "") -> str:
    """Open *url* in the default browser. An empty url starts the browser itself."""
    target = (url or "").strip()
    if sys.platform == "win32":
        # ShellExecute follows the user's default browser association.
        os.startfile(target or "http:")
        return target or "http:"
    import webbrowser

    webbrowser.open(target or "about:blank", new=2)
    return target or "about:blank"
