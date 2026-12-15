"""Regenerate the bundled read-only preview with python -m graphimo_web.addons.pytorch.build_preview."""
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
    target = Path(__file__).parent / 'web/data/preview.json'
    target.write_text(json.dumps(preview, separators=(',', ':')) + '\n')


if __name__ == '__main__':
    main()
