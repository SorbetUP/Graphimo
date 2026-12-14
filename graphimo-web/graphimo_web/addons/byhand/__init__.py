"""PyTorch source associated with the bundled ByHand reference."""
import ast
from pathlib import Path

from ...source import GraphError

REFERENCE = Path(__file__).with_name('qwen.py.txt').read_text()


class ByHand:
    id = 'byhand.pytorch'
    title = 'PyTorch'
    templates = ['qwen4-35b-a3b']

    def create(self, ident, name, options):
        return {'id': ident, 'model': self.templates[0], 'backend': 'pytorch', 'source': REFERENCE}

    def project(self, state, scope):
        source = state.get('source', REFERENCE)
        return {'viewer': self.id, 'model': state['model'], 'source': source, 'reference': source == REFERENCE}

    def validate_source(self, source):
        if not isinstance(source, str) or len(source.encode()) > 512000:
            raise GraphError('Expected Python source up to 500 KiB')
        try:
            tree = ast.parse(source)
            compile(tree, 'model.py', 'exec')
        except SyntaxError as exc:
            raise GraphError(f'Line {exc.lineno}: {exc.msg}') from exc
        if not any(isinstance(n, ast.FunctionDef) and n.name == 'build_model' for n in tree.body):
            raise GraphError('Define build_model() returning a torch.nn.Module')

    def materialize(self, state, function):
        source = state.get('source', REFERENCE)
        return (source + f"\n\n# graphimo:meta {state['id']}\ndef {function}():\n"
                "    import torch\n"
                "    model = build_model()\n"
                "    if not isinstance(model, torch.nn.Module):\n"
                "        raise TypeError('build_model() must return a torch.nn.Module')\n"
                "    model.__graphimo_architecture__ = True\n"
                "    return model\n")


addon = ByHand()
