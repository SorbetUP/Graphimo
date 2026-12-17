"""Editable reusable Python subgraphs. The module itself is ordinary Python."""
from __future__ import annotations
import ast
import json
import keyword
import re
import uuid
from dataclasses import asdict

from .source import (
    END,
    MARK,
    NODE_MARK,
    Definition,
    GraphError,
    Port,
    ProjectSource,
    contract,
    expression,
)

GROUP_MARK = '# graphimo:group'
GROUP_IN='group_inputs'
GROUP_OUT='group_outputs'
GROUP_OUTPUTS_PREFIX = "# graphimo:outputs "

def public_output_names(count, group_name, source=None):
    """Return persisted semantic names, falling back to legacy public names."""
    if source:
        marker = re.compile(
            rf"^{re.escape(GROUP_OUTPUTS_PREFIX)}([A-Za-z_]\w*) (.+)$"
        )
        matches = [
            match.group(2)
            for line in source.splitlines()
            if (match := marker.fullmatch(line.strip()))
            and match.group(1) == group_name
        ]
        if len(matches) > 1:
            raise GraphError(f'Multiple output-name declarations for Group {group_name!r}')
        if matches:
            try:
                names = json.loads(matches[0])
            except json.JSONDecodeError as exc:
                raise GraphError(f'Invalid output-name declaration for Group {group_name!r}') from exc
            if (
                not isinstance(names, list)
                or len(names) != count
                or any(not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name) for name in names)
                or len(set(names)) != len(names)
            ):
                raise GraphError(f'Invalid output-name declaration for Group {group_name!r}')
            return names

    base = re.sub(r'(?<!^)(?=[A-Z])', '_', group_name).lower().strip('_') or 'group'
    if count == 1:
        if base.endswith("_research"):
            base = base.removesuffix("_research") or "research"
            return [f"{base}_bundle"]
        return [base]
    return [f'{base}_{i + 1}' for i in range(count)]

def group_function(source, name=None):
    lines=source.splitlines()
    for node in ast.parse(source).body:
        marker = lines[node.lineno - 2].strip() if node.lineno > 1 else ''
        if isinstance(node, ast.FunctionDef) and (name is None or node.name == name) and (marker == GROUP_MARK or marker.startswith(GROUP_MARK + ' ')):
            return node
    return None

def shared_module(root, path):
    """Only direct links to the same component in an ancestor library."""
    if path.parent != root or not path.name.startswith('shared_') or not path.is_symlink():
        return False
    name = path.name.removeprefix('shared_')
    if not name.endswith('.py') or not name[:-3].isidentifier():
        return False
    import os
    target = path.resolve()
    return (os.readlink(path) == os.path.relpath(target, root)
            and target.name == name and target.parent.name == '.components'
            and target.parent.parent in root.parents and target.is_file()
            and (root / '.canvas-id').is_file())


def local_imports(source, root):
    """Only explicitly marked local imports become node definitions."""
    imports={}
    lines=source.splitlines()
    for item in ast.parse(source).body:
        if not (isinstance(item, ast.ImportFrom) and item.level == 0 and item.module and item.lineno > 1 and NODE_MARK.match(lines[item.lineno-2])):
            continue
        file=root.joinpath(*item.module.split('.')).with_suffix('.py')
        if not shared_module(root, file):
            file = file.resolve()
        if not file.is_relative_to(root.resolve()) or not file.is_file():
            raise GraphError('Marked imports must refer to local Python modules.')
        s=file.read_text()
        module_lines = s.splitlines()
        sub=ast.parse(s)
        for alias in item.names:
            fn=next((x for x in sub.body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == alias.name), None)
            if fn is None:
                raise GraphError(f'Cannot inspect {item.module}.{alias.name}')
            d=contract(s, fn)
            d.name=alias.asname or alias.name
            d.imported=True
            d.entry=alias.name
            d.source_path=str(file.relative_to(root))
            d.editable_copy=any(line.strip() == "# graphimo:editable-copy" for line in module_lines[:64])
            if group_function(s, alias.name):
                d.kind='group'
                d.scope=str(file.relative_to(root))
                d.entry=alias.name
                names = public_output_names(len(d.outputs), fn.name, s)
                d.outputs = [Port(name, port.annotation) for name, port in zip(names, d.outputs)]
            if fn.lineno > 1 and s.splitlines()[fn.lineno-2].strip().startswith('# graphimo:meta '):
                d.kind='meta'
                d.scope=s.splitlines()[fn.lineno-2].strip().split()[-1]
            imports[d.name]=d
    return imports

