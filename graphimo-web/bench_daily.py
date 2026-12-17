"""Run with python bench_daily.py. Each configuration starts a fresh process."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

SOURCE = """# graphimo:node
def calculate():
    return sum(range(1_000_000))

if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 12345678
    g_calculate_12345678 = calculate()
    pass
    # graphimo:end
"""


def benchmark(mode, folder):
    import psutil
    process = psutil.Process()
    path = folder / 'main.py'
    path.write_text(SOURCE)
    if mode == 'core':
        os.environ['GRAPHIMO_DISABLE_ADDONS'] = '1'
    project = None
    start = time.perf_counter()
    if mode != 'python':
        from graphimo_core.project import Project
        from graphimo_core.extensions import ExtensionManager
        project = Project(path)
        ExtensionManager(project)
    program = compile(SOURCE, str(path), 'exec')
    times = []
    try:
        for i in range(5):
            if project:
                project.run(force=True)
                project.worker.join(60)
                assert project.state['12345678']['ports'][0]['text'] == '499999500000'
                assert not project.busy and project.state['12345678']['status'] == 'valid'
            else:
                ns = {'__name__': '__main__'}
                exec(program, ns)
                assert ns['g_calculate_12345678'] == 499999500000
            times.append(round((time.perf_counter()-start)*1000, 2))
            start = time.perf_counter()
        children = process.children()
        print(json.dumps(dict(mode=mode, times_ms=times, rss_mib=round(process.memory_info().rss/2**20, 1),
                              child_mib=round(sum(c.memory_info().rss for c in children)/2**20, 1),
                              cpu_s=round(sum(process.cpu_times()[:2]), 3),
                              bytes=sum(f.stat().st_size for f in folder.rglob('*') if f.is_file()))))
    finally:
        if project:
            project.close()


if __name__ == '__main__':
    if len(sys.argv) == 1:
        for mode in ('python', 'core', 'addons'):
            subprocess.run([sys.executable, __file__, mode], check=True)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            benchmark(sys.argv[1], Path(tmp))
