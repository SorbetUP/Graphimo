export async function open({views, button, el, nodes, outputGrid, renderOutputs, renderMime, request, key, dialog, title, body, toast, ask}) {
    const byId = new Map(nodes.map(node => [node.id, node]));
    const call = data => request('addon-action/presentation', data);
    const saved = await call({});
    const pages = saved.pages;
    const addViews = () => {
        for (const {name, ids} of [...views].reverse()) {
            if (!pages.some(p => p.name === name)) pages.push({name, ids});
        }
    };
    if (!pages.length) addViews();
    if (!pages.length) pages.push({name:'Canvas', ids:[...byId.keys()]});
    let index = 0;
    const toolbar = el('div', 'panel-actions');
    const previous = button('←', () => show(index - 1));
    const next = button('→', () => show(index + 1));
    previous.setAttribute('aria-label', 'Previous view');
    next.setAttribute('aria-label', 'Next view');
    const caption = el('textarea');
    caption.placeholder = 'Markdown · formulas on separate lines between $$ and $$';
    caption.setAttribute('aria-label', 'View caption');
    caption.style.width = '100%';
    caption.oninput = () => { pages[index].caption = caption.value; };
    const save = button('Save to project', async () => {
        save.disabled = true;
        try {
            const result = await call({pages, expected:saved.revision});
            saved.revision = result.revision;
            toast('Presentation saved');
        } catch (error) { toast(error.message, true); }
        finally { save.disabled = false; }
    });
    // Modal dialogs cannot themselves be fullscreen targets.
    let presenting = false;
    const fullscreen = button('Full screen', async () => {
        if (presenting) return exit();
        try {
            await document.documentElement.requestFullscreen();
            presenting = true;
            dialog.style.cssText = 'width:100vw;height:100dvh;max-width:none;max-height:none;border-radius:0';
            fullscreen.textContent = 'Exit full screen';
            show(index);
        } catch (error) { toast(error.message, true); }
    });
    const originalStyle = dialog.style.cssText;
    function exit() {
        if (!presenting) return;
        presenting = false;
        if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
        dialog.style.cssText = originalStyle;
        fullscreen.textContent = 'Full screen';
        if (dialog.open) show(index);
    }
    function changed() { if (!document.fullscreenElement) exit(); }
    document.addEventListener('fullscreenchange', changed);
    toolbar.append(previous, next, save, fullscreen);
    title.after(toolbar);
    function show(i) {
        if (!pages[i]) return;
        index = i;
        const page = pages[index];
        const navigating = toolbar.contains(document.activeElement);
        previous.disabled = !i;
        next.disabled = i === pages.length - 1;
        if (navigating) (next.disabled ? previous : next).focus();
        title.textContent = (i+1) + ' / ' + pages.length + ' · ' + page.name;
        caption.value = page.caption ?? localStorage.getItem(key + JSON.stringify(page.name)) ?? '';
        page.caption = caption.value;
        const tools = el('div', 'panel-actions');
        tools.append(button('Title', async () => {
            const name = await ask({title:'View title', value:page.name});
            if (name) { page.name = name; show(i); }
        }), button('Import saved views', () => { addViews(); show(i); }),
        button('Image', () => image.click()));
        const image = el('input');
        image.type = 'file';
        image.accept = 'image/png,image/jpeg,image/webp';
        image.onchange = () => {
            const file = image.files[0];
            if (!file || file.size > 2000000) return toast('Choose an image under 2 MB', true);
            const reader = new FileReader();
            reader.onload = () => { page.image = reader.result; show(i); };
            reader.readAsDataURL(file);
        };
        const grid = outputGrid([]);
        caption.hidden = false;
        const preview = el('div');
        const toggle = button('Preview Markdown', async () => {
            if (caption.hidden) {
                preview.replaceChildren();
                caption.hidden = false;
                toggle.textContent = 'Preview Markdown';
                return;
            }
            try {
                const output = await call({preview:caption.value});
                preview.replaceChildren(...output.map(item => renderMime(item)));
                caption.hidden = true;
                toggle.textContent = 'Edit caption';
            } catch (error) { toast(error.message, true); }
        });
        tools.style.flexWrap = 'wrap';
        const add = el('select');
        add.setAttribute('aria-label', 'Add block to view');
        add.add(new Option('Add block…', ''));
        for (const n of nodes) if (!page.ids.includes(n.id)) add.add(new Option(n.function, n.id));
        add.onchange = () => { if (add.value) { page.ids.push(add.value); show(i); } };
        tools.append(toggle, add, button('New view', async () => {
            const name = await ask({title:'New view', value:''});
            if (name) { pages.push({name, ids:[]}); show(pages.length - 1); }
        }), button('Reset layout', () => { page.offsets = {}; page.sizes = {}; show(i); }));
        body.replaceChildren(tools, caption, preview, grid);
        if (/^data:image\/(png|jpeg|webp);base64,/.test(page.image)) {
            const img = el('img');
            img.src = page.image;
            img.style.maxWidth = '100%';
            grid.before(img, button('Remove image', () => { delete page.image; show(i); }));
        }
        page.versions ||= {};
        page.sizes ||= {};
        page.offsets ||= {};
        grid.style.display = 'flex';
        grid.style.flexWrap = 'wrap';
        for (const id of page.ids) {
            const node = byId.get(id);
            if (!node) { grid.append(el('small', '', id + ' unavailable')); continue; }
            const card = el('section', 'selected-output');
            const select = el('select');
            select.setAttribute('aria-label', node.function + ' result');
            select.add(new Option(node.function + ' · current', ''));
            for (const row of node.history || []) select.add(new Option('Run ' + (row.run_id || row.id), row.id));
            const version = page.versions[id];
            if (version && ![...select.options].some(o => o.value === version)) select.add(new Option(version, version));
            select.value = version || '';
            select.onchange = () => { page.versions[id] = select.value; show(i); };
            const move = button('←', () => {
                const j = page.ids.indexOf(id);
                page.ids.splice(j, 1);
                page.ids.splice(j-1, 0, id);
                show(i);
            }, id === page.ids[0]);
            move.setAttribute('aria-label', 'Move ' + node.function + ' earlier');
            const handle = button('⠿', () => {});
            handle.title = 'Drag to move · arrow keys to nudge';
            handle.setAttribute('aria-label', 'Move ' + node.function);
            handle.style.cssText = 'touch-action:none;cursor:move';
            function position(x, y) {
                const offset = page.offsets[id] = [Math.max(-card.offsetLeft,x), Math.max(-card.offsetTop,y)];
                card.style.transform = 'translate(' + offset[0] + 'px,' + offset[1] + 'px)';
            }
            handle.onpointerdown = event => {
                const [x,y] = page.offsets[id] || [0,0];
                handle.setPointerCapture(event.pointerId);
                handle.onpointermove = e => position(x+e.clientX-event.clientX, y+e.clientY-event.clientY);
                handle.onlostpointercapture = () => { handle.onpointermove = null; };
            };
            handle.onkeydown = event => {
                const step = {ArrowLeft:[-8,0],ArrowRight:[8,0],ArrowUp:[0,-8],ArrowDown:[0,8]}[event.key];
                if (!step) return;
                event.preventDefault();
                event.stopPropagation();
                const [x,y] = page.offsets[id] || [0,0];
                position(x+step[0], y+step[1]);
            };
            const remove = button('×', () => { page.ids = page.ids.filter(item => item !== id); show(i); });
            remove.setAttribute('aria-label', 'Remove ' + node.function + ' from view');
            card.append(handle, select, move, remove);
            card.style.cssText = 'resize:both;overflow:auto;max-width:100%;min-width:180px;width:420px;min-height:110px';
            const size = page.sizes[id];
            if (size) { card.style.width = size[0]+'px'; card.style.height = size[1]+'px'; }
            card.onpointerup = () => { page.sizes[id] = [card.offsetWidth, card.offsetHeight]; };
            grid.style.position = 'relative';
            grid.append(card);
            if (page.offsets[id]) card.style.transform = 'translate(' + Number(page.offsets[id][0]) + 'px,' + Number(page.offsets[id][1]) + 'px)';
            if (!version) card.append(outputGrid([id]).firstElementChild);
            else {
                const result = el('div', 'node-result', 'Loading…');
                card.append(result);
                request('snapshot', {id, version}).then(data => {
                    result.replaceChildren();
                    renderOutputs(result, {...node, history:[], runtime:{...data, status:'stale', historical:true}}, true);
                    for (const port of data.ports || []) if (port.text != null) result.append(el('pre', '', port.text));
                }).catch(error => { result.textContent = error.message; });
            }
        }
        if (presenting) {
            tools.style.display = 'none';
            toggle.click();
            caption.hidden = true;
        }
        body.scrollTop = 0;
    }
    function navigate(event) {
        if (event.target.closest('input,textarea,select,[contenteditable],.node-result')) return;
        if (event.key === 'ArrowRight') show(index+1);
        if (event.key === 'ArrowLeft') show(index-1);
    }
    dialog.addEventListener('keydown', navigate);
    dialog.addEventListener('close', () => {
        document.removeEventListener('fullscreenchange', changed);
        exit();
        toolbar.remove();
        dialog.removeEventListener('keydown', navigate);
    }, {once:true});
    show(0);
    dialog.showModal();
}
