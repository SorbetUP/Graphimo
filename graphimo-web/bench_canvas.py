"""Chromium benchmark. Run with python bench_canvas.py [count]."""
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
    calls = ''.join(f'    # graphimo:instance {i:08x}\n    g_example_{i:08x} = example()\n'
                    for i in range(count))
    path.write_text(TEMPLATE.replace('    pass', calls + '    pass'))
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
            browser.close()
    finally:
        server.terminate()
        server.wait()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        measure(int(sys.argv[1]) if len(sys.argv)>1 else 1000, Path(tmp))
