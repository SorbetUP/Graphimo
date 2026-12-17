import os
import shutil
import socket
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright, expect
from graphimo_core.client import GraphimoClient
from graphimo_core.new import TEMPLATE


def test_navigate_and_present(tmp_path):
    from graphimo_core.canvases import Canvases
    path = Canvases(tmp_path, 1024**2).change('create', 'Example') / 'main.py'
    path.write_text(TEMPLATE.replace('    pass', '    # graphimo:instance 12345678\n    g_example_12345678 = example()\n    pass'))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen([sys.executable, '-m', 'graphimo_core', str(tmp_path), '--port', str(port), '--no-browser'], env=dict(os.environ, HOME=str(tmp_path)))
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
            page.wait_for_function("location.hash.length === 33")
            original_url = page.url
            page.locator('.node-header').dblclick()
            editor = page.locator('.block-code-editor')
            original = editor.input_value()
            editor.fill(original + '\ninvalid(')
            page.reload()
            expect(editor).to_have_value(original + '\ninvalid(')
            assert 'invalid(' not in path.read_text()
            from graphimo_core.client import Canvas
            agent = Canvas("reviewer", port)
            updated = original.replace("value * 2", "value * 3")
            assert updated != original
            agent.apply("edit/function", name="example", instance_id="12345678",
                        source=updated, expected_source=original)
            page.reload()
            expect(editor).to_have_value(updated)
            assert "value * 3" in path.read_text() and "invalid(" not in path.read_text()
            page.locator('.draft-recovery summary').click()
            expect(page.get_by_label('Previous local draft')).to_have_value(original + '\ninvalid(')
            page.get_by_text('Select text', exact=True).click()
            assert page.evaluate('document.activeElement.selectionEnd') == len(original + '\ninvalid(')
            page.keyboard.press('Escape')
            page.wait_for_function("Object.keys(localStorage).some(k => k.startsWith('graphimo-viewport:'))")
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
            page.get_by_label('Move example', exact=True).press('ArrowRight')
            expect(page.locator('#result-body .selected-output').first).to_have_css('transform','matrix(1, 0, 0, 1, 8, 0)')
            page.get_by_text('Preview Markdown').click()
            expect(page.locator('#result-body .notebook-html')).to_contain_text('Automation')
            page.get_by_text('Full screen', exact=True).click()
            expect(page.locator('html:fullscreen')).to_have_count(1)
            expect(page.locator('#result-body .notebook-html')).to_contain_text('Automation')
            page.get_by_label('Next view').click()
            expect(page.locator('#result-title')).to_contain_text('Second')
            page.get_by_text('Exit full screen', exact=True).click()
            expect(page.locator('html:fullscreen')).to_have_count(0)
            page.get_by_label('Previous view').click()
            with page.expect_response('**/api/addon-action/presentation') as saved:
                page.get_by_role('button', name='Save to project').click()
            assert saved.value.ok
            page.locator('#result-close').click()
            page.evaluate("localStorage.clear()")
            page.reload()
            page.locator('#more-btn').click()
            page.get_by_role('button', name='Presentation').click()
            expect(page.get_by_label('View caption')).to_have_value('Automation')
            expect(page.locator('#result-body .selected-output').first).to_have_css('transform','matrix(1, 0, 0, 1, 8, 0)')
            page.locator('#result-close').click()
            page.locator('#more-btn').click()
            page.get_by_role('button', name='Canvases').click()
            page.get_by_role('button', name='New canvas').click()
            lib = tmp_path / 'Lab/.components'
            lib.mkdir(parents=True)
            (lib / 'normalize.py').write_text('def normalize():\n    return 17\n')
            page.locator('#ask-input').fill('Lab/Automation')
            with page.expect_navigation():
                page.locator('#ask-confirm').click()
            page.locator('#add-tool').click()
            page.locator('#search').fill('normalize')
            expect(page.locator('.palette-card').filter(has_text='Independent copy')).to_be_visible()
            page.locator('.palette-card').filter(has_text='Shared import').click()
            expect(page.locator('.node')).to_have_count(1)
            assert 'from shared_normalize import normalize' in (tmp_path / 'Lab/Automation/main.py').read_text()
            page.locator('#more-btn').click()
            page.get_by_role('button', name='Canvases').click()
            expect(page.locator('#result-title')).to_have_text('Lab/Automation')
            assert page.url != original_url
            page.get_by_placeholder('Find a canvas or folder').fill('Example')
            page.get_by_role('button', name='Preview', exact=True).click()
            expect(page.locator('.canvas-preview')).to_contain_text('def example')
            page.locator('.preview-flow button').click()
            expect(page.locator('#result-title')).to_have_text('Lab/Automation')
            page.get_by_placeholder('Find a canvas or folder').fill('')
            page.locator('.canvas-sidebar input[type=file]').set_input_files(str(path))
            page.locator('#ask-input').fill('Imported/Single')
            page.locator('#ask-confirm').click()
            expect(page.get_by_role('button', name='Single', exact=True)).to_be_visible()
            assert (tmp_path/'Imported/Single/main.py').read_bytes() == path.read_bytes()
            page.get_by_placeholder('Find a canvas or folder').fill('Example')
            with page.expect_navigation():
                page.get_by_role('button', name='Example', exact=True).click()
            expect(page.locator('.node')).to_have_count(1)
            page.locator('#more-btn').click()
            page.get_by_role('button', name='Addons', exact=True).click()
            folder = tmp_path / 'local addon'
            folder.mkdir()
            (folder / 'manifest.json').write_text('{"id":"local.test","entrypoint":"./addon.py"}')
            (folder / 'addon.py').write_text("id='local.test'")
            page.get_by_text('Add local folder', exact=True).click()
            page.locator('#ask-input').fill(str(folder))
            page.locator('#ask-confirm').click()
            expect(page.locator('#ask-confirm')).to_have_text('Trust folder')
            page.locator('#ask-confirm').click()
            expect(page.get_by_text(str(folder), exact=True)).to_be_visible()
            check = [sys.executable, '-c', "from graphimo_core.addons import discover;print('local.test' in discover()[0])"]
            assert subprocess.check_output(check, env=dict(os.environ, HOME=str(tmp_path))).strip() == b'True'
            page.get_by_text('Remove folder', exact=True).click()
            page.locator('#ask-confirm').click()
            expect(page.get_by_text('Remove folder', exact=True)).to_have_count(0)
            assert subprocess.check_output(check, env=dict(os.environ, HOME=str(tmp_path))).strip() == b'False'
            assert (folder / 'addon.py').exists()
            page.get_by_label('presentation', exact=True).uncheck()
            with page.expect_response('**/api/addon-settings') as response:
                page.get_by_text('Save preferences').click()
            assert response.value.ok
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_dev_reload_and_restart(tmp_path):
    from pathlib import Path
    from graphimo_core.canvases import Canvases
    import graphimo_core

    # Only touch the temporary copy of the running frontend.
    shutil.copytree(Path(graphimo_core.__file__).parent, tmp_path/'graphimo_core',
                    ignore=shutil.ignore_patterns('__pycache__'))
    workspace = tmp_path/'projects'
    workspace.mkdir()
    path = Canvases(workspace, 1024**2).change('create', 'Example') / 'main.py'
    other = Canvases(workspace, 1024**2).change('create', 'Other') / 'main.py'
    other.write_text(TEMPLATE.replace('    pass', '''    # graphimo:instance 11111111
    g_example_11111111 = example()
    # graphimo:instance 22222222
    g_example_22222222 = example(value=g_example_11111111)
    pass'''))
    from graphimo_core.project import Project
    saved = Project(other)
    try:
        saved.set_layout('11111111', -200, -100)
        saved.set_layout('22222222', -200, 200)
        saved.run()
        saved.worker.join(30)
        assert saved.state['22222222']['status'] == 'valid'
    finally:
        saved.close()
    collection = Canvases(workspace, 1024**2)
    for i in range(128):
        collection.change('duplicate', 'Other', f'Runs/Copy{i}')
    assert len(list(collection.names())) == 130
    gate = path.parent / 'hold'
    path.write_text(TEMPLATE.replace('return value * 2', '''import os, time
    for _ in range(300):
        if not os.path.exists("hold"):
            break
        time.sleep(.05)
    print("persisted output")
    return os.getpid()''')
                    .replace('    pass', '    # graphimo:instance 12345678\n    g_example_12345678 = example()\n    pass'))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'

    def start():
        return subprocess.Popen([sys.executable, '-m', 'graphimo_core', str(workspace), '--dev',
                                 '--no-addons', '--no-browser', '--port', str(port)], cwd=tmp_path)

    def connect():
        for _ in range(150):
            try:
                return GraphimoClient(url)
            except OSError:
                time.sleep(.1)
        raise TimeoutError('server')

    proc = start()
    try:
        client = connect()
        client.run()
        pid = client.wait()['instances'][0]['runtime']['ports'][0]['text']
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or shutil.which('chromium'))
            page = browser.new_page()
            page.goto(url)
            page.locator('.node-heading').click()
            expect(page.locator('.node.selected')).to_have_count(1)
            page.mouse.move(70, 70)
            camera = page.locator('#world')
            before = camera.evaluate("el => el.style.transform")
            page.mouse.wheel(27, 8)
            page.wait_for_function("() => document.querySelector('#world').style.transform !== " + repr(before))
            moved = camera.evaluate("el => el.style.transform")
            address = page.url
            with (tmp_path/'graphimo_core/web/app.js').open('a') as js:
                js.write("\ndocument.body.dataset.updated = 'yes';\n")
            page.reload()
            expect(page.locator('body')).to_have_attribute('data-updated', 'yes')
            assert camera.evaluate("el => el.style.transform") == moved
            expect(page.locator('.node.selected')).to_have_count(1)
            gate.touch()
            client.run(force=True)
            page.reload()
            expect(page.locator('#stop')).to_be_enabled()
            page.locator('#more-btn').click()
            page.get_by_role('button', name='Canvases').click()
            page.get_by_role('button', name='Other', exact=True).click()
            expect(page.locator('.preview-flow button')).to_have_count(2)
            expect(page.locator('.preview-flow path')).to_have_count(1)
            cards = page.locator('.preview-flow button')
            assert cards.first.bounding_box()['x'] == cards.last.bounding_box()['x']
            cards.last.click()
            expect(page.locator('.preview-history')).to_contain_text('4.0')
            page.get_by_role('button', name='Auto layout').click()
            assert cards.first.bounding_box()['x'] < cards.last.bounding_box()['x']
            assert client.state()['busy']
            gate.unlink()
            page.locator('#result-close').click()
            assert client.wait()['instances'][0]['runtime']['ports'][0]['text'] == pid
            proc.terminate()
            proc.wait(timeout=15)
            proc = start()
            client = connect()
            page.reload()
            expect(page.locator('.node.selected')).to_have_count(1)
            assert page.url == address
            runtime = client.state()['instances'][0]['runtime']
            assert runtime['status'] != 'valid'
            assert runtime['ports'][0]['text'] == pid
            expect(page.locator('.node .saved-output')).to_contain_text('persisted output')
            expect(page.locator('.node .saved-label')).to_contain_text('Saved')
            assert len(client.experiments()) == 2
            page.locator('#more-btn').click()
            page.get_by_role('button', name='Canvases').click()
            page.get_by_placeholder('Find a canvas or folder').fill('Copy127')
            page.get_by_role('button', name='Copy127', exact=True).click()
            expect(page.locator('.node')).to_have_count(2)
            copy_url = page.url
            assert copy_url != address
            for _ in range(2):
                page.go_back()
                expect(page.locator('.node .saved-output')).to_contain_text('persisted output')
                assert page.url == address
                page.go_forward()
                expect(page.locator('.node')).to_have_count(2)
                assert page.url == copy_url
            page.goto(address)
            expect(page.locator('.node .saved-output')).to_contain_text('persisted output')
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=15)


