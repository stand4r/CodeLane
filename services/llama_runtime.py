"""Own one loopback-only llama.cpp server, started lazily on a request worker."""
from __future__ import annotations

import atexit
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request

from core.subprocess_utils import popen_hidden
from services.llama_models import local_files


def validate(config):
    binary = Path(config.get("server") or "")
    if (not binary.is_absolute() or binary.name.lower() not in
            ("llama-server", "llama-server.exe", "llama", "llama.exe") or not binary.is_file()):
        raise ValueError("Укажите установленный llama-server в настройках локальной модели.")
    path = Path(config.get("file") or "")
    if not path.is_absolute() or not path.is_file():
        raise ValueError("Файл GGUF не найден. Проверьте путь в настройках локальной модели.")
    return binary, path


class LlamaRuntime:
    def __init__(self):
        self._start_lock = threading.Lock()
        self._lock = threading.RLock()
        self._process = self._log = self._key = None
        self._address = ""
        self._ready = False
        self._closed = False
        self._http = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def running(self, config):
        with self._lock:
            return bool(self._process and self._process.poll() is None and self._key[0] == config)

    def release_unused(self, providers):
        """Drop a preview after cancel, or a model removed from the saved list."""
        with self._lock:
            if self._key and not any(isinstance(entry, dict) and entry.get("llama") == self._key[0]
                                     for entry in providers):
                self.stop()

    def stop(self, config=None):
        with self._lock:
            if config is not None and not self.running(config):
                return
            proc = self._process
            self._process = self._key = None
            self._ready = False
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)
                except OSError:
                    pass
            if self._log:
                self._log.close()
                self._log = None

    def close(self):
        with self._lock:
            self._closed = True
            self.stop()

    def ensure(self, config, alias, stopped=lambda: False):
        with self._start_lock:
            if stopped() or self._closed:
                raise InterruptedError("Запуск отменён.")
            with self._lock:
                if self.running(config) and self._ready and self._key[1] == alias:
                    return self._address
            binary, file = validate(config)
            model = local_files(file)[0]
            ctx = max(512, min(262144, int(config.get("context") or 8192)))
            layers = int(config.get("gpu_layers", -1))
            with self._lock:
                self.stop()
                if stopped() or self._closed:
                    raise InterruptedError("Запуск отменён.")
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", 0))
                    port = sock.getsockname()[1]
                command = [str(binary)]
                if binary.stem.lower() == "llama":
                    command.append("serve")
                command += ["-m", str(model), "--alias", alias, "--host", "127.0.0.1",
                            "--port", str(port), "-c", str(ctx), "--parallel", "1",
                            "--jinja", "--offline"]
                if layers >= 0:
                    command += ["-ngl", str(layers)]
                self._log = tempfile.TemporaryFile()
                try:
                    proc = popen_hidden(
                        command, cwd=binary.parent, stdin=subprocess.DEVNULL,
                        stdout=self._log, stderr=subprocess.STDOUT)
                except OSError:
                    self.stop()
                    raise
                self._key = (dict(config), alias)
                self._process = proc
                self._address = f"http://127.0.0.1:{port}"
            try:
                deadline = time.monotonic() + 300
                while time.monotonic() < deadline:
                    with self._lock:
                        if self._process is not proc or stopped() or self._closed:
                            raise InterruptedError("Запуск llama.cpp отменён.")
                        if proc.poll() is not None:
                            self._log.seek(max(0, self._log.tell() - 2048))
                            lines = self._log.read().decode("utf-8", "replace").strip().splitlines()
                            detail = " ".join(lines[-3:])[-480:] or f"код {proc.returncode}"
                            raise RuntimeError("llama.cpp не смог загрузить модель. " + detail)
                    try:
                        with self._http.open(self._address + "/v1/models", timeout=1) as response:
                            models = json.loads(response.read(512 * 1024)).get("data", [])
                        if any(m.get("id") == alias for m in models):
                            with self._lock:
                                if self._process is proc and proc.poll() is None:
                                    self._ready = True
                                    return self._address
                    except (OSError, ValueError):
                        pass  # Not listening yet, or a 503 while the weights load.
                    time.sleep(.25)
                raise TimeoutError("llama.cpp не загрузил модель за 5 минут. Проверьте память и контекст.")
            except Exception:
                self.stop()
                raise

    def open(self, req, config, alias, timeout, stopped):
        address = self.ensure(config, alias, stopped)
        if stopped():
            raise InterruptedError("Запрос отменён.")
        path = urllib.parse.urlsplit(req.full_url).path
        # Never forward cloud credentials or system proxy settings to the server.
        local = urllib.request.Request(address + path, data=req.data, method=req.get_method(),
                                       headers={"Content-Type": "application/json"})
        return self._http.open(local, timeout=max(timeout, 180))


runtime = LlamaRuntime()
atexit.register(runtime.close)
