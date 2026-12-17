import mimetypes
import os
import shutil
from pathlib import Path

from graphimo_core.project import Project
from playwright.sync_api import expect, sync_playwright

WEB = Path(__file__).parents[1] / "graphimo_core" / "web"


def test_scripted_rich_return_keeps_plain_text_fallback(tmp_path):
    source = '''# graphimo:node
def result():
    class InteractiveResult:
        def __repr__(self):
            return "ModelResult(name='compact')"

        def _repr_html_(self):
            return "<div>interactive fallback<script>window.example = true</script></div>"

    return InteractiveResult()

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 12345678
    value = result()
    pass
    # graphimo:end
'''
    path = tmp_path / "rich_output.py"
    path.write_text(source)
    project = Project(path)
    try:
        project.run("12345678", cascade=False)
        project.worker.join(45)
        assert not project.worker.is_alive()
        assert project.state["12345678"]["status"] == "valid", project.logs
        output = next(o for o in project.state["12345678"]["outputs"] if "text/html" in o)
        assert "<script>" in output["text/html"]
        assert output.get("text/plain") == "ModelResult(name='compact')"
    finally:
        project.close()


def test_scripted_rich_html_is_collapsed_behind_plain_preview():
    with sync_playwright() as pw:
        binary = os.environ.get("CHROMIUM_PATH") or shutil.which("chromium")
        browser = pw.chromium.launch(
            executable_path=binary,
            headless=True,
            args=["--no-sandbox"] if binary else [],
        )
        try:
            page = browser.new_page()

            def serve(route):
                path = route.request.url.split("graphimo.invalid", 1)[-1].split("?", 1)[0]
                if path == "/test.html":
                    route.fulfill(body="<!doctype html><body></body>", content_type="text/html")
                    return
                if path.startswith("/assets/"):
                    asset = WEB / path.removeprefix("/assets/")
                    if asset.is_file():
                        route.fulfill(
                            body=asset.read_bytes(),
                            content_type=mimetypes.guess_type(str(asset))[0] or "application/octet-stream",
                        )
                        return
                route.abort()

            page.route("**/*", serve)
            page.goto("https://graphimo.invalid/test.html")
            preview = page.evaluate("""async () => {
                const {renderMime} = await import('/assets/renderers.js');
                const host = document.createElement('div');
                host.id = 'host';
                document.body.append(host);
                const current = renderMime({
                    'text/plain': "ModelResult(name='compact')",
                    'text/html': '<div>notebook fallback<script>window.example = true</script></div>'
                });
                const historical = renderMime({
                    'text/html': '<style>.old { color: red }</style><div class="old">LogisticRegression(max_iter=2000)</div><script>window.example = true</script>'
                });
                host.append(current, historical);
                const details = host.querySelector('details.interactive-html');
                const oldDetails = host.querySelectorAll('details.interactive-html')[1];
                return {
                    plain: host.querySelector('.mime-fallback')?.textContent,
                    detailsClosed: !!details && !details.open,
                    customOutputMounted: !!details?.querySelector('.custom-output'),
                    historicalPlain: host.querySelectorAll('.mime-fallback')[1]?.textContent,
                    historicalDetailsClosed: !!oldDetails && !oldDetails.open,
                };
            }""")
            assert preview == {
                "plain": "ModelResult(name='compact')",
                "detailsClosed": True,
                "customOutputMounted": False,
                "historicalPlain": "LogisticRegression(max_iter=2000)",
                "historicalDetailsClosed": True,
            }, preview
            page.locator("#host details.interactive-html summary").first.click()
            expect(page.locator("#host .custom-output button").first).to_have_text("Enable JS (offline)")
        finally:
            browser.close()
