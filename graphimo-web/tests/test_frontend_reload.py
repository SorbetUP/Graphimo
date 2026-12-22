"""Reload the real interface while a kernel owns a live Python object."""
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from graphimo_core.client import GraphimoClient
from graphimo_core.new import TEMPLATE


def test_reload_interface_preserves_kernel(tmp_path):
    web = tmp_path / 'web'
    shutil.copytree(Path(__file__).parents[1] / 'graphimo_core/web', web)
    project = tmp_path / 'demo.py'
    project.write_text(TEMPLATE.replace('return value * 2', """import os, builtins, time
    for _ in range(300):
        if not os.path.exists("hold"):
            break
        time.sleep(.05)
    if not hasattr(builtins, 'reload_probe'):
        builtins.reload_probe = object()
    return str(os.getpid()) + ':' + str(id(builtins.reload_probe))""").replace(
        '    pass', '    # graphimo:instance 12345678\n    result = example()'))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    script = "from graphimo_core import server; server.__file__ = " + repr(str(tmp_path/'server.py')) + "; server.main()"
    proc = subprocess.Popen([sys.executable, '-c', script, str(project), '--port', str(port),
                             '--no-browser', '--no-addons'], env=dict(os.environ, HOME=str(tmp_path), GRAPHIMO_DEV='0'))
    try:
        for _ in range(100):
            try:
                client = GraphimoClient(url)
                break
            except OSError:
                time.sleep(.1)
        else:
            raise TimeoutError('Graphimo startup')

        def identity():
            client.run('12345678', force=True)
            result = client.wait(30)['instances'][0]['runtime']
            assert result['status'] == 'valid'
            return result['ports'][0]['text']

        initial = identity()
        assert ':' in initial
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or shutil.which('chromium'))
            page = browser.new_page()
            page.goto(url)
            page.locator('#more-btn').click()
            page.locator('#more-menu').get_by_text('Addons', exact=True).click()
            with (web/'style.css').open('a') as css:
                css.write('body { --probe: updated; }')
            with (web/'app.js').open('a') as js:
                js.write("\ndocument.body.dataset.probe = 'updated';")
            gate = tmp_path / 'hold'
            gate.touch()
            client.run('12345678', force=True)
            page.get_by_text('Reload interface', exact=True).click()
            expect(page.locator('body')).to_have_attribute('data-probe', 'updated')
            expect(page.locator('.node')).to_have_count(1)
            assert page.evaluate("getComputedStyle(document.body).getPropertyValue('--probe').trim()") == 'updated'
            assert client.state()['busy']
            gate.unlink()
            assert client.wait(30)['instances'][0]['runtime']['ports'][0]['text'] == initial
            assert identity() == initial
            (web/'index.html').write_text('incompatible')
            (web/'app.js').write_text('incompatible')
            page.reload()
            expect(page.locator('body')).to_have_attribute('data-probe', 'updated')
            expect(page.locator('#notice')).to_contain_text('compatible Graphimo server')
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=15)
