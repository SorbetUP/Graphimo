"""Explicit IPython displays are durable before the return, never cache hits."""
import time

from graphimo_core.project import Project
from graphimo_core.client import GraphimoClient

NODE = "11111111"
SOURCE = """# graphimo:node
def train(start=0):
    import time
    from IPython.display import display
    from pathlib import Path
    display({"image/png": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="}, raw=True)
    if start == 3 and Path('hold').exists():
        for _ in range(100):
            if not Path('hold').exists():
                break
            time.sleep(.1)
    for step in (start + 1, start + 2):
        display({"application/json": {"epoch": step, "loss": 1 / step}}, raw=True,
                metadata={"graphimo": {"step": step}}, display_id="epoch")
    display({"application/json":{"name":"curve","x":[0,1],"y":[step,step+1],"x_unit":"s"}}, raw=True)
    if not start:
        for _ in range(300):
            if Path("release").exists():
                break
            time.sleep(.1)
        raise ValueError("training failed")
    return step

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 11111111
    g_train_11111111 = train()
    pass
    # graphimo:end
"""


def test_live_steps_survive_failure_and_restart(tmp_path):
    path = tmp_path / "train.py"
    path.write_text(SOURCE)
    p = Project(path)
    try:
        run = p.run(NODE)
        for _ in range(200):
            if "loss" in str(p.view()["instances"][0]["runtime"]["outputs"]):
                break
            time.sleep(.1)
        assert p.busy and not p.history
        assert p.view()["instances"][0]["history"][0]["step"] == 1
        assert p.snapshot_preview(NODE, p.steps[NODE][0]["id"])["run_id"] == run
    finally:
        (tmp_path / "release").touch()
        p.worker.join(10)
        p.close()
    assert p.state[NODE]["status"] == "error"
    reopened = Project(path)
    try:
        assert reopened.plan() == [NODE]
        assert not reopened.history
        assert reopened.steps[NODE][-1]["step"] == 2
        assert reopened.snapshot_preview(NODE, reopened.steps[NODE][0]["id"])["outputs"][0]["application/json"]["loss"] == 1
    finally:
        reopened.close()


