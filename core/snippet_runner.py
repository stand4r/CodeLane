"""Build a shell-safe command for running an exact Python selection."""

from __future__ import annotations

import base64


def python_selection_command(source: str, interpreter: str) -> str:
    if not source.strip():
        raise ValueError("Empty selection")
    encoded = base64.b64encode(source.encode("utf-8")).decode("ascii")
    # Only the interpreter path is quoted. The code is transmitted as base64,
    # so shell metacharacters and newlines never enter the command grammar.
    executable = '"' + str(interpreter).replace('"', '') + '"'
    expression = (
        "import base64;exec(compile(base64.b64decode('"
        + encoded + "'),'<selection>','exec'))"
    )
    return f'{executable} -c "{expression}"'
