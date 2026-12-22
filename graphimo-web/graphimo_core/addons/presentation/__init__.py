"""Project-local canvas presentation frames, text blocks, and image blocks."""
id = "presentation"
from pathlib import Path

web_dir = Path(__file__).parent / "web"

palette = {
    "name": "Presentation Frame",
    "signature": "Slide · Frame",
    "description": "Transparent slide frame on the canvas; set its order number and put blocks inside",
    "default_name": "Presentation Frame",
    "item_kind": "frame",
    "variants": [
        {
            "name": "Text Block",
            "signature": "Canvas · Text",
            "description": "Editable text block directly on the canvas (saved without editing Python)",
            "default_name": "Text Block",
            "item_kind": "text",
        },
        {
            "name": "Image Block",
            "signature": "Canvas · Image",
            "description": "Drop or pick an image directly on the canvas (saved without editing Python)",
            "default_name": "Image Block",
            "item_kind": "image",
        },
    ],
}

import hashlib
import json
import re
from ...project import atomic_text


def _validate_items(items):
    if not isinstance(items, list):
        raise ValueError("Invalid presentation items")
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
            raise ValueError("Invalid presentation item")
        if item.get("kind") not in ("frame", "text", "image"):
            raise ValueError("Invalid presentation item kind")
        for coord in ("x", "y", "width", "height"):
            val = item.get(coord)
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                raise ValueError(f"Invalid {coord}")
        if "order" in item and (not isinstance(item["order"], int) or isinstance(item["order"], bool) or item["order"] < 1):
            raise ValueError("Invalid slide order")
        if "title" in item and not isinstance(item["title"], str):
            raise ValueError("Invalid title")
        if "text" in item and not isinstance(item["text"], str):
            raise ValueError("Invalid text")
        if "image" in item and not isinstance(item["image"], str):
            raise ValueError("Invalid image")


def project_action(root, data):
    if "preview" in data:
        from ...outputs import OutputBuffer
        buffer = OutputBuffer()
        for part in re.split(r"(?ms)(^\$\$[\s\S]*?\$\$$)", data["preview"]):
            if not part.strip():
                continue
            if part.strip().startswith("$$") and part.strip().endswith("$$"):
                buffer.event("display_data", {"data": {"text/latex": part.strip()}})
            else:
                buffer.event("display_data", {"data": {"text/markdown": part}})
        return buffer.items

    path = root / "presentations" / (data["entry"] + ".json")
    if path.resolve() != path or not path.is_relative_to(root):
        raise ValueError("Invalid presentation path")
    raw = path.read_bytes() if path.exists() else b"[]"
    revision = hashlib.sha256(raw).hexdigest()

    if "items" in data:
        if data.get("expected") not in (None, revision):
            raise ValueError("Presentation changed. Reopen before saving.")
        _validate_items(data["items"])
        raw = json.dumps(data["items"], ensure_ascii=False, indent=2).encode()
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError("Presentation exceeds 8 MiB")
        atomic_text(path, raw.decode())
        return dict(items=data["items"], revision=hashlib.sha256(raw).hexdigest())

    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("Presentation exceeds 8 MiB")
    loaded = json.loads(raw)
    if isinstance(loaded, dict) and "items" in loaded:
        items = loaded["items"]
    elif isinstance(loaded, list):
        items = [item for item in loaded if isinstance(item, dict) and item.get("kind") in ("frame", "text", "image")]
    else:
        raise ValueError("Invalid presentation")
    _validate_items(items)
    return dict(items=items, revision=revision)