def test_live_canvas_and_client(tmp_path):
    import os
    import shutil
    import socket
    import subprocess
    import sys
    from playwright.sync_api import sync_playwright, expect

    path = tmp_path / "train.py"
    path.write_text(SOURCE)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen([sys.executable, "-m", "graphimo_core", str(path),
                             "--port", str(port), "--no-browser"], stdout=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                client = GraphimoClient(url)
                break
            except OSError:
                time.sleep(.1)
        else:
            raise TimeoutError("Server startup")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or shutil.which("chromium"))
            page = browser.new_page(viewport={"width": 896, "height": 822})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            expect(page.locator(".node")).to_have_count(1)
            run = client.run(NODE)["run_id"]
            assert len(run) == 32
            expect(page.locator(".node[data-status=running]")).to_contain_text("loss", timeout=15000)
            page.locator('#logs-btn').click()
            expect(page.locator('#log-text')).to_contain_text('Step 2')
            expect(page.locator('#kernel-usage')).to_contain_text('MiB RSS')
            if 'threads' in (client.state().get('resources') or {}):
                expect(page.locator('#kernel-usage')).to_contain_text('threads')
            expect(page.locator('.log-image')).to_have_js_property('naturalWidth', 1)
            page.locator('#logs-btn').click()
            steps = list(client.history(NODE, run))
            assert [r["step"] for r in steps] == [2, 1]
            live = client.steps(NODE, run, follow=True)
            assert sum(next(live)['metrics']['loss'] for _ in range(2)) == 1.5
            assert client.values(NODE, steps[0]['id'])[0]['epoch'] == 2
            latest = client.snapshot(NODE, steps[0]["id"])["outputs"][0]["application/json"]
            assert latest["epoch"] == 2 and client.state()["busy"]
            expect(page.locator(".node .step-trend").first).to_be_visible()
            page.locator("#more-btn").click()
            page.locator("#artifacts-action").click()
            page.get_by_role("button", name="train · 2 snapshots").click()
            page.locator(".artifact-snapshot").filter(has_text="Step 1").click()
            expect(page.locator("#result-title")).to_contain_text("Step 1")
            page.keyboard.press("Escape")
            client.interrupt()
            assert client.wait()["instances"][0]["runtime"]["status"] != "valid"
            assert list(live) == []
            assert client.experiment(run)['status'] == 'interrupted'
            client.edit("binding", id=NODE, input="start", expression=str(latest["epoch"]))
            for _ in range(8):
                client.run(NODE)
                assert client.wait()["instances"][0]["runtime"]["ports"][0]["text"] == "4"
            rows = list(client.history(NODE))
            assert len(rows) == 26 and rows[-1]["step"] == 1
            saved = [r for r in rows if r["restorable"]]
            assert client.compare(NODE, saved[-1]["id"], saved[0]["id"])["changed"] is False
            last = saved[0]['run_id']
            assert client.experiment(last, source=True)['files']['train.py'] == path.read_text()
            change = client.compare_runs(run, last)
            assert change['files'] == ['train.py'] and change['status'] == ['interrupted', 'completed']
            assert change['blocks'][NODE]['status'] == ['error', 'valid']
            client.restore(NODE, saved[-1]["id"])
            assert client.state()["instances"][0]["runtime"]["restored"]
            page.reload()
            page.locator("#more-btn").click()
            page.locator("#artifacts-action").click()
            page.get_by_role("button", name="train · 20 snapshots").click()
            page.get_by_role("button", name="Older snapshots").click()
            expect(page.locator(".artifact-snapshot")).to_have_count(26)
            assert client.experiments()[0]['id'] == last
            page.get_by_role('button', name='Compare runs').click()
            page.get_by_label('Earlier', exact=True).select_option(run)
            expect(page.locator('.run-comparison')).to_contain_text('train.py')
            page.get_by_text('Inspect Python changes').click()
            expect(page.locator('.run-comparison pre')).to_contain_text('train(start=2)')
            page.get_by_role('button', name='Select changed blocks on canvas').click()
            expect(page.locator('.node.selected')).to_have_count(1)
            page.locator('#more-btn').click()
            page.locator('#artifacts-action').click()
            page.get_by_role('button', name='Compare runs').click()
            page.get_by_label('Earlier', exact=True).select_option(run)
            page.get_by_label('Metric by step').select_option(NODE + ' · loss')
            page.get_by_label('Difference at shared steps').check()
            expect(page.locator('.run-comparison section')).to_contain_text('No shared steps')
            page.get_by_label('Earlier', exact=True).select_option(saved[1]['run_id'])
            expect(page.get_by_label('Metric by step')).to_be_visible()
            page.get_by_label('Difference at shared steps').check()
            expect(page.locator('.run-comparison section')).to_contain_text('Later − earlier')
            page.get_by_text('Overlay additional runs').click()
            page.get_by_label('Additional runs').select_option(saved[2]['run_id'])
            expect(page.locator('.run-comparison section span')).to_have_count(3)
            page.get_by_label('Additional runs').select_option([r['run_id'] for r in saved[2:7]])
            expect(page.locator('.run-comparison section span')).to_have_count(7)
            xy = next(k for k in client.series(last) if ' · XY ' in k)
            assert client.series(last)[xy] == [[0,4],[1,5]]
            page.get_by_label('Metric by step').select_option(xy)
            expect(page.locator('.run-comparison section')).to_contain_text('X 0–1')
            with page.expect_download() as download_series:
                page.get_by_role('button', name='Download series JSON').click()
            import json
            series = json.loads(download_series.value.path().read_text())
            assert series['metric'] == xy and len(series['runs']) == 7
            assert series['runs'][1] == {'run_id': last, 'points': [[0,4],[1,5]]}
            with page.expect_download() as dataset:
                page.get_by_role('button', name='Download experiments JSON').click()
            subprocess.run([sys.executable, '-IS', '-c', '''
import json, sys
data = json.load(open(sys.argv[1]))
runs = data['runs']
assert len(runs) == 7 and len(data['sources']) < 7
assert all('def train(' in data['sources'][r['source']]['train.py'] for r in runs)
assert runs[1]['id'] == sys.argv[2]
assert runs[1]['series'][sys.argv[3]] == [[0,4],[1,5]]
assert sum(y for x,y in runs[1]['series']['11111111 · loss']) > 0
assert 'graphimo_core' not in sys.modules
''', str(dataset.value.path()), last, xy], check=True)
            page.get_by_label('Name', exact=True).fill('Run Alpha')
            page.get_by_role('button', name='Save run details').click()
            expect(page.locator('.settings-body details button').filter(has_text='Run Alpha')).to_have_count(1)
            page.get_by_label('Find runs').fill('Alpha')
            expect(page.locator('.settings-body details button:visible')).to_have_count(1)
            page.get_by_label('Find runs').fill('')
            with page.expect_download() as save:
                page.get_by_role('button', name='Download later Python').click()
            from zipfile import ZipFile
            with ZipFile(save.value.path()) as archive:
                assert archive.read('train.py').decode() == path.read_text()
            with page.expect_download() as canvas:
                page.get_by_role('button', name='Download graph + addon state').click()
            with ZipFile(canvas.value.path()) as archive:
                assert '.graphimo/train/layout.json' in archive.namelist()
            page.get_by_role('button', name='Branch from later graph').click()
            page.locator('#ask-confirm').click()
            expect(page.locator('#result-dialog')).to_be_hidden()
            assert client.experiment(last)['id'] == last
            page.reload()
            page.locator('.node-header').first.click(button='right')
            if client._request('observers', {'id':NODE})['examples']:
                page.locator('#context-observers').click()
                page.locator('#ask-input').fill('{"dvc":{"inputs":[]}}')
                page.locator('#ask-confirm').click()
                expect(page.locator('#ask-dialog')).to_be_hidden()
                page.locator('.node-header').first.click(button='right')
            page.locator('#context-variants').click()
            page.locator('#ask-input').fill('[{"start":3},{"start":"$previous.epoch"}]')
            expect(page.get_by_label('Fresh Python kernel', exact=False)).not_to_be_checked()
            (tmp_path/'hold').touch()
            with page.expect_response('**/api/experiments/variant') as submitted:
                page.locator('#ask-confirm').click()
            assert submitted.value.ok
            page.close()
            assert client.state()['phase'] == 'Variant 1 of 2'
            (tmp_path/'hold').unlink()
            page = browser.new_page(viewport={"width":896, "height":822})
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(url)
            deadline = time.monotonic()+15
            while time.monotonic()<deadline:
                variants = list(client.query(group=client.experiments()[0]['group'])) if client.experiments()[0]['group'] else []
                if len(variants)==2 and variants[0]['status']=='completed':
                    break
                time.sleep(.15)
            assert client.state()['instances'][0]['runtime']['ports'][0]['text']=='7'
            assert client.experiments()[0]['group'].startswith('Variants ')
            if client._request('observers', {'id':NODE})['examples']:
                assert variants[0]['observers'][NODE] == {'dvc':{'inputs':[]}}
                client._request('observers', {'id':NODE, 'settings':{},'expected':variants[0]['observers'][NODE],
                                               'revision':client.state()['revision']})
            client.edit('binding', id=NODE, input='start', expression='2')
            def advance(previous):
                return {'start': list(client.steps(NODE, previous['id']))[-1]['step']}
            batch = list(client.variants(NODE, [{'start': 3}, advance, {}], group='trial'))
            assert len(batch) == 3 and batch[1]['parent'] == batch[0]['id']
            assert list(client.steps(NODE, batch[1]['id']))[-1]['step'] == 7
            assert list(client.steps(NODE, batch[2]['id']))[-1]['step'] == 4
            assert all(row['group'] == 'trial' for row in batch)
            client.annotate(batch[0]['id'], note='Baseline')
            assert [r['id'] for r in client.query('baseline', group='trial')] == [batch[0]['id']]
            if any(a['id'] == 'byhand.pytorch' for a in client._request('addons')):
                import importlib.util
                if importlib.util.find_spec('torch'):
                    client.edit('source', source=SOURCE[:SOURCE.index('    import time')] + """    import torch
    from graphimo_core.addons.pytorch.diagnostics import observe
    model = torch.nn.Linear(2, 1)
    opt = torch.optim.SGD(model.parameters(), lr=.1)
    with observe(model, opt, every=1, checkpoint_every=1):
        model(torch.ones(8,2)).sum().backward()
        opt.step()
    return 1
""" + SOURCE[SOURCE.index('if __name__'):])
                    client.run(NODE)
                    assert client.wait()['instances'][0]['runtime']['status'] == 'valid'
                    page.reload()
                    page.locator('#more-btn').click()
                    page.locator('#artifacts-action').click()
                    page.get_by_role('button', name='train · 20 snapshots').click()
                    page.locator('.artifact-snapshot').filter(has_text='Step 1').first.click()
                    frame = page.frame_locator('iframe[title="PyTorch snapshot"]')
                    expect(frame.locator('summary')).to_contain_text('8 × 2 → 8 × 1')
                    expect(frame.locator('g.node[data-kind="Linear"]')).to_be_visible()
                    expect(frame.locator('details')).to_contain_text('gradient · sampled RMS')
                    expect(frame.locator('details')).to_contain_text('input · sampled RMS')
                    expect(frame.locator('details')).to_contain_text('% zeros')
                    page.locator('#result-close').click()
                    page.locator('.artifact-snapshot').filter(has_text='training-1.pt').first.click()
                    with page.expect_download() as attachment:
                        page.get_by_role('button',name='Download training-1.pt').click()
                    import torch
                    saved_state = torch.load(attachment.value.path(),weights_only=True)
                    assert saved_state['step']==1 and saved_state['model']['weight'].shape==(1,2)
            assert not errors
            browser.close()
    finally:
        (tmp_path / "release").touch()
        proc.terminate()
        proc.wait(timeout=15)


