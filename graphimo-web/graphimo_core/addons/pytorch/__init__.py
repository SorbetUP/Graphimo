"""PyTorch source associated with the bundled ByHand reference."""
import ast
from functools import lru_cache
import hashlib
from pathlib import Path

from ...source import GraphError
from .presets import PRESETS

REFERENCE = Path(__file__).with_name('qwen.py.txt').read_text()


CPU_MODEL = '''import torch
from torch import nn


def build_model():
    return nn.Sequential(
        nn.Linear(3, 8),
        nn.GELU(),
        nn.Linear(8, 2),
    )
'''


@lru_cache(maxsize=16)
def _trace_source_architecture(source_hash, source):
    try:
        import torch
        from .architecture import architecture
        ns = {'__name__': '__graphimo_preview__'}
        exec(compile(source, 'model.py', 'exec'), ns)
        build_fn = ns.get('build_model')
        if not callable(build_fn):
            return None
        model = build_fn()
        if not isinstance(model, torch.nn.Module):
            return None
        return architecture(model)
    except Exception:
        return None


class ByHand:
    observer_example = {'model':'model', 'every':10, 'checkpoint_every':None}
    presets = PRESETS
    id = 'byhand.pytorch'
    title = 'PyTorch'
    templates = ['qwen4-35b-a3b', 'sequential']

    web_dir = Path(__file__).parent / 'web'
    snapshot_url = f'/addons/{id}/index.html?live=1&snapshot=1'
    viewer_url = f'/addons/{id}/index.html?code=pytorch&einsum=no&fit=open&sizes=0.50%2C0.50'
    palette = dict(name='PyTorch · ByHand', signature='Qwen4-35B-A3B',
                   description='Architecture only · meta device', default_name='Qwen4',
                   variants=[dict(name='PyTorch · Sequential', signature='3 → 8 → 2 · CPU',
                                  description='Connect the model output to a Python block',
                                  default_name='Sequential', options={'template':'sequential'})])

    @staticmethod
    def observe_call(args, *, model='model', optimizer=None, states=(), **options):
        from .diagnostics import observe
        return observe(args[model], args[optimizer] if optimizer else None,
                       states={key: args[key] for key in states}, **options)

    @staticmethod
    def checkpoint_kind(value):
        import sys
        torch = sys.modules.get('torch')
        if torch and isinstance(value, torch.nn.Module):
            return 'pytorch-checkpoint'

    @staticmethod
    def mutation_stamp(value):
        """Read version counters without copying weights or synchronizing devices."""
        import sys
        torch = sys.modules.get('torch')
        if torch is None:
            return None
        def stamp(t):
            grad = t.grad if t.is_leaf or t.retains_grad else None
            return t._version, t.requires_grad, None if grad is None else (id(grad), grad._version)
        if isinstance(value, torch.Tensor):
            return stamp(value)
        if isinstance(value, torch.nn.Module):
            modes = tuple((name, id(m), m.training) for name, m in value.named_modules())
            tensors = tuple((name, id(t), stamp(t))
                            for entries in (value.named_parameters(), value.named_buffers())
                            for name, t in entries)
            return modes, tensors

    def describe_output(self, value):
        if not self.checkpoint_kind(value) or getattr(value, '__graphimo_architecture__', False) is not True:
            return None
        from .architecture import architecture
        from torch.nn.parameter import is_lazy
        pending = any(is_lazy(p) for p in value.parameters())
        count = sum(p.numel() for p in value.parameters() if not is_lazy(p))
        summary = f"{count:,} parameters" + (" + uninitialized" if pending else "")
        return dict(parameters=count, devices=sorted({str(p.device) for p in value.parameters()}),
                    architecture=architecture(value), text=f"{type(value).__name__} · {summary}")

    def create(self, ident, name, options):
        if options.get('template') == 'sequential':
            return {'id': ident, 'model': 'sequential', 'backend': 'pytorch', 'source': CPU_MODEL}
        return {'id': ident, 'model': self.templates[0], 'backend': 'pytorch', 'source': REFERENCE}

    def project(self, state, scope):
        source = state.get('source', REFERENCE)
        arch = None
        if source != REFERENCE:
            digest = hashlib.sha256(source.encode('utf-8')).hexdigest()
            arch = _trace_source_architecture(digest, source)
        return {
            'viewer': self.id,
            'model': state['model'],
            'source': source,
            'reference': source == REFERENCE,
            'architecture': arch,
            'viewer_options': {'live': int(source != REFERENCE)},
        }

    def prepare(self, data, saved):
        from .layers import prepare
        source = data.get('source')
        self.validate_source(source)
        return prepare(source, data, saved)

    def learn(self, source, library):
        from .layers import learn
        learn(source, library, REFERENCE)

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
