import os
import shutil
import socket
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright, expect
from graphimo_core.client import GraphimoClient
from graphimo_core.new import TEMPLATE


def test_elk_auto_layout_in_browser(tmp_path):
    project = tmp_path / 'demo.py'
    project.write_text(
        TEMPLATE.replace(
            '    pass',
            '    # graphimo:instance 11111111\n'
            '    a = example()\n'
            '    # graphimo:instance 22222222\n'
            '    b = example(value=a)\n'
            '    # graphimo:instance 33333333\n'
            '    c = example(value=a)\n'
            '    # graphimo:instance 44444444\n'
            '    d = example(value=b)\n'
            '    pass',
        )
    )
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(project), '--port', str(port), '--no-browser'],
        env=dict(os.environ, HOME=str(tmp_path)),
    )
    try:
        for _ in range(100):
            try:
                client = GraphimoClient(url)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError('server')

        # Intentionally stack all nodes on top of each other
        client.layout({
            '11111111': {'x': 100, 'y': 100},
            '22222222': {'x': 100, 'y': 100},
            '33333333': {'x': 100, 'y': 100},
            '44444444': {'x': 100, 'y': 100},
        })

        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or shutil.which('chromium'))
            page = browser.new_page(viewport={'width': 1280, 'height': 860})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))

            page.goto(url)
            expect(page.locator('.node')).to_have_count(4)

            page.locator('#more-btn').click()
            page.locator('#more-menu').get_by_role('button', name='Auto layout', exact=True).click()
            expect(page.locator('#undo')).to_be_enabled()
            expect(page.get_by_text('Auto layout applied')).to_be_visible()

            pos = {n['id']: n['position'] for n in client.state()['instances']}
            assert pos['11111111']['x'] < pos['22222222']['x']
            assert pos['11111111']['x'] < pos['33333333']['x']
            assert pos['22222222']['x'] < pos['44444444']['x']
            assert abs(pos['22222222']['y'] - pos['33333333']['y']) > 100
            assert errors == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