def test_mutation_stamps_for_shared_and_cyclic_values():
    from graphimo_core.kernel_support import _input_stamp
    shared = [-1]
    value = [shared, shared]
    before = _input_stamp(value)
    shared[0] = -2
    assert _input_stamp(value) != before
    shared.append(value)
    assert _input_stamp(value) == _input_stamp(value)


def test_addon_detects_in_place_parameter_update():
    import pytest
    torch = pytest.importorskip("torch")
    from graphimo_core.kernel_support import _input_stamp
    model = torch.nn.Linear(2, 1)
    before = _input_stamp(model)
    model(torch.ones(1, 2))
    assert _input_stamp(model) == before
    model(torch.ones(1, 2)).sum().backward()
    assert _input_stamp(model) != before
    model.zero_grad(set_to_none=True)
    assert _input_stamp(model) == before
    with torch.no_grad():
        model.weight.add_(1)
    assert _input_stamp(model) != before


def test_steps_append_without_rewriting_history(tmp_path):
    path = tmp_path / "train.py"
    path.write_text(SOURCE)
    p = Project(path)
    other = Project(path)
    try:
        for i, owner in enumerate((p, other, p)):
            owner.record_step(NODE, "test", {"started": time.time()},
                              {"metadata": {"graphimo": {"step": i}}, "data": {"text/plain": str(i)}})
            if i == 0:
                journal = next(p.meta.glob("steps.*"))
                inode = journal.stat().st_ino
                with journal.open('ab') as stream:
                    stream.write(b'["interrupted"')
            else:
                assert journal.stat().st_ino == inode
        other.reload()
        assert [r["step"] for r in other.steps[NODE]] == [0, 1, 2]
    finally:
        other.close()
        p.close()


