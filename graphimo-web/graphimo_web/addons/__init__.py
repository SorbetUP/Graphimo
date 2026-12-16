'''Discover installed and bundled extensions.'''
import importlib.metadata
import json
import os
from pathlib import Path


def discover():
    plugins, errors = {}, {}
    if os.getenv("GRAPHIMO_DISABLE_ADDONS") == "1":
        return plugins, errors
    for ep in importlib.metadata.entry_points(group='graphimo_web.metablocks'):
        try:
            d=ep.load()
            plugins[d.id]=d
        except Exception as e:
            errors[ep.name]=str(e)
    # Source checkouts can discover bundled addon manifests too, without domain-specific core code.
    for manifest in (Path(__file__).parent).glob('*/manifest.json'):
        try:
            info=json.loads(manifest.read_text())
            module, attr=info['entrypoint'].split(':')
            d=getattr(importlib.import_module(module), attr)
            plugins.setdefault(d.id, d)
        except Exception as e:
            errors[manifest.parent.name]=str(e)
    for name in os.getenv('GRAPHIMO_DISABLED', '').split(','):
        plugins.pop(name, None)
    return plugins, errors


BUNDLED_OBSERVERS = {'dvc': __name__ + '.dvc'}


def observer_examples():
    names = set(BUNDLED_OBSERVERS) | set(discover()[0])
    names.update(ep.name for ep in importlib.metadata.entry_points(group='graphimo_web.observers'))
    examples = {}
    for name in sorted(names):
        try:
            plugin = provider(name)
            if callable(getattr(plugin, 'observe_call', None)):
                example = getattr(plugin, 'observer_example', {})
                json.dumps(example, allow_nan=False)
                examples[name] = example
        except Exception:
            continue
    return examples


def provider(name):
    """Runtime-only extensions need no palette, UI or model schema."""
    if os.getenv('GRAPHIMO_DISABLE_ADDONS') == '1' or name in os.getenv('GRAPHIMO_DISABLED', '').split(','):
        return None
    if name in BUNDLED_OBSERVERS:
        return importlib.import_module(BUNDLED_OBSERVERS[name])
    for ep in importlib.metadata.entry_points(group='graphimo_web.observers', name=name):
        return ep.load()
    return discover()[0].get(name)
