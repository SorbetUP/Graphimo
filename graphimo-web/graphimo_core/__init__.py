"""Graphimo independent Python-source runtime, experimental edition."""
__version__ = '1.0.0rc5'


def log_metric(step, **metrics):
    """Emit a live scalar metric record inside a running Graphimo kernel."""
    from .kernel_support import log_metric as _log_metric
    return _log_metric(step, **metrics)
