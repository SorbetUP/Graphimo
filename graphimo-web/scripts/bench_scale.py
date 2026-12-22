"""Reproducible, disposable Core workloads. Run python scripts/bench_scale.py."""
import gc
import json
import os
from pathlib import Path
import statistics
import tempfile
import time

import psutil

from bench_daily import SOURCE
from graphimo_core.canvases import Canvases
from graphimo_core.project import Project


def report(label, started, process, **values):
    print(json.dumps(dict(workload=label, elapsed=round(time.perf_counter()-started, 6),
                          cpu=round(sum(process.cpu_times()[:2]), 3),
                          rss_mib=round(process.memory_info().rss / 2**20, 1),
                          children=len(process.children(recursive=True)), **values)), flush=True)


def history(folder, process):
    path = folder / 'main.py'
    path.write_text(SOURCE)
    journal = folder / '.graphimo/main/steps.jsonl'
    journal.parent.mkdir(parents=True)
    with journal.open('w') as stream:
        for i in range(100_000):
            print(json.dumps(['12345678', dict(id=str(i), run_id='aabbccdd', step=i,
                                              metrics={'value': i / 100_000})]), file=stream)
    start = time.perf_counter()
    p = Project(path)
    try:
        report('history-open', start, process, bytes=journal.stat().st_size)
        times = []
        for _ in range(31):
            start = time.perf_counter()
            result = p.progress('12345678', 'aabbccdd')
            times.append((time.perf_counter()-start)*1000)
            assert result['offset'] == 64 and result['items'][0]['step'] == 0
        report('first-page', start, process, median_ms=statistics.median(times))
    finally:
        p.close()


def collection(folder, process):
    shelf = Canvases(folder, 64*1024**2)
    first = shelf.change('create', 'Lab/0')
    (first / 'main.py').write_text(SOURCE)
    shelf.activate(first)
    p = shelf.active
    p.run()
    p.worker.join(30)
    assert p.state['12345678']['status'] == 'valid'
    p.close()
    shelf.active = None
    del p
    for i in range(1, 130):
        shelf.change('duplicate', 'Lab/0', f'Lab/{i}')
    names = sorted(shelf.names())
    assert len(names) == 130
    for cycle in range(2):
        start = time.perf_counter()
        for name in names:
            shelf.activate(shelf.path(name))
            assert shelf.active.kernel.manager is None
            runtime = shelf.active.view()['instances'][0]['runtime']
            assert runtime['historical'] and runtime['status'] == 'stale'
        gc.collect()
        report('130-open-' + str(cycle), start, process)
    shelf.active.close()


def volumes(process):
    import numpy as np
    import torch
    from graphimo_core.kernel_support import _input_stamp
    torch.set_num_threads(1)
    for name, value in [('numpy', np.zeros((256, 256, 256), dtype='float32')),
                        ('torch', torch.zeros(256, 256, 256))]:
        value[:] = 1
        before = _input_stamp(value)
        start = time.perf_counter()
        for _ in range(10):
            assert _input_stamp(value) == before
        report(name + '-64MiB-10-stamps', start, process)
        value[-1, -1, -1] = 2
        assert _input_stamp(value) != before


def training(process):
    import torch
    from contextlib import nullcontext
    from graphimo_core.addons.pytorch.diagnostics import observe
    torch.set_num_threads(1)
    expected = None
    for enabled in (False, True, True, False, False, True):
        torch.manual_seed(42)
        model = torch.nn.Sequential(torch.nn.Linear(64, 128), torch.nn.ReLU(), torch.nn.Linear(128, 8))
        optimizer = torch.optim.Adam(model.parameters())
        x = torch.randn(256, 64)
        steps = []
        context = observe(model, optimizer, every=10, emit=lambda i, data: steps.append(i)) if enabled else nullcontext()
        start = time.perf_counter()
        with context:
            for _ in range(200):
                optimizer.zero_grad()
                loss = model(x).square().mean()
                loss.backward()
                optimizer.step()
        assert len(steps) == (20 if enabled else 0)
        if expected is not None:
            assert torch.equal(expected, model(x))
        expected = model(x).detach()
        report('observed' if enabled else 'plain', start, process, samples=len(steps))


if __name__ == '__main__':
    import sys
    if '--torch' in sys.argv:
        volumes(psutil.Process())
        training(psutil.Process())
        sys.exit(0)
    os.environ['GRAPHIMO_DISABLE_ADDONS'] = '1'
    for run in (history, collection):
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp).resolve(), psutil.Process())
            gc.collect()
