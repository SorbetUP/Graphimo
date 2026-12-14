window.attachModelEditor = (view, save, run) => {
    const pane = document.querySelector('[data-pane="1"]');
    const head = pane.querySelector('.pane-head');
    const original = pane.querySelector('.bh-code-host');
    const diagram = document.querySelector('[data-pane="0"]');
    const tree = document.createElement('section');
    tree.className = 'module-tree';
    diagram.parentElement.append(tree);
    const editor = document.createElement('textarea');
    editor.className = 'model-source';
    editor.setAttribute('aria-label', 'PyTorch source');
    editor.spellcheck = false;
    editor.wrap = 'off';
    editor.value = view.source;
    const message = document.createElement('div');
    message.className = 'model-message';
    message.role = 'status';
    pane.append(message, editor);
    head.replaceChildren();
    function button(label, fn) {
        const b = document.createElement('button');
        b.textContent = label;
        b.onclick = fn;
        head.append(b);
        return b;
    }
    const edit = button('Edit', () => mode(editor.hidden));
    const reset = button('Revert', () => { editor.value = view.source; mode(!view.reference); });
    const commit = button('Save', () => submit(false));
    const execute = button('Run', () => submit(true));
    execute.className = 'model-run';
    let busy = false, previous;
    const dirty = () => editor.value !== view.source;
    function update() {
        commit.disabled = busy || (!dirty() && !view.legacy);
        execute.disabled = busy;
        reset.disabled = busy || !dirty();
        editor.readOnly = busy;
    }
    function mode(editing) {
        editor.hidden = !editing;
        original.style.display = editing ? 'none' : '';
        edit.hidden = !view.reference || editing;
        reset.hidden = !editing || !view.reference && !dirty();
        diagram.style.display = view.reference ? '' : 'none';
        tree.hidden = view.reference;
        message.textContent = view.legacy ? 'Save to upgrade this reference to PyTorch.' :
            view.reference ? 'Qwen4 · meta device · no weights' : 'build_model() → torch.nn.Module';
        if (editing) editor.focus();
        update();
    }
    async function submit(shouldRun) {
        if (busy) return;
        busy = true;
        update();
        try {
            if (dirty() || view.legacy) {
                view = await save(view, editor.value);
                previous = null;
                tree.textContent = 'Run to inspect the saved model.';
                mode(!view.reference);
                message.textContent = 'Saved · kernel reset';
            }
            if (shouldRun) {
                message.textContent = 'Building model…';
                await run();
            }
        } catch (e) { message.textContent = e.message; }
        finally { busy = false; update(); }
    }
    editor.oninput = () => {
        reset.hidden = false;
        message.textContent = dirty() ? 'Unsaved · diagram shows saved version' : 'Saved';
        update();
    };
    editor.onkeydown = e => {
        if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); submit(false); }
        if (e.key === 'Tab' && !busy) {
            e.preventDefault();
            editor.setRangeText('    ',editor.selectionStart,editor.selectionEnd,'end');
            editor.oninput();
        }
    };
    mode(!view.reference);
    return {
        dirty,
        refresh(runtime) {
            const port = runtime?.ports?.[0];
            const key = JSON.stringify([runtime?.status,port?.parameters,port?.type]);
            if (previous === key || busy || dirty()) return;
            previous = key;
            if (runtime?.status === 'error') message.textContent = 'Build failed · see Run logs';
            if (!port?.modules || runtime.status !== 'valid') {
                tree.textContent = 'Run to inspect the saved model.';
                return;
            }
            message.textContent = port.text + ' · ' + (port.devices.join(', ') || 'no parameters');
            tree.replaceChildren();
            const title = document.createElement('strong');
            title.textContent = 'PyTorch modules';
            tree.append(title);
            for (const [path, type] of port.modules.slice(0,500)) {
                const row = document.createElement('div');
                row.textContent = path ? path + '   ·   ' + type : type;
                row.style.marginLeft = (path ? Math.min(path.split('.').length,6)*12 : 0)+'px';
                tree.append(row);
            }
            if (port.modules.length > 500) tree.append('First 500 modules shown');
        }
    };
};