def test_changed_import_invalidates_cached_parent(tmp_path):
    path = tmp_path / "train.py"
    module = tmp_path / "model.py"
    module.write_text("def build(): return 10\n")
    path.write_text("""# graphimo:node
from model import build

# graphimo:node
def infer(value):
    return value + 1

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 11111111
    g_build_11111111 = build()
    # graphimo:instance 22222222
    g_infer_22222222 = infer(value=g_build_11111111)
    pass
    # graphimo:end
""")
    p = Project(path)
    try:
        p.run()
        p.worker.join(30)
        version = p.state[NODE]['version']
        manager = p.kernel.manager
        module.write_text("def build(): return 20\n")
        p.run('22222222')
        p.worker.join(30)
        assert p.state['22222222']['ports'][0]['text'] == '21'
        assert p.kernel.manager is manager
        p.restore(NODE, version)
        assert p.state[NODE]['historical']
    finally:
        p.close()


def test_run_branch(tmp_path):
    from graphimo_core import experiments
    path = tmp_path / 'train.py'
    path.write_text(SOURCE.replace('start=0', 'start=1'))
    p = Project(path)
    try:
        def execute():
            key = p.run(NODE)
            p.worker.join(30)
            assert p.state[NODE]['status'] == 'valid'
            return experiments.read(p, key, True)
        initial = {NODE:{'dvc':{'inputs':[]}}}
        p.persist('observers.json', initial)
        a = execute()
        p.set_layout(NODE, 100, 200)
        b = execute()
        assert a['source'] == b['source'] and a['canvas'] != b['canvas']
        p.edit('source', {'source': path.read_text().replace('start=1', 'start=4')})
        p.persist('observers.json', {})
        c = execute()
        assert c['parent'] == b['id']
        p.controls = {'x': 7}
        p.persist('controls.json', p.controls)
        result = experiments.checkout(p, a['id'], p.revision, True)
        assert result['restored'] == [NODE], result
        assert p.read_json('observers.json',None) == initial
        p.edit('undo', {})
        assert p.read_json('observers.json',None) == {}
        assert p.controls == {'x': 7} and p.read_json('run-head.json', None) == c['id']
        p.edit('redo', {})
        assert p.read_json('observers.json',None) == initial
        assert p.controls == {} and p.read_json('run-head.json', None) == a['id']
        assert not p.layout and path.read_text() == a['files']['train.py']
        d = execute()
        assert d['parent'] == a['id'] == b['parent']
        assert d['source'] == a['source'] and d['canvas'] == a['canvas']
        assert experiments.compare(p, c['id'], d['id'])['files'] == ['train.py']
    finally:
        p.kernel.close()


