"""PyTorch layer discovery and source edits. Never execute project code here."""
import ast
import functools
import hashlib
import json
import subprocess
import sys


def discover():
    import inspect
    from torch import nn
    defaults = dict(in_features=32, out_features=32, num_features=32, normalized_shape=32,
                    in_channels=16, out_channels=16, kernel_size=3, dim=-1, num_groups=4,
                    num_channels=16, num_embeddings=128, embedding_dim=32, output_size=1,
                    input_size=32, hidden_size=32, embed_dim=32, num_heads=4, padding=1,
                    d_model=32, nhead=4, num_parameters=1, in1_features=32, in2_features=32,
                    value=0, min_val=-1, max_val=1, negative_slope=0.01)
    result = []
    for name in sorted(dir(nn)):
        cls = getattr(nn, name)
        if name.startswith('_') or not inspect.isclass(cls) or not issubclass(cls, nn.Module):
            continue
        if cls in (nn.Module, nn.ModuleList, nn.ModuleDict, nn.ParameterList, nn.ParameterDict,
                   nn.Sequential, nn.DataParallel) or inspect.isabstract(cls):
            continue
        try:
            params = inspect.signature(cls).parameters.values()
            forward = inspect.signature(cls.forward).parameters.values()
        except (ValueError, TypeError):
            continue
        required = [p for p in params if p.default is p.empty and p.kind in (p.POSITIONAL_ONLY,p.POSITIONAL_OR_KEYWORD,p.KEYWORD_ONLY)]
        args = ', '.join(f'{p.name}={defaults.get(p.name, "...")}' for p in required)
        if name in ('Softmax', 'LogSoftmax', 'Softmin'):
            args = 'dim=-1'
        category = cls.__module__.split('.')[-1]
        multi = sum(p.default is p.empty and p.name != 'self' and p.kind == p.POSITIONAL_OR_KEYWORD for p in forward) > 1
        result.append(dict(name=name, args=args, category=category, multi=multi))
    return result


@functools.lru_cache(maxsize=4)
def catalog(python=sys.executable):
    # Keep torch out of the web server and use the installed version.
    try:
        return json.loads(subprocess.check_output([python, '-I', __file__], timeout=30))
    except (subprocess.SubprocessError, json.JSONDecodeError) as error:
        raise ValueError('Unable to load torch.nn from the current Python environment') from error


def module_classes(tree):
    return {c.name: c for c in tree.body if isinstance(c, ast.ClassDef)
            and any(ast.unparse(b) in ('nn.Module', 'torch.nn.Module', 'Module') for b in c.bases)}


def learn(source, library, reference):
    tree = ast.parse(source)
    original = module_classes(ast.parse(reference))
    for name, cls in module_classes(tree).items():
        if name in original and ast.dump(original[name]) == ast.dump(cls):
            continue
        init = next((f for f in cls.body if isinstance(f, ast.FunctionDef) and f.name == '__init__'), None)
        args = ''
        if init:
            params = (init.args.posonlyargs + init.args.args)[1:]
            required = params[:len(params)-len(init.args.defaults)]
            required += [p for p, d in zip(init.args.kwonlyargs, init.args.kw_defaults) if d is None]
            args = ', '.join(p.arg + '=...' for p in required)
        library[name] = dict(name=name, category='Saved', args=args, code=ast.unparse(cls))
    # Remember concrete constructor settings, never arbitrary expressions or tensors.
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if ast.unparse(node.func.value) not in ('nn', 'torch.nn') or node.func.attr == 'Sequential':
            continue
        if not (node.args or node.keywords) or any(k.arg is None for k in node.keywords):
            continue
        values = [*node.args, *(k.value for k in node.keywords)]
        if not all(isinstance(v, ast.Constant) and type(v.value) in (bool,int,float,type(None)) for v in values):
            continue
        name = node.func.attr
        if not name[:1].isupper() or name == 'Parameter':
            continue
        args = ast.unparse(node).split('(', 1)[1][:-1]
        if name + '(' + args + ')' in reference or name in ('ModuleList','ModuleDict'):
            continue
        library[name+'('+args+')'] = dict(name=name, category='Saved', args=args)


def sequence(node):
    return (isinstance(node, ast.Call) and ast.unparse(node.func) in ('nn.Sequential','torch.nn.Sequential')
            and not node.keywords and all(isinstance(arg, ast.Call) for arg in node.args)
            and not any(ast.unparse(arg.func).endswith('OrderedDict') for arg in node.args))


def linear_dimension(arg, name, pos):
    value = next((kw.value for kw in arg.keywords if kw.arg == name), None)
    if value is None and len(arg.args) > pos:
        value = arg.args[pos]
    return value.value if isinstance(value, ast.Constant) and type(value.value) is int else None


