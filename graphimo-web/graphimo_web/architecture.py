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
            return dict(mode='modules', nodes=hierarchy(), curves=curves)
        nodes = trace()
        return dict(mode='flow', nodes=nodes, curves=curves)
    except Exception:
        return dict(mode='modules', nodes=hierarchy(), curves=curves)
