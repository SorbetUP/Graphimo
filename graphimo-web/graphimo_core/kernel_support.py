"""Helpers executed inside the actual IPython kernel, never in the web server."""
from __future__ import annotations
import json
import re
from pathlib import Path
import cloudpickle
import pickle
from IPython.display import display

class LimitedWriter:
    def __init__(self, stream, limit):
        self.stream, self.limit, self.size=stream, limit, 0
    def write(self, data):
        self.size += len(data)
        if self.size > self.limit:
            raise ValueError('Snapshot size limit exceeded')
        return self.stream.write(data)


from functools import lru_cache
from contextlib import contextmanager, ExitStack, suppress
import sys


@contextmanager
def observe_call(options, args, snapshot_path=None):
    with ExitStack() as stack:
        if snapshot_path:
            token = _attachment_dir.set(Path(snapshot_path).parent)
            stack.callback(_attachment_dir.reset, token)
        for name, config in options.items():
            try:
                addon = runtime_addons().get(name)
                if addon is None:
                    print(f'Observer {name} unavailable', file=sys.stderr)
                    continue
                observer = addon.observe_call(dict(args), **config)
                observer.__enter__()
                # A probe must never suppress a user exception or fail a completed call.
                stack.push(lambda *exc, n=name, o=observer: _release(n, o, *exc))
            except Exception as exc:
                print(f'Observer {name}: {exc}', file=sys.stderr)
        yield


def _release(name, observer, *exc_info):
    try:
        observer.__exit__(*exc_info)
    except Exception as exc:
        print(f'Observer {name}: {exc}', file=sys.stderr)



@lru_cache(maxsize=1)
def runtime_addons():
    from graphimo_core.addons import discover
    return discover()[0]


def checkpoint_kind(value):
    for addon in runtime_addons().values():
        with suppress(Exception):
            hook = getattr(addon, 'checkpoint_kind', None)
            if hook and (kind := hook(value)):
                return kind
    return 'python-checkpoint'


def describe(value):
    info={'type': type(value).__name__}
    for addon in runtime_addons().values():
        with suppress(Exception):
            hook = getattr(addon, 'describe_output', None)
            if hook and (preview := hook(value)):
                return {**info, **preview}
    if type(value) in (str, int, float, bool, type(None)):
        info['text']=str(value)[: 4000]
    else:
        info['text']=type(value).__module__+'.'+type(value).__name__
    if hasattr(value, 'shape'):
        try:
            info['shape']=[int(n) for n in value.shape]
        except Exception:
            pass
    if hasattr(value, 'dtype'):
        try:
            info['dtype']=str(value.dtype)
        except Exception:
            pass
    # Give generic container outputs a useful, bounded preview without calling
    # repr() on arbitrary user objects. This is especially helpful for Group
    # ports, whose values are often dictionaries containing named results.
    if type(value) is dict:
        keys=[]
        for key in value:
            if type(key) in (str, int, float, bool):
                keys.append(str(key)[:48])
            if len(keys) == 4:
                break
        summary=f"dict · {len(value)} keys"
        if keys:
            summary += " · " + ", ".join(keys)
            if len(value) > len(keys):
                summary += ", …"
        info['summary']=summary[:180]
    elif type(value) in (list, tuple, set, frozenset):
        info["summary"]=f"{type(value).__name__} · {len(value)} items"
        # A bounded peek at the contents. Without it the run record held no part of
        # a list at all, so two different lists were indistinguishable.
        head=list(value)[:4]
        info["preview"]=(repr(head)[:120] + (", …" if len(value) > len(head) else ""))
    try:
        import pandas as pd
        if isinstance(value, (pd.DataFrame, pd.Series)):
            frame=value.to_frame() if isinstance(value, pd.Series) else value
            total_rows, total_cols=frame.shape
            frame=frame.iloc[: 1000,: 100]
            info['table']={'columns': [str(c) for c in frame.columns], 'total_rows': total_rows, 'total_columns': total_cols, 'rows': json.loads(frame.to_json(orient='values', date_format='iso', default_handler=str))}
    except Exception:
        pass
    return info


def describe_port(value):
    """Return a small, JSON-safe port summary without serializing rich values."""
    info={'type': type(value).__name__}
    if type(value) in (str, int, float, bool, type(None)):
        info['text']=str(value)[: 4000]
    else:
        info['text']=type(value).__module__+'.'+type(value).__name__
    try:
        info['shape']=[int(size) for size in value.shape]
    except Exception:
        pass
    try:
        info['dtype']=str(value.dtype)
    except Exception:
        pass
    if type(value) is dict:
        keys=[]
        for key in value:
            if type(key) in (str, int, float, bool):
                keys.append(str(key)[:48])
            if len(keys) == 4:
                break
        info['summary']=f"dict · {len(value)} keys" + (" · "+", ".join(keys) if keys else "")
    elif type(value) in (list, tuple, set, frozenset):
        info["summary"]=f"{type(value).__name__} · {len(value)} items"
        # A bounded peek at the contents. Without it the run record held no part of
        # a list at all, so two different lists were indistinguishable.
        head=list(value)[:4]
        info["preview"]=(repr(head)[:120] + (", …" if len(value) > len(head) else ""))
    return info


