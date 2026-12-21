"""Persistent IPykernel transport. One kernel per project; messages correlated by parent id."""
from __future__ import annotations
import queue, time, sys, os
from pathlib import Path
from dataclasses import dataclass
from typing import Callable
from jupyter_client import KernelManager

COMM_TYPES = {'comm_open', 'comm_msg', 'comm_close'}
EVENT_TYPES = COMM_TYPES | {'stream', 'display_data', 'execute_result', 'update_display_data', 'error', 'clear_output'}

class KernelError(RuntimeError):
    pass


def parent_id(message):
    return message.get('parent_header', {}).get('msg_id')


def event_from(message):
    return {'kind': message['msg_type'], 'content': message['content'], 'buffers': message.get('buffers', [])}


@dataclass
class Execution:
    callback: Callable | None = None
    idle: bool = False
    reply: dict | None = None

    @property
    def done(self):
        return self.idle and self.reply is not None

    @property
    def error(self):
        if self.reply is None or self.reply.get('status') == 'ok':
            return None
        return self.reply.get('ename', 'Execution error') + ': ' + self.reply.get('evalue', '')

    def receive(self, message):
        kind = message['msg_type']
        if kind == 'status' and message['content'].get('execution_state') == 'idle':
            self.idle = True
        elif kind in EVENT_TYPES and self.callback:
            self.callback(event_from(message))


