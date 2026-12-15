"""File and directory icons shared by the project tree and editor tabs."""
from functools import lru_cache
from pathlib import Path

from PyQt6.QtGui import QIcon

from core.language_services import LanguageProviderFactory


_ROOT = Path(__file__).resolve().parents[1] / "src" / "icons"
# Keys are registry IDs. Use the registry for all extensions and special names.
_LANGUAGES = {
    "py": "python", "js": "javascript", "ts": "typescript", "jsx": "jsx", "tsx": "tsx",
    "c": "c", "cpp": "cpp", "cs": "csharp", "java": "java", "kt": "kotlin", "go": "go",
    "php": "php", "rb": "ruby", "rs": "rust", "scala": "scala", "swift": "swift",
    "dart": "dart", "html": "html", "css": "css", "sql": "sql", "json": "json",
    "xml": "xml", "yaml": "yaml", "md": "markdown", "dockerfile": "dockerfile",
    "sh": "shell", "ex": "elixir", "erl": "erlang", "hs": "haskell", "jl": "julia",
    "zig": "zig", "v": "verilog", "sol": "solidity", "asm": "assembly", "m": "objective-c",
    "mm": "objective-cpp", "fs": "fsharp", "r": "r", "lua": "lua", "pl": "perl",
    "ml": "ocaml", "nim": "nim", "clj": "clojure", "txt": "text",
}
_OTHER = {
    "pyw": "python", "pyi": "python", "mts": "typescript", "cts": "typescript",
    "scss": "css", "sass": "css", "less": "css", "jsonc": "json", "ps1": "shell",
    "log": "text", "txt": "text", "xaml": "xml", "csproj": "xml", "fsproj": "xml",
    **dict.fromkeys("svg png jpg jpeg bmp gif webp ico avif tif tiff".split(), "image"),
    **dict.fromkeys("mp4 m4v mkv mov webm avi wmv mpeg mpg ogv m2ts".split(), "video"),
    **dict.fromkeys("xlsx xlsm csv tab tsv".split(), "sheet"),
    "docx": "word-page", "odt": "word-page", "pdf": "pdf",
}
_FOLDERS = {
    "source": "src source sources lib libs app core api components widgets",
    "tests": "test tests __tests__ specs spec",
    "assets": "assets images img media icons fonts resources design static public",
    "docs": "doc docs documentation wiki",
    "config": "config configs settings .config .vscode .idea .kvelyra",
    "git": ".git .github .gitlab",
    "cache": "build dist out target bin obj __pycache__ .cache .pytest_cache .venv venv node_modules",
}
_FOLDER_NAMES = {word: f"folder-{role}" for role, words in _FOLDERS.items() for word in words.split()}


@lru_cache(maxsize=96)
def _icon(name):
    icon = QIcon(str(_ROOT / f"{name}.svg"))
    if name.startswith("folder"):
        icon.addFile(str(_ROOT / f"{name}-open.svg"), mode=QIcon.Mode.Normal, state=QIcon.State.On)
    return icon


def folder_icon(name):
    return QIcon(_icon(_FOLDER_NAMES.get(name.casefold(), "folder")))


def file_icon(path=None, language=None):
    """Resolve from the filename alone, including virtual and unsaved buffers."""
    name = Path(path).name.lower() if path else ""
    if name in {".gitignore", ".gitattributes", ".gitmodules", ".gitconfig"}:
        return QIcon(_icon("git"))
    key = LanguageProviderFactory.language_for_path(name) if name else None
    if not name and language:
        config = LanguageProviderFactory.get_language_config(language)
        if config and config.extensions:
            key = LanguageProviderFactory.language_for_path("buffer." + config.extensions[0])
    kind = _LANGUAGES.get(key) or _OTHER.get(name.rpartition(".")[2], "file")
    return QIcon(_icon(kind))
