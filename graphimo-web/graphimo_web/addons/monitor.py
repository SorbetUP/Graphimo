"""Optional process metrics. No accelerator runtime is loaded."""
def measure(process):
    import psutil
    values = {}
    for key, read in (
        ('threads', lambda: process.num_threads()),
        ('ram_available', lambda: psutil.virtual_memory().available / 1048576),
        ('read_bytes', lambda: process.io_counters().read_bytes),
        ('write_bytes', lambda: process.io_counters().write_bytes),
    ):
        try:
            values[key] = read()
        except Exception:
            continue
    return values
