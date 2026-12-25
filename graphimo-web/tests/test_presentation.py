import base64
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
import pytest
from playwright.sync_api import expect, sync_playwright

from graphimo_core.addons.presentation import project_action

ROOT = Path(__file__).parents[1]

# 1x1 transparent PNG
PNG_1X1 = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII='
)


def test_presentation_canvas_items_validation(tmp_path):
    items = project_action(tmp_path, {
        'preview': 'Intro text\n$$\nE = mc^2\n$$\nOutro',
    })
    assert [next(iter(item)) for item in items] == ['text/markdown', 'text/latex', 'text/markdown']
    assert 'E = mc^2' in items[1]['text/latex']

    rev = project_action(tmp_path, {'entry': 'demo.py'})['revision']
    saved = project_action(tmp_path, {
        'entry': 'demo.py',
        'expected': rev,
        'items': [
            {'id': 'f1', 'kind': 'frame', 'x': 0, 'y': 0, 'width': 600, 'height': 400, 'order': 1, 'title': 'Intro'},
            {'id': 't1', 'kind': 'text', 'x': 20, 'y': 30, 'width': 280, 'height': 140, 'text': 'Hello'},
            {'id': 'i1', 'kind': 'image', 'x': 320, 'y': 30, 'width': 240, 'height': 180, 'image': ''},
        ],
    })
    assert len(saved['items']) == 3

    with pytest.raises(ValueError, match='Invalid presentation item kind'):
        project_action(tmp_path, {
            'entry': 'demo.py',
            'expected': saved['revision'],
            'items': [{'id': 'bad', 'kind': 'video', 'x': 0, 'y': 0, 'width': 100, 'height': 100}],
        })

    with pytest.raises(ValueError, match='Invalid slide order'):
        project_action(tmp_path, {
            'entry': 'demo.py',
            'expected': saved['revision'],
            'items': [{'id': 'f2', 'kind': 'frame', 'x': 0, 'y': 0, 'width': 100, 'height': 100, 'order': 0}],
        })


