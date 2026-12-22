"""Regenerate the bundled read-only preview with python -m graphimo_core.addons.pytorch.build_preview."""
import hashlib
import json
from pathlib import Path

from . import REFERENCE
from .architecture import architecture


def main():
    namespace = {}
    exec(compile(REFERENCE, 'qwen.py.txt', 'exec'), namespace)
    model = namespace['build_model']()
    preview = dict(sha256=hashlib.sha256(REFERENCE.encode()).hexdigest(),
                   architecture=architecture(model))
    # Trace a single recurrent step, retaining the original line numbers.
    loop = 'for t in range(4096):'
    assert REFERENCE.count(loop) == 1
    sample = {}
    exec(compile(REFERENCE.replace(loop, 'for t in range(1):'), 'qwen.py.txt', 'exec'), sample)
    details = {}
    lines = REFERENCE.splitlines()
    for layer in sample['build_model']().modules():
        kind = type(layer).__name__
        if kind in details or sample.get(kind) is not type(layer) or kind == type(model).__name__:
            continue
        graph = architecture(layer, scope_only=True)
        assert graph['nodes'][-1]['kind'] == 'Output', kind
        for node in graph['nodes']:
            if not node.get('line'):
                continue
            line = lines[node['line']-1].strip()
            if ' = ' in line:
                node['variable'] = line.split(' = ')[0]
            if kind == 'DeltaNet' and 82 < node['line'] < 97:
                node['repeatStep'] = True
        details[kind] = graph
    directory = Path(__file__).parent / 'web/data'
    (directory / 'scopes.js').write_text('window.QWEN_SCOPES=' + json.dumps(details, separators=(',', ':')) + ';\n')
    target = Path(__file__).parent / 'web/data/preview.json'
    target.write_text(json.dumps(preview, separators=(',', ':')) + '\n')


if __name__ == '__main__':
    main()
