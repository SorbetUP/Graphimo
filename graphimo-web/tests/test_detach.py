import json
import os
import signal
import socket
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen

import pytest

ROOT = Path(__file__).parents[1]
pytestmark = pytest.mark.skipif(sys.platform == 'win32', reason='uses lsof to stop the detached server')


def _port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _run(*args, home):
    return subprocess.run([sys.executable, "-m", "graphimo_core", *args], cwd=ROOT, capture_output=True, text=True,
                          timeout=90, env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)))


def test_detach_starts_once_and_returns(tmp_path):
    port = _port()
    folder = tmp_path / "ws"
    args = [str(folder), "--port", str(port), "--create", "--no-addons", "--detach"]
    pid = None
    try:
        first = _run(*args, home=tmp_path)
        assert first.returncode == 0, first.stderr
        assert f"http://127.0.0.1:{port}" in first.stdout
        assert folder.is_dir()
        with urlopen(f"http://127.0.0.1:{port}/api/bootstrap", timeout=5) as reply:
            assert json.load(reply)["token"]
        again = _run(*args, home=tmp_path)
        assert again.returncode == 0 and "already running" in again.stdout
    finally:
        out = subprocess.run(["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
        for line in out.split():
            os.kill(int(line), signal.SIGTERM)


def test_detach_reports_a_server_that_cannot_start(tmp_path):
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        result = _run(str(tmp_path), "--port", str(port), "--no-addons", "--detach", home=tmp_path)
    assert result.returncode == 1
    assert "stopped while starting" in result.stderr
