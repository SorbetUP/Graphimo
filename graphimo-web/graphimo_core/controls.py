"""Controls a block displays, the way a notebook cell displays a slider.

A block is an input and an output; a control is *part of the output*, not a knob
pasted next to a variable. That keeps a card readable, and it makes a control
composable: a group block can arrange displays the same way it arranges values.

    from graphimo_core.controls import slider

    # graphimo:node
    def tune():
        return slider('learning rate', 0, 1, 0.3, step=0.01)

Downstream reads `tune().value`, exactly as a marimo cell uses `slider.value`.
The value lives in the kernel (this module's `_VALUES`), so moving the control
does not re-run the block that declared it: only its descendants are stale.
"""
from __future__ import annotations

CONTROL_MIME = 'application/vnd.graphimo.control+json'

# Control values, by name, in the kernel. `Project` writes here when a person
# moves a control, and pushes the saved values back after a kernel restart.
_VALUES = {}


def set_value(name, value):
    """Write a control's value. Called by the engine, not by notebook code."""
    _VALUES[str(name)] = value
    return value


def values():
    """Return a copy of the current control values in the kernel."""
    return dict(_VALUES)


class Slider:
    """A numeric control displayed in a block's output, readable as `.value`."""

    def __init__(self, label, minimum, maximum, value=None, step=None, name=None):
        low, high = float(minimum), float(maximum)
        if not high > low:
            raise ValueError('a slider needs maximum > minimum')
        self.label = str(label)
        self.minimum = low
        self.maximum = high
        self.step = (
            float(step)
            if step
            else (1.0 if float(low).is_integer() and float(high).is_integer() else round((high - low) / 100, 6))
        )
        self.name = str(name or self.label)
        self.default = float(value if value is not None else low)
        if self.default < low or self.default > high:
            raise ValueError('a slider value must sit between its bounds')

    @property
    def value(self):
        return _VALUES.get(self.name, self.default)

    @value.setter
    def value(self, new):
        set_value(self.name, self._clamp(new))

    def _clamp(self, new):
        return min(self.maximum, max(self.minimum, float(new)))

    def bundle(self):
        return {
            'kind': 'slider',
            'name': self.name,
            'label': self.label,
            'min': self.minimum,
            'max': self.maximum,
            'step': self.step,
            'value': self.value,
        }

    def _repr_mimebundle_(self, include=None, exclude=None):
        """What IPython captures: the control, plus a plain-text fallback."""
        return {CONTROL_MIME: self.bundle(), 'text/plain': f'{self.label} = {self.value}'}

    def __repr__(self):
        return f'Slider({self.label!r}, {self.minimum}, {self.maximum}, value={self.value})'


def slider(label, minimum, maximum, value=None, step=None, name=None):
    """A slider displayed where the block's output is displayed."""
    return Slider(label, minimum, maximum, value, step, name)
