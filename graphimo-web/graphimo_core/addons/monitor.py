"""Optional process metrics. No accelerator runtime is loaded."""
id = "monitor"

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


def accelerators():
    """System-wide readings only. Never import a compute runtime."""
    import math
    import platform
    import re
    import shutil
    import subprocess
    from pathlib import Path
    values = {}

    def record(label, value):
        try:
            number = float(value)
            if math.isfinite(number) and number >= 0 and ('%' not in label or number <= 100):
                values[label] = number
        except ValueError:
            pass

    if platform.system() == 'Darwin':
        output = subprocess.check_output(['/usr/sbin/ioreg','-r','-c','AGXAccelerator','-d','1'],
                                         timeout=1, text=True, stderr=subprocess.DEVNULL)
        for line in output.splitlines():
            if '"PerformanceStatistics"' not in line:
                continue
            for key, label, scale in [('Device Utilization %','Apple GPU (%)',1),
                                      ('In use system memory','Apple GPU system memory (MiB)',1048576)]:
                match = re.search('"' + key + '"=([0-9]+)', line)
                if match:
                    record(label, int(match[1])/scale)
        return values
    for device in Path('/sys/class/drm').glob('card[0-9]*/device'):
        try:
            if not device.parent.name[4:].isdigit() or (device/'vendor').read_text().strip() != '0x1002':
                continue
        except OSError:
            continue
        for file, label, scale in [('gpu_busy_percent','GPU (%)',1),('mem_info_vram_used','VRAM (MiB)',1048576)]:
            try:
                record(f'AMD {device.parent.name} {label}', int((device/file).read_text())/scale)
            except (OSError, ValueError):
                continue
    tool = shutil.which('nvidia-smi')
    if tool:
        try:
            output = subprocess.check_output([tool, '--query-gpu=index,utilization.gpu,memory.used',
                '--format=csv,noheader,nounits'], text=True, timeout=1, stderr=subprocess.DEVNULL)
            for line in output.splitlines():
                index, usage, memory = map(str.strip, line.split(','))
                record(f'NVIDIA {index} GPU (%)', usage)
                record(f'NVIDIA {index} VRAM (MiB)', memory)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return values


class AcceleratorSampler:
    def __init__(self):
        self.next = 0
        from queue import SimpleQueue
        self.readings = SimpleQueue()

    def sample(self):
        import time
        import threading
        now = time.monotonic()
        if now >= self.next:
            self.next = now + 5
            threading.Thread(target=self._read, daemon=True).start()
        return None if self.readings.empty() else self.readings.get_nowait()

    def _read(self):
        try:
            self.readings.put(accelerators())
        except Exception:
            self.readings.put({})