def targets(tree):
    for owner in tree.body:
        if isinstance(owner, ast.FunctionDef) and owner.name == 'build_model':
            for n in ast.walk(owner):
                if isinstance(n, ast.Return) and n.value:
                    yield 'Model output', n.value, None, {}
    owners = {id(child): parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    for seq in filter(sequence, ast.walk(tree)):
        parent = owners[id(seq)]
        field = ast.unparse(parent.targets[0]) if isinstance(parent, ast.Assign) else ''
        if isinstance(parent, ast.Assign) and isinstance(parent.targets[0], ast.Name):
            field = ''
        names = [ast.unparse(arg.func).split('.')[-1] for arg in seq.args]
        width = None
        for index in range(len(names)+1):
            if not names:
                break
            before = names[index-1] if index else 'Input'
            after = names[index] if index < len(names) else 'Output'
            if after == 'Linear':
                width = linear_dimension(seq.args[index], 'in_features', 0)
            prefix = field.removeprefix('self.')
            label = f'{prefix or "Sequential"} L{seq.lineno} · {index} · {before} → {after}'
            yield label, seq, None, dict(gap=index, prefix=prefix, width=width, line=seq.lineno)
            if after == 'Linear':
                width = linear_dimension(seq.args[index], 'out_features', 1)
            elif after not in ('ReLU','GELU','Sigmoid','SiLU','Dropout','Tanh','LayerNorm','Identity'):
                width = None
    for cls in module_classes(tree).values():
        methods = {m.name:m for m in cls.body if isinstance(m, ast.FunctionDef)}
        if not {'__init__','forward'} <= methods.keys():
            continue
        for n in ast.walk(methods['forward']):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and ast.unparse(n.func.value) == 'self':
                for side in ('after', 'before'):
                    if side == 'before' and (not n.args or isinstance(n.args[0], ast.Starred)):
                        continue
                    point = n if side == 'after' else n.args[0]
                    yield (f'{cls.name} · {side} {n.func.attr} · L{n.lineno}', point, methods['__init__'],
                           dict(module=n.func.attr, side=side, owner=cls.name))
            elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.MatMult) and ast.unparse(n.right) == 'self.lmhead.T':
                yield f'{cls.name} · before LM Head', n.left, methods['__init__'], dict(width=2048)


def reference_edges(tree):
    """Wrap the consumer operand, so the other branch keeps its original value."""
    methods = {n.name: n for n in module_classes(tree)['Qwen435bA3b'].body
               if isinstance(n, ast.FunctionDef)}
    forward = methods['forward']
    calls = {ast.unparse(n.func): n for n in ast.walk(forward) if isinstance(n, ast.Call)}
    residual = calls['self.DeltaLayer2'].args[0]
    logits = next(n.value for n in forward.body if isinstance(n, ast.Assign)
                  and ast.unparse(n.targets[0]) == 'logits')
    edges = [
        ('ids', 'embedding', calls['F.embedding'].args[0], None),
        ('ids', 'Engram', calls['self.Engram'].args[1], None),
        ('embedding', 'DeltaLayer', calls['self.DeltaLayer'].args[0], 4),
        ('DeltaLayer', 'Engram', calls['self.Engram'].args[0], 4),
        ('DeltaLayer', 'add', residual.left, 4),
        ('Engram', 'add', residual.right, 4),
        ('add', 'DeltaLayer2', residual, 4),
        ('DeltaLayer2', 'DeltaLayer3', calls['self.DeltaLayer2'], 4),
        ('DeltaLayer3', 'AttentionLayer', calls['self.DeltaLayer3'], 4),
        ('AttentionLayer', 'Groups', calls['self.AttentionLayer'], 4),
        ('Groups', 'Mixer', calls['self.Mixer'].args[0], 4),
        ('Mixer', 'matmul', logits.left, 2048),
        ('matmul', 'logits', logits, 248320),
    ]
    for src, dst, point, width in edges:
        yield (f'Qwen · after {src} → {dst}', point, methods['__init__'],
               dict(edge=f'{src}:{dst}', width=width, indices=src == 'ids'))


