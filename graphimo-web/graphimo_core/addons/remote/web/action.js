export async function open({dialog, title, body, request, el, button, ask}) {
    title.textContent = 'Cloud & remote';
    const form = el('div', 'settings-body');
    const status = el('p', 'hint');
    status.setAttribute('role', 'status');
    const select = (label) => {
        const node = el('select');
        node.setAttribute('aria-label', label);
        return node;
    };
    const option = (value, text) => {
        const node = el('option', '', text);
        node.value = value;
        return node;
    };
    const input = (label) => {
        const node = el('input');
        node.placeholder = label;
        node.setAttribute('aria-label', label);
        return node;
    };
    const compute = select('Run on'), computeNote = el('small', ''), fields = el('div', 'settings-body');
    const files = input('Data files or folders to send, comma separated');
    const jobs = el('div'), log = el('pre');
    log.setAttribute('aria-label', 'Job log');
    const storage = select('Storage'), storageNote = el('small', ''), archives = select('Stored archives');
    let providers = {compute: [], storage: []}, selected = null, timer = null;
    const values = new Map();
    const current = (kind, node) => providers[kind].find(item => item.id === node.value);

    const drawFields = () => {
        const provider = current('compute', compute);
        computeNote.textContent = provider?.detail || '';
        run.disabled = !provider?.ready;
        values.clear();
        fields.replaceChildren(...(provider?.options || []).map(field => {
            const node = field.choices ? select(field.label) : input(field.label);
            for (const value of field.choices || []) node.append(option(value, value || 'Default'));
            node.value = field.default ?? '';
            values.set(field.name, node);
            const row = el('label', '', field.label);
            row.append(node);
            return row;
        }));
    };
    const drawStorage = () => {
        const provider = current('storage', storage);
        storageNote.textContent = provider?.detail || '';
        push.disabled = list.disabled = !provider?.ready;
        pull.disabled = true;
        archives.replaceChildren();
    };
    const guard = async (work) => {
        status.textContent = 'Working…';
        try { status.textContent = await work() || ''; }
        catch (error) { status.textContent = error.message; }
    };
    const refresh = async () => {
        if (!form.isConnected || !dialog.open) return clearInterval(timer);
        try {
            const remote = await request('remote');
            jobs.replaceChildren(...remote.jobs.slice(0, 5).map(job => {
                const row = el('div');
                row.append(button(`${job.status} · ${job.provider} · ${new Date(job.started * 1000).toLocaleString()}`, () => {
                    selected = job.id;
                    return refresh();
                }));
                if (job.status === 'running') row.append(button('Cancel', () => request('remote/cancel', {id: job.id})));
                return row;
            }));
            if (selected) {
                const job = await request('remote/job/' + selected);
                log.textContent = job.log.join('\n') + (job.outputs.length ? `\n\nOutputs in ${job.outputs_folder}` : '');
            }
        } catch (error) { status.textContent = error.message; }
    };

    const run = button('Run this canvas remotely', () => guard(async () => {
        const job = await request('remote/run', {
            provider: compute.value,
            options: Object.fromEntries([...values].map(([name, node]) => [name, node.value])),
            files: files.value.split(',').map(name => name.trim()).filter(Boolean),
        });
        selected = job.id;
        await refresh();
        return 'Started. The program keeps running if you close this window.';
    }));
    const push = button('Save experiments to this storage', () => guard(async () => {
        if (!await ask({title: 'Upload sources, run history and results?', message: storage.value})) return '';
        return 'Saved ' + (await request('remote/push', {provider: storage.value})).name;
    }));
    const list = button('Show stored archives', () => guard(async () => {
        const {names} = await request('remote/files/' + storage.value);
        archives.replaceChildren(...names.map(name => option(name, name)));
        pull.disabled = !names.length;
        return names.length ? '' : 'Nothing stored yet.';
    }));
    const pull = button('Restore into a new folder', () => guard(async () =>
        'Restored to ' + (await request('remote/pull', {provider: storage.value, name: archives.value})).folder));
    compute.addEventListener('change', drawFields);
    storage.addEventListener('change', drawStorage);
    form.append(
        el('strong', '', 'Remote run'), compute, computeNote, fields, files, run, jobs, log,
        el('strong', '', 'Cloud storage'), storage, storageNote, push, list, archives, pull, status,
    );
    body.replaceChildren(form);
    dialog.showModal();
    providers = await request('remote');
    compute.append(...providers.compute.map(item => option(item.id, item.title)));
    storage.append(...providers.storage.map(item => option(item.id, item.title)));
    drawFields();
    drawStorage();
    await refresh();
    timer = setInterval(refresh, 2000);
}
