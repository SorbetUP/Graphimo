function ensureStyles() {
    const id = 'graphimo-presentation-css';
    if (document.getElementById(id)) return;
    const link = document.createElement('link');
    link.id = id;
    link.rel = 'stylesheet';
    link.href = '/addons/presentation/presentation.css';
    document.head.append(link);
}

function makeId() {
    return (crypto.randomUUID ? crypto.randomUUID().slice(0, 8) : Math.random().toString(36).slice(2, 10));
}

function createLaserController(host) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'pres-laser-overlay');
    const trail = document.createElementNS(ns, 'path');
    trail.setAttribute('class', 'pres-laser-trail');
    const dot = document.createElementNS(ns, 'circle');
    dot.setAttribute('class', 'pres-laser-dot');
    dot.setAttribute('r', '5');
    dot.style.display = 'none';
    svg.append(trail, dot);

    let active = false;
    let rafId = 0;
    let points = [];

    function draw() {
        const now = performance.now();
        points = points.filter(p => now - p.t < 420);
        if (points.length > 1) {
            const d = points.map((p, idx) => `${idx === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
            trail.setAttribute('d', d);
            const age = (now - points[points.length - 1].t) / 420;
            trail.setAttribute('stroke-width', String(Math.max(1.5, 4.5 * (1 - age))));
            trail.setAttribute('opacity', String(Math.max(0, 0.85 * (1 - age))));
        } else {
            trail.setAttribute('d', '');
        }
        if (active || points.length) rafId = requestAnimationFrame(draw);
        else rafId = 0;
    }

    function onMove(e) {
        if (!active) return;
        dot.style.display = '';
        dot.setAttribute('cx', String(e.clientX));
        dot.setAttribute('cy', String(e.clientY));
        points.push({x: e.clientX, y: e.clientY, t: performance.now()});
        if (!rafId) rafId = requestAnimationFrame(draw);
    }

    function onLeave() { dot.style.display = 'none'; }

    return {
        toggle(force) {
            const next = typeof force === 'boolean' ? force : !active;
            if (next === active) return active;
            active = next;
            if (active) {
                host.append(svg);
                window.addEventListener('pointermove', onMove);
                window.addEventListener('pointerleave', onLeave);
                if (!rafId) rafId = requestAnimationFrame(draw);
            } else {
                dot.style.display = 'none';
                points = [];
                window.removeEventListener('pointermove', onMove);
                window.removeEventListener('pointerleave', onLeave);
                svg.remove();
                if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
            }
            return active;
        },
        destroy() { this.toggle(false); },
    };
}

export async function mount({openPalette, closePalette, icon, worldEl, canvasEl, button, el, toast, request, renderMime, getZoom, camera, clearNodeSelection, onMutate}) {
    ensureStyles();
    const call = data => request('addon-action/presentation', data);
    const layer = el('div', 'pres-world-layer');
    worldEl.prepend(layer);

    let items = [];
    let revision = null;
    let saving = Promise.resolve();
    let selectedItemIds = new Set();
    let primaryItemId = null;
    let copiedItems = [];
    let pasteCount = 0;
    const undoStack = [];
    const redoStack = [];

    const present = () => startPresentation(primaryItemId);
    const presentBtn = button('', present, false, 'icon-button');
    presentBtn.id = 'pres-start-btn';
    presentBtn.title = 'Present';
    presentBtn.setAttribute('aria-label', 'Present');
    presentBtn.append(icon('slideshow'));
    document.getElementById('add-tool').after(presentBtn);
    const menuItem = button('Present', present);
    menuItem.prepend(icon('slideshow'));
    document.getElementById('artifacts-action').after(menuItem);

    function reconcileSelection() {
        const validIds = new Set(items.map(it => it.id));
        for (const id of [...selectedItemIds]) if (!validIds.has(id)) selectedItemIds.delete(id);
        if (!validIds.has(primaryItemId)) primaryItemId = [...selectedItemIds][0] || null;
    }

    function selectItem(id, additive = false) {
        if (id !== null && !additive) clearNodeSelection?.();
        if (id === null) {
            selectedItemIds.clear();
            primaryItemId = null;
        } else if (additive) {
            if (selectedItemIds.has(id)) selectedItemIds.delete(id);
            else selectedItemIds.add(id);
            primaryItemId = selectedItemIds.has(id) ? id : ([...selectedItemIds][0] || null);
        } else {
            selectedItemIds = new Set([id]);
            primaryItemId = id;
        }
        for (const node of layer.querySelectorAll('.pres-canvas-item')) {
            node.classList.toggle('is-selected', selectedItemIds.has(node.dataset.presId));
        }
        reconcileSelection();
    }

    canvasEl?.addEventListener('pointerdown', e => {
        if (!e.target.closest('.pres-canvas-item')) {
            selectItem(null);
        }
    });

    async function load() {
        try {
            const data = await call({});
            items = data.items || [];
            revision = data.revision;
            renderAll();
        } catch (error) {
            toast(error.message, true);
        }
    }

    function save() {
        saving = saving.then(async () => {
            try {
                const res = await call({items, expected: revision});
                revision = res.revision;
            } catch (error) {
                toast(error.message, true);
            }
        });
        return saving;
    }

    function commitHistory(prevSnapshot) {
        undoStack.push(prevSnapshot);
        if (undoStack.length > 50) undoStack.shift();
        redoStack.length = 0;
        onMutate?.();
        return save();
    }

    function attachDrag(handle, item, box, skipInteractive = true) {
        handle.onpointerdown = event => {
            if (skipInteractive && event.target.closest('input,button,textarea')) return;
            event.stopPropagation();
            event.preventDefault();
            selectItem(item.id);
            const startX = item.x;
            const startY = item.y;
            const prevSnapshot = JSON.stringify(items);
            const originX = event.clientX;
            const originY = event.clientY;
            const z = getZoom() || 1;
            handle.setPointerCapture(event.pointerId);
            handle.onpointermove = e => {
                item.x = Math.round(startX + (e.clientX - originX) / z);
                item.y = Math.round(startY + (e.clientY - originY) / z);
                box.style.left = item.x + 'px';
                box.style.top = item.y + 'px';
            };
            handle.onlostpointercapture = () => {
                handle.onpointermove = null;
                if (item.x !== startX || item.y !== startY) commitHistory(prevSnapshot);
            };
        };
    }

    function attachResize(handle, item, box, minW, minH, corner = 'se') {
        handle.onpointerdown = event => {
            event.stopPropagation();
            event.preventDefault();
            selectItem(item.id);
            const startX = item.x, startY = item.y;
            const startW = item.width, startH = item.height;
            const prevSnapshot = JSON.stringify(items);
            const originX = event.clientX, originY = event.clientY;
            const z = getZoom() || 1;
            const west = corner.includes('w'), north = corner.includes('n');
            handle.setPointerCapture(event.pointerId);
            handle.onpointermove = e => {
                const dx = (e.clientX - originX) / z;
                const dy = (e.clientY - originY) / z;
                const nextW = Math.max(minW, Math.round(west ? startW - dx : startW + dx));
                const nextH = Math.max(minH, Math.round(north ? startH - dy : startH + dy));
                if (west) item.x = Math.round(startX + (startW - nextW));
                if (north) item.y = Math.round(startY + (startH - nextH));
                item.width = nextW;
                item.height = nextH;
                box.style.left = item.x + 'px';
                box.style.top = item.y + 'px';
                box.style.width = item.width + 'px';
                box.style.height = item.height + 'px';
            };
            handle.onlostpointercapture = () => {
                handle.onpointermove = null;
                if (item.x !== startX || item.y !== startY || item.width !== startW || item.height !== startH) commitHistory(prevSnapshot);
            };
        };
    }

    function removeItem(id) {
        const prevSnapshot = JSON.stringify(items);
        selectedItemIds.delete(id);
        if (primaryItemId === id) primaryItemId = [...selectedItemIds][0] || null;
        items = items.filter(it => it.id !== id);
        renderAll();
        commitHistory(prevSnapshot);
    }

    function renderFrame(item) {
        const box = el('section', 'pres-canvas-item pres-canvas-frame');
        box.dataset.presId = item.id;
        box.style.left = item.x + 'px';
        box.style.top = item.y + 'px';
        box.style.width = item.width + 'px';
        box.style.height = item.height + 'px';

        const head = el('div', 'pres-frame-head');
        const orderInput = el('input', 'pres-frame-order');
        orderInput.type = 'number';
        orderInput.min = '1';
        orderInput.value = String(item.order || 1);
        orderInput.title = 'Slide order';
        orderInput.setAttribute('aria-label', 'Slide order');
        orderInput.onchange = () => {
            const val = Math.max(1, parseInt(orderInput.value, 10) || 1);
            if (val === item.order) { orderInput.value = String(val); return; }
            const prevSnapshot = JSON.stringify(items);
            item.order = val;
            orderInput.value = String(val);
            commitHistory(prevSnapshot);
        };

        const titleInput = el('input', 'pres-frame-title');
        titleInput.type = 'text';
        titleInput.value = item.title || 'Slide';
        titleInput.placeholder = 'Slide title';
        titleInput.setAttribute('aria-label', 'Slide title');
        titleInput.onchange = () => {
            const nextTitle = titleInput.value.trim() || 'Slide';
            titleInput.value = nextTitle;
            if (nextTitle === item.title) return;
            const prevSnapshot = JSON.stringify(items);
            item.title = nextTitle;
            commitHistory(prevSnapshot);
        };

        const playBtn = button('▶', () => startPresentation(item.id));
        playBtn.title = 'Present from this slide';
        playBtn.setAttribute('aria-label', 'Present from ' + item.title);

        const delBtn = button('×', () => removeItem(item.id));
        delBtn.title = 'Remove frame';
        delBtn.setAttribute('aria-label', 'Remove frame');

        const grip = el('span', 'pres-frame-grip', '⠿');
        grip.title = 'Drag to move frame';
        head.append(grip, orderInput, titleInput, playBtn, delBtn);
        attachDrag(head, item, box);

        for (const side of ['top', 'right', 'bottom', 'left']) {
            const edge = el('div', 'pres-frame-edge pres-frame-edge-' + side);
            edge.title = 'Drag to move frame';
            attachDrag(edge, item, box);
            box.append(edge);
        }
        for (const corner of ['nw', 'ne', 'sw', 'se']) {
            const handle = el('div', 'pres-frame-corner pres-frame-corner-' + corner);
            handle.title = 'Drag to resize frame';
            attachResize(handle, item, box, 240, 160, corner);
            box.append(handle);
        }
        box.append(head);
        if (selectedItemIds.has(item.id)) box.classList.add('is-selected');
        box.addEventListener('pointerdown', e => selectItem(item.id, e.shiftKey), true);
        return box;
    }

    function renderTextBlock(item) {
        const box = el('section', 'pres-canvas-item pres-canvas-text');
        box.dataset.presId = item.id;
        box.style.left = item.x + 'px';
        box.style.top = item.y + 'px';
        box.style.width = item.width + 'px';
        box.style.height = item.height + 'px';

        const tools = el('div', 'pres-item-tools');
        const grip = el('span', 'pres-item-grip', '⠿');
        grip.title = 'Drag to move text';
        attachDrag(grip, item, box, false);
        const delBtn = button('×', () => removeItem(item.id));
        delBtn.title = 'Delete text';
        tools.append(grip, delBtn);

        const body = el('div', 'pres-text-body');
        const rendered = el('div', 'pres-text-render');
        const editor = el('textarea', 'pres-text-editor');
        editor.placeholder = 'Write text…';
        editor.setAttribute('aria-label', 'Text block content');
        editor.hidden = true;

        async function refreshView() {
            const text = item.text || '';
            if (!text.trim()) {
                rendered.classList.add('is-placeholder');
                rendered.textContent = 'Click to write…';
                return;
            }
            rendered.classList.remove('is-placeholder');
            try {
                const out = await call({preview: text});
                rendered.replaceChildren(...out.map(part => renderMime(part)));
            } catch {
                rendered.textContent = text;
            }
        }

        body.onpointerdown = e => {
            e.stopPropagation();
            selectItem(item.id);
        };
        body.onclick = e => {
            e.stopPropagation();
            if (!editor.hidden) return;
            editor.value = item.text || '';
            rendered.hidden = true;
            editor.hidden = false;
            editor.focus();
        };
        editor.onpointerdown = e => e.stopPropagation();
        editor.onblur = () => {
            const changed = editor.value !== (item.text || '');
            const prevSnapshot = changed ? JSON.stringify(items) : null;
            item.text = editor.value;
            editor.hidden = true;
            rendered.hidden = false;
            refreshView();
            if (changed) commitHistory(prevSnapshot);
        };

        body.append(rendered, editor);
        refreshView();

        const resize = el('div', 'pres-resize-handle');
        attachResize(resize, item, box, 80, 32);
        box.append(tools, body, resize);
        if (selectedItemIds.has(item.id)) box.classList.add('is-selected');
        return box;
    }

    function renderImageBlock(item) {
        const box = el('section', 'pres-canvas-item pres-canvas-image');
        box.dataset.presId = item.id;
        box.style.left = item.x + 'px';
        box.style.top = item.y + 'px';
        box.style.width = item.width + 'px';
        box.style.height = item.height + 'px';

        const tools = el('div', 'pres-item-tools');
        const grip = el('span', 'pres-item-grip', '⠿');
        grip.title = 'Drag to move image';
        attachDrag(grip, item, box, false);
        const pickBtn = button('↺', () => fileInput.click());
        pickBtn.title = 'Replace image';
        const delBtn = button('×', () => removeItem(item.id));
        delBtn.title = 'Remove image';
        tools.append(grip, pickBtn, delBtn);

        const body = el('div', 'pres-image-body');
        const fileInput = el('input');
        fileInput.type = 'file';
        fileInput.accept = 'image/png,image/jpeg,image/webp,image/gif,image/svg+xml';
        fileInput.hidden = true;

        function loadFile(file) {
            if (!file || !file.type.startsWith('image/')) return toast('Drop an image file', true);
            if (file.size > 2 * 1024 * 1024) return toast('Choose an image under 2 MB', true);
            const reader = new FileReader();
            reader.onload = () => {
                const prevSnapshot = JSON.stringify(items);
                item.image = reader.result;
                renderImageContent();
                commitHistory(prevSnapshot);
            };
            reader.readAsDataURL(file);
        }

        function renderImageContent() {
            body.replaceChildren(fileInput);
            if (/^data:image\/[a-z0-9+.-]+;base64,/i.test(item.image || '')) {
                const img = el('img');
                img.src = item.image;
                body.append(img);
                attachDrag(body, item, box, false);
            } else {
                const drop = el('div', 'pres-image-drop', 'Drop image or click');
                drop.onclick = e => { e.stopPropagation(); fileInput.click(); };
                body.onpointerdown = e => { e.stopPropagation(); selectItem(item.id); };
                body.append(drop);
            }
        }

        fileInput.onchange = () => { if (fileInput.files[0]) loadFile(fileInput.files[0]); };
        body.ondragover = e => { e.preventDefault(); e.stopPropagation(); body.classList.add('is-dragover'); };
        body.ondragleave = () => body.classList.remove('is-dragover');
        body.ondrop = e => {
            e.preventDefault();
            e.stopPropagation();
            body.classList.remove('is-dragover');
            const file = e.dataTransfer?.files?.[0];
            if (file) loadFile(file);
        };

        renderImageContent();

        const resize = el('div', 'pres-resize-handle');
        attachResize(resize, item, box, 80, 60);
        box.append(tools, body, resize);
        if (selectedItemIds.has(item.id)) box.classList.add('is-selected');
        return box;
    }

    function renderAll() {
        layer.replaceChildren();
        for (const item of items) {
            if (item.kind === 'frame') layer.append(renderFrame(item));
            else if (item.kind === 'text') layer.append(renderTextBlock(item));
            else if (item.kind === 'image') layer.append(renderImageBlock(item));
        }
        reconcileSelection();
    }

    function startPresentation(startFrameId = null) {
        const frames = items
            .map((item, idx) => ({item, idx}))
            .filter(entry => entry.item.kind === 'frame')
            .sort((a, b) => (Number(a.item.order) || 1) - (Number(b.item.order) || 1) || a.idx - b.idx)
            .map(entry => entry.item);
        if (!frames.length) return openPalette('Presentation Frame');
        closePalette();

        let idx = startFrameId ? Math.max(0, frames.findIndex(f => f.id === startFrameId)) : 0;
        const savedCam = camera.get();
        let animId = 0;

        document.body.classList.add('pres-presenting');
        const laser = createLaserController(document.body);
        const dock = document.querySelector('nav.dock') || document.body;
        const controls = el('div', 'pres-dock-controls');
        const prevBtn = button('‹', () => go(idx - 1));
        prevBtn.setAttribute('aria-label', 'Previous slide');
        const counter = el('span', '', '');
        counter.style.cssText = 'padding:0 8px;font-size:13px;font-weight:600';
        const nextBtn = button('›', () => go(idx + 1));
        nextBtn.setAttribute('aria-label', 'Next slide');
        const laserBtn = button('● Laser', () => {
            laserBtn.classList.toggle('is-active', laser.toggle());
        });
        const exitBtn = button('Exit', stop);
        controls.append(prevBtn, counter, nextBtn, el('span', 'pres-pill-sep'), laserBtn, exitBtn);
        dock.append(controls);

        function animateTo(targetPan, targetZoom) {
            if (animId) cancelAnimationFrame(animId);
            const start = camera.get();
            const t0 = performance.now();
            const duration = 340;
            function step(now) {
                const raw = Math.min(1, (now - t0) / duration);
                const ease = 1 - Math.pow(1 - raw, 3);
                camera.set(
                    {
                        x: start.pan.x + (targetPan.x - start.pan.x) * ease,
                        y: start.pan.y + (targetPan.y - start.pan.y) * ease,
                    },
                    start.zoom + (targetZoom - start.zoom) * ease,
                );
                if (raw < 1) animId = requestAnimationFrame(step);
                else animId = 0;
            }
            animId = requestAnimationFrame(step);
        }

        function go(nextIdx) {
            if (!frames[nextIdx]) return;
            idx = nextIdx;
            const frame = frames[idx];
            prevBtn.disabled = idx === 0;
            nextBtn.disabled = idx === frames.length - 1;
            counter.textContent = `${idx + 1} / ${frames.length} · ${frame.title || 'Slide'}`;

            for (const elFrame of layer.querySelectorAll('.pres-canvas-frame')) {
                elFrame.classList.toggle('is-active-slide', elFrame.dataset.presId === frame.id);
            }

            const rect = canvasEl.getBoundingClientRect();
            const vw = rect.width || window.innerWidth;
            const vh = rect.height || window.innerHeight;
            const targetZoom = Math.max(0.2, Math.min(2.0, Math.min((vw - 96) / frame.width, (vh - 120) / frame.height)));
            const cx = frame.x + frame.width / 2;
            const cy = frame.y + frame.height / 2;
            animateTo({x: vw / 2 - cx * targetZoom, y: vh / 2 - cy * targetZoom}, targetZoom);
        }

        function onKey(e) {
            if (e.key === 'ArrowRight' || e.key === 'PageDown' || e.key === ' ') {
                e.preventDefault();
                go(idx + 1);
            } else if (e.key === 'ArrowLeft' || e.key === 'PageUp') {
                e.preventDefault();
                go(idx - 1);
            } else if (e.key.toLowerCase() === 'l') {
                e.preventDefault();
                laserBtn.classList.toggle('is-active', laser.toggle());
            } else if (e.key === 'Escape') {
                e.preventDefault();
                stop();
            }
        }

        function stop() {
            if (animId) cancelAnimationFrame(animId);
            window.removeEventListener('keydown', onKey, true);
            laser.destroy();
            controls.remove();
            document.body.classList.remove('pres-presenting');
            for (const elFrame of layer.querySelectorAll('.is-active-slide')) {
                elFrame.classList.remove('is-active-slide');
            }
            camera.set(savedCam.pan, savedCam.zoom);
        }

        window.addEventListener('keydown', onKey, true);
        go(idx);
    }

    await load();

    return {
        async place(palette, point) {
            const kind = palette.item_kind || 'frame';
            const x = Math.round(point?.x ?? 80);
            const y = Math.round(point?.y ?? 80);
            let created;
            if (kind === 'frame') {
                const maxOrder = items
                    .filter(it => it.kind === 'frame')
                    .reduce((m, it) => Math.max(m, Number(it.order) || 0), 0);
                const order = maxOrder + 1;
                created = {id: makeId(), kind: 'frame', x, y, width: 620, height: 420, order, title: 'Slide ' + order};
            } else if (kind === 'text') {
                created = {id: makeId(), kind: 'text', x, y, width: 240, height: 64, text: ''};
            } else {
                created = {id: makeId(), kind: 'image', x, y, width: 260, height: 180, image: ''};
            }
            const prevSnapshot = JSON.stringify(items);
            items.push(created);
            selectedItemIds = new Set([created.id]);
            primaryItemId = created.id;
            renderAll();
            await commitHistory(prevSnapshot);
            return created;
        },
        onSelectAll() {
            if (!items.length) return false;
            selectedItemIds = new Set(items.map(it => it.id));
            primaryItemId = items.find(it => it.kind === 'frame')?.id || items[0].id;
            for (const node of layer.querySelectorAll('.pres-canvas-item')) {
                node.classList.toggle('is-selected', selectedItemIds.has(node.dataset.presId));
            }
            reconcileSelection();
            return true;
        },
        onCopy() {
            const selected = items.filter(it => selectedItemIds.has(it.id));
            if (!selected.length) return false;
            copiedItems = JSON.parse(JSON.stringify(selected));
            pasteCount = 0;
            toast(selected.length === 1 ? `Copied ${selected[0].kind}` : `Copied ${selected.length} items`);
            return true;
        },
        async onPaste() {
            if (!copiedItems.length) return false;
            const offset = ++pasteCount * 36;
            const prevSnapshot = JSON.stringify(items);
            const newIds = [];
            let maxOrder = items
                .filter(it => it.kind === 'frame')
                .reduce((m, it) => Math.max(m, Number(it.order) || 0), 0);
            for (const src of copiedItems) {
                const clone = JSON.parse(JSON.stringify(src));
                clone.id = makeId();
                clone.x = Math.round(clone.x + offset);
                clone.y = Math.round(clone.y + offset);
                if (clone.kind === 'frame') {
                    clone.order = ++maxOrder;
                    clone.title = `${clone.title || 'Slide'} (copy)`;
                }
                items.push(clone);
                newIds.push(clone.id);
            }
            selectedItemIds = new Set(newIds);
            primaryItemId = newIds[0] || null;
            renderAll();
            await commitHistory(prevSnapshot);
            return true;
        },
        onUndo() {
            if (!undoStack.length) return false;
            const prevIds = new Set(items.map(it => it.id));
            redoStack.push(JSON.stringify(items));
            items = JSON.parse(undoStack.pop());
            const restored = items.filter(it => !prevIds.has(it.id)).map(it => it.id);
            if (restored.length) {
                selectedItemIds = new Set(restored);
                primaryItemId = restored[0];
            }
            renderAll();
            save();
            return true;
        },
        onRedo() {
            if (!redoStack.length) return false;
            const prevIds = new Set(items.map(it => it.id));
            undoStack.push(JSON.stringify(items));
            items = JSON.parse(redoStack.pop());
            const restored = items.filter(it => !prevIds.has(it.id)).map(it => it.id);
            if (restored.length) {
                selectedItemIds = new Set(restored);
                primaryItemId = restored[0];
            }
            renderAll();
            save();
            return true;
        },
        onDelete() {
            const toDelete = items.filter(it => selectedItemIds.has(it.id));
            if (!toDelete.length) return false;
            const prevSnapshot = JSON.stringify(items);
            const drop = new Set(toDelete.map(it => it.id));
            items = items.filter(it => !drop.has(it.id));
            selectedItemIds.clear();
            primaryItemId = null;
            renderAll();
            commitHistory(prevSnapshot);
            return true;
        },
        onEscape() {
            selectItem(null);
        },
    };
}
