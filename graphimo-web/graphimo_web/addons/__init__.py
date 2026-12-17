'''Discover installed and bundled extensions.'''
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path


def enabled(name):
    return os.getenv('GRAPHIMO_DISABLE_ADDONS') != '1' and name not in {
        item.strip() for item in os.getenv('GRAPHIMO_DISABLED', '').split(',')
    }


def discover(disabled=()):
    plugins, errors = {}, {}
    if os.getenv("GRAPHIMO_DISABLE_ADDONS") == "1":
        return plugins, errors
    candidates = {}
    for ep in (*importlib.metadata.entry_points(group='graphimo.addons'),
               *importlib.metadata.entry_points(group='graphimo_web.metablocks')):
        if ep.name in disabled or not enabled(ep.name):
            continue
        try:
            d=ep.load()
            candidates[d.id]=d
        except Exception as e:
            errors[ep.name]=str(e)
    # Source checkouts can discover bundled addon manifests too, without domain-specific core code.
    for manifest in (Path(__file__).parent).glob('*/manifest.json'):
        try:
            info=json.loads(manifest.read_text())
            if info.get('id') in disabled or not enabled(info.get('id', manifest.parent.name)):
                continue
            missing = [m for m in info.get('requires_modules', ()) if importlib.util.find_spec(m) is None]
            if missing:
                errors[info['id']] = 'Missing modules: ' + ', '.join(missing)
                continue
            module, attr=info['entrypoint'].split(':')
            d=getattr(importlib.import_module(module), attr)
            candidates.setdefault(d.id, d)
        except Exception as e:
            errors[manifest.parent.name]=str(e)
    # Resolve parents first. An extension contributes through its own hooks.
    import re
    pending = {}
    for name, plugin in candidates.items():
        try:
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', name) or name in disabled or not enabled(name):
                continue
            parents = getattr(plugin, 'requires_addons', ())
            if isinstance(parents, str):
                raise ValueError('requires_addons must be a sequence of ids')
            pending[name] = set(parents)
        except Exception as exc:
            errors[name] = str(exc)
    while pending:
        ready = [name for name, parents in pending.items() if parents <= plugins.keys()]
        if not ready:
            for name in pending:
                errors[name] = 'Missing or cyclic addon dependency'
            break
        for name in ready:
            del pending[name]
            try:
                plugin = candidates[name]
                # Optional version requirements complement the existing id-only contract.
                for parent, spec in getattr(plugin, 'requires_versions', {}).items():
                    from packaging.specifiers import SpecifierSet
                    if parent not in plugin.requires_addons or str(plugins[parent].version) not in SpecifierSet(spec):
                        raise ValueError(f'Incompatible addon: {parent} {spec}')
                extend = getattr(plugin, 'extend', None)
                if extend:
                    plugin = extend({key: plugins[key] for key in plugin.requires_addons})
                    if plugin.id != name:
                        raise ValueError('Extension changed its id')
                plugins[name] = plugin
            except Exception as exc:
                errors[name] = str(exc)
    return plugins, errors


BUNDLED_OBSERVERS = {'dvc': __name__ + '.dvc'}


def observer_examples(disabled=()):
    names = set(BUNDLED_OBSERVERS) | set(discover(disabled)[0])
    names.update(ep.name for ep in importlib.metadata.entry_points(group='graphimo_web.observers'))
    examples = {}
    for name in sorted(names):
        try:
            plugin = provider(name, disabled)
            if callable(getattr(plugin, 'observe_call', None)):
                example = getattr(plugin, 'observer_example', {})
                json.dumps(example, allow_nan=False)
                examples[name] = example
        except Exception:
            continue
    return examples


def provider(name, disabled=()):
    """Runtime-only extensions need no palette, UI or model schema."""
    if name in disabled or not enabled(name):
        return None
    if name in BUNDLED_OBSERVERS:
        return importlib.import_module(BUNDLED_OBSERVERS[name])
    for ep in importlib.metadata.entry_points(group='graphimo_web.observers', name=name):
        return ep.load()
    return discover(disabled)[0].get(name)
