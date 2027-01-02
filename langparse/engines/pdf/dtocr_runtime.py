"""Start one offline CPU llama-server lazily for the lifetime of a PDF."""

import os
import secrets
import shutil
import socket
import subprocess
import time
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from langparse.engines.pdf.dtocr_client import DTClient

FILES = ("DT-OCR-1.0-Q8_0.gguf", "mmproj-DT-OCR-1.0-f16.gguf")


def available(directory=None) -> bool:
    """Offline readiness: both GGUF files non-empty and llama-server on PATH."""
    if not shutil.which("llama-server"):
        return False
    root = Path(directory or Path.home() / ".cache/langparse/dtocr").expanduser()
    return all((root / name).is_file() and (root / name).stat().st_size for name in FILES)


@contextmanager
def local_client(directory, threads):
    root = Path(directory or Path.home() / ".cache/langparse/dtocr").expanduser()
    model = root / "DT-OCR-1.0-Q8_0.gguf"
    projection = root / "mmproj-DT-OCR-1.0-f16.gguf"
    for file in (model, projection):
        if not file.is_file():
            raise FileNotFoundError(f"Missing DT-OCR model: {file}")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = secrets.token_hex(24)
    client = DTClient(f"http://127.0.0.1:{port}", api_key=key)
    args = (
        "--offline --no-webui --host 127.0.0.1 --poll 0 --poll-batch 0 "
        "-dev none -ngl 0 --no-mmproj-offload --no-op-offload --no-kv-offload "
        "--fit off -np 1 -c 8192 --jinja --reasoning off"
    ).split()
    proc = subprocess.Popen(
        [
            "llama-server",
            *args,
            "--port",
            str(port),
            "-t",
            str(threads),
            "-tb",
            str(threads),
            "-m",
            str(model),
            "--mmproj",
            str(projection),
        ],
        env={**os.environ, "LLAMA_API_KEY": key},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"llama-server exited during startup ({proc.returncode})")
            conn = HTTPConnection(client.host, port, timeout=1)
            try:
                conn.request("GET", "/health")
                if conn.getresponse().status == 200:
                    break
            except (OSError, HTTPException):
                pass
            finally:
                conn.close()
            time.sleep(0.1)
        else:
            raise TimeoutError("DT-OCR startup timed out")
        yield client
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
