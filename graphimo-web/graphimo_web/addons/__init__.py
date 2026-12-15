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
    return plugins, errors
