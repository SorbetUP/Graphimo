"""What a rerun changed — the question the loop exists to answer.

A run record already carries its duration and its outputs. What nothing answered
was whether the newest run shows something different from the one before it,
which is the only reason to rerun a block at all. `changed = None` means "nothing
to compare", never "nothing changed": the two must not look alike.
"""
from __future__ import annotations
import hashlib, json

# Volatile keys: identical outputs must digest identically, so anything that
# changes on every render is excluded from the fingerprint.
VOLATILE = ('_display_id', '_markdown_html')


def digest(outputs, ports=None):
    """A fingerprint of what a run showed: its displayables *and* its port values.

    Both matter: a list has no rich output at all on this engine, it is displayed
    through its ports, so a fingerprint of the outputs alone was always 'empty' and
    every rerun read as unchanged. Duration is excluded on purpose.
    """
    clean = [
        {k: v for k, v in item.items() if k not in VOLATILE}
        for item in (outputs or [])
        if isinstance(item, dict)
    ]
    shown = [
        {k: port.get(k) for k in ('type', 'text', 'shape', 'dtype', 'summary', 'preview') if port.get(k) is not None}
        for port in (ports or [])
        if isinstance(port, dict)
    ]
    table = [
        {'rows': (port.get('table') or {}).get('total_rows'), 'columns': len((port.get('table') or {}).get('columns') or [])}
        for port in (ports or [])
        if isinstance(port, dict) and port.get('table')
    ]
    if not clean and not shown and not table:
        return 'empty'
    blob = json.dumps({'outputs': clean, 'ports': shown, 'tables': table}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode('utf-8')).hexdigest()[:16]


def _seconds(value):
    try:
        return round(float(value), 3)
    except (TypeError, ValueError):
        return None


def diff(history):
    """The newest run compared with the one before it, for one block.

    Three different things can make a rerun show something new, and a developer
    needs to tell them apart: they changed this block, an upstream value moved, or
    nothing moved and the block is not deterministic. `why` names which.
    """
    records = list(history or [])
    fingerprinted = [r for r in records if r.get('digest')]
    base = {'runs': len(records)}
    if not fingerprinted:
        return {**base, 'changed': None, 'why': 'no fingerprint'}
    current = fingerprinted[-1]
    base.update({'seconds': _seconds(current.get('seconds')), 'at': current.get('at')})
    if len(fingerprinted) == 1:
        return {**base, 'changed': None, 'why': 'first run'}
    previous = fingerprinted[-2]
    seconds, before = _seconds(current.get('seconds')), _seconds(previous.get('seconds'))
    changed = previous['digest'] != current['digest']
    same_source = previous.get('signature') == current.get('signature')
    same_inputs = (previous.get('parents') == current.get('parents') and
                   previous.get('controls', {}) == current.get('controls', {}))
    if changed:
        why = 'mine' if not same_source else ('upstream' if not same_inputs else 'random')
    else:
        why = 'source' if not same_source else 'nothing'
    return {
        **base,
        'changed': changed,
        'same_source': same_source,
        'same_inputs': same_inputs,
        'previous_seconds': before,
        'delta_seconds': round(seconds - before, 3) if None not in (seconds, before) else None,
        'previous_at': previous.get('at'),
        'previous_id': previous.get('id'),
        'why': why,
    }


def caption(iteration):
    """The one line a card shows, or `None` when there is nothing to say."""
    if not iteration or not iteration.get('runs'):
        return None
    parts = [f"×{iteration['runs']}"]
    seconds = iteration.get('seconds')
    if isinstance(seconds, (int, float)):
        parts.append(f"{seconds:.2f} s")
    if iteration.get('changed') is True:
        parts.append('changed')
    elif iteration.get('changed') is False:
        parts.append('unchanged')
    return ' · '.join(parts)


def tooltip(iteration):
    """What the caption cannot say in that space, for the hover."""
    if not iteration:
        return ''
    why = iteration.get('why')
    if why == 'no fingerprint':
        return 'No run recorded with a fingerprint yet'
    if why == 'first run':
        return 'First run with a fingerprint; rerun it to compare'
    delta = iteration.get('delta_seconds')
    cost = f", {delta:+.2f} s" if isinstance(delta, (int, float)) else ''
    if why == 'mine':
        return f'Outputs changed after you edited this block{cost}'
    if why == 'upstream':
        return f'Outputs changed, and this block was not edited: an upstream value moved{cost}'
    if why == 'random':
        return f'Same code, same inputs, different outputs: this block is not deterministic{cost}'
    if why == 'source':
        return 'Same outputs; the code or its inputs changed'
    return 'Same outputs, same source as the previous run'
