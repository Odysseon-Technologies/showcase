"""Start the child process with a time limit, a memory limit and an almost empty environment."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

from app.config import settings

API_DIR = Path(__file__).resolve().parents[2]
KEEP = ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "LANG", "LC_ALL", "USERPROFILE", "HOME")


class ChildFailed(Exception):
    """`retryable` is False when the file itself is the problem."""

    def __init__(self, code: str, retryable: bool):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def run_child(task: str, path: Path, mime: str, timeout: float, **extra) -> dict:
    s = settings()
    args = {"task": task, "path": str(path), "mime": mime, "max_pages": s.max_pages, "max_pixels": s.max_image_pixels, **extra}
    environment = {k: v for k, v in os.environ.items() if k.upper() in KEEP}
    environment["PYTHONPATH"] = str(API_DIR)
    limit = s.child_memory_mb * 1024 * 1024
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen([sys.executable, "-m", "app.pipeline.child"], cwd=API_DIR, env=environment,
                                   stdin=subprocess.PIPE, stdout=output, stderr=subprocess.DEVNULL)
        process.stdin.write(json.dumps(args).encode())
        process.stdin.close()
        deadline = time.monotonic() + timeout
        watcher = psutil.Process(process.pid)
        try:
            while process.poll() is None:
                if time.monotonic() > deadline:
                    raise ChildFailed("PROCESSING_TIMEOUT", True)
                try:
                    memory = sum(p.memory_info().rss for p in [watcher, *watcher.children(recursive=True)])
                except psutil.Error:
                    memory = 0
                if memory > limit:
                    raise ChildFailed("PROCESSING_MEMORY_LIMIT", False)
                time.sleep(0.03)
        finally:
            if process.poll() is None:
                for p in [*watcher.children(recursive=True), watcher]:
                    try:
                        p.kill()
                    except psutil.Error:
                        pass
                process.wait(10)
        output.seek(0)
        lines = output.read().splitlines()
    try:
        reply = json.loads(lines[-1])
    except (IndexError, ValueError):
        raise ChildFailed("PROCESSING_CRASHED", True) from None
    if not reply["ok"]:
        raise ChildFailed(reply["code"], False)
    return reply["result"]
