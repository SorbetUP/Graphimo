"""Cloud drives through rclone, which owns the sign-in and the tokens."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from .source import GraphError

_FOLDER = "Graphimo"


class RcloneStorage:
    def __init__(self, title: str, backend: str, variable: str):
        self.title = title
        self.backend = backend
        self.variable = variable

    def _run(self, *args: str, timeout: float = 600) -> subprocess.CompletedProcess:
        return subprocess.run(
            [shutil.which("rclone") or "rclone", *args], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=timeout,
        )

    def _remote(self) -> str | None:
        """The configured rclone remote of this kind, or the one named by the variable."""
        if name := os.getenv(self.variable):
            return name.rstrip(":")
        listing = self._run("listremotes", "--long", timeout=15)
        for line in listing.stdout.splitlines():
            name, _, kind = line.partition(":")
            if kind.strip() == self.backend:
                return name
        return None

    def status(self) -> dict:
        if not shutil.which("rclone"):
            return {"ready": False, "detail": "Install rclone (https://rclone.org), then run: rclone config"}
        name = self._remote()
        if not name:
            return {"ready": False, "detail": f"Run rclone config and add a remote of type {self.backend}."}
        return {"ready": True, "detail": f"rclone remote {name}, folder {_FOLDER}"}

    def _path(self, name: str = "") -> str:
        remote = self._remote()
        if not remote:
            raise GraphError(self.status()["detail"])
        return f"{remote}:{_FOLDER}" + (f"/{name}" if name else "")

    def _checked(self, *args: str) -> str:
        result = self._run(*args)
        if result.returncode:
            raise GraphError(f"{self.title}: {result.stderr.strip()[-300:]}")
        return result.stdout

    def list(self) -> list[str]:
        result = self._run("lsjson", "--files-only", self._path())
        # Exit code 3 means the folder does not exist: nothing was saved yet.
        if result.returncode == 3:
            return []
        if result.returncode:
            raise GraphError(f"{self.title}: {result.stderr.strip()[-300:]}")
        return [item["Name"] for item in json.loads(result.stdout)]

    def put(self, path: Path, name: str) -> None:
        self._checked("copyto", str(path), self._path(name))

    def get(self, name: str, path: Path) -> None:
        self._checked("copyto", self._path(name), str(path))