def prepare(source, data, saved):
    tree = ast.parse(source)
    from . import REFERENCE
    places = list(targets(tree))
    if source == REFERENCE:
        places.extend(reference_edges(tree))
    if 'remove_module' in data:
        path = data['remove_module']
        prefix, _, name = path.rpartition('.')
        owner = data.get('owner')
        matches = []
        for _, node, init, pos in places:
            if name.isdecimal() and pos.get('prefix') == prefix and pos.get('gap') == int(name):
                if int(name) < len(node.args):
                    matches.append((node, int(name)))
            elif (pos.get('side') == 'after' and pos['module'] == name
                  and (not owner or owner == pos['owner']) and len(node.args) == 1
                  and not node.keywords and not isinstance(node.args[0], ast.Starred)):
                matches.append((node, None))
        if len(matches) != 1:
            raise ValueError('This operation has no unique single input. Edit its forward method in the code pane.')
        node, index = matches[0]
        if index is None:
            # Bypass only this call. The module may still own shared weights.
            replacement = ast.get_source_segment(source, node.args[0])
        else:
            del node.args[index]
            replacement = ast.unparse(node)
        lines = source.encode().splitlines(keepends=True)
        start = sum(map(len, lines[:node.lineno-1])) + node.col_offset
        end = sum(map(len, lines[:node.end_lineno-1])) + node.end_col_offset
        updated = (source.encode()[:start] + replacement.encode() + source.encode()[end:]).decode()
        ast.parse(updated)
        return {'source': updated}
    def fingerprint(entry):
        return hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()

    available = catalog(data['_interpreter']) if '_interpreter' in data else catalog()
    layers = [*saved.values(), *available]
    if 'layer' not in data:
        keys = list(saved)
        return dict(layers=[dict(component=fingerprint(entry), key=keys[i] if i < len(keys) else None,
                                 **{k:v for k,v in entry.items() if k != 'code'}) for i, entry in enumerate(layers)],
                    targets=[name for name, *_ in places], positions=[place[3] for place in places])
    index, target = data['layer'], data['target']
    if not (0 <= index < len(layers) and 0 <= target < len(places)):
        raise ValueError('Select a layer and an insertion point')
    layer = layers[index]
    if 'component' in data and data['component'] != fingerprint(layer):
        raise ValueError('This component changed. Reopen Add layer.')
    name = layer['name']
    args = data['args'].strip()
    if '...' in args:
        raise ValueError('Replace … with the required arguments')
    constructor = name if 'code' in layer else 'torch.nn.' + name
    expression = f'{constructor}({args})'
    parsed = ast.parse(expression, mode='eval').body
    if not isinstance(parsed, ast.Call) or ast.unparse(parsed.func) != constructor:
        raise ValueError('Enter constructor arguments only')
    label, node, init, position = places[target]
    lines = source.encode().splitlines(keepends=True)
    def offset(line, col):
        return sum(map(len, lines[:line-1])) + col
    def bounds(n):
        return offset(n.lineno, n.col_offset), offset(n.end_lineno, n.end_col_offset)
    start, end = bounds(node)
    original = source.encode()[start:end].decode()
    edits = []
    if layer.get('multi'):
        cursor = data['cursor']
        if not isinstance(cursor, int) or cursor < 0:
            raise ValueError('Place your cursor in the model code first')
        start = end = len(source.encode('utf-16-le')[:cursor*2].decode('utf-16-le').encode())
        replacement = expression
    elif init:
        if init.lineno == init.body[-1].lineno:
            raise ValueError('Split __init__ onto separate lines first')
        field = name.lower()
        number = 1
        while 'self.' + field in source:
            number += 1
            field = name.lower() + str(number)
        pos = offset(init.end_lineno+1, 0)
        edits.append((pos,pos,' '*init.body[-1].col_offset + f'self.{field} = {expression}\n'))
        replacement = f'self.{field}({original})'
    elif 'gap' in position and position['gap'] < len(node.args):
        right = node.args[position['gap']]
        start = end = bounds(right)[0]
        separator = ',\n' + ' '*right.col_offset if right.lineno > node.lineno else ', '
        replacement = expression + separator
    elif sequence(node):
        if node.args:
            start = end = bounds(node.args[-1])[1]
            last = node.args[-1]
            separator = ',\n' + ' '*last.col_offset if last.lineno > node.lineno else ', '
            replacement = separator + expression
        else:
            start = end = end - 1
            replacement = expression
    else:
        replacement = f'torch.nn.Sequential({original}, {expression})'
    edits.append((start,end,replacement))
    if 'code' in layer and name not in module_classes(tree):
        build = next(f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == 'build_model')
        pos = offset(min([build.lineno]+[d.lineno for d in build.decorator_list]), 0)
        edits.append((pos,pos,layer['code']+'\n\n'))
    missing = []
    for imp in ['import torch','import torch.nn as nn','import torch.nn.functional as F']:
        if imp != 'import torch' and 'code' not in layer:
            continue
        if not any(ast.unparse(n) == imp for n in tree.body if isinstance(n,ast.Import)):
            missing.append(imp)
    if missing:
        first = next(n for n in tree.body if isinstance(n,(ast.ClassDef,ast.FunctionDef)))
        pos = offset(min([first.lineno]+[d.lineno for d in first.decorator_list]),0)
        imports = '\n'.join(missing)+'\n\n'
        if edits[-1][:2] == (pos,pos):
            edits[-1] = (pos,pos,imports + edits[-1][2])
        else:
            edits.append((pos,pos,imports))
    raw = source.encode()
    for left,right,text in sorted(edits,reverse=True):
        raw = raw[:left]+text.encode()+raw[right:]
    result = raw.decode()
    if not layer.get('multi'):
        compile(result,'model.py','exec')
    return dict(source=result)


if __name__ == '__main__':
    print(json.dumps(discover()))