class GroupSource:
    def __init__(self, source, root):
        self.source=source
        self.root=root
        self.lines=source.splitlines(keepends=True)
        self.fn=group_function(source)
        if not self.fn:
            raise GraphError('No marked group entry function')
        self.definition=contract(source, self.fn)
        names = public_output_names(len(self.definition.outputs), self.fn.name, source)
        self.definition.outputs = [Port(name, port.annotation) for name, port in zip(names, self.definition.outputs)]
        self.start = next((i for i, line in enumerate(self.lines) if line.strip() == MARK), -1)
        self.end = next((i for i, line in enumerate(self.lines) if line.strip() == END), -1)
        if not self.fn.lineno <= self.start < self.end < self.fn.end_lineno:
            raise GraphError('Group requires a managed section and return after it')
        if self.fn.lineno != self.start or self.fn.decorator_list:
            raise GraphError('Group entry must have a one-line signature followed by the managed section')
        ret=self.fn.body[-1]
        if not isinstance(ret, ast.Return) or ret.lineno != self.end+2 or ret.end_lineno != self.fn.end_lineno:
            raise GraphError('Group must end with one return line after # graphimo:end')
        self.return_expr=ast.unparse(ret.value) if ret.value else 'None'
        self.indent=' '*4
        self.prefix=''.join(self.lines[: self.fn.lineno-1])
        self.suffix=''.join(self.lines[self.fn.end_lineno:])
        self.header=self.lines[self.fn.lineno-1]
        virtual=self.prefix+"if __name__ == '__main__':\n"+''.join(self.lines[self.start: self.end+1])+self.suffix
        self.model=ProjectSource(virtual, local_imports(source, root))
        self.validate_return()
    def validate_return(self):
        e=expression(self.return_expr)
        allowed={p.name for p in self.definition.inputs}|{n.variable for n in self.model.instances.values()}
        if any(isinstance(n, ast.Name) and n.id not in allowed for n in ast.walk(e)):
            raise GraphError('Group output must reference an input or a node result')
    def current_output_names(self):
        """The names of the values this Group returns, one per value.

        A port edit chooses names explicitly; otherwise the declaration in the
        file wins, and the generated names are the last resort.
        """
        count = len(self.output_expressions())
        chosen = getattr(self, 'chosen_outputs', None)
        if chosen:
            return list(chosen)[:count]
        try:
            names = public_output_names(count, self.fn.name, self.suffix)
        except GraphError:
            names = public_output_names(count, self.fn.name, None)
        return list(names)

    def declared_outputs(self):
        """The output-name line, kept in step with the return expression.

        Editing the return changes how many values the Group hands out. A stale
        declaration then disagreed with the arity, and `public_output_names`
        refused the whole file: the Group became impossible to open. The
        declaration is rewritten for the new arity, keeping the names it already
        had when they are still valid.
        """
        names = self.current_output_names()
        return f'{GROUP_OUTPUTS_PREFIX}{self.fn.name} {json.dumps(names)}\n' if names else ''
    def render(self):
        self.validate_return()
        rendered=self.model.render()
        lines=rendered.splitlines(keepends=True)
        a = next(i for i, line in enumerate(lines) if line.strip() == MARK)
        b = next(i for i, line in enumerate(lines) if line.strip() == END)
        marker = f'{GROUP_OUTPUTS_PREFIX}{self.fn.name} '
        suffix = ''.join(line for line in self.suffix.splitlines(keepends=True) if not line.startswith(marker))
        out=self.prefix+self.header+''.join(lines[a: b+1])+f'    return {self.return_expr}\n'+suffix
        declaration = self.declared_outputs()
        if declaration:
            if not out.endswith('\n'):
                out += '\n'
            out += declaration
        ast.parse(out)
        return out

    def detach_names(self, names):
        """Remove references to vanished inputs or child results, keeping sibling slots."""
        def uses_name(value):
            return any(isinstance(n, ast.Name) and n.id in names for n in ast.walk(expression(value)))

        for node in self.model.instances.values():
            node.bindings = {key: value for key, value in node.bindings.items() if not uses_name(value)}
        values = ['None' if uses_name(v) else v for v in self.output_expressions()]
        if values:
            self.return_expr = values[0] if len(values) == 1 else '(' + ', '.join(values) + ')'

    def reset_ports(self, side):
        if side in ('inputs', 'both'):
            self.detach_names({port.name for port in self.definition.inputs})
            self.fn.args = ast.arguments(posonlyargs=[], args=[], kwonlyargs=[], kw_defaults=[],
                                         defaults=[], vararg=None, kwarg=None)
            self.header = ast.unparse(self.fn).splitlines()[0] + '\n'
        if side in ('outputs', 'both'):
            self.return_expr = 'None'

    def free_output_names(self, definition, node, values, names):
        """Unique, readable names for the outputs of `node` that are not kept yet."""
        taken = set(names) | {port.name for port in self.definition.inputs}
        taken |= {item.variable for item in self.model.instances.values()}
        for index, port in enumerate(definition.outputs):
            expression_text = self.model.output_expression(node.id, index)
            if expression_text in values:
                continue
            base = port.name if re.fullmatch(r'[A-Za-z_]\w{0,23}', port.name or '') else 'result'
            name = base or 'result'
            suffix = 1
            while name in taken:
                suffix += 1
                name = f'{base}_{suffix}'
            taken.add(name)
            yield index, name

    def expose_outputs(self, data):
        """Keep the free outputs of a block dropped on `Group outputs`.

        Each drop appends ports, so a group can hand out as many values as it
        needs; an output already kept is skipped instead of duplicated.
        """
        m = self.model
        node = m.instances.get(data.get('id'))
        if not node:
            raise GraphError('Choose a block inside this group')
        definition = m.definitions[node.function]
        if not definition.outputs:
            raise GraphError('This block has no outputs to keep')
        values = self.output_expressions()
        names = self.current_output_names()
        kept = []
        for index, name in self.free_output_names(definition, node, values, names):
            values.append(m.output_expression(node.id, index))
            names.append(name)
            kept.append(name)
        if not kept:
            raise GraphError('These outputs are already kept')
        self.return_expr = values[0] if len(values) == 1 else '(' + ', '.join(values) + ')'
        self.chosen_outputs = names
        self.result = {'outputs': kept}
        return self

    def expose_inputs(self, data):
        m = self.model
        node = m.instances.get(data.get('id'))
        if not node:
            raise GraphError('Choose a block inside this group')
        args = self.fn.args
        existing = {p.name for p in self.definition.inputs}
        replace = 'replace' in data
        if replace and data['replace'] != node.bindings:
            raise GraphError('Bindings changed. Drop the block again.')
        taken = existing | set(m.definitions)
        taken.update(n.variable for n in m.instances.values())
        exposed = []
        for port in m.definitions[node.function].inputs:
            if port.name in node.bindings and (not replace or node.bindings[port.name] in existing):
                continue
            name = port.name
            suffix = 1
            while name in taken:
                suffix += 1
                name = f'{port.name}_{suffix}'
            taken.add(name)
            # Keyword-only ports preserve existing positional calls and defaults.
            default = None
            if port.default is not None:
                try:
                    ast.literal_eval(port.default)
                except (ValueError, SyntaxError):
                    raise GraphError(f'Expose {port.name} manually: its default is computed')
                default = expression(port.default)
            args.kwonlyargs.append(ast.arg(arg=name))
            args.kw_defaults.append(default)
            m.set_binding(node.id, port.name, name)
            exposed.append(name)
        if not exposed:
            raise GraphError('No free inputs. Disconnect a port first or choose a block with inputs.')
        self.header = ast.unparse(self.fn).splitlines()[0] + '\n'
        self.result = {'inputs': exposed}
        return self

    def edit(self, op, data):
        m=self.model
        if op == 'source':
            return GroupSource(data['source'], self.root)
        if op == 'expose_inputs':
            return self.expose_inputs(data)
        if op == 'expose_outputs':
            return self.expose_outputs(data)
        if op == 'add_output':
            import keyword
            name = data['name'].strip()
            names = self.current_output_names()
            if (not name.isidentifier() or keyword.iskeyword(name) or name in names
                    or name in {p.name for p in self.definition.inputs}
                    or name in {n.variable for n in m.instances.values()}):
                raise GraphError('Choose a unique Python output name')
            values = self.output_expressions()
            values.append('None')
            names.append(name)
            self.return_expr = values[0] if len(values) == 1 else '(' + ', '.join(values) + ')'
            self.chosen_outputs = names
            self.result = {'outputs': [name]}
            return self
        if op == 'add_input':
            import keyword
            name = data['name'].strip()
            if (not name.isidentifier() or keyword.iskeyword(name) or
                    name in {p.name for p in self.definition.inputs} or
                    name in {n.variable for n in m.instances.values()} or name in m.definitions):
                raise GraphError('Choose a unique Python input name')
            args = self.fn.args
            args.args.insert(len(args.args) - len(args.defaults), ast.arg(arg=name))
            self.header = ast.unparse(self.fn).splitlines()[0] + '\n'
            return self
        if op == 'function':
            m.replace_function(data.get('name'), data.get('source'))
            self.result = {}
            return self
        if op == 'binding' and data['id'] == GROUP_OUT:
            if data.get('expression', '') != '':
                raise GraphError('Connect an output using its port')
            values = self.output_expressions()
            names = public_output_names(len(values), self.fn.name, self.source)
            if data['input'] not in names:
                raise GraphError('Invalid group output')
            # Keep indices stable for callers wired to later results.
            values[names.index(data['input'])] = 'None'
            self.return_expr = values[0] if len(values) == 1 else '(' + ', '.join(values) + ')'
            return self
        if op == 'connect':
            source, target, port = data['source'], data['target'], data['input']
            index = int(data.get('output', 0))
            if source == GROUP_IN:
                if not 0 <= index < len(self.definition.inputs):
                    raise GraphError('Invalid group input')
                expr = self.definition.inputs[index].name
            else:
                expr = m.output_expression(source, index)
            if target == GROUP_OUT:
                values = self.output_expressions()
                if data.get('append_output'):
                    values.append(expr)
                    self.return_expr = expr if len(values) == 1 else '(' + ', '.join(values) + ')'
                    return self
                if not values:
                    if port != 'new_output':
                        raise GraphError('This Group returns nothing yet: connect to the new output port')
                    self.return_expr = expr
                    return self
                # Accept old result_N callers while exposing value/value_N in the UI.
                names = public_output_names(len(values), self.fn.name, self.source)
                if port in names:
                    ix = names.index(port)
                elif port.removeprefix('result_').isdigit():
                    ix = int(port.removeprefix('result_'))
                else:
                    raise GraphError('Invalid group output')
                if not 0 <= ix < len(values):
                    raise GraphError('Invalid group output')
                values[ix] = expr
                self.return_expr = values[0] if len(values) == 1 else '(' + ', '.join(values) + ')'
            elif source == GROUP_IN:
                m.set_binding(target, port, expr)
            else:
                m.edit(op, data)
        elif op == 'return':
            self.return_expr = data['expression']
        else:
            if op == 'delete_many':
                removed = {m.instances[i].variable for i in data['ids']}
                outputs = self.output_expressions()
                for idx, value in enumerate(outputs):
                    if any(isinstance(n, ast.Name) and n.id in removed for n in ast.walk(expression(value))):
                        outputs[idx] = 'None'
                if outputs:
                    self.return_expr = outputs[0] if len(outputs)==1 else '(' + ', '.join(outputs) + ')'
            if op == 'delete':
                n = m.instances[data['id']]
                names = {x.id for x in ast.walk(expression(self.return_expr)) if isinstance(x, ast.Name)}
                if n.variable in names:
                    self.return_expr = 'None'
            self.result = m.edit(op, data)
        m.validate()
        return self
    def output_expressions(self):
        e=expression(self.return_expr)
        # `return None` is a Group that publishes nothing. Counting it as one
        # output named None made every Group created from a selection with no
        # outgoing edge impossible to open: the declared names were [] and the
        # count was 1.
        if isinstance(e, ast.Constant) and e.value is None:
            return []
        return [ast.unparse(x) for x in e.elts] if isinstance(e, ast.Tuple) and e.elts else [ast.unparse(e)]
    def view(self, layout=None, runtime=None, group_inputs=None):
        m=self.model
        blocked=m.blocked()
        runtime=runtime or {}
        layout=layout or {}
        group_inputs={item['name']: {k: v for k, v in item.items() if k != 'name'} for item in (group_inputs or []) if isinstance(item, dict) and isinstance(item.get('name'), str)}
        instances=[{**asdict(n), 'definition': asdict(m.definitions[n.function]), 'position': layout.get(i), 'runtime': runtime.get(i, {'status': 'disabled' if n.disabled else 'blocked' if i in blocked else 'idle', 'ports': [], 'outputs': [], 'reason': blocked.get(i)}), 'history': []} for i, n in m.instances.items()]
        # The boundary blocks are projections, not extra Python operations.
        values = self.output_expressions()
        input_names = [p.name for p in self.definition.inputs]
        def boundary(ident, label, ins, outs, bindings, position):
            boundary_ports=[group_inputs.get(name, {}) for name in input_names] if ident == GROUP_IN else []
            boundary_status='valid' if ident == GROUP_IN and group_inputs else 'idle'
            return {'id': ident, 'function': label, 'variable': ident, 'bindings': bindings, 'disabled': False, 'definition': asdict(Definition(label, ins, outs, 'Group interface', kind='boundary')), 'runtime': {'status': boundary_status, 'ports': boundary_ports, 'outputs': []}, 'history': [], 'position': layout.get(ident, position)}
        # The input card also creates the first port of a closed group.
        instances.append(boundary(GROUP_IN, 'Group inputs', [], self.definition.inputs, {}, {'x': -320, 'y': 0}))
        output_names = public_output_names(len(values), self.fn.name, self.source)
        ports = [Port(name) for name in output_names] or [Port('new_output')]
        bindings = {name: v for name, v in zip(output_names, values) if v != 'None'}
        instances.append(boundary(GROUP_OUT, 'Group outputs', ports, [], bindings,
                                  {'x': max(340, len(m.instances)*325), 'y': 0}))
        edges=m.edges()
        result_names={n.variable: (i, len(m.definitions[n.function].outputs)) for i, n in m.instances.items()}
        def source_for(expr):
            e=expression(expr)
            if isinstance(e, ast.Name):
                if e.id in input_names:
                    return GROUP_IN, input_names.index(e.id)
                if e.id in result_names and result_names[e.id][1] == 1:
                    return result_names[e.id][0], 0
            if isinstance(e, ast.Subscript) and isinstance(e.value, ast.Name) and e.value.id in result_names and isinstance(e.slice, ast.Constant) and isinstance(e.slice.value, int) and not isinstance(e.slice.value, bool):
                ident, count=result_names[e.value.id]
                if isinstance(e.slice.value, int) and not isinstance(e.slice.value, bool) and 0 <= e.slice.value < count:
                    return ident, e.slice.value
            return None
        for i, n in m.instances.items():
            for k, v in n.bindings.items():
                ref=source_for(v)
                if ref and ref[0] == GROUP_IN:
                    edges.append({'source': ref[0], 'target': i, 'input': k, 'output': ref[1]})
        for i, v in enumerate(values):
            ref=source_for(v)
            if ref:
                edges.append({'source': ref[0], 'target': GROUP_OUT, 'input': output_names[i], 'output': ref[1]})
        return {'name': self.fn.name, 'source': self.source, 'definitions': [asdict(d) for d in m.definitions.values()], 'instances': instances, 'edges': edges, 'group': {'inputs': [asdict(p) for p in self.definition.inputs], 'return': self.return_expr}}

def new_group_source(name):
    if not name.isidentifier() or name.startswith('_'):
        raise GraphError('Invalid group name')
    return f'''# graphimo:node\ndef identity(value):\n    return value\n\n\n# graphimo:group\ndef {name}(value):\n    # graphimo:run\n    # graphimo:instance {uuid.uuid4().hex[:8]}\n    g_identity = identity(value=value)\n    pass\n    # graphimo:end\n    return g_identity\n'''
