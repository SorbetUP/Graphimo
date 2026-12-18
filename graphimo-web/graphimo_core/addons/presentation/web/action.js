function ensureStyles() {
    const id = 'graphimo-presentation-css';
    if (document.getElementById(id)) return;
    const link = document.createElement('link');
    link.id = id;
    link.rel = 'stylesheet';
    link.href = '/addons/presentation/presentation.css';
    document.head.append(link);
}

function escapeHtml(value) {
    return String(value ?? '')
        .replaceAll('&', '&amp;')
        .replaceAll('<', '&lt;')
        .replaceAll('>', '&gt;')
        .replaceAll('"', '&quot;');
}

function createLaserController(host) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'ex-laser-overlay');
    const trail = document.createElementNS(ns, 'path');
    trail.setAttribute('class', 'ex-laser-trail');
    const dot = document.createElementNS(ns, 'circle');
    dot.setAttribute('class', 'ex-laser-dot');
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
            const newest = points[points.length - 1];
            const age = (now - newest.t) / 420;
            trail.setAttribute('stroke-width', String(Math.max(1.5, 4.5 * (1 - age))));
            trail.setAttribute('opacity', String(Math.max(0, 0.85 * (1 - age))));
        } else {
            trail.setAttribute('d', '');
        }
        if (active || points.length) {
            rafId = requestAnimationFrame(draw);
        } else {
            rafId = 0;
        }
    }

    function onMove(e) {
        if (!active) return;
        dot.style.display = '';
        dot.setAttribute('cx', String(e.clientX));
        dot.setAttribute('cy', String(e.clientY));
        points.push({x: e.clientX, y: e.clientY, t: performance.now()});
        if (!rafId) rafId = requestAnimationFrame(draw);
    }

    function onLeave() {
        dot.style.display = 'none';
    }

    return {
        isActive: () => active,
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
        destroy() {
            this.toggle(false);
        },
    };
}

