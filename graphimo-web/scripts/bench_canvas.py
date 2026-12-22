"""Chromium benchmark. Run with python scripts/bench_canvas.py [count]."""
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil
from playwright.sync_api import sync_playwright, expect
from graphimo_core.client import GraphimoClient
from graphimo_core.new import TEMPLATE


def measure(count, folder):
    path = folder / 'demo.py'
    calls = []
    edges = 0
    for i in range(count):
        args = [f'{arg}=g_example_{i-j:08x}' for j, arg in enumerate(('value', 'extra'), 1) if i >= j]
        edges += len(args)
        calls.append(f'    # graphimo:instance {i:08x}\n    g_example_{i:08x} = example({", ".join(args)})\n')
    program = TEMPLATE.replace('value: float = 1.0', 'value: float = 1.0, extra: float = 0.0')
    path.write_text(program.replace('value * 2', 'value + extra').replace('    pass', ''.join(calls) + '    pass'))
    print(count, 'nodes', edges, 'edges')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    server = subprocess.Popen([sys.executable, '-m', 'graphimo_core', str(path), '--no-addons',
                               '--port', str(port), '--no-browser'], stdout=subprocess.DEVNULL)
    try:
        url = f'http://127.0.0.1:{port}'
        for _ in range(150):
            try:
                GraphimoClient(url)
                break
            except OSError:
                time.sleep(.1)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=shutil.which('chromium'))
            page = browser.new_page()
            start = time.perf_counter()
            page.goto(url)
            expect(page.locator('.node')).to_have_count(count, timeout=30000)
            expect(page.locator('#edges .wire')).to_have_count(edges, timeout=60000)
            print('load ms', round(1000*(time.perf_counter()-start)))
            print('js heap MiB', page.evaluate("performance.memory.usedJSHeapSize/1048576"))
            print('server MiB', psutil.Process(server.pid).memory_info().rss/2**20)
            print('pan ms/frame', page.evaluate("""async () => {
                const canvas = document.querySelector('#canvas');
                const start = performance.now();
                for(let i=0; i<60; i++) {
                    canvas.dispatchEvent(new WheelEvent('wheel',{deltaX:3,bubbles:true,cancelable:true}));
                    await new Promise(requestAnimationFrame);
                }
                return (performance.now()-start)/60;
            }"""))
            print('zoom ms/frame', page.evaluate('''async () => {
                const canvas = document.querySelector('#canvas');
                const start = performance.now();
                for(let i=0; i<30; i++) {
                    canvas.dispatchEvent(new WheelEvent('wheel',{deltaY:i<15?-5:5,ctrlKey:true,bubbles:true,cancelable:true}));
                    await new Promise(requestAnimationFrame);
                }
                return (performance.now()-start)/30;
            }'''))
            start = time.perf_counter()
            page.keyboard.press('Control+a')
            expect(page.locator('.node.selected')).to_have_count(count, timeout=60000)
            print('select all ms', round(1000*(time.perf_counter()-start)))
            browser.close()
    finally:
        server.terminate()
        server.wait()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        measure(int(sys.argv[1]) if len(sys.argv)>1 else 1000, Path(tmp))
