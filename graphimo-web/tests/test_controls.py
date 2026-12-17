"""A control is a block's output, not a knob glued to a variable.

The block declares a slider and returns it; the card displays it where outputs
are displayed; moving it changes the value the kernel holds and reruns what
depends on it — without rerunning the block that declared it.
"""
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

from graphimo_core.project import Project

ROOT = Path(__file__).parents[1]

NOTEBOOK = '''"""A tuned experiment."""


# graphimo:node
def tune():
    from graphimo_core.controls import slider
    return slider('rate', 0.0, 1.0, 0.30, step=0.01)


# graphimo:node
def scaled(control):
    return round(control.value * 100, 2)


if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 1a2b3c4d
    g_tune_1a2b3c4d = tune()
    # graphimo:instance 2a2b3c4d
    g_scaled_2a2b3c4d = scaled(control=g_tune_1a2b3c4d)
    pass
    # graphimo:end
'''

CONTROL = 'application/vnd.graphimo.control+json'


@pytest.fixture
def project(tmp_path):
    path = tmp_path / 'tuned.py'
    path.write_text(NOTEBOOK, encoding='utf-8')
    instance = Project(path)
    yield instance
    instance.close()


def run(project, *args, **kwargs):
    project.run(*args, **kwargs)
    project.worker.join(45)
    assert not project.worker.is_alive()
    assert not project.notice, project.notice


def node(project, function):
    return next(n for n in project.view()['instances'] if n['function'] == function)


def control_of(project, function='tune'):
    outputs = node(project, function)['runtime']['outputs']
    return next(o[CONTROL] for o in outputs if CONTROL in o)


def test_the_slider_is_part_of_the_output(project):
    run(project)
    bundle = control_of(project)
    assert bundle['kind'] == 'slider'
    assert bundle['name'] == 'rate'
    assert (bundle['min'], bundle['max'], bundle['value']) == (0.0, 1.0, 0.3)
    assert bundle['step'] == 0.01
    outputs = node(project, 'tune')['runtime']['outputs']
    assert any(CONTROL in o for o in outputs)
    from graphimo_core.controls import slider
    assert 'rate = 0.3' in slider('rate', 0.0, 1.0, 0.30, step=0.01)._repr_mimebundle_()['text/plain']


def test_moving_the_control_changes_the_value_downstream_reads(project):
    run(project)
    assert node(project, 'scaled')['runtime']['ports'][0]['text'].strip() == '30.0'
    project.set_control('1a2b3c4d', 'rate', 0.72)
    project.worker.join(45)
    assert not project.worker.is_alive()
    assert node(project, 'scaled')['runtime']['ports'][0]['text'].strip() == '72.0'
    assert not node(project, 'scaled')['runtime']['iteration']['same_inputs']
    previous = project.history['2a2b3c4d'][0]
    project.restore('2a2b3c4d', previous['id'])
    assert node(project, 'scaled')['runtime']['status'] == 'stale'


def test_moving_the_control_does_not_rerun_the_block_that_declared_it(project):
    run(project)
    before = node(project, 'tune')['runtime']['iteration']['runs']
    project.set_control('1a2b3c4d', 'rate', 0.5)
    project.worker.join(45)
    assert node(project, 'tune')['runtime']['iteration']['runs'] == before, 'the declaring block only produced the widget'
    assert node(project, 'scaled')['runtime']['iteration']['runs'] == 2


def test_the_displayed_value_follows_the_control(project):
    run(project)
    project.set_control('1a2b3c4d', 'rate', 0.9)
    project.worker.join(45)
    assert control_of(project)['value'] == 0.9, 'the stored bundle must not snap back'
    assert any('rate = 0.9' in o.get('text/plain', '') for o in node(project, 'tune')['runtime']['outputs'])


def test_a_value_outside_the_bounds_is_clamped_not_accepted(project):
    run(project)
    assert project.set_control('1a2b3c4d', 'rate', 5)['value'] == 1.0
    project.worker.join(45)
    assert project.set_control('1a2b3c4d', 'rate', -3)['value'] == 0.0
    project.worker.join(45)


