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


def test_presentation_backend_preview_and_validation(tmp_path):
    items = project_action(tmp_path, {
        'preview': 'Intro text\n$$\nE = mc^2\n$$\nOutro',
    })
    assert [next(iter(item)) for item in items] == ['text/markdown', 'text/latex', 'text/markdown']
    assert 'E = mc^2' in items[1]['text/latex']

    saved = project_action(tmp_path, {
        'entry': 'demo',
        'expected': project_action(tmp_path, {'entry': 'demo'})['revision'],
        'pages': [{'name': 'Intro', 'ids': ['n1'], 'layout': 'two-col', 'notes': 'Remember to pause'}],
    })
    assert saved['pages'][0]['layout'] == 'two-col'
    assert saved['pages'][0]['notes'] == 'Remember to pause'

    with pytest.raises(ValueError, match='Invalid layout'):
        project_action(tmp_path, {
            'entry': 'demo',
            'expected': saved['revision'],
            'pages': [{'name': 'Intro', 'ids': [], 'layout': 'diagonal'}],
        })

    with pytest.raises(ValueError, match='Invalid notes'):
        project_action(tmp_path, {
            'entry': 'demo',
            'expected': saved['revision'],
            'pages': [{'name': 'Intro', 'ids': [], 'notes': 123}],
        })


def test_presentation_workbench_rail_layout_notes_and_export(tmp_path):
    notebook = tmp_path / 'demo.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', notebook)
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

            page.locator('#more-btn').click()
            page.get_by_role('button', name='Presentation').click()

            expect(page.locator('#result-dialog.pres-dialog')).to_be_visible()
            expect(page.locator('.pres-rail .pres-thumb')).to_have_count(1)

            # Edit caption, layout, and speaker notes -> dirty save state
            page.get_by_label('View caption').fill('# Slide One')
            expect(page.locator('.pres-save')).to_have_text('Save to project *')
            page.get_by_label('Slide layout').select_option('two-col')
            expect(page.locator('.pres-grid')).to_have_attribute('data-layout', 'two-col')

            page.locator('.pres-notes summary').click()
            page.locator('.pres-notes textarea').fill('Presenter talking point')

            # Duplicate and reorder slides via the rail
            page.locator('.pres-thumb').first.get_by_title('Duplicate slide').click()
            expect(page.locator('.pres-rail .pres-thumb')).to_have_count(2)
            expect(page.locator('#result-title')).to_contain_text('2 / 2 · Canvas (copy)')

            page.locator('.pres-rail .pres-thumb').nth(1).get_by_title('Move slide up').click()
            expect(page.locator('#result-title')).to_contain_text('1 / 2 · Canvas (copy)')

            # Delete the duplicate slide
            page.locator('.pres-rail .pres-thumb').first.get_by_title('Delete slide').click()
            expect(page.locator('.pres-rail .pres-thumb')).to_have_count(1)

            # Save clears dirty indicator
            with page.expect_response('**/api/addon-action/presentation') as saved:
                page.get_by_role('button', name='Save to project *').click()
            assert saved.value.ok
            expect(page.locator('.pres-save')).to_have_text('Save to project')

            # Export standalone HTML deck
            with page.expect_download() as download_info:
                page.get_by_role('button', name='Export HTML').click()
            download = download_info.value
            assert download.suggested_filename == 'presentation.html'
            exported_path = tmp_path / 'exported.html'
            download.save_as(exported_path)
            exported_html = exported_path.read_text(encoding='utf-8')
            assert 'Slide One' in exported_html
            assert 'Presenter talking point' not in exported_html

            # Laser pointer activates SVG trail on pointer move
            page.locator('.ex-pill-laser').click()
            expect(page.locator('.ex-laser-overlay')).to_be_visible()
            page.mouse.move(400, 300)
            page.mouse.move(460, 340)
            expect(page.locator('.ex-laser-dot')).to_be_visible()

            # Canvas tour closes modal and presents frames directly on #canvas
            page.get_by_role('button', name='Canvas tour').click()
            expect(page.locator('#result-dialog')).to_be_hidden()
            expect(page.locator('body.ex-canvas-presenting')).to_have_count(1)
            expect(page.locator('.ex-canvas-frame')).to_be_visible()
            expect(page.locator('body > .ex-pill')).to_be_visible()
            page.locator('body > .ex-pill').get_by_role('button', name='Exit').click()
            expect(page.locator('body.ex-canvas-presenting')).to_have_count(0)

            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=5)