function buildExportHtml(slides) {
    const sections = slides.map((slide, idx) => `
    <section class="slide${idx === 0 ? ' is-active' : ''}" data-index="${idx}">
        <header class="slide-head">
            <span class="slide-num">${idx + 1} / ${slides.length}</span>
            <h1>${escapeHtml(slide.name)}</h1>
        </header>
        ${slide.captionHtml ? `<div class="slide-caption">${slide.captionHtml}</div>` : ''}
        ${slide.image ? `<div class="slide-image"><img src="${escapeHtml(slide.image)}" alt=""></div>` : ''}
        <div class="slide-grid" data-layout="${escapeHtml(slide.layout || 'auto')}">
            ${slide.cardsHtml.map(html => `<article class="slide-card">${html}</article>`).join('')}
        </div>
    </section>`).join('\n');

    return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Presentation</title>
<style>
:root { color-scheme: light dark; --bg: #f8f9fa; --panel: #ffffff; --ink: #1b1b1f; --muted: #6e6e7a; --line: #e4e5ea; --accent: #6965db; }
@media (prefers-color-scheme: dark) {
    :root { --bg: #121215; --panel: #1c1c21; --ink: #f0f0f5; --muted: #9898a6; --line: #2d2d36; --accent: #a8a5ff; }
}
* { box-sizing: border-box; }
body { margin: 0; font: 15px/1.6 system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--ink); }
.deck { min-height: 100dvh; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 24px 20px 76px; }
.slide { display: none; width: min(1160px, 100%); background: var(--panel); border: 1.5px solid var(--line); border-radius: 14px; padding: clamp(20px, 3vw, 40px); box-shadow: 0 12px 32px #0001; }
.slide.is-active { display: flex; flex-direction: column; gap: 18px; }
.slide-head { display: flex; align-items: baseline; gap: 12px; border-bottom: 1px solid var(--line); padding-bottom: 12px; }
.slide-head h1 { margin: 0; font-size: clamp(20px, 2.4vw, 28px); }
.slide-num { font: 600 12px/1 ui-monospace, monospace; color: var(--accent); }
.slide-image { text-align: center; }
.slide-image img { max-width: 100%; max-height: 48vh; border-radius: 8px; }
.slide-grid { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(min(360px, 100%), 1fr)); }
.slide-grid[data-layout="two-col"] { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.slide-grid[data-layout="single"] { grid-template-columns: minmax(0, 1fr); }
.slide-card { border: 1px solid var(--line); border-radius: 10px; padding: 12px; background: var(--bg); overflow: auto; }
.slide-card img, .slide-card svg { max-width: 100%; height: auto; }
.nav { position: fixed; bottom: 18px; left: 50%; transform: translateX(-50%); display: flex; gap: 6px; background: var(--panel); border: 1px solid var(--line); padding: 5px 8px; border-radius: 12px; box-shadow: 0 8px 24px #0002; }
.nav button { font: inherit; padding: 6px 12px; border-radius: 8px; border: 0; background: transparent; color: var(--ink); cursor: pointer; }
.nav button:hover { background: rgba(105, 101, 219, 0.12); }
@media print {
    body { background: #fff; color: #111; }
    .nav { display: none; }
    .deck { display: block; padding: 0; }
    .slide { display: flex !important; break-after: page; box-shadow: none; border: 0; margin: 0 auto 24px; }
}
</style>
</head>
<body>
<main class="deck">${sections}</main>
<div class="nav">
    <button type="button" id="prev">‹</button>
    <span id="counter" style="align-self:center;font-size:13px;color:var(--muted);padding:0 6px">1 / ${slides.length}</span>
    <button type="button" id="next">›</button>
</div>
<script>
const slides = [...document.querySelectorAll('.slide')];
let i = 0;
function go(n) {
    if (!slides[n]) return;
    slides[i].classList.remove('is-active');
    i = n;
    slides[i].classList.add('is-active');
    document.getElementById('counter').textContent = (i + 1) + ' / ' + slides.length;
}
document.getElementById('prev').onclick = () => go(i - 1);
document.getElementById('next').onclick = () => go(i + 1);
window.addEventListener('keydown', e => {
    if (e.key === 'ArrowRight' || e.key === 'PageDown' || e.key === ' ') { e.preventDefault(); go(i + 1); }
    if (e.key === 'ArrowLeft' || e.key === 'PageUp') { e.preventDefault(); go(i - 1); }
});
</script>
</body>
</html>`;
}

function startCanvasTour({pages, startIndex, camera, worldEl, canvasEl, button, el, onExit}) {
    if (!camera || !worldEl || !canvasEl) return false;
    const savedCam = camera.get();
    let idx = Math.max(0, Math.min(startIndex, pages.length - 1));
    let animId = 0;

    document.body.classList.add('ex-canvas-presenting');
    const frame = el('div', 'ex-canvas-frame');
    const tag = el('div', 'ex-canvas-frame-tag');
    frame.append(tag);
    worldEl.append(frame);

    const laser = createLaserController(document.body);
    const pill = el('div', 'ex-pill');
    const prevBtn = button('‹', () => go(idx - 1));
    const counter = el('span', '', '');
    counter.style.cssText = 'padding:0 8px;font-size:13px;font-weight:600';
    const nextBtn = button('›', () => go(idx + 1));
    const laserBtn = button('● Laser', () => {
        const on = laser.toggle();
        laserBtn.classList.toggle('is-active', on);
    });
    laserBtn.classList.add('ex-pill-laser');
    const exitBtn = button('Exit', stop);
    pill.append(prevBtn, counter, nextBtn, el('span', 'ex-pill-sep'), laserBtn, exitBtn);
    document.body.append(pill);

    function animateTo(targetPan, targetZoom) {
        if (animId) cancelAnimationFrame(animId);
        const start = camera.get();
        const t0 = performance.now();
        const duration = 360;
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
        if (!pages[nextIdx]) return;
        idx = nextIdx;
        const page = pages[idx];
        prevBtn.disabled = idx === 0;
        nextBtn.disabled = idx === pages.length - 1;
        counter.textContent = `${idx + 1} / ${pages.length} · ${page.name}`;
        tag.textContent = `${idx + 1}. ${page.name}`;

        const activeSet = new Set(page.ids || []);
        for (const nodeEl of worldEl.querySelectorAll('.node')) {
            const nid = nodeEl.id.replace(/^node-/, '');
            nodeEl.classList.toggle('ex-dimmed', activeSet.size > 0 && !activeSet.has(nid));
        }

        const box = camera.bounds(page.ids);
        if (box) {
            const pad = 44;
            frame.style.display = '';
            frame.style.left = (box.x - pad) + 'px';
            frame.style.top = (box.y - pad) + 'px';
            frame.style.width = (box.width + pad * 2) + 'px';
            frame.style.height = (box.height + pad * 2) + 'px';

            const rect = canvasEl.getBoundingClientRect();
            const vw = rect.width || window.innerWidth;
            const vh = rect.height || window.innerHeight;
            const fw = box.width + pad * 2;
            const fh = box.height + pad * 2;
            const targetZoom = Math.max(0.25, Math.min(1.6, Math.min((vw - 120) / fw, (vh - 140) / fh)));
            const cx = box.x + box.width / 2;
            const cy = box.y + box.height / 2;
            animateTo({x: vw / 2 - cx * targetZoom, y: vh / 2 - cy * targetZoom}, targetZoom);
        } else {
            frame.style.display = 'none';
        }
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
            const on = laser.toggle();
            laserBtn.classList.toggle('is-active', on);
        } else if (e.key === 'Escape') {
            e.preventDefault();
            stop();
        }
    }

    function stop() {
        if (animId) cancelAnimationFrame(animId);
        window.removeEventListener('keydown', onKey, true);
        laser.destroy();
        frame.remove();
        pill.remove();
        document.body.classList.remove('ex-canvas-presenting');
        for (const nodeEl of worldEl.querySelectorAll('.node.ex-dimmed')) {
            nodeEl.classList.remove('ex-dimmed');
        }
        camera.set(savedCam.pan, savedCam.zoom);
        if (onExit) onExit(idx);
    }

    window.addEventListener('keydown', onKey, true);
    go(idx);
    return true;
}

export async function open({views, button, el, nodes, outputGrid, renderOutputs, renderMime, request, key, dialog, title, body, toast, ask, camera, worldEl, canvasEl}) {
    ensureStyles();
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
    if (!pages.length) pages.push({name: 'Canvas', ids: [...byId.keys()]});

    let index = 0;
    let railCollapsed = false;
    let presenting = false;
    let cleanSnapshot = JSON.stringify(pages);

    dialog.classList.add('pres-dialog');
    const laser = createLaserController(dialog);

    const toolbar = el('div', 'panel-actions pres-toolbar');
    const previous = button('←', () => show(index - 1));
    const next = button('→', () => show(index + 1));
    previous.setAttribute('aria-label', 'Previous view');
    next.setAttribute('aria-label', 'Next view');

    const toggleRail = button('Slides', () => {
        railCollapsed = !railCollapsed;
        shell.classList.toggle('rail-collapsed', railCollapsed);
        toggleRail.setAttribute('aria-pressed', String(!railCollapsed));
    });
    toggleRail.setAttribute('aria-pressed', 'true');

    const save = button('Save to project', async () => {
        save.disabled = true;
        try {
            const result = await call({pages, expected: saved.revision});
            saved.revision = result.revision;
            cleanSnapshot = JSON.stringify(pages);
            updateDirty();
            toast('Presentation saved');
        } catch (error) { toast(error.message, true); }
        finally { save.disabled = false; }
    });
    save.classList.add('pres-save');

    function updateDirty() {
        const dirty = JSON.stringify(pages) !== cleanSnapshot;
        save.classList.toggle('is-dirty', dirty);
        save.textContent = dirty ? 'Save to project *' : 'Save to project';
    }

    const exportBtn = button('Export HTML', async () => {
        exportBtn.disabled = true;
        try {
            const exported = [];
            for (const page of pages) {
                let captionHtml = '';
                const text = page.caption ?? '';
                if (text.trim()) {
                    const out = await call({preview: text});
                    const tmp = el('div');
                    for (const item of out) tmp.append(renderMime(item));
                    captionHtml = tmp.innerHTML;
                }
                const cardsHtml = [];
                for (const id of page.ids) {
                    const node = byId.get(id);
                    if (!node) continue;
                    const box = el('div');
                    const version = page.versions?.[id];
                    if (!version) {
                        const rendered = outputGrid([id]).firstElementChild;
                        if (rendered) box.append(rendered);
                    } else {
                        const data = await request('snapshot', {id, version});
                        renderOutputs(box, {...node, history: [], runtime: {...data, status: 'stale', historical: true}}, true);
                    }
                    cardsHtml.push(`<strong>${escapeHtml(node.function)}</strong>${box.innerHTML}`);
                }
                exported.push({name: page.name, layout: page.layout || 'auto', captionHtml, image: page.image || '', cardsHtml});
            }
            const blob = new Blob([buildExportHtml(exported)], {type: 'text/html;charset=utf-8'});
            const url = URL.createObjectURL(blob);
            const a = el('a');
            a.href = url;
            a.download = 'presentation.html';
            a.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
            toast('Exported presentation.html');
        } catch (error) { toast(error.message, true); }
        finally { exportBtn.disabled = false; }
    });

    const canvasTourBtn = button('Canvas tour', () => {
        if (!camera) return toast('Canvas camera unavailable', true);
        dialog.close();
        startCanvasTour({
            pages, startIndex: index, camera, worldEl, canvasEl, button, el,
            onExit: () => {},
        });
    });

    // Modal dialogs cannot themselves be fullscreen targets.
    const fullscreen = button('Full screen', async () => {
        if (presenting) return exit();
        try {
            await document.documentElement.requestFullscreen();
            presenting = true;
            dialog.classList.add('is-presenting');
            fullscreen.textContent = 'Exit full screen';
            show(index);
        } catch (error) { toast(error.message, true); }
    });
    function exit() {
        if (!presenting) return;
        presenting = false;
        if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
        dialog.classList.remove('is-presenting');
        fullscreen.textContent = 'Full screen';
        if (dialog.open) show(index);
    }
    function changed() { if (!document.fullscreenElement) exit(); }
    document.addEventListener('fullscreenchange', changed);

    toolbar.append(toggleRail, previous, next, save, exportBtn, canvasTourBtn, fullscreen);
    title.after(toolbar);

    const progress = el('div', 'pres-progress');
    const progressBar = el('div', 'pres-progress-bar');
    progress.append(progressBar);

    const shell = el('div', 'pres-shell');
    const rail = el('aside', 'pres-rail');
    const railHead = el('div', 'pres-rail-head');
    railHead.append(el('span', '', 'Frames'), button('+ New', async () => {
        const name = await ask({title: 'New view', value: ''});
        if (name) {
            pages.push({name, ids: []});
            updateDirty();
            show(pages.length - 1);
        }
    }));
    const railList = el('div', 'pres-rail-list');
    rail.append(railHead, railList);
    const stage = el('div', 'pres-stage');
    shell.append(rail, stage);
    body.replaceChildren(progress, shell);

    const caption = el('textarea', 'pres-caption-input');
    caption.placeholder = 'Markdown · formulas on separate lines between $$ and $$';
    caption.setAttribute('aria-label', 'View caption');
    caption.oninput = () => {
        pages[index].caption = caption.value;
        updateDirty();
    };

    function moveSlide(from, to) {
        if (to < 0 || to >= pages.length || from === to) return;
        const [item] = pages.splice(from, 1);
        pages.splice(to, 0, item);
        if (index === from) index = to;
        else if (from < index && to >= index) index--;
        else if (from > index && to <= index) index++;
        updateDirty();
        show(index);
    }

    function duplicateSlide(i) {
        const copy = JSON.parse(JSON.stringify(pages[i]));
        copy.name = copy.name + ' (copy)';
        pages.splice(i + 1, 0, copy);
        updateDirty();
        show(i + 1);
    }

    function deleteSlide(i) {
        if (pages.length <= 1) return toast('Keep at least one view', true);
        pages.splice(i, 1);
        updateDirty();
        show(Math.min(i, pages.length - 1));
    }

    function renderRail() {
        railList.replaceChildren();
        pages.forEach((p, idx) => {
            const thumb = el('div', 'pres-thumb' + (idx === index ? ' is-active' : ''));
            thumb.tabIndex = 0;
            thumb.onclick = e => {
                if (e.target.closest('button')) return;
                show(idx);
            };
            thumb.onkeydown = e => {
                if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); show(idx); }
            };
            const top = el('div', 'pres-thumb-top');
            top.append(el('span', 'pres-thumb-title', `${idx + 1}. ${p.name}`));
            const meta = el('div', 'pres-thumb-meta');
            const count = (p.ids || []).length;
            meta.append(el('span', '', `${count} ${count === 1 ? 'block' : 'blocks'}`));
            const actions = el('div', 'pres-thumb-actions');
            const up = button('↑', () => moveSlide(idx, idx - 1), idx === 0);
            up.title = 'Move slide up';
            const down = button('↓', () => moveSlide(idx, idx + 1), idx === pages.length - 1);
            down.title = 'Move slide down';
            const dup = button('⧉', () => duplicateSlide(idx));
            dup.title = 'Duplicate slide';
            const del = button('×', () => deleteSlide(idx), pages.length <= 1);
            del.title = 'Delete slide';
            actions.append(up, down, dup, del);
            meta.append(actions);
            thumb.append(top, meta);
            railList.append(thumb);
        });
    }

    function buildBottomPill(i) {
        const pill = el('div', 'ex-pill');
        const pPrev = button('‹', () => show(i - 1), i === 0);
        pPrev.title = 'Previous slide';
        const pCount = el('span', '', `${i + 1} / ${pages.length}`);
        pCount.style.cssText = 'padding:0 8px;font-size:12px;font-weight:600;color:var(--ex-muted)';
        const pNext = button('›', () => show(i + 1), i === pages.length - 1);
        pNext.title = 'Next slide';
        const pLaser = button('● Laser', () => {
            const on = laser.toggle();
            pLaser.classList.toggle('is-active', on);
        });
        pLaser.classList.add('ex-pill-laser');
        pLaser.classList.toggle('is-active', laser.isActive());
        pLaser.title = 'Laser pointer (L)';
        pill.append(pPrev, pCount, pNext, el('span', 'ex-pill-sep'), pLaser);
        return pill;
    }

    function show(i) {
        if (!pages[i]) return;
        index = i;
        const page = pages[index];
        const navigating = toolbar.contains(document.activeElement);
        previous.disabled = !i;
        next.disabled = i === pages.length - 1;
        if (navigating) (next.disabled ? previous : next).focus();
        title.textContent = (i + 1) + ' / ' + pages.length + ' · ' + page.name;
        progressBar.style.width = (((i + 1) / pages.length) * 100) + '%';

        const storedCaption = page.caption ?? localStorage.getItem(key + JSON.stringify(page.name)) ?? '';
        if (page.caption === undefined) page.caption = storedCaption;
        caption.value = page.caption;
        renderRail();

        const tools = el('div', 'pres-tools');
        const image = el('input');
        image.type = 'file';
        image.accept = 'image/png,image/jpeg,image/webp';
        image.hidden = true;
        image.onchange = () => {
            const file = image.files[0];
            if (!file || file.size > 2000000) return toast('Choose an image under 2 MB', true);
            const reader = new FileReader();
            reader.onload = () => { page.image = reader.result; updateDirty(); show(i); };
            reader.readAsDataURL(file);
        };

        const layoutSelect = el('select');
        layoutSelect.setAttribute('aria-label', 'Slide layout');
        for (const [val, label] of [['auto', 'Layout: Auto'], ['two-col', 'Layout: 2 columns'], ['single', 'Layout: Single'], ['freeform', 'Layout: Freeform']]) {
            layoutSelect.add(new Option(label, val));
        }
        layoutSelect.value = page.layout || 'auto';
        layoutSelect.onchange = () => {
            page.layout = layoutSelect.value;
            grid.dataset.layout = page.layout;
            updateDirty();
        };

        const preview = el('div', 'pres-preview');
        caption.hidden = false;
        const toggle = button('Preview Markdown', async () => {
            if (caption.hidden) {
                preview.replaceChildren();
                caption.hidden = false;
                toggle.textContent = 'Preview Markdown';
                return;
            }
            try {
                const output = await call({preview: caption.value});
                preview.replaceChildren(...output.map(item => renderMime(item)));
                caption.hidden = true;
                toggle.textContent = 'Edit caption';
            } catch (error) { toast(error.message, true); }
        });

        const add = el('select');
        add.setAttribute('aria-label', 'Add block to view');
        add.add(new Option('Add block…', ''));
        for (const n of nodes) if (!page.ids.includes(n.id)) add.add(new Option(n.function, n.id));
        add.onchange = () => {
            if (add.value) {
                page.ids.push(add.value);
                updateDirty();
                show(i);
            }
        };

        tools.append(
            button('Title', async () => {
                const name = await ask({title: 'View title', value: page.name});
                if (name) { page.name = name; updateDirty(); show(i); }
            }),
            layoutSelect,
            add,
            el('span', 'pres-sep'),
            toggle,
            button('Image', () => image.click()),
            image,
            el('span', 'pres-sep'),
            button('Import saved views', () => { addViews(); updateDirty(); show(i); }),
            button('New view', async () => {
                const name = await ask({title: 'New view', value: ''});
                if (name) { pages.push({name, ids: []}); updateDirty(); show(pages.length - 1); }
            }),
            button('Reset layout', () => {
                page.offsets = {};
                page.sizes = {};
                updateDirty();
                show(i);
            })
        );

        const frameWrap = el('div', 'pres-frame-wrap');
        const frameLabel = button(`Frame ${i + 1} · ${page.name}`, async () => {
            const name = await ask({title: 'View title', value: page.name});
            if (name) { page.name = name; updateDirty(); show(i); }
        });
        frameLabel.className = 'pres-frame-label';

        const slide = el('article', 'pres-slide');
        const grid = outputGrid([]);
        grid.className = 'pres-grid';
        grid.dataset.layout = page.layout || 'auto';
        slide.append(caption, preview);

        if (/^data:image\/(png|jpeg|webp);base64,/.test(page.image)) {
            const imgWrap = el('div', 'pres-image-wrap');
            const img = el('img');
            img.src = page.image;
            const rmImg = button('Remove image', () => { delete page.image; updateDirty(); show(i); });
            rmImg.classList.add('pres-image-remove');
            imgWrap.append(img, rmImg);
            slide.append(imgWrap);
        }

        page.versions ||= {};
        page.sizes ||= {};
        page.offsets ||= {};

        for (const id of page.ids) {
            const node = byId.get(id);
            if (!node) { grid.append(el('small', '', id + ' unavailable')); continue; }
            const card = el('section', 'selected-output pres-card');
            const head = el('div', 'pres-card-head');

            const select = el('select');
            select.setAttribute('aria-label', node.function + ' result');
            select.add(new Option(node.function + ' · current', ''));
            for (const row of node.history || []) select.add(new Option('Run ' + (row.run_id || row.id), row.id));
            const version = page.versions[id];
            if (version && ![...select.options].some(o => o.value === version)) select.add(new Option(version, version));
            select.value = version || '';
            select.onchange = () => { page.versions[id] = select.value; updateDirty(); show(i); };

            const moveLeft = button('←', () => {
                const j = page.ids.indexOf(id);
                page.ids.splice(j, 1);
                page.ids.splice(j - 1, 0, id);
                updateDirty();
                show(i);
            }, id === page.ids[0]);
            moveLeft.setAttribute('aria-label', 'Move ' + node.function + ' earlier');

            const moveRight = button('→', () => {
                const j = page.ids.indexOf(id);
                page.ids.splice(j, 1);
                page.ids.splice(j + 1, 0, id);
                updateDirty();
                show(i);
            }, id === page.ids[page.ids.length - 1]);
            moveRight.setAttribute('aria-label', 'Move ' + node.function + ' later');

            const handle = button('⠿', () => {});
            handle.classList.add('pres-drag-handle');
            handle.title = 'Drag to move · arrow keys to nudge';
            handle.setAttribute('aria-label', 'Move ' + node.function);
            function position(x, y) {
                const offset = page.offsets[id] = [Math.max(-card.offsetLeft, x), Math.max(-card.offsetTop, y)];
                card.style.transform = 'translate(' + offset[0] + 'px,' + offset[1] + 'px)';
                updateDirty();
            }
            handle.onpointerdown = event => {
                const [x, y] = page.offsets[id] || [0, 0];
                handle.setPointerCapture(event.pointerId);
                handle.onpointermove = e => position(x + e.clientX - event.clientX, y + e.clientY - event.clientY);
                handle.onlostpointercapture = () => { handle.onpointermove = null; };
            };
            handle.onkeydown = event => {
                const step = {ArrowLeft: [-8, 0], ArrowRight: [8, 0], ArrowUp: [0, -8], ArrowDown: [0, 8]}[event.key];
                if (!step) return;
                event.preventDefault();
                event.stopPropagation();
                const [x, y] = page.offsets[id] || [0, 0];
                position(x + step[0], y + step[1]);
            };

            const remove = button('×', () => {
                page.ids = page.ids.filter(item => item !== id);
                updateDirty();
                show(i);
            });
            remove.setAttribute('aria-label', 'Remove ' + node.function + ' from view');

            head.append(handle, select, moveLeft, moveRight, remove);
            card.append(head);

            const size = page.sizes[id];
            if (size && page.layout === 'freeform') {
                card.style.width = size[0] + 'px';
                card.style.height = size[1] + 'px';
            }
            card.onpointerup = () => {
                if (page.layout === 'freeform') {
                    page.sizes[id] = [card.offsetWidth, card.offsetHeight];
                    updateDirty();
                }
            };
            if (page.offsets[id]) {
                card.style.transform = 'translate(' + Number(page.offsets[id][0]) + 'px,' + Number(page.offsets[id][1]) + 'px)';
            }

            const cardBody = el('div', 'pres-card-body');
            if (!version) {
                const rendered = outputGrid([id]).firstElementChild;
                if (rendered) cardBody.append(rendered);
            } else {
                const result = el('div', 'node-result', 'Loading…');
                cardBody.append(result);
                request('snapshot', {id, version}).then(data => {
                    result.replaceChildren();
                    renderOutputs(result, {...node, history: [], runtime: {...data, status: 'stale', historical: true}}, true);
                    for (const port of data.ports || []) if (port.text != null) result.append(el('pre', '', port.text));
                }).catch(error => { result.textContent = error.message; });
            }
            card.append(cardBody);
            grid.append(card);
        }

        slide.append(grid);
        frameWrap.append(frameLabel, slide);

        const notes = el('details', 'pres-notes');
        if (page.notes) notes.open = true;
        const summary = el('summary', '', 'Speaker notes');
        const notesArea = el('textarea');
        notesArea.placeholder = 'Private presenter notes (hidden in Full screen and HTML export)…';
        notesArea.value = page.notes || '';
        notesArea.oninput = () => {
            page.notes = notesArea.value;
            updateDirty();
        };
        notes.append(summary, notesArea);

        stage.replaceChildren(tools, frameWrap, notes, buildBottomPill(i));
        if (presenting) {
            toggle.click();
            caption.hidden = true;
        }
        stage.scrollTop = 0;
        updateDirty();
    }

    function navigate(event) {
        if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') {
            event.preventDefault();
            save.click();
            return;
        }
        if (event.target.closest('input,textarea,select,[contenteditable],.node-result')) return;
        if (event.key.toLowerCase() === 'l') {
            event.preventDefault();
            const on = laser.toggle();
            dialog.querySelector('.ex-pill-laser')?.classList.toggle('is-active', on);
        } else if (event.key === 'ArrowRight' || event.key === 'PageDown' || (presenting && event.key === ' ')) {
            event.preventDefault();
            show(index + 1);
        } else if (event.key === 'ArrowLeft' || event.key === 'PageUp') {
            event.preventDefault();
            show(index - 1);
        } else if (event.key === 'Home') {
            event.preventDefault();
            show(0);
        } else if (event.key === 'End') {
            event.preventDefault();
            show(pages.length - 1);
        }
    }

    dialog.addEventListener('keydown', navigate);
    dialog.addEventListener('close', () => {
        document.removeEventListener('fullscreenchange', changed);
        laser.destroy();
        exit();
        dialog.classList.remove('pres-dialog', 'is-presenting');
        toolbar.remove();
        dialog.removeEventListener('keydown', navigate);
    }, {once: true});

    show(0);
    dialog.showModal();
}