def test_an_unknown_control_or_node_is_refused(project):
    run(project)
    from graphimo_core.source import GraphError
    with pytest.raises(GraphError):
        project.set_control('1a2b3c4d', 'nope', 1)
    with pytest.raises(GraphError):
        project.set_control('doesnotexist', 'rate', 1)
    with pytest.raises(GraphError):
        project.set_control('1a2b3c4d', 'rate', 'not a number')


def test_the_value_survives_a_kernel_restart(project):
    run(project)
    project.set_control('1a2b3c4d', 'rate', 0.44)
    project.worker.join(45)
    project.reset()
    run(project)
    assert node(project, 'scaled')['runtime']['ports'][0]['text'].strip() == '44.0', (
        'the value a person set must come back with the kernel, not the default')


def test_browser_slider_control(tmp_path):
    path = tmp_path / 'tuned.py'
    path.write_text(NOTEBOOK, encoding='utf-8')
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(path), '--port', str(port), '--no-browser'],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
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
            pytest.fail('Server did not start')

        with sync_playwright() as pw:
            binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser = pw.chromium.launch(
                executable_path=binary,
                headless=True,
                args=['--no-sandbox'] if binary else [],
            )
            page = browser.new_page(viewport={'width': 1280, 'height': 800})
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on(
                'console',
                lambda m: errors.append(f'console {m.type}: {m.text}') if m.type == 'error' else None,
            )
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks localhost navigation; run on desktop.')
                raise

            expect(page.locator('.node')).to_have_count(2)
            page.locator('#node-2a2b3c4d').hover()
            page.locator('#node-2a2b3c4d .node-run').click()
            expect(page.locator('.node[data-status="valid"]')).to_have_count(2, timeout=45000)

            slider = page.locator('#node-1a2b3c4d .node-result input[type="range"][aria-label="rate"]')
            expect(slider).to_be_visible(timeout=5000)
            expect(page.locator('#node-1a2b3c4d .graphimo-control-value')).to_have_text('0.30')
            expect(page.locator('#node-2a2b3c4d .port-value').last).to_contain_text('30.0')

            card_box_before = page.locator('#node-1a2b3c4d').bounding_box()
            slider_box = slider.bounding_box()
            assert card_box_before and slider_box

            # Drag the slider thumb to ~80% of its width.
            start_x = slider_box['x'] + slider_box['width'] * 0.30
            target_x = slider_box['x'] + slider_box['width'] * 0.80
            y = slider_box['y'] + slider_box['height'] / 2
            page.mouse.move(start_x, y)
            page.mouse.down()
            page.mouse.move(target_x, y, steps=6)
            page.mouse.up()

            # Dragging the slider must not drag the card.
            card_box_after = page.locator('#node-1a2b3c4d').bounding_box()
            assert abs(card_box_after['x'] - card_box_before['x']) < 1.0
            assert abs(card_box_after['y'] - card_box_before['y']) < 1.0

            # Wait for the downstream node to finish rerunning with the new value.
            expect(page.locator('#node-2a2b3c4d')).to_have_attribute('data-status', 'valid', timeout=45000)
            expect(page.locator('#node-2a2b3c4d .node-iteration')).to_contain_text('×2', timeout=45000)
            expect(page.locator('#node-1a2b3c4d .node-iteration')).to_contain_text('×1')

            new_slider_val = float(slider.input_value())
            assert new_slider_val > 0.6
            expected_scaled = str(round(new_slider_val * 100, 2))
            expect(page.locator('#node-2a2b3c4d .port-value').last).to_contain_text(expected_scaled)
            page.locator('#node-2a2b3c4d .node-heading').click()
            page.keyboard.press('Control+a')
            page.locator('#node-2a2b3c4d .node-heading').click(button='right')
            page.get_by_role('button', name='View selected outputs').click(timeout=3000)
            panel = page.locator('#result-body')
            expect(panel).to_contain_text(expected_scaled)
            panel.get_by_role('slider').press('Home')
            expect(panel.locator('.selected-output').last).to_contain_text('0.0', timeout=10000)
            expect(panel.get_by_role('slider')).to_have_value('0')
            page.locator('#save-view').click()
            page.locator('#ask-input').fill('Study')
            page.locator('#ask-confirm').click()
            expect(page.locator('#result-title')).to_have_text('Study')
            page.reload()
            page.locator('#more-btn').click()
            page.locator('#saved-views').click()
            page.get_by_role('button', name='Study · 2/2').click()
            expect(panel.get_by_role('slider')).to_have_value('0')
            page.keyboard.press('Escape')
            page.locator('#node-2a2b3c4d .node-heading').click(button='right')
            page.locator('#context-clear').click()
            page.locator('#node-2a2b3c4d .node-heading').click(button='right')
            page.get_by_role('button', name='Run history').click()
            expect(page.locator('.artifact-snapshot')).to_have_count(3)
            assert not errors, errors
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_branch_restores_slider_and_dependent_values(project):
    from graphimo_core import experiments
    run(project)
    project.set_control('1a2b3c4d', 'rate', .72)
    project.worker.join(30)
    key = project.read_json('run-head.json', None)
    project.set_control('1a2b3c4d', 'rate', .47)
    project.worker.join(30)
    result = experiments.checkout(project, key, project.revision, True)
    assert not result['skipped'], result
    assert control_of(project)['value'] == .72
    assert node(project,'scaled')['runtime']['status'] == 'valid'
    project.edit('undo', {})
    run(project)
    assert control_of(project)['value'] == .47


