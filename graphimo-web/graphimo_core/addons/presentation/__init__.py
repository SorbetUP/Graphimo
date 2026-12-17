"""Project-local presentation references. Outputs stay in the canvas history."""
id = "presentation"
from pathlib import Path
action = "Presentation"
web_dir = Path(__file__).parent / "web"

import hashlib
import json
from ...project import atomic_text


def project_action(root, data):
    if 'preview' in data:
        from ...outputs import OutputBuffer
        buffer = OutputBuffer()
        import re
        for part in re.split(r'(?ms)(^\$\$[\s\S]*?\$\$$)', data['preview']):
            if not part.strip():
                continue
            if part.strip().startswith('$$') and part.strip().endswith('$$'):
                buffer.event('display_data', {'data': {'text/latex':part.strip()}})
            else:
                buffer.event('display_data', {'data': {'text/markdown':part}})
        return buffer.items
    path = root / 'presentations' / (data['entry'] + '.json')
    if path.resolve() != path or not path.is_relative_to(root):
        raise ValueError('Invalid presentation path')
    raw = path.read_bytes() if path.exists() else b'[]'
    revision = hashlib.sha256(raw).hexdigest()
    if 'pages' in data:
        if data['expected'] != revision:
            raise ValueError('Presentation changed. Reopen before saving.')
        raw = json.dumps(data['pages'], ensure_ascii=False, indent=2).encode()
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError('Presentation exceeds 8 MiB')
    pages = json.loads(raw)
    if not isinstance(pages, list):
        raise ValueError('Invalid presentation')
    for page in pages:
        if (not isinstance(page, dict)
                or not isinstance(page.get('name'), str)
                or not isinstance(page.get('ids'), list)
                or not all(isinstance(i, str) for i in page['ids'])):
            raise ValueError('Invalid view')
        if 'layout' in page and page['layout'] not in ('auto', 'two-col', 'single', 'freeform'):
            raise ValueError('Invalid layout')
        if 'notes' in page and not isinstance(page['notes'], str):
            raise ValueError('Invalid notes')
    if 'pages' in data:
        atomic_text(path, raw.decode())
    return dict(pages=pages, revision=hashlib.sha256(raw).hexdigest())
