"""Bounded visual projection of a live torch module, inside the kernel."""
from itertools import islice


def architecture(model, *, scope_only=False):
    import torch
    from torch import nn

    activations = (nn.Sigmoid, nn.ReLU, nn.GELU, nn.Tanh, nn.SiLU, nn.LeakyReLU,
                   nn.Softplus, nn.ELU, nn.Hardswish, nn.Mish, nn.ReLU6, nn.CELU,
                   nn.SELU, nn.Softsign, nn.Hardsigmoid, nn.Hardtanh, nn.LogSigmoid,
                   nn.Softshrink, nn.Hardshrink, nn.Tanhshrink, nn.Threshold)
    curves = {}
    def describe(layer):
        item = {'kind': type(layer).__name__}
        if isinstance(layer, nn.Linear):
            item.update(widths=[layer.in_features, layer.out_features], bias=layer.bias is not None)
        elif isinstance(layer, nn.Embedding):
            item['detail'] = f'{layer.num_embeddings} × {layer.embedding_dim}'
        elif isinstance(layer, (nn.Conv1d, nn.Conv2d, nn.Conv3d)):
            item['detail'] = f'{layer.in_channels} → {layer.out_channels} · kernel {layer.kernel_size}'
        elif type(layer) in activations:
            key = repr(layer)
            if key not in curves:
                with torch.no_grad():
                    curves[key] = layer(torch.linspace(-4, 4, 65)).tolist()
            item['curve'] = key
        elif isinstance(layer, nn.Dropout):
            item['detail'] = f'p = {layer.p}'
        elif isinstance(layer, nn.LayerNorm):
            item['detail'] = str(tuple(layer.normalized_shape))
        return item

    def hierarchy():
        items = []
        ids = {}
        for path, layer in islice(model.named_modules(), 501):
            parent = ids.get(path.rpartition('.')[0])
            ids[path] = len(items)
            items.append(dict(describe(layer), name=path, parent=parent, inputs=[]))
        return items

    def operation(node):
        label = getattr(node.target, '__name__', str(node.target))
        for cls in activations:
            if label.lower().rstrip('_') != cls.__name__.lower():
                continue
            # Sample only known elementwise functions with literal arguments.
            try:
                x = torch.linspace(-4, 4, 65)
                fn = node.target if callable(node.target) else getattr(torch.Tensor, label)
                values = fn(x, *node.args[1:], **node.kwargs)
                key = str((label, node.args[1:], node.kwargs))
                curves[key] = values.tolist()
                return dict(kind=cls.__name__, curve=key)
            except (TypeError, AttributeError, RuntimeError):
                break
        return dict(kind='+' if label == 'add' else label)

    class Outer(torch.fx.Tracer):
        def __init__(self, root_module):
            super().__init__()
            self.root_module = root_module

        def create_node(self, *args, **kwargs):
            node = super().create_node(*args, **kwargs)
            import sys
            frame = sys._getframe(1)
            helper = None
            forward_code = self.root_module.forward.__func__.__code__
            while frame:
                if frame.f_code is forward_code:
                    if scope_only:
                        node.meta['source_line'] = frame.f_lineno
                    if helper is not None:
                        node.meta['helper_call'] = ((id(helper), frame.f_lineno), helper.f_code.co_name)
                    break
                if (frame.f_locals.get('self') is self.root_module
                        and frame.f_code.co_name not in ('__call__', '_call_impl', '_wrapped_call_impl')):
                    helper = frame
                frame = frame.f_back
            return node

        def is_leaf_module(self, module, path):
            return not isinstance(module, nn.ModuleList)

    def overview():
        items, nested = [], []

        def project(module, parent=None, path=''):
            ids = {}
            inner_ids = {}
            helper_groups = {}
            helper_counts = {}
            cap = 500 if parent is None else 900
            for n in Outer(module).trace(module).nodes:
                if len(items) >= cap:
                    break
                label = getattr(n.target, '__name__', str(n.target))
                hc = n.meta.get('helper_call') if parent is None and not scope_only else None
                hid = hc[0] if hc else None
                g_idx = helper_groups.get(hid) if hid is not None else None
                links = list(dict.fromkeys(i for x in n.all_input_nodes for i in ids[x]))
                if (n.op == 'get_attr' or label in ('expand', 'transpose', 'getattr')
                        or (label == 'getitem' and len(n.args[0].users) == 1)
                        or (parent is not None and n.op == 'output')
                        or (parent is not None and n.op == 'placeholder' and len(n.users) == 1
                            and next(iter(n.users)) == n.next)):
                    ids[n] = [g_idx] if g_idx is not None else links
                    if hid is not None:
                        inner_ids[n] = list(dict.fromkeys(i for x in n.all_input_nodes for i in inner_ids.get(x, ())))
                    continue

                item_parent = parent
                if hc is not None and n.op not in ('placeholder', 'output'):
                    hname = hc[1]
                    if g_idx is None:
                        ext_links = [i for i in links]
                        g_idx = len(items)
                        helper_groups[hid] = g_idx
                        helper_counts[hid] = 0
                        items.append(dict(kind=hname, title=hname, name=hname, inputs=ext_links, module_call=True))
                    else:
                        ext_links = [i for i in links if i != g_idx]
                        for i in ext_links:
                            if i not in items[g_idx]['inputs']:
                                items[g_idx]['inputs'].append(i)
                    if helper_counts[hid] >= 36:
                        ids[n] = [g_idx]
                        continue
                    helper_counts[hid] += 1
                    item_parent = g_idx
                    links = list(dict.fromkeys(i for x in n.all_input_nodes for i in inner_ids.get(x, ())))

                item = dict(kind=label, name=path+label, inputs=links)
                if scope_only:
                    item['line'] = n.meta.get('source_line')
                    if label == 'einsum' and isinstance(n.args[0], str):
                        item['detail'] = n.args[0].replace('->', ' → ')
                    elif label in ('softmax', 'sum', 'mean', 'chunk', 'narrow', 'unflatten', 'flatten'):
                        item['detail'] = ', '.join(map(str, n.args[1:]))
                    elif label in ('mul', 'add', 'truediv') and len(n.args)>1:
                        for value in n.args:
                            if isinstance(value, (int,float)):
                                item['detail'] = f'{value:.5g}'
                if item_parent is not None:
                    item['parent'] = item_parent
                if n.op == 'placeholder':
                    item.update(kind='Input', name=label)
                elif n.op == 'output':
                    item['kind'] = 'Output'
                    outputs = n.args[0]
                    if isinstance(outputs, dict):
                        ports = {str(k): ids[v] for k,v in outputs.items() if isinstance(v, torch.fx.Node)}
                        if ports:
                            key = 'logits' if 'logits' in ports else next(iter(ports))
                            item.update(name=key, inputs=ports[key], outputs=ports)
                elif n.op == 'call_module':
                    item['module_call'] = True
                    layer = module.get_submodule(label)
                    prefix, _, index = label.rpartition('.')
                    if index.isdigit() and isinstance(module.get_submodule(prefix), nn.ModuleList):
                        if (items and items[-1]['name'] == path+prefix and links == [len(items)-1]
                                and items[-1].get('repeat') == type(layer).__name__
                                and len(n.all_input_nodes[0].users) == 1):
                            ids[n] = [g_idx] if g_idx is not None else links
                            if hid is not None:
                                inner_ids[n] = links
                            items[-1]['count'] += 1
                            nested.append((links[0], path+label, layer, True))
                            continue
                        item.update(name=path+prefix, kind='ModuleList', count=1, repeat=type(layer).__name__)
                        nested.append((len(items), path+label, layer, True))
                    else:
                        item.update(describe(layer))
                        if isinstance(layer, nn.Sequential):
                            short = label.rpartition('.')[2]
                            if short:
                                item['title'] = short
                        nested.append((len(items), path+label, layer, False))
                elif label == 'embedding':
                    item['kind'] = 'Token Embedding'
                    weight = n.args[1]
                    if getattr(weight, 'op', '') == 'get_attr':
                        item['detail'] = ' × '.join(map(str, module.get_parameter(weight.target).shape))
                elif label == 'matmul':
                    item['kind'] = 'MatMul'
                    rhs = n.args[1]
                    if getattr(rhs, 'op', '') == 'call_function' and rhs.args[1:] == ('T',):
                        if getattr(rhs.args[0], 'target', None) == 'lmhead':
                            vocab, dim = module.get_parameter('lmhead').shape
                            item.update(kind='LM Head', detail=f'{dim} → {vocab}')
                elif n.op in ('call_function','call_method'):
                    item.update(operation(n))
                new_idx = len(items)
                ids[n] = [g_idx] if g_idx is not None else [new_idx]
                if hid is not None:
                    inner_ids[n] = [new_idx]
                items.append(item)

        project(model)
        if scope_only:
            return items
        # Keep each scope independent. A failed trace only affects that scope.
        for parent, path, layer, include in nested:
            if len(items) >= 900:
                break
            if include:
                previous = items[parent].get('last')
                items[parent]['last'] = len(items)
                items.append(dict(describe(layer), name=path, parent=parent,
                                  inputs=[] if previous is None else [previous]))
                parent = len(items)-1
            if (type(layer).__module__.startswith('torch.nn.') and not isinstance(layer, nn.Sequential)) or path.count('.') > 10:
                continue
            start, queued = len(items), len(nested)
            try:
                project(layer, parent, path+'.')
            except Exception:
                del items[start:]
                del nested[queued:]
                for key, child in layer.named_children():
                    if len(items) >= 500:
                        break
                    name = path + '.' + key
                    nested.append((len(items), name, child, False))
                    items.append(dict(describe(child), name=name, parent=parent, inputs=[]))
        for item in items:
            item.pop('last', None)
        return items

    try:
        if isinstance(model, (nn.Linear, *activations)):
            nodes = [dict(describe(model), name='', inputs=[])]
        else:
            nodes = overview()
        mode = 'overview' if any('parent' in n for n in nodes) else 'flow'
        return dict(mode=mode, nodes=nodes, curves=curves)
    except Exception:
        return dict(mode='modules', nodes=hierarchy(), curves=curves)