def test_presentation_metablocks_on_canvas(tmp_path):
    notebook = tmp_path / 'demo.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', notebook)
    img_file = tmp_path / 'sample.png'
    img_file.write_bytes(PNG_1X1)

    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(notebook), '--port', str(port), '--no-browser'],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    url = f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError('Server did not start')

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={'width': 1280, 'height': 840})
            page.goto(f'{url}/')
            page.wait_for_selector('.node')

            # Old Presentation modal button is removed from More menu
            page.locator('#more-btn').click()
            expect(page.get_by_role('button', name='Presentation', exact=True)).to_have_count(0)
            page.locator('#more-menu').get_by_role('button', name='Present', exact=True).click()
            expect(page.locator('#search')).to_have_value('Presentation Frame')
            frame_card = page.locator('.palette-card').filter(has_text='Presentation Frame')
            frame_card.click()
            page.locator('#add-tool').click()
            page.locator('#search').fill('Presentation Frame')
            frame_card.click()

            expect(page.locator('.pres-canvas-frame')).to_have_count(2)

            # Rename and reorder: first frame -> order 2 "Second", second frame -> order 1 "First"
            frames = page.locator('.pres-canvas-frame')
            frames.nth(0).get_by_label('Slide order').fill('2')
            frames.nth(0).get_by_label('Slide order').press('Enter')
            frames.nth(0).get_by_label('Slide title').fill('Second')
            frames.nth(0).get_by_label('Slide title').press('Enter')

            frames.nth(1).get_by_label('Slide order').fill('1')
            frames.nth(1).get_by_label('Slide order').press('Enter')
            frames.nth(1).get_by_label('Slide title').fill('First')
            frames.nth(1).get_by_label('Slide title').press('Enter')

            # Drag top frame by its bottom border and resize from its bottom-right corner
            box_before = frames.nth(1).bounding_box()
            edge = frames.nth(1).locator('.pres-frame-edge-bottom').bounding_box()
            page.mouse.move(edge['x'] + edge['width'] / 2, edge['y'] + edge['height'] / 2)
            page.mouse.down()
            page.mouse.move(edge['x'] + edge['width'] / 2 + 40, edge['y'] + edge['height'] / 2 + 25)
            page.mouse.up()
            box_moved = frames.nth(1).bounding_box()
            assert box_moved['x'] > box_before['x'] + 20
            assert box_moved['y'] > box_before['y'] + 10

            corner = frames.nth(1).locator('.pres-frame-corner-se').bounding_box()
            page.mouse.move(corner['x'] + corner['width'] / 2, corner['y'] + corner['height'] / 2)
            page.mouse.down()
            page.mouse.move(corner['x'] + corner['width'] / 2 + 50, corner['y'] + corner['height'] / 2 + 30)
            page.mouse.up()
            box_resized = frames.nth(1).bounding_box()
            assert box_resized['width'] > box_moved['width'] + 25
            assert box_resized['height'] > box_moved['height'] + 15

            # Add a Text Block and edit text directly without touching Python code
            page.locator('#add-tool').click()
            page.locator('#search').fill('Text Block')
            page.locator('.palette-card').filter(has_text='Text Block').click()
            text_card = page.locator('.pres-canvas-text').first
            expect(text_card).to_be_visible()
            text_card.locator('.pres-text-body').click()
            text_card.get_by_label('Text block content').fill('# Hello Slides')
            text_card.get_by_label('Text block content').blur()
            expect(text_card.locator('.pres-text-render')).to_contain_text('Hello Slides')

            # Add an Image Block and upload/drop an image without touching Python code
            page.locator('#add-tool').click()
            page.locator('#search').fill('Image Block')
            page.locator('.palette-card').filter(has_text='Image Block').click()
            img_card = page.locator('.pres-canvas-image').first
            expect(img_card).to_be_visible()
            img_card.locator('input[type="file"]').set_input_files(str(img_file))
            expect(img_card.locator('img')).to_be_visible()

            # Reload and verify everything persisted without modifying Python code
            page.wait_for_timeout(300)
            page.reload()
            expect(page.locator('.pres-canvas-frame')).to_have_count(2)
            expect(page.locator('.pres-canvas-text .pres-text-render')).to_contain_text('Hello Slides')
            expect(page.locator('.pres-canvas-image img')).to_be_visible()

            # No selected frame required. Present lives in the More actions menu, not the tool dock.
            expect(page.locator('#pres-start-btn')).to_have_count(0)
            page.locator('#more-btn').click()
            page.locator('#more-menu').get_by_role('button', name='Present', exact=True).click()
            expect(page.locator('.pres-dock-controls')).to_contain_text('1 / 2 · First')
            page.keyboard.press('Escape')

            # Selecting a frame starts at its own position.
            page.locator('.pres-canvas-frame').nth(1).locator('.pres-frame-edge-bottom').click()
            page.locator('#more-btn').click()
            page.locator('#more-menu').get_by_role('button', name='Present', exact=True).click()
            expect(page.locator('body.pres-presenting')).to_have_count(1)
            expect(page.locator('nav.dock .pres-dock-controls')).to_contain_text('1 / 2 · First')
            expect(page.locator('#select-tool')).to_be_hidden()
            expect(page.locator('.pres-canvas-frame').nth(0)).to_be_hidden()

            page.keyboard.press('ArrowRight')
            expect(page.locator('nav.dock .pres-dock-controls')).to_contain_text('2 / 2 · Second')
            expect(page.locator('.pres-canvas-frame').nth(1)).to_be_hidden()

            page.keyboard.press('ArrowLeft')
            expect(page.locator('nav.dock .pres-dock-controls')).to_contain_text('1 / 2 · First')

            page.keyboard.press('Escape')
            expect(page.locator('body.pres-presenting')).to_have_count(0)
            expect(page.locator('#select-tool')).to_be_visible()

            # Selecting the "Second" frame (nth(0), order 2) starts presentation on 2 / 2 · Second
            page.locator('.pres-canvas-frame').nth(0).locator('.pres-frame-edge-bottom').click()
            page.locator('#more-btn').click()
            page.locator('#more-menu').get_by_role('button', name='Present', exact=True).click()
            expect(page.locator('nav.dock .pres-dock-controls')).to_contain_text('2 / 2 · Second')
            page.keyboard.press('Escape')

            # Copy & paste a Frame with Ctrl+C / Ctrl+V
            page.locator('.pres-canvas-frame').nth(0).locator('.pres-frame-edge-bottom').click()
            page.keyboard.press('Control+c')
            page.keyboard.press('Control+v')
            expect(page.locator('.pres-canvas-frame')).to_have_count(3)

            # Copy & paste an Image Block with Ctrl+C / Ctrl+V
            page.locator('.pres-canvas-image').first.locator('.pres-image-body').click()
            page.keyboard.press('Control+c')
            page.keyboard.press('Control+v')
            expect(page.locator('.pres-canvas-image')).to_have_count(2)

            # Ctrl+Z / Ctrl+Shift+Z / Delete work on presentation items
            page.keyboard.press('Control+z')
            expect(page.locator('.pres-canvas-image')).to_have_count(1)
            page.keyboard.press('Control+Shift+z')
            expect(page.locator('.pres-canvas-image')).to_have_count(2)
            page.keyboard.press('Delete')
            expect(page.locator('.pres-canvas-image')).to_have_count(1)
            page.keyboard.press('Control+z')
            expect(page.locator('.pres-canvas-image')).to_have_count(2)

            # Ctrl+A selects all graph blocks AND all presentation items (Frame, Text, Image)
            page.keyboard.press('Control+a')
            expect(page.locator('.pres-canvas-frame.is-selected')).to_have_count(3)
            expect(page.locator('.pres-canvas-text.is-selected')).to_have_count(1)
            expect(page.locator('.pres-canvas-image.is-selected')).to_have_count(2)
            expect(page.locator('.node.selected')).to_have_count(4)

            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=5)
