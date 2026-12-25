export async function open({dialog, title, body, request, el, button}) {
    title.textContent = 'Google Colab';
    const form = el('div', 'settings-body');
    const note = el('small', '');
    const status = el('p', 'hint');
    status.setAttribute('role', 'status');
    const accelerator = el('select');
    accelerator.setAttribute('aria-label', 'Accelerator');
    for (const value of ['', 'T4', 'L4', 'G4', 'A100', 'H100']) {
        const option = el('option', '', value || 'CPU');
        option.value = value;
        accelerator.append(option);
    }
    const field = (label) => {
        const input = el('input');
        input.placeholder = label;
        input.setAttribute('aria-label', label);
        return input;
    };
    const files = field('Data files or folders to send, comma separated');
    const packages = field('Extra pip packages, space separated');
    const jobs = el('div');
    const log = el('pre');
    log.setAttribute('aria-label', 'Job log');
    let selected = null, timer = null;

    const refresh = async () => {
        if (!form.isConnected || !dialog.open) return clearInterval(timer);
        try {
            const remote = await request('remote');
            const colab = remote.compute.find(item => item.id === 'colab');
            note.textContent = colab?.detail || '';
            run.disabled = !colab?.ready;
            jobs.replaceChildren(...remote.jobs.filter(job => job.provider === 'colab').slice(0, 5).map(job => {
                const row = el('div');
                row.append(button(`${job.status} · ${new Date(job.started * 1000).toLocaleString()}`, () => {
                    selected = job.id;
                    return refresh();
                }));
                if (job.status === 'running') row.append(button('Cancel', () => request('remote/cancel', {id: job.id})));
                return row;
            }));
            if (selected) {
                const job = await request('remote/job/' + selected);
                log.textContent = job.log.join('\n') + (job.outputs.length
                    ? `\n\nOutputs in ${job.outputs_folder}` : '');
            }
        } catch (error) { status.textContent = error.message; }
    };

    const run = button('Run this canvas on Colab', async () => {
        run.disabled = true;
        status.textContent = 'Sending…';
        try {
            const job = await request('remote/run', {
                provider: 'colab',
                options: {gpu: accelerator.value, packages: packages.value},
                files: files.value.split(',').map(name => name.trim()).filter(Boolean),
            });
            selected = job.id;
            status.textContent = 'Started. The program keeps running if you close this window.';
        } catch (error) { status.textContent = error.message; }
        await refresh();
    });
    form.append(note, accelerator, files, packages, run, status, jobs, log);
    body.replaceChildren(form);
    dialog.showModal();
    await refresh();
    timer = setInterval(refresh, 2000);
}