def _input_stamp(value, seen=None):
    """Observe input aliases and changes without invoking user serialization."""
    kind = type(value)
    if kind in (int, float, str, bytes, complex, bool, type(None)):
        # Equal hashes (notably -1 and -2) need not mean identical values.
        return hash((id(value), value))
    if seen is None:
        seen = set()
    key = id(value)
    if key in seen:
        return key
    seen.add(key)
    if kind in (list, tuple, set, frozenset):
        return hash((key, tuple(_input_stamp(v, seen) for v in value)))
    if kind is dict:
        return hash((key, tuple((_input_stamp(k, seen), _input_stamp(v, seen)) for k, v in value.items())))
    if kind is bytearray:
        return hash((key, bytes(value)))
    for addon in runtime_addons().values():
        hook = getattr(addon, 'mutation_stamp', None)
        if hook and (stamp := hook(value)) is not None:
            return key, stamp
    try:
        view = memoryview(value)
    except TypeError:
        return key
    with view:
        import hashlib
        if 'O' in view.format:
            raise ValueError('Object buffers cannot be verified from raw bytes')
        digest = hashlib.sha256()
        if view.c_contiguous:
            digest.update(view)
        elif view.nbytes:
            # Slicing a strided view avoids materialising an entire array.
            row_bytes = view.nbytes // len(view)
            if row_bytes > 4 * 1024 * 1024:
                raise ValueError('Strided row exceeds comparison budget')
            rows = max(1, 4 * 1024 * 1024 // row_bytes)
            for start in range(0, len(view), rows):
                digest.update(view[start:start+rows].tobytes())
        return key, view.format, view.shape, view.strides, digest.digest()


def run_call(ns, results, ident, function, bindings, output_count, snapshot_path, limit, observers=None):
    import ast
    names = {node.id for expr in bindings.values() for node in ast.walk(ast.parse(expr, mode="eval"))
             if isinstance(node, ast.Name) and node.id in results}
    def stamp(name):
        try:
            return _input_stamp(results[name])
        except Exception:
            # Unobservable inputs must not prevent execution or yield a cache hit.
            return None

    before = {name: stamp(name) for name in names}
    try:
        return _run_call(ns, results, ident, function, bindings, output_count, snapshot_path, limit, observers)
    finally:
        changed = [name for name, old in before.items() if old is None or old != stamp(name)]
        if changed:
            display({"application/vnd.graphimo.mutated+json": changed}, raw=True)


def _run_call(ns, results, ident, function, bindings, output_count, snapshot_path, limit, observers=None):
    import inspect
    from IPython import get_ipython
    # Keep previous successful result until a new result is fully validated.
    args={k: eval(compile(v, '<graphimo input>', 'eval'), ns, results) for k, v in bindings.items()}
    shell=get_ipython()
    publisher=shell.display_pub if shell is not None else None
    published=[]
    original_publish=getattr(publisher, 'publish', None)
    if original_publish:
        def capture_publish(*publish_args, **publish_kwargs):
            data=publish_kwargs.get('data', publish_args[0] if publish_args else None)
            if isinstance(data, dict):
                published.append(dict(data))
            return original_publish(*publish_args, **publish_kwargs)
        publisher.publish=capture_publish
    try:
        fn=ns[function]
        if getattr(fn, '__graphimo_output_count__', None) is not None:
            # Group boundary previews must include Python defaults as well as
            # explicit Graphimo bindings. The function call itself already
            # applies these defaults; mirror that resolved call at the UI
            # boundary without changing the execution arguments.
            bound=inspect.signature(fn).bind_partial(**args)
            bound.apply_defaults()
            display({'application/vnd.graphimo.group-inputs+json': {
                'ports': [
                    {'name': name, **describe_port(value)}
                    for name, value in bound.arguments.items()
                ],
            }}, raw=True)
        is_group=bool(getattr(fn, '__graphimo_is_group__', False))
        owner_token=None
        if is_group:
            # A Group rerun invalidates every runtime object captured from its
            # previous execution. These values remain inside the live kernel;
            # the service only ever receives the path used to look one up.
            _purge_nested_results(ident)
            owner_token=_runtime_owner.set(ident)
        try:
            with observe_call(observers or {}, args, snapshot_path):
                value=fn(**args)
        except BaseException:
            if is_group:
                _purge_nested_results(ident)
            raise
        finally:
            if is_group:
                _runtime_owner.reset(owner_token)
    finally:
        if original_publish:
            publisher.publish=original_publish
    if inspect.isawaitable(value):
        # IPykernel already owns an asyncio loop. Async nodes require a separate
        # supported async execution path; fail explicitly in this alpha.
        if inspect.iscoroutine(value): value.close()
        raise TypeError('Async nodes are not supported in this runtime yet')
    if output_count > 1 and (not isinstance(value, tuple) or len(value) != output_count):
        raise ValueError(f'Expected tuple with {output_count} outputs')
    if output_count == 0 and value is not None:
        raise ValueError('Expected no returned output')
    # A rich return may be useful as an implicit preview (e.g. a Plotly
    # Figure returned from a node). Keep it separate from the port value and
    # suppress only an identical rich MIME representation already published
    # explicitly during this call.
    if value is not None and shell is not None:
        try:
            rich_bundle, rich_metadata=shell.display_formatter.format(value)
            rich_html=rich_bundle.get('text/html')
            scripted_html=isinstance(rich_html, str) and re.search(r'<script\b', rich_html, re.IGNORECASE)
            rich_bundle={k: v for k, v in rich_bundle.items() if k != 'text/plain' or scripted_html}
            missing_bundle={}
            missing_metadata={}
            for mime, data in rich_bundle.items():
                is_duplicate=False
                for bundle in published:
                    if mime not in bundle:
                        continue
                    try:
                        equal=bundle[mime] == data
                        if isinstance(equal, bool) and equal:
                            is_duplicate=True
                            break
                    except Exception:
                        continue
                if not is_duplicate:
                    missing_bundle[mime]=data
                    if mime in rich_metadata:
                        missing_metadata[mime]=rich_metadata[mime]
            # Keep each rich representation once while preserving formats
            # not present in the explicit display emitted by the node.
            if missing_bundle:
                display(missing_bundle, raw=True, metadata=missing_metadata)
        except Exception:
            # Preview formatting must never turn a successful node call into
            # an execution failure; the value remains available through ports.
            pass
    info=[describe(v) for v in (value if output_count > 1 else [value] if output_count else [])]
    # snapshot before subsequent nodes can modify the result in place
    checkpoint={'saved': False, 'reason': 'disabled'}
    if limit:
        try:
            with open(snapshot_path, 'wb') as f:
                cloudpickle.dump(value, LimitedWriter(f, limit))
            checkpoint={'saved': True, 'kind': checkpoint_kind(value)}
        except Exception as e:
            Path(snapshot_path).unlink(missing_ok=True)
            checkpoint={'saved': False, 'reason': str(e)[: 500]}
    results[ident]=value
    display({'application/vnd.graphimo.result+json': {'ports': info, 'checkpoint': checkpoint}}, raw=True)



class _CheckpointReader(pickle.Unpickler):
    def find_class(self, module, name):
        # Archived sliders are immutable. Resolve their original class on read.
        if module == 'graphimo_web.controls' and name == 'Slider':
            from .controls import Slider
            return Slider
        return super().find_class(module, name)


def restore(results, variable, filename):
    with open(filename, 'rb') as f:
        results[variable]=_CheckpointReader(f).load()

# Runtime-only instrumentation. The on-disk group functions remain standard Python.
from contextvars import ContextVar
_attachment_dir = ContextVar('graphimo_attachment_dir', default=None)


def publish_file(step, name, write, *, data=None):
    """Hand a closed file to the server through the current job's temporary directory."""
    import uuid
    directory = _attachment_dir.get()
    if directory is None:
        raise RuntimeError('No active observed call')
    key = uuid.uuid4().hex
    with (directory/key).open('xb') as stream:
        write(stream)
    display({'application/json':{**(data or {}), 'attachment':name}}, raw=True,
            metadata={'graphimo':{'step':step, 'file':key}})


_group_path=ContextVar('graphimo_group_path', default=())
_runtime_owner=ContextVar('graphimo_runtime_owner', default=None)
_NESTED_RESULT_PREFIX='__graphimo_nested__:'
_MAX_NESTED_PATH=32
_MAX_NESTED_RESULTS_PER_OWNER=2048
_MAX_NESTED_RESULTS_TOTAL=8192
_nested_results={}

def nested_result_key(path):
    """Return a non-Python-identifier key for a bounded nested runtime path."""
    if not isinstance(path, tuple) or not path or len(path) > _MAX_NESTED_PATH:
        return None
    if any(not isinstance(part, str) or not part or '/' in part for part in path):
        return None
    return _NESTED_RESULT_PREFIX + '/'.join(path)

def _purge_nested_results(owner):
    prefix=_NESTED_RESULT_PREFIX + owner + '/'
    for key in tuple(_nested_results):
        if key.startswith(prefix):
            del _nested_results[key]

def _store_nested_result(path, value):
    key=nested_result_key(path)
    if key is None:
        return False
    owner_prefix=_NESTED_RESULT_PREFIX + path[0] + '/'
    count=sum(1 for item in _nested_results if item.startswith(owner_prefix))
    if count >= _MAX_NESTED_RESULTS_PER_OWNER or (key not in _nested_results and len(_nested_results) >= _MAX_NESTED_RESULTS_TOTAL):
        return False
    _nested_results[key]=value
    return True

def nested_runtime_object(key):
    """Resolve an opaque runtime key inside the kernel, never in the service."""
    if not isinstance(key, str) or not key.startswith(_NESTED_RESULT_PREFIX) or len(key) > 512:
        raise KeyError('Invalid nested runtime reference')
    try:
        return _nested_results[key]
    except KeyError as exc:
        raise KeyError('Nested runtime reference expired; rerun its containing Group') from exc

def group_call(ident, fn, **kwargs):
    path=_group_path.get()+(ident,)
    token=_group_path.set(path)
    inputs=[{'name': name, **describe_port(value)} for name, value in kwargs.items()]
    display({'application/vnd.graphimo.inner+json': {'path': list(path), 'status': 'running', 'input_ports': inputs}}, raw=True)
    try:
        value=fn(**kwargs)
        # Keep the actual Python object in this kernel process. A bounded path
        # is the only handle exposed to the service; the object is never copied
        # or serialized to the HTTP server.
        owner=_runtime_owner.get()
        if owner and getattr(fn, '__graphimo_meta_scope__', None):
            _store_nested_result((owner, *path), value)
        # preserve the declared port count, including single tuple-valued outputs
        count=getattr(fn, '__graphimo_output_count__', None)
        parts=list(value) if count and count > 1 and isinstance(value, tuple) else [value] if value is not None else []
        display({'application/vnd.graphimo.inner+json': {'path': list(path), 'status': 'valid', 'ports': [describe(x) for x in parts]}}, raw=True)
        return value
    except BaseException as e:
        display({'application/vnd.graphimo.inner+json': {'path': list(path), 'status': 'error', 'reason': str(e)}}, raw=True)
        raise
    finally:
        _group_path.reset(token)

def instrument_groups(ns, root):
    import ast, sys, types
    from .groups import group_function, GroupSource
    from .source import contract
    root=Path(root).resolve()
    for module in list(sys.modules.values()):
        file=getattr(module, '__file__', None)
        if not file:
            continue
        try:
            path=Path(file).resolve()
        except Exception:
            continue
        if not path.is_relative_to(root) or path.suffix != '.py':
            continue
        try:
            text=path.read_text()
            fn=group_function(text)
        except (OSError, ValueError, SyntaxError, UnicodeError):
            continue
        if not fn:
            continue
        model=GroupSource(text, root).model
        by_var={n.variable: i for i, n in model.instances.items()}
        # Tag definitions for correct tuple port semantics.
        for name, d in model.definitions.items():
            obj=getattr(module, name, None)
            if callable(obj):
                try:
                    obj.__graphimo_output_count__=len(d.outputs)
                    if d.kind == 'meta' and isinstance(d.scope, str):
                        obj.__graphimo_meta_scope__=d.scope
                except Exception:
                    pass
        for stmt in fn.body:
            if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name) and stmt.targets[0].id in by_var and isinstance(stmt.value, ast.Call):
                call=stmt.value
                stmt.value=ast.copy_location(ast.Call(func=ast.Name(id='__graphimo_group_call', ctx=ast.Load()), args=[ast.Constant(by_var[stmt.targets[0].id]), call.func], keywords=call.keywords), call)
        module.__dict__['__graphimo_group_call']=group_call
        old=getattr(module, fn.name)
        exec(compile(ast.fix_missing_locations(ast.Module(body=[fn], type_ignores=[])), str(path), 'exec'), module.__dict__)
        new=getattr(module, fn.name)
        new.__graphimo_output_count__=len(contract(text, fn).outputs)
        new.__graphimo_is_group__=True
        # Update existing aliases in other local modules and the project namespace.
        for space in [ns]+[m.__dict__ for m in list(sys.modules.values()) if isinstance(m, types.ModuleType) and getattr(m, '__file__', None) and str(getattr(m, '__file__', '')).startswith(str(root))]:
            for k, v in list(space.items()):
                if v is old:
                    space[k]=new


def log_metric(step, **metrics):
    """Emit a live scalar metric record during a block run (shows up in .step-trend and client.steps)."""
    clean = {}
    for key, value in metrics.items():
        if isinstance(value, (int, float, bool)) or value is None:
            clean[key] = value
        else:
            clean[key] = float(value) if hasattr(value, '__float__') else str(value)
    display(
        {'application/json': {'step': step, **clean}},
        raw=True,
        metadata={'graphimo': {'step': step}},
        display_id='metrics',
    )
    return clean
