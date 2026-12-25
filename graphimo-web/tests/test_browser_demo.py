"""The GitHub Pages demo: its static build and its in-browser server, run natively."""
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_build_stays_below_the_base_path(tmp_path):
    out = tmp_path / "site"
    subprocess.run(
        [sys.executable, ROOT / "demo" / "build.py", "--out", out, "--base", "/x/"],
        check=True, capture_output=True,
    )
    texts = [p.read_text("utf-8") for p in [out / "index.html", *out.rglob("*.js")]
             if "xterm" not in p.parts and "elk" not in p.parts]
    assert not any(
        f"{quote}/{folder}/" in text
        for text in texts for quote in "'\"`" for folder in ("assets", "addons")
    )
    assert (out / "assets" / "icons.svg").is_file()
    assert (out / "addons" / "presentation" / "action.js").is_file()
    names = zipfile.ZipFile(out / "graphimo.zip").namelist()
    assert {"browser.py", "graphimo_core/server.py"} <= set(names)


def test_server_runs_a_graph_without_sockets_or_threads(tmp_path):
    """browser.py replaces the kernel for the whole process, hence a subprocess."""
    canvas = tmp_path / "demo"
    canvas.mkdir()
    (canvas / "main.py").write_text((ROOT / "demo" / "example.py").read_text())
    (canvas / ".canvas-id").write_text("0" * 32)
    script = textwrap.dedent(
        """
        import asyncio, json, sys
        import browser

        browser.boot(sys.argv[1])

        async def call(method, url, data=None, token=""):
            headers = {"x-graphimo-token": token, "content-type": "application/json"}
            body = b"" if data is None else json.dumps(data).encode()
            status, _, content = await browser.request(method, url, headers, body)
            assert status == 200, content
            return json.loads(content)

        async def main():
            token = (await call("GET", "/api/bootstrap"))["token"]
            await call("POST", "/api/run", {"force": True}, token)
            assert browser.run_pending()
            state = await call("GET", "/api/state", token=token)
            print([i["runtime"]["status"] for i in state["instances"]])
            print([line["text"] for line in state["logs"] if "Mean" in line["text"]])

        asyncio.run(main())
        """
    )
    done = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True,
        env={"PYTHONPATH": f"{ROOT / 'demo'}:{ROOT}", "HOME": str(tmp_path),
             "PATH": "/usr/bin:/bin"},
        timeout=120,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert "['valid', 'valid', 'valid', 'valid']" in done.stdout
    assert "Std: 1.0\\n'" in done.stdout  # one log entry per printed line
