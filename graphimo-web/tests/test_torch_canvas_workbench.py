"""Playwright verification for the Torch Canvas 3-pane workbench."""
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

from graphimo_web.extensions import ExtensionManager
from graphimo_web.project import Project


ROOT = Path(__file__).parents[1]


def _start_server(notebook: Path) -> tuple[subprocess.Popen, str]:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_web', str(notebook), '--port', str(port), '--no-browser'],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f'http://127.0.0.1:{port}'
    for _ in range(100):
        try:
            urllib.request.urlopen(url, timeout=0.5).close()
            return process, url
        except OSError:
            time.sleep(0.1)
    process.terminate()
    process.wait(timeout=5)
    pytest.fail('Graphimo Web server did not start')


def test_torch_canvas_three_pane_workbench_live_code_and_breadcrumbs(tmp_path):
    notebook = tmp_path / 'torch-canvas-workbench.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', notebook)
    project = Project(notebook)
    try:
        ExtensionManager(project).create(
            'pytorch.model',
            'LlamaWorkbench',
            {'template': 'llama_causal_lm_small'},
        )
    finally:
        project.close()

    process, url = _start_server(notebook)
    try:
        with sync_playwright() as playwright:
            binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser = playwright.chromium.launch(
                executable_path=binary,
                headless=True,
                args=['--no-sandbox'] if binary else [],
            )
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks localhost navigation; run on desktop.')
                raise

            meta = page.locator('.node[data-kind="meta"]').first
            expect(meta).to_be_visible()
            meta.hover()
            meta.locator('.node-open').click()
            expect(page.locator('#meta-dialog')).to_be_visible()

            # 1. 2-pane ByHand layout visible on desktop open; #meta-left and #meta-right hidden by default.
            expect(page.locator('#meta-left')).to_be_hidden()
            expect(page.locator('#meta-library')).to_have_attribute('aria-expanded', 'false')
            expect(page.locator('#meta-work')).to_be_visible()
            expect(page.locator('#meta-code-pane')).to_be_visible()
            expect(page.locator('#meta-right')).to_be_hidden()

            # 5. Shape status displays "shapes OK" on a valid model, and parameter count badge is shown.
            expect(page.locator('#meta-shape-status')).to_have_text('shapes OK')
            param_badge = page.locator('#meta-param-count')
            expect(param_badge).to_be_visible()
            expect(param_badge).to_contain_text('params')
            initial_params_title = param_badge.get_attribute('title')

            # 6. Typed Torch-Canvas layer nodes on root forward graph.
            expect(page.locator('.meta-layer[data-node-type="io"]').first).to_be_visible()
            linear_card = page.locator('.meta-layer[data-node-type="linear"]').first
            expect(linear_card).to_be_visible()
            expect(linear_card.locator('.layer-dims')).to_be_visible()
            expect(page.locator('.meta-layer[data-node-type="norm"]').first).to_be_visible()
            composite_card = page.locator('.meta-layer[data-node-type="composite"]').first
            expect(composite_card).to_be_visible()

            # 3. Click + Add (#meta-library) to open #meta-left, then search & category tabs filter components.
            page.locator('#meta-library').click()
            expect(page.locator('#meta-left')).to_be_visible()
            norms_tab = page.locator('#meta-left .meta-category-tabs button', has_text='Norms')
            norms_tab.click()
            expect(norms_tab).to_have_attribute('aria-selected', 'true')
            expect(page.locator('#meta-left .meta-palette-chip')).to_contain_text(['RMSNorm'])
            expect(page.locator('#meta-left .meta-palette-chip', has_text='relu')).to_have_count(0)

            activations_tab = page.locator('#meta-left .meta-category-tabs button', has_text='Activations')
            activations_tab.click()
            expect(page.locator('#meta-left .meta-palette-chip')).to_contain_text(['ReLU', 'GELU', 'SiLU'])

            layers_tab = page.locator('#meta-left .meta-category-tabs button', has_text='Layers')
            layers_tab.click()
            expect(page.locator('#meta-left .meta-palette-chip')).to_contain_text(['Linear'])

            page.locator('#meta-left .meta-category-tabs button', has_text='All').click()
            page.locator('#meta-search').fill('softmax')
            expect(page.locator('#meta-left .meta-palette-chip')).to_have_count(1)
            expect(page.locator('#meta-left .meta-palette-chip')).to_have_text('Softmax')
            page.locator('#meta-search').fill('')

            # 2. Live PyTorch code updates immediately when editing a parameter
            #    or adding a layer from #meta-left.
            code_pane = page.locator('#meta-code-pane')
            initial_code = code_pane.inner_text()
            expect(code_pane.locator('.meta-code-line').first).to_be_visible()

            # Edit an external parameter in #meta-left Parameters tab and verify live code updates.
            page.locator('#meta-left button[role="tab"]', has_text='Parameters').click()
            param_panel = page.locator('#meta-panel-parameters')
            expect(param_panel).to_be_visible()
            first_param_input = param_panel.locator('input').first
            expect(first_param_input).to_be_visible()
            original_val = first_param_input.input_value()
            updated_val = str(int(original_val) + 8) if original_val.isdigit() else '64'
            first_param_input.fill(updated_val)
            first_param_input.press('Enter')
            expect(code_pane).to_contain_text(updated_val)
            after_param_code = code_pane.inner_text()
            expect(page.locator('#meta-shape-status')).to_have_text('shapes OK')

            # Switch back to Layers tab and add a layer from #meta-left; code pane updates immediately.
            page.locator('#meta-tab-layers').click()
            page.locator('#meta-left .meta-palette-chip', has_text='relu').first.click()
            expect(page.locator('.meta-layer', has_text='relu')).to_have_count(1)
            expect(code_pane).not_to_have_text(after_param_code)

            # Diagnostic banner sits inside #meta-work below #meta-breadcrumbs and never overlaps #meta-left or #meta-code-pane.
            diag_banner = page.locator('#meta-diagnostics')
            expect(diag_banner).to_be_visible()
            diag_box = diag_banner.bounding_box()
            left_box = page.locator('#meta-left').bounding_box()
            code_box = code_pane.bounding_box()
            crumb_box = page.locator('#meta-breadcrumbs').bounding_box()
            assert diag_box is not None and left_box is not None and code_box is not None and crumb_box is not None
            assert diag_box['x'] >= left_box['x'] + left_box['width']
            assert diag_box['x'] + diag_box['width'] <= code_box['x']
            assert diag_box['y'] >= crumb_box['y'] + crumb_box['height']

            # Undo adding the disconnected layer so the model returns to valid "shapes OK" state.
            page.locator('#meta-undo').click()
            expect(page.locator('.meta-layer', has_text='relu')).to_have_count(0)
            expect(page.locator('#meta-shape-status')).to_have_text('shapes OK')
            expect(code_pane.locator('.meta-code-line').first).to_be_visible()

            # Clicking Inspector reveals #meta-right and hides #meta-code-pane.
            page.locator('#meta-inspector').click()
            expect(page.locator('#meta-right')).to_be_visible()
            expect(page.locator('#meta-code-pane')).to_be_hidden()

            # Close Inspector to restore 3-pane view.
            page.locator('#meta-inspector').click()
            expect(page.locator('#meta-right')).to_be_hidden()
            expect(page.locator('#meta-code-pane')).to_be_visible()

            # 4. Breadcrumbs navigate into a group scope and back to forward.
            breadcrumbs = page.locator('#meta-breadcrumbs')
            expect(breadcrumbs).to_contain_text('LlamaWorkbench')
            expect(breadcrumbs).to_contain_text('forward')

            page.locator('.meta-layer .meta-open-group').first.click()
            back_link = breadcrumbs.locator('.meta-crumb-link')
            expect(back_link).to_be_visible()
            expect(breadcrumbs).to_contain_text('group:')

            back_link.click()
            expect(breadcrumbs.locator('.meta-crumb-link')).to_have_count(0)
            expect(breadcrumbs).to_contain_text('forward')

            # Double-clicking a composed block also drills into the group scope.
            page.locator('.meta-layer[data-node-type="composite"]').first.dblclick()
            expect(breadcrumbs.locator('.meta-crumb-link')).to_be_visible()
            expect(breadcrumbs).to_contain_text('group:')
            expect(page.locator('.meta-layer[data-node-type="activation"][data-kind="silu"]').first).to_contain_text('σ · SiLU')
            expect(page.locator('.meta-layer[data-node-type="activation"][data-kind="softmax"]').first).to_contain_text('Softmax')
            expect(page.locator('.meta-layer[data-node-type="op"] .meta-op-glyph').first).to_be_visible()
            expect(param_badge).not_to_have_attribute('title', initial_params_title)
            breadcrumbs.locator('.meta-crumb-link').click()
            expect(breadcrumbs.locator('.meta-crumb-link')).to_have_count(0)
            expect(breadcrumbs).to_contain_text('forward')

            # 7. ByHand semantic zoom tiers: overview (<0.7) -> normal (0.7..1.25) -> detail (>=1.25).
            work = page.locator('#meta-work')
            nodes = page.locator('#meta-nodes')
            for _ in range(8):
                if work.get_attribute('data-zoom-tier') == 'overview':
                    break
                page.locator('#meta-zoom-out').click()
            expect(work).to_have_attribute('data-zoom-tier', 'overview')
            expect(nodes).to_have_attribute('data-zoom-tier', 'overview')
            expect(linear_card.locator('.port-name').first).to_be_hidden()
            expect(linear_card.locator('.meta-layer-detail')).to_be_hidden()

            for _ in range(8):
                if work.get_attribute('data-zoom-tier') == 'normal':
                    break
                page.locator('#meta-zoom-in').click()
            expect(work).to_have_attribute('data-zoom-tier', 'normal')
            expect(nodes).to_have_attribute('data-zoom-tier', 'normal')
            expect(linear_card.locator('.meta-layer-detail')).to_be_hidden()

            # Double-clicking a non-composite layer zooms to 140% (detail tier) and reveals .meta-layer-detail.
            linear_card.dblclick()
            expect(work).to_have_attribute('data-zoom-tier', 'detail')
            expect(nodes).to_have_attribute('data-zoom-tier', 'detail')
            expect(page.locator('#meta-zoom-level')).to_have_text('140%')
            expect(linear_card.locator('.meta-layer-detail')).to_be_visible()
            expect(linear_card.locator('.meta-layer-detail')).to_contain_text('params')

            # 8. Bidirectional Code <-> Diagram highlighting.
            linear_card.click()
            highlighted_lines = code_pane.locator('.meta-code-line.is-highlighted')
            expect(highlighted_lines.first).to_be_attached()
            page.locator('#meta-inspector').click()
            expect(code_pane).to_be_visible()
            expect(highlighted_lines.first).to_be_visible()
            highlighted_lines.first.hover()
            expect(page.locator('.meta-layer.is-code-hovered').first).to_be_visible()
            assert linear_card.evaluate('el => el.classList.contains("is-code-hovered")')

            page.set_viewport_size({'width': 800, 'height': 900})
            expect(page.locator('#meta-code-pane')).to_be_hidden()
            page.locator('#meta-code-toggle').click()
            expect(page.locator('#meta-code-pane')).to_be_visible()
            expect(page.locator('#meta-code-toggle')).to_have_attribute('aria-expanded', 'true')
            page.locator('#meta-code-toggle').click()
            expect(page.locator('#meta-code-pane')).to_be_hidden()
            assert errors == []
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=5)