def test_archived_addon_is_independent_of_current_state(tmp_path):
    import io
    import json
    from zipfile import ZipFile
    from graphimo_core import experiments
    path = tmp_path / 'train.py'
    path.write_text(SOURCE)
    p = Project(path)
    try:
        p.persist('metablocks/aaaaaaaaaaaa.json', {'function':'build_model', 'state':1})
        p.persist('metablocks/bbbbbbbbbbbb.json', {'function':'other'})
        files = {'train.py':'from graphimo_models.build_model import build_model',
                 'graphimo_models/build_model.py':'def build_model(): return 1'}
        experiments.begin(p, '12345678', None, False, False, False, files)
        p.persist('metablocks/aaaaaaaaaaaa.json', {'function':'build_model', 'state':2})
        with ZipFile(io.BytesIO(experiments.archive(p, '12345678', workspace=True))) as z:
            assert json.loads(z.read('.graphimo/train/metablocks/aaaaaaaaaaaa.json'))['state'] == 1
            assert not any('bbbbbbbbbbbb' in name for name in z.namelist())
    finally:
        p.kernel.close()


def test_branch_recovery_and_addon(tmp_path):
    from graphimo_core import experiments
    path = tmp_path / 'train.py'
    path.write_text(SOURCE)
    p = Project(path)
    side = 'metablocks/aaaaaaaaaaaa.json'
    module = tmp_path/'graphimo_models'/'build_model.py'
    module.parent.mkdir()
    module.write_text('def build_model(): return 1')
    p.persist(side, {'function':'build_model', 'state':1})
    original = SOURCE + '\nfrom graphimo_models.build_model import build_model\n'
    experiments.begin(p, '12345678', None, False, False, False, {'train.py':original})
    p.persist(side, {'function':'build_model', 'state':2})
    module.write_text('def build_model(): return 2')
    experiments.checkout(p, '12345678', p.revision)
    assert p.read_json(side, {})['state'] == 1 and module.read_text().endswith('1')
    import pytest
    from graphimo_core.source import GraphError
    original_module = module.read_text()
    module.write_text('# externally edited')
    with pytest.raises(GraphError, match='changed'):
        p.edit('undo', {})
    assert module.read_text() == '# externally edited'
    module.write_text(original_module)
    p.edit('undo', {})
    assert p.read_json(side, {})['state'] == 2 and module.read_text().endswith('2')
    p.persist('checkout.pending', {'train.py':SOURCE})
    path.write_text('invalid syntax!')
    assert Project(path).model.source == SOURCE


def test_checkout_write_failure_rolls_back(tmp_path, monkeypatch):
    from graphimo_core import experiments
    import pytest
    path = tmp_path/'train.py'
    path.write_text(SOURCE)
    p = Project(path)
    try:
        experiments.begin(p, 'abcd1234', None, False, False, False, experiments.sources(p))
        p.set_layout(NODE, 88, 99)
        before = p.graph_snapshot()
        previous = p.persist
        def fail(name, data):
            if name == 'edits.json':
                raise OSError('simulated full volume')
            previous(name, data)
        monkeypatch.setattr(p, 'persist', fail)
        with pytest.raises(OSError, match='simulated'):
            experiments.checkout(p, 'abcd1234', p.revision)
        assert before == p.graph_snapshot() == Project(path).graph_snapshot()
        assert not (p.meta/'checkout.pending').exists()
    finally:
        p.close()


