"""Build the static browser demo: ``python demo/build.py --out dist``."""

from __future__ import annotations

import argparse
import shutil
import zipfile
from pathlib import Path

DEMO = Path(__file__).resolve().parent
PACKAGE = DEMO.parent / "graphimo_core"
PLOTLY = "https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.3/plotly.min.js"

OVERLAY = """<div id="demo-loading"><img src="assets/graphimo.svg" alt="">
<p>Loading…</p><small>Graphimo runs entirely in your browser. The first visit
downloads Python (about 30 MB).</small></div>"""

STYLE = """<style>
#demo-loading{position:fixed;inset:0;z-index:1000;display:flex;flex-direction:column;
align-items:center;justify-content:center;gap:10px;background:#0f1115;color:#d7dce2;
font:14px system-ui;text-align:center;padding:24px}
#demo-loading img{width:64px;height:64px}
#demo-loading small{color:#89929d;max-width:36em}
#demo-loading.failed p{color:#ff8b8b}
#show-terminal{display:none}
</style>"""


def rewrite(text: str, base: str) -> str:
    """Point the application's absolute URLs below the site's base path."""
    text = text.replace("'/vendor/plotly.js'", f"'{PLOTLY}'")
    for quote in "'\"`":
        for folder in ("assets", "addons"):
            text = text.replace(f"{quote}/{folder}/", f"{quote}{base}{folder}/")
    return text


def build(out: Path, base: str) -> None:
    if out.exists():
        shutil.rmtree(out)
    assets = out / "assets"
    shutil.copytree(PACKAGE / "web", assets)
    (assets / "index.html").unlink()
    for addon in (PACKAGE / "addons").iterdir():
        if (addon / "web").is_dir():
            shutil.copytree(addon / "web", out / "addons" / addon.name)
    for file in [*assets.glob("*.js"), *assets.glob("*.css"),
                 *out.glob("addons/*/*.js")]:
        file.write_text(rewrite(file.read_text(encoding="utf-8"), base), "utf-8")

    page = rewrite((PACKAGE / "web" / "index.html").read_text("utf-8"), base)
    entry = f'<script type="module" src="{base}assets/app.js"></script>'
    assert entry in page and "</head>" in page and "<body>" in page
    page = page.replace("</head>", STYLE + "</head>")
    page = page.replace("<body>", "<body>" + OVERLAY)
    page = page.replace(entry, '<script type="module" src="boot.js"></script>')
    (out / "index.html").write_text(page, "utf-8")

    for name in ("boot.js", "worker.js"):
        shutil.copy(DEMO / name, out / name)
    shutil.copy(DEMO / "example.py", out / "demo.py")
    with zipfile.ZipFile(out / "graphimo.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(DEMO / "browser.py", "browser.py")
        for file in sorted(PACKAGE.rglob("*")):
            relative = file.relative_to(PACKAGE)
            heavy = relative.parts[:1] == ("web",) and len(relative.parts) > 2
            if file.is_file() and "__pycache__" not in relative.parts and not heavy:
                archive.write(file, Path("graphimo_core") / relative)
    (out / ".nojekyll").touch()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEMO.parent / "dist-demo")
    parser.add_argument("--base", default="/Graphimo/", help="Path the site is under")
    args = parser.parse_args()
    build(args.out.resolve(), args.base)
    print(args.out)
