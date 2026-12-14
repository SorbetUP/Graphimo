"""PyTorch source associated with the bundled ByHand reference."""
import ast
from pathlib import Path

from ...source import GraphError

REFERENCE = Path(__file__).with_name('qwen.py.txt').read_text()


class ByHand:
    id = 'byhand.pytorch'
    title = 'PyTorch'
    templates = ['qwen4-35b-a3b']

    web_dir = Path(__file__).parent / 'web'
    viewer_url = f'/addons/{id}/index.html?code=pytorch&einsum=no&fit=open&sizes=0.50%2C0.50'
    palette = dict(name='PyTorch · ByHand', signature='Qwen4-35B-A3B',
                   description='Explore architecture and code', default_name='Qwen4')

    @staticmethod
    def checkpoint_kind(value):
        import sys
        torch = sys.modules.get('torch')
        if torch and isinstance(value, torch.nn.Module):
            return 'pytorch-checkpoint'

    def describe_output(self, value):
        if not self.checkpoint_kind(value) or getattr(value, '__graphimo_architecture__', False) is not True:
            return None
        from .architecture import architecture
        count = sum(p.numel() for p in value.parameters())
        return dict(parameters=count, devices=sorted({str(p.device) for p in value.parameters()}),
                    architecture=architecture(value), text=f"{type(value).__name__} · {count:,} parameters")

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