def test_series_compatibility_and_annotation_conflict(tmp_path):
    import pytest
    from graphimo_core import experiments
    from graphimo_core.source import GraphError
    path = tmp_path/'chart.py'
    path.write_text(SOURCE)
    p = Project(path)
    try:
        keys = []
        for i, unit in enumerate(('s', 'ms')):
            run_id = f'{i:08x}'
            record = experiments.begin(p, run_id, NODE, False, False, False, experiments.sources(p))
            outputs = [
                {'application/json': dict(x=[0,1], y=[1,2], x_unit=unit)},
                {'application/vnd.plotly.v1+json': dict(data=[dict(name='speed', x=[1,2], y=[5,6])])},
                {'application/json': dict(x=[1,1], y=[1,2])},
                {'application/vnd.plotly.v1+json': dict(layout={'xaxis':{'type':'log'}},
                    data=[dict(x=[1,2], y=[3,4])])}
            ]
            import json
            ref = p.store.put_bytes(json.dumps(outputs).encode(), kind='run-output')
            p.history.setdefault(NODE, []).append(dict(id=run_id, run_id=run_id,
                output_artifact=ref.artifact_id, ports=[], seconds=1, at=1))
            p.state[NODE].update(status='valid', version=run_id)
            experiments.finish(p, record, 'completed')
            curves = experiments.series(p, run_id)
            assert len(curves) == 2
            keys.append(set(curves))
        shared, = keys[0] & keys[1]
        assert 'speed' in shared
        experiments.annotate(p, run_id, {'note':'first'}, {})
        with pytest.raises(GraphError, match='changed'):
            experiments.annotate(p, run_id, {'note':'late'}, {})
        assert experiments.read(p, run_id)['note'] == 'first'
    finally:
        p.close()


def test_partial_manifest_does_not_hide_step_history(tmp_path):
    import json
    from graphimo_core import experiments
    path = tmp_path/'chart.py'
    path.write_text(SOURCE)
    p = Project(path)
    try:
        run = 'abcdef01'
        rec = experiments.begin(p,run,NODE,False,False,False,experiments.sources(p))
        rec['resources'] = [dict(elapsed=1, cpu_seconds=1, rss=100, cpu_pct=120, ram_available=400, threads=6)]
        experiments.finish(p,rec,'interrupted')
        (p.meta/'runs'/'99999999.json').write_text('{"id":')
        p.persist('steps.json', {NODE:[dict(step=1,run_id=run,metrics={'loss':3})]})
        row = dict(step=2,run_id=run,metrics={'loss':2})
        (p.meta/'steps.jsonl').write_text(json.dumps([NODE,row])+'\n[1')
        p.load_steps()
        assert [x['id'] for x in experiments.recent(p)] == [run]
        curves = experiments.series(p,run)
        assert curves[NODE+' · loss'] == [(1,3),(2,2)]
        assert curves['Kernel · Threads'] == [(1,6)]
        assert curves['Kernel · CPU (%)'] == [(1,120)]
    finally:
        p.close()


def test_variant_interrupt_stops_sequence(tmp_path):
    path = tmp_path / 'train.py'
    path.write_text(SOURCE)
    p = Project(path)
    try:
        run = p.run_variants(dict(id=NODE, group='batch', revision=p.revision,
                                  cases=[{'start':0}, {'start':8}]))['run_id']
        deadline = time.monotonic() + 15
        while not p.run_steps.get(run) and time.monotonic() < deadline:
            time.sleep(.05)
        assert p.run_steps[run] and p.view()['phase'] == 'Variant 1 of 2'
        p.interrupt()
        p.worker.join(10)
        assert not p.busy and p.variants is None
        assert len(list((p.meta/'runs').glob('*.json'))) == 1
        assert 'start=8' not in path.read_text()
    finally:
        p.close()


