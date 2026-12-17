export async function browse({request, el, button, ask}) {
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
                    title: {create:'New canvas', duplicate:'Duplicate canvas', move:'Move or rename'}[op],
                    message:'Use folder/name to organize canvases.', value:name || '',
                });
                if (!entered) return;
                data[op === 'create' ? 'name' : 'target'] = entered;
            }
            await request('canvases', data);
            if (op === 'create' || op === 'open') location.reload();
            else await refresh();
        } catch (error) { message.textContent = error.message; }
        finally { busy = false; }
    }
    async function refresh() {
        const {active, names} = await request('canvases');
        document.getElementById('result-title').textContent = active;
        function filter() {
            list.replaceChildren();
            for (const name of names) {
                if (!name.toLowerCase().includes(search.value.toLowerCase())) continue;
                const row = el('div', 'saved-view-row');
                row.append(button(name, () => change('open', name), name === active),
                    button('Duplicate', () => change('duplicate', name)));
                if (name !== active) row.append(button('Move / rename', () => change('move', name)));
                list.append(row);
            }
        }
        search.oninput = filter;
        filter();
    }
    await refresh();
    body.replaceChildren(search, button('New canvas', () => change('create')), message, list);
    dialog.showModal();
    search.focus();
}
