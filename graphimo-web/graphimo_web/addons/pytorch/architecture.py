"""Bounded visual projection of a live torch module, inside the kernel."""
from itertools import islice


def architecture(model):
    import torch
    from torch import nn

    activations = (nn.Sigmoid, nn.ReLU, nn.GELU, nn.Tanh, nn.SiLU, nn.LeakyReLU,
                   nn.Softplus, nn.ELU, nn.Hardswish, nn.Mish, nn.ReLU6)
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

    def overview():
        # Trace the outer forward without inlining the transformer blocks.
        class Outer(torch.fx.Tracer):
            def is_leaf_module(self, module, path):
                return not isinstance(module, (nn.ModuleList, nn.Sequential))

        items, ids, nested = [], {}, []
        for n in Outer().trace(model).nodes:
            label = getattr(n.target, '__name__', str(n.target))
            links = list(dict.fromkeys(i for x in n.all_input_nodes for i in ids[x]))
            if n.op == 'get_attr' or label in ('expand', 'getitem', 'transpose', 'getattr'):
                ids[n] = links
                continue
            item = dict(kind=label, name=label, inputs=links)
            if n.op == 'placeholder':
                item['kind'] = 'Input'
            elif n.op == 'output':
                item['kind'] = 'Output'
                outputs = n.args[0]
                if isinstance(outputs, dict) and 'logits' in outputs:
                    item['outputs'] = {key: ids[node] for key, node in outputs.items() if isinstance(node, torch.fx.Node)}
                    if 'logits' in item['outputs']:
                        item.update(name='logits', inputs=item['outputs']['logits'])
            elif n.op == 'call_module':
                layer = model.get_submodule(label)
                prefix, _, index = label.rpartition('.')
                if index.isdigit() and isinstance(model.get_submodule(prefix), nn.ModuleList):
                    if items and items[-1]['name'] == prefix and links == [len(items)-1]:
                        ids[n] = links
                        items[-1]['count'] += 1
                        nested.append((links[0], label, layer, True))
                        continue
                    item.update(name=prefix, kind='ModuleList', count=1)
                    nested.append((len(items), label, layer, True))
                else:
                    item.update(describe(layer))
                    nested.append((len(items), label, layer, False))
            elif label == 'embedding':
                item['kind'] = 'Token Embedding'
                weight = n.args[1]
                if getattr(weight, 'op', '') == 'get_attr':
                    item['detail'] = ' × '.join(map(str, model.get_parameter(weight.target).shape))
            elif label == 'matmul':
                item['kind'] = 'MatMul'
                rhs = n.args[1]
                if getattr(rhs, 'op', '') == 'call_function' and rhs.args[1:] == ('T',):
                    weight = rhs.args[0]
                    if getattr(weight, 'target', None) == 'lmhead':
                        vocab, dim = model.get_parameter('lmhead').shape
                        item.update(kind='LM Head', detail=f'{dim} → {vocab}')
            elif label == 'add':
                item['kind'] = '+'
            ids[n] = [len(items)]
            items.append(item)

        # Breadth first so a deep first block cannot crowd out its siblings.
        for parent, path, layer, include in nested:
            if len(items) >= 501:
                break
            if include:
                nested_parent = parent
                parent = len(items)
                items.append(dict(describe(layer), name=path, parent=nested_parent, inputs=[]))
            for key, child in layer.named_children():
                if len(items) >= 501:
                    break
                name = path + '.' + key
                nested.append((len(items), name, child, False))
                items.append(dict(describe(child), name=name, parent=parent, inputs=[]))
        return items

    def trace():
        if isinstance(model, (nn.Linear, *activations)):
            return [dict(describe(model), name='', inputs=[])]
        graph = torch.fx.symbolic_trace(model)
        items, ids = [], {}
        for node in islice(graph.graph.nodes, 501):
            label = getattr(node.target, '__name__', str(node.target))
            item = {'kind': label}
            if node.op == 'call_module':
                item = describe(graph.get_submodule(node.target))
            elif node.op in ('call_function', 'call_method'):
                for cls in activations:
                    if label.lower() == cls.__name__.lower() and len(node.args) == 1 and not node.kwargs:
                        item = describe(cls())
                        break
            elif node.op in ('placeholder', 'output'):
                item['kind'] = 'Input' if node.op == 'placeholder' else 'Output'
            ids[node] = len(items)
            items.append(dict(item, name=label, inputs=[ids[n] for n in node.all_input_nodes]))
        return items

    try:
        # Keep deep architectures navigable instead of unrolling repeated layers.
        if len(list(islice(model.modules(), 81))) > 80:
            return dict(mode='overview', nodes=overview(), curves=curves)
        nodes = trace()
        return dict(mode='flow', nodes=nodes, curves=curves)
    except Exception:
        return dict(mode='modules', nodes=hierarchy(), curves=curves)
