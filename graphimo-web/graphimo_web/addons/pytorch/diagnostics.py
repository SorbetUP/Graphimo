"""Opt-in probes for ordinary training loops. Times measure host dispatch, not GPU completion."""
from contextlib import contextmanager, suppress
import math
import os
from time import perf_counter


def _sample(tensor):
    # Slice before conversion, even for non-contiguous tensors.
    import torch
    if not isinstance(tensor, torch.Tensor) or tensor.is_meta or not tensor.numel():
        return {}
    with torch.no_grad():
        view = tensor.detach()
        while view.ndim and view.numel() > 256:
            if view.ndim == 1:
                view = view[:256]
                break
            view = view[0]
        values = view.float().reshape(-1).cpu().tolist()
        finite = [x for x in values if math.isfinite(x)]
        result = dict(shape=list(tensor.shape), nonfinite=len(values)-len(finite),
                      sample=[x if math.isfinite(x) else None for x in values[:8]])
        if finite:
            result['rms'] = math.sqrt(sum(x*x for x in finite)/len(finite))
            mean = sum(finite)/len(finite)
            result['std'] = math.sqrt(sum((x-mean)**2 for x in finite)/len(finite))
            result['zero_fraction'] = finite.count(0)/len(finite)
        return result


def _memory(device):
    import torch
    if device.type == 'cuda':
        usage = {}
        with suppress(Exception):
            usage['gpu_utilization_pct'] = torch.cuda.utilization(device)
        with suppress(Exception):
            usage['gpu_reserved_bytes'] = torch.cuda.memory_reserved(device)
        return {**usage, 'gpu_bytes':torch.cuda.memory_allocated(device),
                'backend':'rocm' if torch.version.hip else 'cuda'}
    if device.type == 'mps':
        usage = {}
        with suppress(Exception):
            usage['driver_bytes'] = torch.mps.driver_allocated_memory()
        return {**usage, 'gpu_bytes':torch.mps.current_allocated_memory(), 'backend':'mps'}
    return {}


@contextmanager
def observe(model, optimizer, *, layers=None, every=10, start=0, emit=None, checkpoint_every=None, states=None):
    """Sample 16 leaves by default or all explicitly selected paths at optimizer steps."""
    if checkpoint_every is not None and (type(checkpoint_every) is not int or checkpoint_every < 1):
        raise ValueError('checkpoint_every must be a positive integer')
    if type(every) is not int or every < 1:
        raise ValueError('every must be positive')
    if os.getenv('GRAPHIMO_DISABLE_ADDONS') == '1':
        yield
        return
    if emit is None:
        def emit(step, data):
            from IPython.display import display
            display({'application/json': data}, raw=True, display_id='layer-diagnostics',
                    metadata={'graphimo':{'step': step}})
    handles, selected, rows, clocks = [], {}, {}, {}
    step = start

    def before(name, inputs):
        if (step+1) % every == 0:
            with suppress(Exception):
                rows[name] = {'input':list(inputs[0].shape)} if inputs else {}
                if inputs:
                    rows[name]['input_sample'] = _sample(inputs[0])
                clocks[name] = perf_counter()

    def after(name, output):
        if name in clocks:
            with suppress(Exception):
                rows[name]['host_ms'] = (perf_counter()-clocks.pop(name))*1000
                rows[name]['activation'] = _sample(output)

    def report(opt, *args):
        nonlocal step
        step += 1
        if checkpoint_every and step % checkpoint_every == 0:
            try:
                import torch
                from ...kernel_support import publish_file
                import random
                import sys
                state = dict(step=step, model=model.state_dict(), optimizer=opt.state_dict(),
                             phase='after_optimizer_step', training=model.training,
                             rng=torch.get_rng_state(), python_rng=random.getstate())
                # Do not import NumPy for monitoring. Keep weights_only compatibility.
                if 'numpy' in sys.modules:
                    with suppress(Exception):
                        kind, keys, pos, cached, value = sys.modules['numpy'].random.get_state()
                        state['numpy_rng'] = (kind, keys.tolist(), pos, cached, value)
                if states:
                    state['states'] = {key: obj.state_dict() for key, obj in states.items()}
                if torch.cuda.is_initialized():
                    state['cuda_rng'] = torch.cuda.get_rng_state_all()
                if any(p.device.type == 'mps' for p in model.parameters()):
                    with suppress(Exception):
                        state['mps_rng'] = torch.mps.get_rng_state()
                publish_file(step, f'training-{step}.pt', lambda stream: torch.save(state, stream))
            except Exception as exc:
                import sys
                print(f'Checkpoint unavailable: {exc}', file=sys.stderr)
        if step % every:
            return
        try:
            metrics = {}
            for name, row in rows.items():
                row['kind'] = type(selected[name]).__name__
                with suppress(Exception):
                    weight = selected[name].weight
                    row['weight'] = _sample(weight)
                    row['gradient'] = _sample(weight.grad)
                for key in ('input_sample','activation','gradient','weight'):
                    if 'rms' in row.get(key, {}):
                        metrics[f'{name}.{key}_rms'] = row[key]['rms']
                    sample = row.get(key, {})
                    if 'zero_fraction' in sample:
                        metrics[f'{name}.{key}_zero_fraction'] = sample['zero_fraction']
                    if sample.get('nonfinite'):
                        metrics[f'{name}.{key}_nonfinite'] = sample['nonfinite']
                if 'std' in row.get('activation', {}):
                    metrics[f'{name}.activation_std'] = row['activation']['std']
                if 'host_ms' in row:
                    metrics[f'{name}.host_ms'] = row['host_ms']
            with suppress(Exception):
                metrics.update(_memory(next(model.parameters()).device))
            emit(step, dict(metrics, layers=rows.copy(), viewer='byhand.pytorch'))
        except Exception:
            pass  # Telemetry must not interrupt training.
        finally:
            rows.clear()
            clocks.clear()

    try:
        try:
            if optimizer is None:
                from torch.optim.optimizer import register_optimizer_step_post_hook
                parameters = {id(p) for p in model.parameters()}
                def local_report(opt, *args):
                    with suppress(Exception):
                        if any(id(p) in parameters for group in opt.param_groups for p in group['params']):
                            report(opt)
                handles.append(register_optimizer_step_post_hook(local_report))
            else:
                handles.append(optimizer.register_step_post_hook(report))
            if layers is not None:
                layers = set(layers)
            for path, layer in model.named_modules():
                if (path not in layers if layers is not None else any(layer.children())):
                    continue
                name = path or 'model'
                selected[name] = layer
                handles.append(layer.register_forward_pre_hook(lambda m,x,n=name: before(n,x)))
                handles.append(layer.register_forward_hook(lambda m,x,y,n=name: after(n,y)))
                if layers is None and len(selected) == 16:
                    break
        except Exception:
            for handle in handles:
                handle.remove()
            handles.clear()
        yield
    finally:
        for handle in handles:
            handle.remove()
