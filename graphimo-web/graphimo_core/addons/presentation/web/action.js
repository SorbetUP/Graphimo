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

export async function mount({worldEl, canvasEl, button, el, toast, request, renderMime, getZoom, camera}) {
    ensureStyles();
    const call = data => request('addon-action/presentation', data);
    const layer = el('div', 'pres-world-layer');
    worldEl.prepend(layer);

    let items = [];
    let revision = null;
    let saving = Promise.resolve();

    const presentBtn = button('▶ Present', () => startPresentation());
    presentBtn.id = 'pres-start-btn';
    presentBtn.className = 'pres-canvas-present-btn';
    presentBtn.hidden = true;
    canvasEl?.append(presentBtn);

    function syncToolbar() {
        presentBtn.hidden = !items.some(item => item.kind === 'frame');
    }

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

    function attachDrag(handle, item, box) {
        handle.onpointerdown = event => {
            if (event.target.closest('input,button,textarea')) return;
            event.stopPropagation();
            event.preventDefault();
            const startX = item.x;
            const startY = item.y;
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
                if (item.x !== startX || item.y !== startY) save();
            };
        };
    }

    function attachResize(handle, item, box, minW, minH) {
        handle.onpointerdown = event => {
            event.stopPropagation();
            event.preventDefault();
            const startW = item.width;
            const startH = item.height;
            const originX = event.clientX;
            const originY = event.clientY;
            const z = getZoom() || 1;
            handle.setPointerCapture(event.pointerId);
            handle.onpointermove = e => {
                item.width = Math.max(minW, Math.round(startW + (e.clientX - originX) / z));
                item.height = Math.max(minH, Math.round(startH + (e.clientY - originY) / z));
                box.style.width = item.width + 'px';
                box.style.height = item.height + 'px';
            };
            handle.onlostpointercapture = () => {
                handle.onpointermove = null;
                if (item.width !== startW || item.height !== startH) save();
            };
        };
    }

    function removeItem(id) {
        items = items.filter(it => it.id !== id);
        renderAll();
        save();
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
            item.order = val;
            orderInput.value = String(val);
            save();
        };

        const titleInput = el('input', 'pres-frame-title');
        titleInput.type = 'text';
        titleInput.value = item.title || 'Slide';
        titleInput.placeholder = 'Slide title';
        titleInput.setAttribute('aria-label', 'Slide title');
        titleInput.onchange = () => {
            item.title = titleInput.value.trim() || 'Slide';
            titleInput.value = item.title;
            save();
        };

        const playBtn = button('▶', () => startPresentation(item.id));
        playBtn.title = 'Present from this slide';
        playBtn.setAttribute('aria-label', 'Present from ' + item.title);

        const delBtn = button('×', () => removeItem(item.id));
        delBtn.title = 'Remove frame';
        delBtn.setAttribute('aria-label', 'Remove frame');

        head.append(orderInput, titleInput, playBtn, delBtn);
        attachDrag(head, item, box);

        const resize = el('div', 'pres-resize-handle');
        attachResize(resize, item, box, 240, 160);
        box.append(head, resize);
        return box;
    }

    function renderTextBlock(item) {
        const box = el('section', 'pres-canvas-item pres-canvas-text');
        box.dataset.presId = item.id;
        box.style.left = item.x + 'px';
        box.style.top = item.y + 'px';
        box.style.width = item.width + 'px';
        box.style.height = item.height + 'px';

        const head = el('div', 'pres-item-head');
        head.append(el('span', '', 'Text'), button('×', () => removeItem(item.id)));
        attachDrag(head, item, box);

        const body = el('div', 'pres-text-body');
        const rendered = el('div', 'pres-text-render');
        const editor = el('textarea', 'pres-text-editor');
        editor.placeholder = 'Write text or Markdown…';
        editor.setAttribute('aria-label', 'Text block content');
        editor.hidden = true;

        async function refreshView() {
            const text = item.text || '';
            if (!text.trim()) {
                rendered.classList.add('is-placeholder');
                rendered.textContent = 'Click to write text…';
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

        body.onpointerdown = e => e.stopPropagation();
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
            item.text = editor.value;
            editor.hidden = true;
            rendered.hidden = false;
            refreshView();
            if (changed) save();
        };

        body.append(rendered, editor);
        refreshView();

        const resize = el('div', 'pres-resize-handle');
        attachResize(resize, item, box, 180, 100);
        box.append(head, body, resize);
        return box;
    }

    function renderImageBlock(item) {
        const box = el('section', 'pres-canvas-item pres-canvas-image');
        box.dataset.presId = item.id;
        box.style.left = item.x + 'px';
        box.style.top = item.y + 'px';
        box.style.width = item.width + 'px';
        box.style.height = item.height + 'px';

        const head = el('div', 'pres-item-head');
        const actions = el('div');
        actions.style.display = 'flex';
        actions.style.gap = '2px';
        const pickBtn = button('↺', () => fileInput.click());
        pickBtn.title = 'Replace image';
        const delBtn = button('×', () => removeItem(item.id));
        delBtn.title = 'Remove image block';
        actions.append(pickBtn, delBtn);
        head.append(el('span', '', 'Image'), actions);
        attachDrag(head, item, box);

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
                item.image = reader.result;
                renderImageContent();
                save();
            };
            reader.readAsDataURL(file);
        }

        function renderImageContent() {
            body.replaceChildren(fileInput);
            if (/^data:image\/[a-z0-9+.-]+;base64,/i.test(item.image || '')) {
                const img = el('img');
                img.src = item.image;
                body.append(img);
            } else {
                const drop = el('div', 'pres-image-drop', 'Drop image here or click to choose');
                drop.onclick = e => { e.stopPropagation(); fileInput.click(); };
                body.append(drop);
            }
        }

        fileInput.onchange = () => { if (fileInput.files[0]) loadFile(fileInput.files[0]); };
        body.onpointerdown = e => e.stopPropagation();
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
        attachResize(resize, item, box, 160, 120);
        box.append(head, body, resize);
        return box;
    }

    function renderAll() {
        layer.replaceChildren();
        for (const item of items) {
            if (item.kind === 'frame') layer.append(renderFrame(item));
            else if (item.kind === 'text') layer.append(renderTextBlock(item));
            else if (item.kind === 'image') layer.append(renderImageBlock(item));
        }
        syncToolbar();
    }

    function startPresentation(startFrameId = null) {
        const frames = items
            .map((item, idx) => ({item, idx}))
            .filter(entry => entry.item.kind === 'frame')
            .sort((a, b) => (Number(a.item.order) || 1) - (Number(b.item.order) || 1) || a.idx - b.idx)
            .map(entry => entry.item);
        if (!frames.length) return toast('Add a Presentation Frame from the block library first', true);

        let idx = startFrameId ? Math.max(0, frames.findIndex(f => f.id === startFrameId)) : 0;
        const savedCam = camera.get();
        let animId = 0;

        document.body.classList.add('pres-presenting');
        const laser = createLaserController(document.body);
        const pill = el('div', 'pres-present-pill');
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
        pill.append(prevBtn, counter, nextBtn, el('span', 'pres-pill-sep'), laserBtn, exitBtn);
        document.body.append(pill);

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
            pill.remove();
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
                created = {id: makeId(), kind: 'text', x, y, width: 320, height: 180, text: ''};
            } else {
                created = {id: makeId(), kind: 'image', x, y, width: 340, height: 240, image: ''};
            }
            items.push(created);
            renderAll();
            await save();
            return created;
        },
    };
}
