"""Two independent kernels exchange JSON, without importing a checkpoint pickle."""
import time

import pytest

from graphimo_web.experiments import read
from graphimo_web.project import Project

NODE = '11111111'
SOURCE = '''# graphimo:node
def train(resume=None, pause=True):
    import time
    import torch
    from IPython.display import display
    torch.manual_seed(7)
    model = torch.nn.Linear(1, 1)
    if resume:
        model.load_state_dict({k:torch.tensor(v) for k,v in resume['weights'].items()})
    opt = torch.optim.SGD(model.parameters(), lr=0.1)
    x = torch.linspace(-1, 1, 32).view(-1, 1)
    for epoch in range(resume['epoch'] + 1 if resume else 1, 7):
        loss = (model(x) - (2*x+1)).square().mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        display({'application/json': {'epoch':epoch, 'loss':loss.item(),
                 'weights':{k:v.tolist() for k,v in model.state_dict().items()}}},
                 raw=True, metadata={'graphimo':{'step':epoch}}, display_id='training')
        if pause and epoch == 3:
            time.sleep(60)
    return model(torch.ones(1, 1)).item()

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 11111111
    g_train_11111111 = train()
    pass
    # graphimo:end
'''


def test_resume_and_reuse_in_another_canvas(tmp_path):
    pytest.importorskip('torch')
    path = tmp_path / 'train.py'
    path.write_text(SOURCE)
    project = Project(path)
    try:
        initial = project.run()
        for _ in range(500):
            if len(project.progress(NODE, initial)['items']) == 3 or not project.busy:
                break
            time.sleep(.1)
        assert project.busy and len(project.steps[NODE]) == 3
        last = project.steps[NODE][-1]['id']
        project.interrupt()
        project.worker.join(15)
        assert read(project, initial)['status'] == 'interrupted'
    finally:
        project.close()

    project = Project(path)
    try:
        step = project.snapshot_preview(NODE, last)['outputs'][0]['application/json']
        assert step['epoch'] == 3
        project.edit('binding', dict(id=NODE, input='pause', expression='False'))
        baseline = project.run()
        project.worker.join(40)
        record = read(project, baseline)['results'][NODE]
        assert record['status'] == 'valid'
        value = project.state[NODE]['ports'][0]['text']
        project.edit('source', {'source':project.model.source.replace('torch.nn.Linear(1, 1)',
                    'torch.nn.Sequential(torch.nn.Linear(1, 4), torch.nn.ReLU(), torch.nn.Linear(4, 1))')})
        changed = project.run()
        project.worker.join(30)
        revised = read(project, changed)['results'][NODE]
        assert revised['status'] == 'valid' and revised['digest'] != record['digest']
        project.restore(NODE, record['version'])
        assert project.state[NODE]['historical']
        assert project.state[NODE]['ports'][0]['text'] == value
    finally:
        project.close()

    other = tmp_path / 'other.py'
    other.write_text(SOURCE)
    second = Project(other)
    try:
        second.edit('binding', dict(id=NODE, input='resume', expression=repr(step)))
        resumed = second.run()
        second.worker.join(40)
        assert [row['step'] for row in second.progress(NODE, resumed)['items']] == [4, 5, 6]
        assert second.state[NODE]['ports'][0]['text'] == value
    finally:
        second.close()
