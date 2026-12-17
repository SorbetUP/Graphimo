import os
import shutil
import socket
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright, expect
from graphimo_web.client import GraphimoClient
from graphimo_web.new import TEMPLATE


def test_navigate_and_present(tmp_path):
    path = tmp_path / 'main.py'
    path.write_text(TEMPLATE.replace('    pass', '    # graphimo:instance 12345678\n    g_example_12345678 = example()\n    pass'))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen([sys.executable, '-m', 'graphimo_web', str(path), '--port', str(port), '--no-browser'])
    try:
        for _ in range(100):
            try:
                client = GraphimoClient(url)
                break
            except OSError:
                time.sleep(.1)
        else:
            raise TimeoutError('server')
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or shutil.which('chromium'))
            page = browser.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(url)
            expect(page.locator('.node')).to_have_count(1)
            page.evaluate("""() => {
                const key = Object.keys(localStorage).find(k=>k.startsWith('graphimo-viewport:'));
                if (!key) throw Error('missing viewport');
                localStorage.setItem(key+':views', JSON.stringify(['Second','First'].map(name=>({name, ids:['12345678']}))));
            }""")
            page.locator('#more-btn').click()
            page.get_by_role('button', name='Presentation').click()
            expect(page.locator('#result-title')).to_contain_text('First')
            page.get_by_label('View caption').fill('Automation')
            page.get_by_label('Next view').click()
            expect(page.locator('#result-title')).to_contain_text('Second')
            page.keyboard.press('ArrowLeft')
            expect(page.get_by_label('View caption')).to_have_value('Automation')
            page.locator('#result-close').click()
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
