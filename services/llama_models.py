"""Public Hugging Face GGUF catalogs, resumable transfers and llama.cpp builds."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import tempfile
from urllib.parse import quote, unquote, urlsplit
import urllib.request
import zipfile


HF = "https://huggingface.co"
RELEASES = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=5"
SHARD = re.compile(r"(.+)-(\d{5})-of-(\d{5})\.gguf$", re.I)
CHUNK = 1024 * 1024


def data_root():
    folder = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    return (Path(folder) if folder else Path.home() / ".local" / "share") / "Kvelyra" / "llama"


def find_server():
    for name in ("llama-server", "llama"):
        binary = shutil.which(name)
        if binary:
            return binary
    builds = data_root() / "runtime"
    if builds.is_dir():
        installed = list(builds.glob("*/llama-server.exe"))
        if installed:
            return str(max(installed, key=lambda p: p.stat().st_mtime))
    return ""


def _safe_path(path):
    parts = path.split("/")
    if not parts or any(not p or p in (".", "..") or p != p.strip() or p.endswith(".")
                        or re.search(r'[\\:*?"<>|\x00-\x1f]', p) or
                        re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", p)
                        for p in parts):
        raise ValueError("Недопустимое имя файла модели.")
    return path


def repository(value):
    value = value.strip().rstrip("/")
    if "://" in value:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or parsed.netloc.lower() not in ("huggingface.co", "www.huggingface.co", "hf.co"):
            raise ValueError("Нужна ссылка на репозиторий huggingface.co.")
        value = unquote(parsed.path).strip("/")
    parts = value.split("/")
    if len(parts) < 2 or not all(re.fullmatch(r"[\w.-]+", p) for p in parts[:2]):
        raise ValueError("Введите ссылку Hugging Face или имя вида автор/модель.")
    repo = _safe_path("/".join(parts[:2]))
    ref, filename = "main", ""
    if len(parts) > 2:
        if len(parts) < 4 or parts[2] not in ("tree", "resolve", "blob"):
            raise ValueError("Укажите страницу модели или ссылку на файл GGUF.")
        ref = _safe_path(parts[3])
        if parts[2] != "tree":
            filename = _safe_path("/".join(parts[4:]))
    return repo, ref, filename


def _open(url, headers=None):
    request = urllib.request.Request(url, headers={"User-Agent": "Kvelyra", **(headers or {})})
    response = urllib.request.urlopen(request, timeout=30)
    if not response.geturl().startswith("https://"):
        response.close()
        raise ValueError("Источник не поддерживает HTTPS.")
    return response


def _metadata(url):
    with _open(url) as response:
        return json.loads(response.read(16 * CHUNK))


@dataclass(frozen=True)
class Asset:
    filename: str
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Model:
    repo: str
    revision: str
    files: tuple[Asset, ...]

    @property
    def size(self):
        return sum(f.size for f in self.files)

    @property
    def label(self):
        filename = self.files[0].filename
        match = SHARD.fullmatch(filename)
        name = match[1] if match else filename[:-5]
        prefix = re.sub(r"(?i)-gguf$", "", self.repo.split("/")[-1])
        if name.lower().startswith(prefix.lower() + "-"):
            name = name[len(prefix) + 1:]
        return name


def catalog(value):
    repo, ref, target = repository(value)
    suffix = "" if ref == "main" else "/revision/" + quote(ref, safe="")
    info = _metadata(f"{HF}/api/models/{quote(repo)}{suffix}?blobs=true")
    revision = info.get("sha", "")
    if not re.fullmatch("[a-f0-9]{40,64}", revision):
        raise ValueError("Hugging Face не вернул версию репозитория.")
    groups = {}
    for item in info.get("siblings", []):
        name = str(item.get("rfilename") or "")
        if not name.lower().endswith(".gguf") or "mmproj" in name.lower() or "imatrix" in name.lower():
            continue
        if re.search(r"(?:^|[/_.-])(?:patch|lora|adapter)(?:[/_.-]|$)", name, re.I):
            continue
        _safe_path(name)
        size = int(item.get("size") or 0)
        sha = (item.get("lfs") or {}).get("sha256", "")
        if size < 24 or not re.fullmatch("[a-fA-F0-9]{64}", sha):
            continue
        split = SHARD.fullmatch(name)
        prefix, number, count = (split[1], int(split[2]), int(split[3])) if split else (name, 1, 1)
        url = f"{HF}/{quote(repo)}/resolve/{revision}/{quote(name)}"
        groups.setdefault((prefix, count), {})[number] = Asset(name, url, size, sha.lower())
    result = []
    for (_, count), parts in groups.items():
        if len(parts) != count or set(parts) != set(range(1, count + 1)):
            continue
        if target and not any(f.filename == target for f in parts.values()):
            continue
        result.append(Model(repo, revision, tuple(parts[i] for i in sorted(parts))))
    if not result:
        raise ValueError("Не найден полный комплект GGUF с размером и SHA-256. Можно выбрать файл с диска.")
    return sorted(result, key=lambda m: m.size)


def local_files(path):
    path = Path(path)
    if path.suffix.lower() != ".gguf" or "mmproj" in path.name.lower():
        raise ValueError("Выберите основной файл модели .gguf.")
    split = SHARD.fullmatch(path.name)
    files = [path]
    if split:
        files = [path.with_name(f"{split[1]}-{n:05d}-of-{split[3]}.gguf")
                 for n in range(1, int(split[3]) + 1)]
    if not files:
        raise ValueError("Некорректное количество частей модели.")
    for file in files:
        if not file.is_file():
            raise ValueError(f"Нет файла {file.name}. Проверьте путь и все части модели.")
        with file.open("rb") as stream:
            if file.stat().st_size < 24 or stream.read(4) != b"GGUF":
                raise ValueError(f"Файл {file.name} не является моделью GGUF.")
    return files


def _check(cancel):
    if cancel.is_set():
        raise InterruptedError("Загрузка остановлена. Повторите её, чтобы продолжить.")


def _transfer(asset, target, cancel, report):
    """Check old bytes, resume at a validated offset and publish only verified files."""
    _check(cancel)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    source = target if target.exists() else partial
    if source.is_symlink() or partial.is_symlink():
        raise ValueError("Выберите обычную папку для загрузки.")
    digest = hashlib.sha256()
    offset = 0
    if source.exists():
        with source.open("rb") as stream:
            while block := stream.read(CHUNK):
                _check(cancel)
                digest.update(block)
                offset += len(block)
                report(offset)
    if source == target:
        if offset == asset.size and digest.hexdigest() == asset.sha256:
            return
        raise ValueError("Уже есть другой файл с таким именем. Выберите другую папку.")
    if offset < asset.size:
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        with _open(asset.url, headers) as response:
            if response.status == 206:
                if not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                    raise ValueError("Сервер вернул неверное смещение файла.")
            elif response.status == 200:
                offset, digest = 0, hashlib.sha256()
            else:
                raise ValueError("Источник не вернул файл.")
            with partial.open("ab" if offset else "wb") as stream:
                while block := response.read(CHUNK):
                    _check(cancel)
                    offset += len(block)
                    if offset > asset.size:
                        raise ValueError("Размер загрузки превышает указанный в каталоге.")
                    stream.write(block)
                    digest.update(block)
                    report(offset)
    _check(cancel)
    if offset < asset.size:
        raise ValueError("Соединение прервалось. Нажмите «Скачать» для продолжения.")
    if offset != asset.size or digest.hexdigest() != asset.sha256:
        partial.unlink(missing_ok=True)
        raise ValueError("SHA-256 не совпадает. Повторите загрузку.")
    partial.replace(target)


def download(model, folder, cancel, progress):
    root = Path(folder).expanduser().resolve()
    base = root / model.repo.replace("/", "--") / model.revision[:12]
    paths = [base / _safe_path(f.filename) for f in model.files]
    if not all(p.resolve().is_relative_to(root) for p in paths):
        raise ValueError("Выберите другую папку для сохранения.")
    base.mkdir(parents=True, exist_ok=True)
    missing = model.size
    for path, asset in zip(paths, model.files):
        part = path.with_name(path.name + ".part")
        if path.exists():
            missing -= asset.size
        elif part.is_file():
            missing -= min(asset.size, part.stat().st_size)
    if shutil.disk_usage(base).free < missing:
        raise ValueError(f"Недостаточно места. Требуется ещё {missing / 10**9:.2f} ГБ.")
    done = 0
    for path, asset in zip(paths, model.files):
        _transfer(asset, path, cancel, lambda n: progress(done + n, model.size))
        done += asset.size
    return local_files(paths[0])[0]


def install_runtime(backend, cancel, progress):
    """Install only the server and supporting DLLs from a checksummed upstream build."""
    if os.name != "nt" or backend not in ("cpu", "vulkan"):
        raise ValueError("Выберите установленный llama-server.")
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    for release in _metadata(RELEASES):
        tag = release.get("tag_name", "")
        if not re.fullmatch(r"b\d+", tag):
            continue
        expected = f"llama-{tag}-bin-win-{backend}-{arch}.zip"
        for item in release.get("assets", []):
            if item["name"] != expected:
                continue
            sha = (item.get("digest") or "").removeprefix("sha256:")
            if not re.fullmatch("[a-f0-9]{64}", sha):
                continue
            url = f"https://github.com/ggml-org/llama.cpp/releases/download/{tag}/{expected}"
            archive = Asset(expected, url, int(item["size"]), sha)
            root = data_root() / "runtime"
            dest = root / expected[:-4]
            binary = dest / "llama-server.exe"
            if binary.is_file():
                return binary
            package = root / expected
            _transfer(archive, package, cancel, lambda n: progress(n, archive.size))
            with tempfile.TemporaryDirectory(dir=root) as folder, zipfile.ZipFile(package) as z:
                extracted = Path(folder) / "bin"
                extracted.mkdir()
                for entry in z.infolist():
                    _check(cancel)
                    name = Path(entry.filename).name
                    if name.lower() != "llama-server.exe" and not name.lower().endswith(".dll"):
                        continue
                    with z.open(entry) as source, (extracted / _safe_path(name)).open("xb") as dst:
                        shutil.copyfileobj(source, dst, CHUNK)
                if not (extracted / binary.name).exists():
                    raise ValueError("В сборке нет llama-server.exe. Выберите движок вручную.")
                extracted.rename(dest)
            package.unlink(missing_ok=True)
            return binary
    raise ValueError("Не найдена подходящая сборка llama.cpp. Выберите движок вручную.")
