import os
import shutil
import socket
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright, expect
from graphimo_core.client import Canvas, GraphimoClient
from urllib.error import HTTPError
import pytest
from graphimo_core.new import TEMPLATE


def test_shared_versions(tmp_path):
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

        def execute():
            client.run('11111111', force=True)
            client.wait(30)
            return next(client.lineage())

        first = execute()
        second = execute()
        assert second['parent'] == first['id']
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or shutil.which('chromium'))
            page = browser.new_page()
            page.set_default_timeout(4500)
            page.goto(url)
            page.locator('#more-btn').click()
            page.locator('#artifacts-action').click()
            details = page.locator('.version-row > button:last-child')
            expect(details).to_have_count(2)
            details.first.click()
            expect(page.locator('.version-editor')).to_be_hidden()
            expect(page.locator('.version-step')).to_have_count(2)
            expect(page.locator('.version-changes')).to_contain_text('Block records')
            page.locator('button.version-step').click()
            expect(page.locator('.version-changes')).to_have_count(0)
            page.locator('button.version-step').click()
            page.get_by_text('Compare with parent', exact=True).click()
            expect(page.locator('.cmp-chip')).to_have_count(2)
            page.locator('#result-close').click()
            details.last.click()
            page.get_by_text('Edit details', exact=True).click()
            page.get_by_label('Version name', exact=True).fill('Baseline')
            page.get_by_label('Notes', exact=True).fill('First trial')
            page.get_by_text('Save details', exact=True).click()
            expect(page.get_by_text('Details saved', exact=True)).to_be_visible()
            assert client.experiment(first['id'])['name'] == 'Baseline'
            agent = Canvas("reviewer", port)
            agent.annotate(list(agent.lineage())[-1], note='Agent note')
            page.get_by_label('Notes', exact=True).fill('Other note')
            page.get_by_text('Save details', exact=True).click()
            expect(page.locator('.version-details [role=status]')).to_contain_text('Annotation changed')
            page.locator('#result-close').click()
            details.last.click()
            third = execute()
            with pytest.raises(HTTPError) as conflict:
                agent.checkout(first['id'])
            assert conflict.value.code == 409
            page.get_by_text('Branch from here', exact=True).click()
            page.locator('#ask-confirm').click()
            expect(page.locator('.version-details [role=status]')).to_contain_text('changed')
            assert next(client.lineage())['id'] == third['id']
            page.locator('#result-close').click()
            page.locator('#refresh-library').click()
            expect(details).to_have_count(3)
            details.last.click()
            expect(page.locator('.version-notes')).to_contain_text('Agent note')
            expect(page.get_by_label('Notes', exact=True)).to_have_value('Agent note')
            page.get_by_label('Restore available outputs without rerunning').check()
            page.get_by_text('Branch from here', exact=True).click()
            page.locator('#ask-confirm').click()
            expect(page.locator('#result-title')).to_contain_text('Current base')
            expect(page.locator('.version-details [role=status]')).to_contain_text('Restored outputs:')
            fourth = execute()
            assert fourth['parent'] == first['id']
            assert [r['id'] for r in client.lineage(third['id'])] == [third['id'], second['id'], first['id']]
            agent.read()
            assert agent.checkout(second['id'])['parent'] == second['id']
            assert next(agent.lineage())['id'] == second['id']
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