def test_monitor_without_process_metrics(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    from graphimo_core.kernel import Kernel
    kernel = Kernel(tmp_path)
    kernel.manager = SimpleNamespace(provisioner=SimpleNamespace(pid=1))
    monkeypatch.setitem(sys.modules, 'psutil', None)
    kernel.start_sampling()
    kernel.sample()
    assert kernel.live_resources() is None
    assert kernel.finish_sampling() == []


def test_clean_variant_kernel_and_standalone_workflow(tmp_path):
    import subprocess, sys
    from graphimo_core import experiments
    path = tmp_path / 'count.py'
    path.write_text("""# graphimo:node
def count(case=0):
    import builtins
    from pathlib import Path
    builtins.calls = getattr(builtins, 'calls', 0) + 1
    with Path('calls.txt').open('a') as log:
        print(case, builtins.calls, file=log)
    return builtins.calls

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 11111111
    g_count_11111111 = count()
    pass
    # graphimo:end
""")
    p = Project(path)
    try:
        p.run_variants(dict(id=NODE, group='fresh', revision=p.revision,
                            cases=[{'case':1}, {'case':2}], fresh=True))
        deadline = time.monotonic() + 30
        while p.view()['busy'] and time.monotonic() < deadline:
            time.sleep(.05)
        assert not p.busy and not p.notice
        later, earlier = experiments.recent(p)
        run = experiments.read(p, later['id'])
        assert run['parent'] == earlier['id']
        assert run['variant'] == dict(index=2, total=2, fresh=True)
        subprocess.run([sys.executable,'-IS',path.name], cwd=tmp_path,check=True)
        assert (tmp_path/'calls.txt').read_text().splitlines() == ['1 1','2 1','2 1']
    finally:
        p.close()


def test_mutation_of_shared_numeric_buffers(tmp_path):
    import pytest
    np = pytest.importorskip('numpy')
    from graphimo_core.kernel_support import _input_stamp
    data = np.arange(60).reshape(10,6)
    view = data[::2,::2]
    before = _input_stamp(view)
    data[-2,-2] = 77
    assert _input_stamp(view) != before
    path = tmp_path/'shared.py'
    path.write_text("""# graphimo:node
def readings():
    import numpy as np
    return np.arange(8)

# graphimo:node
def process(data, delta=1):
    data[::2] += delta
    return int(data.sum())

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 11111111
    g_readings_11111111 = readings()
    # graphimo:instance 22222222
    g_process_22222222 = process(data=g_readings_11111111)
    pass
    # graphimo:end
""")
    p = Project(path)
    try:
        for _ in range(2):
            p.run('22222222')
            p.worker.join(30)
            assert p.state[NODE]['status'] == 'stale'
            assert p.state['22222222']['ports'][0]['text'] == '32'
    finally:
        p.close()


def test_deep_metric_names_survive_reopen(tmp_path):
    path = tmp_path / 'train.py'
    path.write_text(SOURCE)
    key = 'encoder.' * 12 + 'gradient_rms'
    data = {str(i): i for i in range(150)}
    data[key] = .25
    p = Project(path)
    try:
        p.record_step(NODE, 'test', {'started': time.time()},
                      {'metadata': {'graphimo': {'step': 1}}, 'data': {'application/json': data}})
    finally:
        p.close()
    reopened = Project(path)
    try:
        assert reopened.steps[NODE][-1]['metrics'][key] == .25
        assert reopened.steps[NODE][-1]['metrics']['149'] == 149
    finally:
        reopened.close()


def test_progress_cursor_across_legacy_steps_journal_and_interruption(tmp_path):
    import json
    from io import BytesIO
    path = tmp_path / 'main.py'
    path.write_text(SOURCE)
    meta = tmp_path / '.graphimo/main'
    meta.mkdir(parents=True)
    old = dict(id='old', run_id='past', step=0)
    (meta / 'steps.json').write_text(json.dumps({NODE: [old]}))
    lines = [json.dumps([NODE, dict(id=str(i), run_id='current', step=i)]) + '\n' for i in range(70)]
    (meta / 'steps.jsonl').write_text(''.join(lines)[:-1])
    project = Project(path)
    try:
        assert project.progress(NODE, 'past')['items'][0]['id'] == 'old'
        first = project.progress(NODE, 'current')
        assert first['offset'] == 65 and first['more']
        assert len(project.progress(NODE, 'current', 65)['items']) == 5
        project.read_steps(BytesIO(''.join(lines).encode()))
        assert project.progress(NODE, 'current', 65)['items'][-1]['step'] == 69
        assert project.progress(NODE, 'current')['items'][0]['step'] == 0
    finally:
        project.close()
