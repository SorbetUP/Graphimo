export async function browse({request, el, button, ask, readOnly}) {
    const dialog = document.getElementById('result-dialog');
    const body = document.getElementById('result-body');
    const search = el('input');
    search.placeholder = 'Find a canvas or folder';
    const list = el('div', 'settings-body');
    const message = el('div', 'notice');
    let busy = false;
    async function change(op, name) {
        if (busy) return;
        busy = true;
        try {
            const data = {op, name};
            if (op !== 'open') {
                const entered = await ask({
                    title: {import:'Import in place', create:'New canvas', duplicate:'Duplicate canvas', move:'Move or rename'}[op],
                    message:op === 'import' ? 'Place your project folder in the collection and enter its relative path, e.g. Lab/demo.py. The whole folder becomes one canvas.' : 'Use folder/name to organize canvases.', value:name || '',
                });
                if (!entered) return;
                data[op === 'create' || op === 'import' ? 'name' : 'target'] = entered;
            }
            const result = await request('canvases', data);
            if (result.canvas) {
                history.pushState(null, '', '#' + result.canvas);
                location.reload();
            }
            else await refresh();
        } catch (error) { message.textContent = error.message; }
        finally { busy = false; }
    }
    async function refresh() {
        const {active, names} = await request('canvases');
        document.getElementById('result-title').textContent = active;
        function filter() {
            list.replaceChildren();
            const folders = new Map([['', list]]);
            for (const name of names) {
                if (!name.toLowerCase().includes(search.value.toLowerCase())) continue;
                const parts = name.split('/');
                const label = parts.pop();
                let parent = '';
                for (const part of parts) {
                    const path = parent + '/' + part;
                    if (!folders.has(path)) {
                        const folder = el('details');
                        folder.open = !!search.value || active.startsWith(path.slice(1) + '/');
                        folder.append(el('summary', '', part));
                        folders.get(parent).append(folder);
                        folders.set(path, folder);
                    }
                    parent = path;
                }
                const row = el('div', 'canvas-entry');
                const preview = el('div', 'canvas-preview');
                preview.hidden = true;
                async function inspect() {
                    if (!preview.hidden) {
                        preview.hidden = true;
                        preview.textContent = '';
                        return;
                    }
                    try {
                        const data = await request('canvases/preview?name=' + encodeURIComponent(name));
                        preview.replaceChildren();
                        if (data.error) preview.append(el('small', '', data.error));
                        else if (data.nodes.length) preview.append(graphPreview(data, el, button));
                        preview.append(el('pre', '', data.source));
                        preview.hidden = false;
                    } catch (error) { message.textContent = error.message; }
                }
                if (readOnly) row.append(button(label, inspect));
                else {
                    row.append(button(label, () => change('open', name), name === active),
                        button('Preview', inspect), button('Duplicate', () => change('duplicate', name)));
                    if (name !== active) row.append(button('Move / rename', () => change('move', name)));
                }
                row.append(preview);
                folders.get(parent).append(row);
            }
        }
        search.oninput = filter;
        filter();
    }
    const file = el('input');
    file.type = 'file';
    file.accept = '.py';
    file.hidden = true;
    file.onchange = async () => {
        const selected = file.files[0];
        file.value = '';
        if (!selected || busy) return;
        busy = true;
        try {
            const name = await ask({title:'Copy Python canvas', value:selected.name.slice(0,-3),
                message:'For single Graphimo .py files only. Use Import project to retain history and local modules.'});
            if (!name) return;
            const source = new TextDecoder('utf-8', {fatal:true}).decode(await selected.arrayBuffer());
            await request('canvases', {op:'upload', name, target:selected.name, source});
            search.value = name;
            await refresh();
        } catch (error) { message.textContent = error.message; }
        finally { busy = false; }
    };
    await refresh();
    if (readOnly) body.replaceChildren(search, el('p', 'hint', 'Run in progress · Select a canvas to preview its saved graph and Python.'), message, list);
    else body.replaceChildren(search, button('New canvas', () => change('create')), button('Import project', () => change('import')), button('Import .py', () => file.click()), file, message, list);
    dialog.classList.add('canvas-sidebar');
    dialog.addEventListener('close', () => dialog.classList.remove('canvas-sidebar'), {once:true});
    dialog.showModal();
    search.focus();
}

// Use dependency columns instead of shrinking the full workspace into a sidebar.
function graphPreview({nodes, edges}, el, button) {
    const view = el('div', 'preview-flow');
    const incoming = new Map(nodes.map(n => [n.id, []]));
    for (const edge of edges) incoming.get(edge.target).push(edge);
    const points = new Map(), rows = [];
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    view.append(svg);
    for (const node of nodes) {
        const links = incoming.get(node.id);
        const depth = links.reduce((d, e) => Math.max(d, points.get(e.source).depth + 1), 0);
        const x = 8 + depth * 150, y = 8 + (rows[depth] || 0) * 48;
        rows[depth] = (rows[depth] || 0) + 1;
        points.set(node.id, {depth, x, y, name:node.name});
        const card = button(node.name, () => {
            const source = view.nextElementSibling;
            const lines = source.textContent.split('\n');
            const line = lines.findIndex(text => text.startsWith('def ' + node.name + '('));
            const index = line >= 0 ? line : lines.findIndex(text => text.includes('graphimo:instance ' + node.id));
            source.scrollTop = Math.max(0, index - 1) * parseFloat(getComputedStyle(source).lineHeight);
        });
        card.style.left = x + 'px';
        card.style.top = y + 'px';
        card.title = [node.name, ...links.map(e => e.input + ' ← ' + points.get(e.source).name)].join('\n');
        view.append(card);
        for (const edge of links) {
            const start = points.get(edge.source);
            const path = document.createElementNS(svg.namespaceURI, 'path');
            path.setAttribute('d', 'M' + (start.x+118) + ' ' + (start.y+16) +
                ' C' + (start.x+141) + ' ' + (start.y+16) + ' ' + (x-23) + ' ' + (y+16) + ' ' + x + ' ' + (y+16));
            svg.append(path);
        }
    }
    svg.setAttribute('width', rows.length * 150 - 16);
    svg.setAttribute('height', rows.reduce((a,b) => Math.max(a,b), 0) * 48);
    return view;
}
