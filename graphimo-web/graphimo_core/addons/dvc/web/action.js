export function open({dialog, title, body, request, el, button, ask}) {
    title.textContent = 'DVC';
    const form = el('div', 'settings-body');
    const path = el('input');
    path.placeholder = 'data.csv or data.csv.dvc';
    path.setAttribute('aria-label', 'Project file');
    const status = el('pre');
    status.setAttribute('role', 'status');
    form.append(el('small', '', 'Requires DVC and an initialized repository. Use a relative project path.'), path);
    for (const [operation, label] of Object.entries({
        track:'Track data file', restore:'Restore missing file from .dvc',
        fetch:'Fetch from default remote', push:'Push to default remote',
    })) {
        form.append(button(label, async () => {
            const file = path.value.trim();
            if (!file || !await ask({title:label, message:file})) return;
            form.inert = true;
            status.textContent = 'Working…';
            try {
                const result = await request('addon-action/dvc', {operation, path:file});
                status.textContent = 'Done · ' + (result.dvc || result.path);
            } catch (error) { status.textContent = error.message; }
            finally { form.inert = false; }
        }));
    }
    form.append(status);
    body.replaceChildren(form);
    dialog.showModal();
}
