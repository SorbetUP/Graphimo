window.attachModelEditor = (view, save, run, highlight) => {
    const pane = document.querySelector('[data-pane="1"]');
    const head = pane.querySelector('.pane-head');
    const original = pane.querySelector('.bh-code-host');
    const editor = document.createElement('textarea');
    editor.className = 'model-source';
    editor.setAttribute('aria-label', 'PyTorch source');
    editor.spellcheck = false;
    editor.wrap = 'off';
    editor.value = view.source;
    const message = document.createElement('div');
    message.className = 'model-message';
    message.role = 'status';
    head.remove();
    pane.append(message);
    const code = original.querySelector('.code');
    const pre = code.querySelector('pre');
    code.parentElement.append(editor);
    const dirty = () => editor.value !== view.source;
    let previous, timer, saving = false, running = false, started = false;
    function paint() {
        const lines = editor.value.split('\n');
        pre.replaceChildren(...lines.map((text, index) => {
            const row = document.createElement('div');
            row.dataset.i = index;
            const number = document.createElement('span');
            number.className = 'no';
            number.textContent = index + 1;
            const content = document.createElement('code');
            content.innerHTML = highlight(text);
            row.append(number, content);
            return row;
        }));
    }
    if (!view.reference) paint();
    else {
        const lines = editor.value.split('\n');
        for (let i = pre.children.length; i < lines.length; i++) {
            const row = document.createElement('div');
            row.innerHTML = '<span class="no">' + (i+1) + '</span><code>' + highlight(lines[i]) + '</code>';
            pre.append(row);
        }
    }
    editor.onscroll = () => {
        code.scrollTop = editor.scrollTop;
        code.scrollLeft = editor.scrollLeft;
    };
    code.onscroll = () => {
        if (code.scrollTop !== editor.scrollTop) editor.scrollTop = code.scrollTop;
    };
    function schedule(delay = 1000) {
        clearTimeout(timer);
        timer = setTimeout(submit, delay);
    }
    async function submit() {
        if (saving || running) { schedule(400); return; }
        saving = true;
        const source = editor.value;
        try {
            if (dirty() || view.legacy) {
                message.textContent = 'Saving…';
                view = await save(view, source);
                if (dirty()) return;
                window.setArchitecture(null, source);
            }
            previous = null;
            message.textContent = 'Building model…';
            await run();
        } catch (e) { message.textContent = e.message; }
        finally { saving = false; }
    }
    editor.oninput = () => {
        paint();
        message.textContent = 'Editing…';
        schedule();
    };
    editor.onkeydown = e => {
        if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); schedule(0); }
        if (e.key === 'Tab') {
            e.preventDefault();
            editor.setRangeText('    ',editor.selectionStart,editor.selectionEnd,'end');
            editor.oninput();
        }
    };
    window.addEventListener('pagehide', () => clearTimeout(timer));

    return {
        dirty,
        refresh(runtime, busy) {
            running = busy;
            if (!started) {
                started = true;
                if (view.legacy || (!busy && !runtime?.ports?.[0]?.architecture)) schedule(300);
            }
            const port = runtime?.ports?.[0];
            const key = JSON.stringify([runtime?.status,port?.parameters,port?.type,runtime?.version]);
            if (previous === key || saving || dirty()) return;
            previous = key;
            if (runtime?.status === 'error') message.textContent = 'Build failed · see Run logs';
            if (!port?.architecture || runtime.status !== 'valid') {
                if (busy) message.textContent = 'Building model…';
                return;
            }
            message.textContent = port.text + ' · ' + (port.devices.join(', ') || 'no parameters');
            window.setArchitecture(port.architecture, view.source);
        }
    };
};
