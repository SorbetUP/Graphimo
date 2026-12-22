"""Run with python scripts/bench_daily.py. Each configuration starts a fresh process."""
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
    short = '--short' in sys.argv
    source = SOURCE
    expected = 499999500000
    if short:
        calls = ''.join(f'    # graphimo:instance {i:08x}\n    g_calculate_{i:08x} = calculate()\n'
                        for i in range(99))
        source = source.replace('    pass', calls + '    pass').replace('1_000_000', '10')
        expected = 45
    path.write_text(source)
    if mode == 'core':
        os.environ['GRAPHIMO_DISABLE_ADDONS'] = '1'
    project = None
    start = time.perf_counter()
    if mode != 'python':
        from graphimo_core.project import Project
        from graphimo_core.extensions import ExtensionManager
        project = Project(path)
        ExtensionManager(project)
    program = compile(source, str(path), 'exec')
    times = []
    try:
        for i in range(5):
            if project:
                project.run(force=True)
                project.worker.join(60)
                assert not project.busy and len(project.state) == (100 if short else 1)
                assert all(row['status'] == 'valid' and row['ports'][0]['text'] == str(expected)
                           for row in project.state.values()), project.notice
            else:
                ns = {'__name__': '__main__'}
                exec(program, ns)
                results = [v for k, v in ns.items() if k.startswith('g_calculate_')]
                assert results == [expected] * (100 if short else 1)
            times.append(round((time.perf_counter()-start)*1000, 2))
            start = time.perf_counter()
        children = process.children()
        idle = {}
        if short:
            for proc in [process, *children]:
                proc.cpu_percent()
            time.sleep(2)
            idle = {str(proc.pid): proc.cpu_percent() for proc in [process, *children]}
        print(json.dumps(dict(mode=mode, idle_cpu_percent=idle, times_ms=times, rss_mib=round(process.memory_info().rss/2**20, 1),
                              child_mib=round(sum(c.memory_info().rss for c in children)/2**20, 1),
                              cpu_s=round(sum(process.cpu_times()[:2]), 3),
                              bytes=sum(f.stat().st_size for f in folder.rglob('*') if f.is_file()))))
    finally:
        if project:
            project.close()


if __name__ == '__main__':
    if len(sys.argv) == 1 or sys.argv[1] == '--short':
        for mode in ('python', 'core', 'addons'):
            subprocess.run([sys.executable, __file__, mode, *sys.argv[1:]], check=True)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            benchmark(sys.argv[1], Path(tmp))
