"""Canvas files shared by the collection, independent of Python execution."""
from pathlib import Path
from threading import Lock

from fastapi import HTTPException
from fastapi.responses import HTMLResponse, Response

# Bump with the matching HTML marker only for incompatible HTTP API changes.
API_MARKER = b'<meta name="graphimo-api" content="1">'
MEDIA = {".js": "application/javascript", ".svg": "image/svg+xml",
         ".html": "text/html", ".css": "text/css"}


class CanvasAssets:
    def __init__(self, directory: Path, dev=False):
        self.dev = dev
        self.directory = directory
        self.lock = Lock()
        self.files = self._read()
        self.notice = None

    def _read(self):
        return {p.name: p.read_bytes() for p in self.directory.iterdir() if p.suffix in MEDIA}

    def page(self):
        # Refresh together on navigation, never during individual module requests.
        with self.lock:
            try:
                fresh = self._read()
                if API_MARKER not in fresh.get("index.html", b""):
                    self.notice = "Interface update needs a compatible Graphimo server. Previous interface retained."
                elif not all(fresh.get(name) for name in ("app.js", "style.css")):
                    self.notice = "Incomplete interface update. Previous interface retained."
                else:
                    self.files = fresh
                    self.notice = None
            except OSError:
                self.notice = "Cannot read interface update. Previous interface retained."
            return HTMLResponse(self.files["index.html"])

    def response(self, name):
        data = self.files.get(name)
        if data is None:
            raise HTTPException(404)
        if self.dev and not self.notice:
            data = (self.directory / name).read_bytes()
        return Response(data, media_type=MEDIA[Path(name).suffix])