class Kernel:
    def __init__(self, cwd: Path):
        self.cwd=cwd
        self.python=sys.executable
        self.disabled_addons = ()
        self.manager=None
        self.client=None
        self.unsolicited=None
        self.changed_modules=set()
        self.samples=None
        self.resource_samplers = {}

    def start_sampling(self):
        self.resource_samplers = {}
        self.samples = []
        self.sample_origin = self.next_sample = time.monotonic()
        self.sample_interval = 1

    def sample(self, final=False):
        if self.samples is None:
            return
        now = time.monotonic()
        if not final and now < self.next_sample:
            return
        self.next_sample = now + self.sample_interval
        try:
            values = self.resources()
            if not values:
                return
            if not final and now - self.sample_origin >= 1:
                for name, plugin in self.resource_plugins.items():
                    try:
                        factory = getattr(plugin, 'AcceleratorSampler', None)
                        if not factory:
                            continue
                        if name not in self.resource_samplers:
                            self.resource_samplers[name] = factory()
                        reading = self.resource_samplers[name].sample()
                        if reading:
                            values.setdefault('accelerators', {}).update(reading)
                    except Exception:
                        continue
            if len(self.samples) >= 512:
                self.samples = self.samples[::2]
                self.sample_interval *= 2
            elapsed = round(now-self.sample_origin, 6)
            if self.samples:
                previous = self.samples[-1]
                interval = elapsed - previous['elapsed']
                if interval >= .1:
                    values['cpu_pct'] = round(100 * max(0,values['cpu_seconds']-previous['cpu_seconds'])/interval, 2)
            self.samples.append(dict(elapsed=elapsed, **values))
        except Exception:
            pass

    def finish_sampling(self):
        self.sample(final=True)
        rows, self.samples = self.samples, None
        return rows

    def live_resources(self):
        samples = self.samples
        return samples[-1].copy() if samples else self.resources()

    @property
    def resource_plugins(self):
        if not hasattr(self, '_plugins'):
            from .addons import discover
            self._plugins, self.addon_errors = discover(self.disabled_addons)
        return self._plugins

    def close_canvas(self):
        if not hasattr(self, '_plugins') or getattr(self, '_addons_closed', False):
            return
        self._addons_closed = True
        for name, plugin in reversed(self._plugins.items()):
            try:
                hook = getattr(plugin, 'close_canvas', None)
                if hook:
                    hook(self.cwd)
            except Exception as exc:
                self.addon_errors[name] = f'Closing canvas: {exc}'

    def resources(self):
        """Inspect the kernel process without sending work to a busy interpreter."""
        pid = getattr(getattr(self.manager, 'provisioner', None), 'pid', None)
        if not pid:
            return None
        try:
            import psutil
        except Exception:
            return None
        try:
            process = psutil.Process(pid)
            with process.oneshot():
                times = process.cpu_times()
                values = dict(rss=process.memory_info().rss, cpu_seconds=round(times.user + times.system, 2))
                for plugin in self.resource_plugins.values():
                    try:
                        if measure := getattr(plugin, 'measure', None):
                            extra = measure(process)
                            values.update({k:v for k,v in extra.items() if k not in values})
                    except Exception:
                        continue
                return values
        except Exception:
            return None

    def start(self):
        if self.client:
            return
        self.manager=KernelManager(kernel_name='python3')
        self.manager.kernel_spec.argv=[self.python, '-m', 'ipykernel_launcher', '-f', '{connection_file}']
        env=os.environ.copy()
        if self.python != sys.executable:
            binary = Path(self.python).parent
            env['PATH'] = str(binary) + os.pathsep + env.get('PATH', '')
            for name in ('VIRTUAL_ENV', 'CONDA_PREFIX', 'CONDA_DEFAULT_ENV', 'PYTHONHOME'):
                env.pop(name, None)
            if (binary.parent / 'conda-meta').is_dir():
                env['CONDA_PREFIX'] = str(binary.parent)
        env['GRAPHIMO_DISABLED'] = ','.join([env.get('GRAPHIMO_DISABLED',''), *self.disabled_addons])
        env['PLOTLY_RENDERER']='plotly_mimetype'
        env['PYTHONDONTWRITEBYTECODE']='1'
        env['PYTHONPYCACHEPREFIX']=str(self.cwd/'.graphimo'/'pycache-runtime')
        env['PYTHONPATH']=str(Path(__file__).resolve().parent.parent)+os.pathsep+env.get('PYTHONPATH', '')
        self.manager.start_kernel(cwd=str(self.cwd), env=env)
        self.client=self.manager.blocking_client()
        self.client.start_channels()
        try:
            self.client.wait_for_ready(timeout=30)
        except Exception:
            self.close()
            raise
        self.execute('from graphimo_core.kernel_support import run_call as __g_run, restore as __g_restore\n__g_ns = {}\n__g_results = {}')
    def _receive(self, pending, timeout=None):
        """One message pump for sequential and parallel requests.

        Each request finishes after both its shell reply and IOPub idle.
        Late messages must not be assigned to an unrelated block.
        """
        deadline = time.monotonic() + timeout if timeout is not None else None
        while not all(job.done for job in pending.values()):
            self.sample()
            if deadline is not None and time.monotonic() >= deadline:
                raise KernelError('Execution timed out')
            if not self.manager.is_alive():
                raise KernelError('Python kernel exited')
            try:
                message = self.client.get_iopub_msg(timeout=.1)
            except queue.Empty:
                message = None
            if message is not None:
                job = pending.get(parent_id(message))
                if job is not None:
                    job.receive(message)
                elif self.unsolicited and message['msg_type'] in EVENT_TYPES:
                    self.unsolicited(event_from(message))
            try:
                message = self.client.get_shell_msg(timeout=.01)
            except queue.Empty:
                continue
            job = pending.get(parent_id(message))
            if job is not None:
                job.reply = message['content']

    def execute(self, code, callback=None, timeout=None):
        if not self.client:
            self.start()
        events = []

        def receive(event):
            events.append(event)
            if callback:
                callback(event)

        job = Execution(receive)
        mid = self.client.execute(code, store_history=False, allow_stdin=False, stop_on_error=False)
        try:
            self._receive({mid: job}, timeout)
        except Exception:
            # Incomplete execution is not a known, reusable kernel state.
            self.close()
            raise
        if job.error:
            raise KernelError(job.error)
        return events

    def _control(self, kind, content):
        msg=self.client.session.msg(kind, content)
        self.client.control_channel.send(msg)
        mid=msg['header']['msg_id']
        deadline=time.monotonic()+15
        while time.monotonic() < deadline:
            try:
                r=self.client.get_control_msg(timeout=.3)
                if r.get('parent_header', {}).get('msg_id') == mid:
                    if r['content'].get('status') == 'error':
                        raise KernelError(str(r['content']))
                    return r['content']
            except queue.Empty:
                pass
        raise KernelError('Subshell control timed out')
    def execute_batch(self, jobs, timeout=None):
        """Send one execution per subshell, multiplex events by request ID."""
        if not jobs:
            return {}
        if len(jobs) == 1:
            ident, code, callback=jobs[0]
            try:
                self.execute(code, callback, timeout=timeout)
                return {ident: None}
            except Exception as e:
                if self.manager and not self.manager.is_alive():
                    self.close()
                return {ident: str(e)}
        if not self.client:
            self.start()
        subs=[]
        pending={}
        by_id={}
        try:
            # Provision the entire batch before executing any user code. Avoid
            # overlapping control requests with a newly launched execution.
            for _ in jobs:
                subs.append(self._control('create_subshell_request', {})['subshell_id'])
            for (ident, code, callback), sub in zip(jobs, subs):
                content={'code': code, 'silent': False, 'store_history': False, 'user_expressions': {}, 'allow_stdin': False, 'stop_on_error': False}
                msg=self.client.session.msg('execute_request', content)
                msg['header']['subshell_id']=sub
                job = Execution(callback)
                pending[msg['header']['msg_id']] = job
                by_id[ident] = job
                self.client.shell_channel.send(msg)
            self._receive(pending, timeout)
            return {ident: job.error for ident, job in by_id.items()}
        except Exception as exc:
            # Never retry automatically: functions may have external side effects.
            self.close()
            return {ident: str(exc) for ident, _, _ in jobs}
        finally:
            if self.client:
                for sub in subs:
                    try:
                        self._control('delete_subshell_request', {'subshell_id': sub})
                    except Exception:
                        pass
    def widget_message(self, ident, data, callback, buffers=()):
        if not self.client:
            raise KernelError('Kernel not running')
        # Use the actual Jupyter comm protocol; a barrier drains shell/iopub events.
        msg=self.client.session.msg('comm_msg', {'comm_id': ident, 'data': data})
        previous=self.unsolicited
        self.unsolicited=callback
        try:
            self.client.session.send(self.client.shell_channel.socket, msg, buffers=list(buffers))
            self.execute('pass', callback, timeout=30)
        finally:
            self.unsolicited=previous
    def drain(self, callback, limit=100):
        if not self.client:
            return
        for _ in range(limit):
            try:
                msg=self.client.get_iopub_msg(timeout=0)
            except queue.Empty:
                break
            if msg['msg_type'] in COMM_TYPES:
                callback(event_from(msg))
    def load(self, source, filename):
        # Do not expose internal kernel machinery to the source namespace.
        imports = ''.join(f'__import__("sys").modules.pop({name!r}, None)\n' for name in self.changed_modules)
        self.execute(imports + f'__g_ns = {{"__name__": "__graphimo_project__", "__file__": {str(filename)!r}}}\nexec(compile({source!r}, {str(filename)!r}, "exec"), __g_ns)\nfrom graphimo_core.kernel_support import instrument_groups as __g_instrument\n__g_instrument(__g_ns, {str(self.cwd)!r})')
        self.changed_modules.clear()
    def interrupt(self):
        if self.manager and self.manager.is_alive():
            self.manager.interrupt_kernel()
    def kill(self):
        if self.manager and self.manager.is_alive():
            self.close()
    def close(self):
        if self.client:
            self.client.stop_channels()
            self.client=None
        if self.manager:
            try:
                self.manager.shutdown_kernel(now=True)
            finally:
                self.manager=None
