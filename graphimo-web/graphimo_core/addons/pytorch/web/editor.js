window.attachModelEditor = (view, save, run, highlight, prepare, searchComponents, library) => {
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
    pane.prepend(message);
    message.classList.add('model-status');
    const code = original.querySelector('.code');
    const pre = code.querySelector('pre');
    code.parentElement.append(editor);
    const dirty = () => editor.value !== view.source;
    let previous, timer, saving = false, running = false, started = false;
    // A projection is a snapshot, never a restored Python object.
    const key = view.canvas + ':' + view.id;
    const cacheKey = () => 'byhand:projection:v2:' + key;
    function cached() {
        try {
            const entry = JSON.parse(localStorage.getItem(cacheKey()));
            if (entry?.revision === view.revision && entry.file === view.file_hash) return entry.port;
        } catch { /* Storage can be disabled. */ }
    }
    const positionKey = 'byhand:position:' + key;
    const draftKey = 'byhand:draft:' + key;
    function storeDraft() {
        try {
            if (dirty()) localStorage.setItem(draftKey, JSON.stringify({
                revision:view.revision, file:view.file_hash, text:editor.value
            }));
            else localStorage.removeItem(draftKey);
        } catch { message.textContent = 'Local draft storage unavailable'; }
    }
    let displayed = false;
    function draw(projection, previewOnly = false) {
        message.classList.add('model-status');
        window.setArchitecture(projection, view.source, previewOnly);
        if (!displayed) {
            displayed = true;
            try {
                const saved = JSON.parse(localStorage.getItem(positionKey));
                if (saved?.file === view.file_hash) {
                    window.architecture.restore(saved.position);
                    editor.setSelectionRange(saved.start || 0, saved.end || 0);
                    editor.scrollTo(saved.left, saved.top);
                }
            } catch { /* Optional navigation state. */ }
        }
    }
    function rememberPosition() {
        if (!displayed) return;
        try {
            localStorage.setItem(positionKey, JSON.stringify({
                file:view.file_hash, position:window.architecture.position(),
                left:editor.scrollLeft, top:editor.scrollTop, start:editor.selectionStart, end:editor.selectionEnd
            }));
        } catch { /* Private browsing may disable storage. */ }
    }
    window.addEventListener('pagehide', rememberPosition);
    async function preview() {
        if (!view.reference) {
            message.classList.remove('model-status');
            message.textContent = 'Run this block on the canvas to inspect its first build.';
            return;
        }
        try {
            const response = await fetch('data/preview.json');
            const data = await response.json();
            const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(view.source));
            const hash = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2,'0')).join('');
            if (displayed || dirty() || saving) return;
            if (hash !== data.sha256) throw Error('Preview does not match model source');
            draw(data.architecture, true);
            message.textContent = 'PyTorch · Bundled preview';
        } catch (error) {
            if (!displayed && !dirty()) {
                message.classList.remove('model-status');
                message.textContent = error.message;
            }
        }
    }
    function display(port, snapshot) {
        const arch = (!view.reference && view.architecture) ? view.architecture : port.architecture;
        message.textContent = (snapshot ? 'Last build · ' : '') + port.text + ' · ' + (port.devices.join(', ') || 'no parameters');
        if (view.reference) paint();
        draw(arch, view.reference);
    }
    function paint() {
        const lines = editor.value.split('\n');
        while (pre.children.length > lines.length) pre.lastElementChild.remove();
        lines.forEach((text, index) => {
            const old = pre.children[index];
            if (old?.lastElementChild?.textContent === text) return;
            const row = document.createElement('div');
            row.dataset.i = index;
            const number = document.createElement('span');
            number.className = 'no';
            number.textContent = index + 1;
            const content = document.createElement('code');
            content.innerHTML = highlight(text);
            row.append(number, content);
            if (old) old.replaceWith(row);
            else pre.append(row);
        });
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
        if (!dirty()) return;
        if (saving || running) { schedule(400); return; }
        saving = true;
        const source = editor.value;
        try {
            if (dirty() || view.legacy) {
                message.textContent = 'Saving…';
                view = await save(view, source);
                storeDraft();
                if (dirty()) return;
                // Keep the last drawing visible until the new build arrives.
            }
            previous = null;
            message.textContent = 'Building model…';
            await run();
        } catch (e) { message.classList.remove('model-status'); message.textContent = e.message; }
        finally { saving = false; }
    }
    document.addEventListener('keydown', async event => {
        if (!['Backspace','Delete'].includes(event.key) ||
            event.target.closest('input,textarea,select,dialog,[contenteditable]')) return;
        event.preventDefault();
        event.stopPropagation();
        if (event.repeat || saving || running || dirty()) return;
        const module = window.architecture.selectedModule;
        const source = editor.value;
        try {
            if (!module) throw Error('Select a module to remove, or edit the operation in forward.');
            const result = await prepare({source, remove_module:module, owner:window.architecture.selectedOwner});
            if (source !== editor.value || !result.source) return;
            editor.value = result.source;
            editor.oninput();
            schedule(0);
        } catch (error) {
            message.classList.remove('model-status');
            message.textContent = error.message;
        }
    });
    editor.oninput = () => {
        paint();
        message.textContent = 'Editing…';
        storeDraft();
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
        discard() { clearTimeout(timer); localStorage.removeItem(draftKey); },
        addLayer: window.layerPicker(editor, prepare, source => {
            editor.value = source;
            editor.oninput();
            schedule(0);
        }, searchComponents, library),
        refresh(runtime, busy) {
            running = busy;
            const port = runtime?.ports?.[0];
            const valid = runtime?.status === 'valid' && port?.architecture;
            if (!started) {
                started = true;
                try {
                    const draft = JSON.parse(localStorage.getItem(draftKey));
                    if (draft && draft.text !== view.source) {
                        if (draft.revision === view.revision && draft.file === view.file_hash) {
                            editor.value = draft.text;
                            paint();
                            const saved = JSON.parse(localStorage.getItem(positionKey));
                            if (saved?.file === view.file_hash) {
                                editor.setSelectionRange(saved.start || 0, saved.end || 0);
                                editor.scrollTo(saved.left, saved.top);
                            }
                        } else {
                            localStorage.setItem(draftKey + ':conflict:' + crypto.randomUUID(), draft.text);
                            localStorage.removeItem(draftKey);
                        }
                    }
                    const conflicts = Object.keys(localStorage).filter(k => k.startsWith(draftKey + ':conflict:'));
                    if (conflicts.length) {
                        const details = document.createElement('details');
                        details.className = 'model-conflicts';
                        const summary = document.createElement('summary');
                        summary.textContent = 'Conflicting drafts (' + conflicts.length + ')';
                        details.append(summary);
                        conflicts.forEach((key, index) => {
                            const link = document.createElement('a');
                            link.textContent = 'Download draft ' + (index + 1);
                            link.download = 'draft-' + key.split(':').pop() + '.py';
                            link.href = '#';
                            link.onclick = event => {
                                const text = localStorage.getItem(key);
                                if (text === null) { event.preventDefault(); return; }
                                const url = URL.createObjectURL(new Blob([text], {type:'text/plain'}));
                                link.href = url;
                                setTimeout(() => URL.revokeObjectURL(url), 1000);
                            };
                            details.append(link, document.createElement('br'));
                        });
                        pane.prepend(details);
                    }
                } catch { message.textContent = 'Local draft storage unavailable'; }
                if (dirty()) {
                    const previousPort = valid ? port : cached();
                    if (previousPort) display(previousPort, true);
                    message.classList.remove('model-status');
                    message.textContent = 'Recovered draft · Ctrl/⌘ S to build';
                    return;
                }
                const last = !view.legacy && !valid && cached();
                if (last) display(last, true);
                else if (!valid && view.architecture) {
                    draw(view.architecture, false);
                    message.textContent = 'PyTorch · Live architecture preview';
                }
                else if (!valid) preview();
            }
            const key = JSON.stringify([runtime?.status,port?.parameters,port?.type,runtime?.version]);
            if (previous === key || saving || dirty()) return;
            previous = key;
            if (runtime?.status === 'error') {
                message.classList.remove('model-status');
                message.textContent = 'Build failed · see Terminal';
            }
            if (!port?.architecture || runtime.status !== 'valid') {
                if (runtime?.status === 'running') message.textContent = 'Building model…';
                return;
            }
            clearTimeout(timer);
            try {
                const {architecture, devices, text} = port;
                localStorage.setItem(cacheKey(), JSON.stringify({
                    revision:view.revision, file:view.file_hash, port:{architecture,devices,text}
                }));
            } catch { /* An oversized snapshot must not prevent rendering. */ }
            display(port, false);
        }
    };
};
