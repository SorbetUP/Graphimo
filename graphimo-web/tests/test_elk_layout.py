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
            paths = page.locator('#edges .edge-halo').evaluate_all("paths => paths.map(p => p.getAttribute('d'))")
            assert len(paths) == 3 and all('C' not in path for path in paths)
            wire = page.locator('#edges .wire-hit').first
            x, y = wire.evaluate("""p => {
                const mid = p.getPointAtLength(p.getTotalLength()/2).matrixTransform(p.getScreenCTM());
                return [mid.x, mid.y];
            }""")
            page.mouse.move(x, y)
            expect(page.locator('.handle.wire-endpoint')).to_have_count(2)
            page.mouse.move(1, 1)
            expect(page.locator('.handle.wire-endpoint')).to_have_count(0)
            # Moving a card must preserve its rendered content and measure its full height.
            page.set_viewport_size({'width': 624, 'height': 822})
            page.locator('#node-33333333').evaluate("n => n.style.minHeight = '650px'")
            page.locator('#more-btn').click()
            page.locator('#more-menu').get_by_role('button', name='Auto layout', exact=True).click()
            page.wait_for_function("""() => {
                const nodes = [...document.querySelectorAll('.node')];
                const bottom = document.querySelector('.dock').getBoundingClientRect().top;
                return nodes.every(n => {
                    const r = n.getBoundingClientRect();
                    return r.top >= 0 && r.bottom <= bottom && r.left >= 0 && r.right <= innerWidth;
                });
            }""", timeout=4000)
            assert page.locator('#node-33333333').evaluate('n => n.offsetHeight') >= 650
            assert errors == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_elk_auto_layout_high_fanout(tmp_path):
    project = tmp_path / 'fanout.py'
    project.write_text(
        TEMPLATE.replace(
            '    pass',
            '    # graphimo:instance 11111111\n'
            '    src = example()\n'
            '    # graphimo:instance 22222222\n'
            '    b0 = example(value=src)\n'
            '    # graphimo:instance 33333333\n'
            '    b1 = example(value=src)\n'
            '    # graphimo:instance 44444444\n'
            '    b2 = example(value=src)\n'
            '    # graphimo:instance 55555555\n'
            '    b3 = example(value=src)\n'
            '    # graphimo:instance 66666666\n'
            '    b4 = example(value=src)\n'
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

        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or shutil.which('chromium'))
            page = browser.new_page(viewport={'width': 1280, 'height': 860})
            page.goto(url)
            expect(page.locator('.node')).to_have_count(6)
            page.locator('#more-btn').click()
            page.locator('#more-menu').get_by_role('button', name='Auto layout', exact=True).click()
            expect(page.get_by_text('Auto layout applied')).to_be_visible()

            pos = {n['id']: n['position'] for n in client.state()['instances']}
            ys = [pos[i]['y'] for i in ('22222222', '33333333', '44444444', '55555555', '66666666')]
            # Targets must be monotonically ordered and source centered vertically
            assert ys == sorted(ys)
            mid_y = (ys[0] + ys[-1]) / 2
            assert abs(pos['11111111']['y'] - mid_y) < 120
            # Wide column spacing for high fan-out (5 targets)
            assert pos['22222222']['x'] - pos['11111111']['x'] >= 380
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