def test_local_component_lifecycle(tmp_path):
    """Use a real trusted folder without touching the developer's registry."""
    project = tmp_path / 'demo.py'
    project.write_text(TEMPLATE)
    folder = tmp_path / 'tools'
    blocks = folder / 'blocks'
    blocks.mkdir(parents=True)
    (folder / 'manifest.json').write_text('{"id":"local.measure","entrypoint":"./addon.py"}')
    (folder / 'addon.py').write_text("""from pathlib import Path
id = "local.measure"
action = "Measurements"
web_dir = Path(__file__).parent
component_dir = web_dir / 'blocks'
""")
    (blocks / 'measure.py').write_text("def measure():\n    return 42\n")
    action = folder / 'action.js'
    def update(title):
        action.write_text("""export function open({dialog, title, body}) {
            title.textContent = '%s';
            body.textContent = 'Local addon';
            dialog.showModal();
        }""" % title)
    update('First version')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'

    def start():
        proc = subprocess.Popen([sys.executable, '-m', 'graphimo_core', str(project),
            '--dev', '--no-browser', '--port', str(port)], env=dict(os.environ, HOME=str(tmp_path)))
        for _ in range(150):
            try:
                GraphimoClient(url)
                return proc
            except OSError:
                time.sleep(.1)
        proc.terminate()
        proc.wait(timeout=10)
        raise TimeoutError('server')

    proc = start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or shutil.which('chromium'))
            page = browser.new_page()
            page.goto(url)
            def menu(name):
                page.locator('#more-btn').click()
                page.get_by_role('button', name=name, exact=True).click()

            menu('Addons')
            page.get_by_text('Add local folder', exact=True).click()
            page.locator('#ask-input').fill(str(folder))
            page.locator('#ask-confirm').click()
            expect(page.locator('#ask-confirm')).to_have_text('Trust folder')
            page.locator('#ask-confirm').click()
            expect(page.get_by_text('Remove folder', exact=True)).to_be_visible()
            proc.terminate()
            proc.wait(timeout=15)
            proc = start()
            page.reload()
            menu('Measurements')
            expect(page.locator('#result-title')).to_have_text('First version')
            page.locator('#result-close').click()
            page.locator('#add-tool').click()
            page.locator('#search').fill('measure')
            page.locator('.palette-card').filter(has_text='Addon · local.measure').click()
            expect(page.locator('.node')).to_have_count(1)
            assert 'def measure()' in project.read_text()
            client = GraphimoClient(url)
            client.run()
            result = client.wait()['instances'][0]['runtime']
            assert result['status'] == 'valid' and result['ports'][0]['text'] == '42'
            update('Updated version')
            menu('Addons')
            with page.expect_navigation():
                page.get_by_text('Reload interface', exact=True).click()
            menu('Measurements')
            expect(page.locator('#result-title')).to_have_text('Updated version')
            page.locator('#result-close').click()
            menu('Addons')
            page.get_by_label('local.measure', exact=True).uncheck()
            with page.expect_response('**/api/addon-settings') as response:
                page.get_by_text('Save preferences').click()
            assert response.value.ok
            proc.terminate()
            proc.wait(timeout=15)
            proc = start()
            page.reload()
            expect(page.locator('.node')).to_have_count(1)
            menu('Addons')
            expect(page.get_by_label('local.measure', exact=True)).not_to_be_checked()
            expect(page.get_by_text('Measurements', exact=True)).to_have_count(0)
            client = GraphimoClient(url)
            assert 'Addon · local.measure' not in client._request('library')
            client.run(force=True)
            assert client.wait()['instances'][0]['runtime']['ports'][0]['text'] == '42'
            page.get_by_text('Remove folder', exact=True).click()
            page.locator('#ask-confirm').click()
            expect(page.get_by_text('Remove folder', exact=True)).to_have_count(0)
            assert action.exists()
            subprocess.run([sys.executable, '-I', '-S', str(project)], check=True)
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=15)
