import os
import shutil
import socket
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright, expect
from graphimo_core.canvases import Canvases
from graphimo_core.client import GraphimoClient
from graphimo_core.new import TEMPLATE


def test_home_projects_and_canvas_tiles(tmp_path):
    canvases = Canvases(tmp_path, 1024**2)
    alpha_train = canvases.change('create', 'Alpha/train') / 'main.py'
    alpha_train.write_text(
        TEMPLATE.replace(
            '    pass',
            '    # graphimo:instance 11111111\n'
            '    g_first = example()\n'
            '    # graphimo:instance 22222222\n'
            '    g_second = example(value=g_first)\n'
            '    pass',
        )
    )
    alpha_eval = canvases.change('create', 'Alpha/eval') / 'main.py'
    alpha_eval.write_text(
        TEMPLATE.replace(
            '    pass',
            '    # graphimo:instance 33333333\n'
            '    g_eval = example()\n'
            '    pass',
        )
    )
    beta_pipe = canvases.change('create', 'Beta/pipeline') / 'main.py'
    beta_pipe.write_text(
        TEMPLATE.replace(
            '    pass',
            '    # graphimo:instance 44444444\n'
            '    g_beta = example()\n'
            '    pass',
        )
    )
    canvases.change('open', 'Alpha/train')

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(tmp_path), '--port', str(port), '--no-browser'],
        env=dict(os.environ, HOME=str(tmp_path)),
    )
    try:
        for _ in range(100):
            try:
                GraphimoClient(url)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError('server')

        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or shutil.which('chromium'))
            page = browser.new_page(viewport={'width': 1280, 'height': 860})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))

            page.goto(url)
            expect(page.locator('.node')).to_have_count(1)
            expect(page.locator('#home-btn')).to_have_count(0)

            # Level 1: Projects grid via More actions -> Projects
            page.locator('#more-btn').click()
            page.locator('#more-menu').get_by_role('button', name='Projects', exact=True).click()
            overlay = page.locator('#home-overlay')
            expect(overlay).to_be_visible()
            expect(overlay.locator('.home-project-card')).to_have_count(2)
            alpha_card = overlay.locator('.home-project-card', has_text='Alpha')
            expect(alpha_card).to_contain_text('2 canvases')
            expect(alpha_card.locator('.home-mini-svg rect').first).to_be_visible()

            # Level 2: Canvas tiles inside Alpha
            alpha_card.click()
            expect(overlay.locator('.home-back-btn')).to_be_visible()
            expect(overlay.locator('.home-canvas-tile')).to_have_count(2)
            train_tile = overlay.locator('.home-canvas-tile', has_text='train')
            expect(train_tile.locator('.home-tile-svg rect').first).to_be_visible()
            expect(train_tile.locator('.home-tile-svg path')).to_have_count(1)
            expect(train_tile).to_contain_text('2 blocks · 1 wire')

            # Open Alpha/train from its tile (which has 2 nodes)
            train_tile.locator('.home-tile-open').click()
            expect(page.locator('.node')).to_have_count(2)

            # Reopen via More actions -> Projects and close back to canvas
            page.locator('#more-btn').click()
            page.locator('#more-menu').get_by_role('button', name='Projects', exact=True).click()
            expect(page.locator('#home-overlay')).to_be_visible()
            page.locator('.home-secondary-btn').click()
            expect(page.locator('#home-overlay')).to_have_count(0)

            assert errors == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