def test_control_undo_moves_head_and_clears_kernel_defaults(project):
    run(project)
    first = project.read_json('run-head.json', None)
    project.set_control('1a2b3c4d', 'rate', .86)
    project.worker.join(30)
    second = project.read_json('run-head.json', None)
    project.edit('undo', {})
    assert project.controls == {} and project.read_json('run-head.json', None) == first
    project.edit('redo', {})
    assert project.controls == {'rate':.86} and project.read_json('run-head.json', None) == second
    project.edit('undo', {})
    run(project)
    assert control_of(project)['value'] == .3


def test_previous_slider_import_and_checkpoint(tmp_path):
    from graphimo_core.kernel_support import restore
    from graphimo_core.migrate import migrate
    from graphimo_core.new import TEMPLATE
    from graphimo_core.controls import Slider
    path = tmp_path/'old.py'
    old = TEMPLATE.replace('    return value * 2', '    from graphimo_web.controls import slider\n    return slider("rate", 0, 10, value)')
    path.write_text(old)
    assert migrate(path)
    assert not migrate(path)
    assert 'from graphimo_core.controls' in path.read_text()
    project = Project(path)
    try:
        project.edit('undo', {})
        assert path.read_text() == old
    finally:
        project.close()
    import pickle
    checkpoint = tmp_path/'old.pkl'
    raw = pickle.dumps(Slider('rate', 0, 10, 4), protocol=2)
    checkpoint.write_bytes(raw.replace(b'graphimo_core.controls', b'graphimo_web.controls'))
    result = {}
    restore(result, 'x', checkpoint)
    assert result['x'].value == 4

def test_migrated_slider_runs_standalone(tmp_path):
    import subprocess, sys
    from graphimo_core.migrate import migrate
    from graphimo_core.new import TEMPLATE
    path = tmp_path / 'old.py'
    path.write_text(TEMPLATE.replace('    return value * 2', '    from graphimo_web.controls import slider as tune\n    return tune("rate", 0, 10, value).value'))
    assert migrate(path)
    assert not migrate(path)
    subprocess.run([sys.executable, '-I', '-S', '-c',
                    "import runpy,sys; assert runpy.run_path(sys.argv[1])['example'](3) == 3", str(path)], check=True)

def test_server_backs_up_before_automatic_migration(tmp_path):
    from graphimo_core.server import create_app
    from graphimo_core.new import TEMPLATE
    path = tmp_path / 'old.py'
    old = TEMPLATE.replace('    return value * 2', '    from graphimo_web.controls import slider\n    return slider("rate", 0, 10, value)')
    path.write_text(old)
    for _ in range(2):
        project = Project(path)
        try:
            create_app(project)
            assert 'graphimo_web' not in path.read_text()
            assert [f.read_text() for f in project.meta.glob('before-rename-*')] == [old]
        finally:
            project.close()

def test_isolated_control_does_not_schedule_run(project):
    project.edit('delete', {'id':'2a2b3c4d'})
    run(project)
    head = project.read_json('run-head.json', None)
    worker = project.worker
    project.set_control('1a2b3c4d', 'rate', .55)
    assert project.worker is worker
    assert project.read_json('run-head.json', None) == head
    assert control_of(project)['value'] == .55
