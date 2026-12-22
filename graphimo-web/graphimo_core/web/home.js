const SVG_NS = 'http://www.w3.org/2000/svg';

function svgEl(tag, attrs = {}) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) {
        if (v !== undefined && v !== null) node.setAttribute(k, String(v));
    }
    return node;
}

function projectOf(name) {
    const idx = name.indexOf('/');
    return idx === -1 ? 'Root' : name.slice(0, idx);
}

function canvasLabel(name, project) {
    if (project === 'Root' || !name.startsWith(project + '/')) return name;
    return name.slice(project.length + 1);
}

function renderGraphSvg(preview, className = 'home-tile-svg') {
    const svg = svgEl('svg', { class: className, viewBox: '0 0 280 160', preserveAspectRatio: 'xMidYMid meet' });
    const nodes = preview?.nodes || [];
    const edges = preview?.edges || [];
    if (!nodes.length) {
        const txt = svgEl('text', { x: 140, y: 84, 'text-anchor': 'middle', class: 'home-svg-empty' });
        txt.textContent = preview?.error ? 'Preview unavailable' : 'Empty canvas';
        svg.append(txt);
        return svg;
    }

    const pos = new Map();
    const w = 132, h = 44;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    nodes.forEach((n, i) => {
        const raw = Array.isArray(n.position) && n.position.length >= 2
            ? n.position
            : [(i % 3) * 180, Math.floor(i / 3) * 90];
        const x = Number(raw[0]) || 0;
        const y = Number(raw[1]) || 0;
        pos.set(n.id, { x, y, name: n.name || n.id });
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (x + w > maxX) maxX = x + w;
        if (y + h > maxY) maxY = y + h;
    });

    const pad = 28;
    const spanX = Math.max(120, maxX - minX);
    const spanY = Math.max(80, maxY - minY);
    svg.setAttribute('viewBox', `${minX - pad} ${minY - pad} ${spanX + pad * 2} ${spanY + pad * 2}`);

    for (const e of edges) {
        const a = pos.get(e.source);
        const b = pos.get(e.target);
        if (!a || !b) continue;
        const x1 = a.x + w;
        const y1 = a.y + h / 2;
        const x2 = b.x;
        const y2 = b.y + h / 2;
        const dx = Math.max(32, Math.abs(x2 - x1) * 0.45);
        const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
        svg.append(svgEl('path', { d, class: 'home-svg-edge' }));
    }

    for (const [id, p] of pos) {
        const g = svgEl('g', { class: 'home-svg-node', 'data-node': id });
        g.append(svgEl('rect', { x: p.x, y: p.y, width: w, height: h, rx: 8, ry: 8, class: 'home-svg-rect' }));
        g.append(svgEl('rect', { x: p.x, y: p.y, width: w, height: 14, rx: 8, ry: 8, class: 'home-svg-head' }));
        const label = svgEl('text', { x: p.x + 10, y: p.y + 30, class: 'home-svg-label' });
        const name = String(p.name || '');
        label.textContent = name.length > 15 ? name.slice(0, 14) + '…' : name;
        g.append(label);
        svg.append(g);
    }

    return svg;
}

export async function openHome({ request, el, button, ask, toast, onClose }) {
    const existing = document.getElementById('home-overlay');
    if (existing) existing.remove();

    const overlay = el('div', 'home-overlay');
    overlay.id = 'home-overlay';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-label', 'Projects & Canvases');

    const shell = el('div', 'home-shell');
    const head = el('header', 'home-head');
    const titleArea = el('div', 'home-title-area');
    const actions = el('div', 'home-actions');
    const toolbar = el('div', 'home-toolbar');
    const body = el('div', 'home-body');

    const search = document.createElement('input');
    search.type = 'search';
    search.className = 'home-search';
    search.placeholder = 'Search projects or canvases…';
    search.setAttribute('aria-label', 'Search projects or canvases');

    shell.append(head, toolbar, body);
    overlay.append(shell);
    document.body.append(overlay);

    let data = { active: '', names: [], running: [] };
    let selectedProject = null;
    const previews = new Map();
    let closed = false;

    function close() {
        if (closed) return;
        closed = true;
        window.removeEventListener('keydown', onKey);
        overlay.remove();
        onClose?.();
    }

    function onKey(e) {
        if (e.key === 'Escape') {
            e.preventDefault();
            if (selectedProject !== null) {
                selectedProject = null;
                search.value = '';
                render();
            } else {
                close();
            }
        }
    }
    window.addEventListener('keydown', onKey);

    async function fetchPreview(name) {
        if (previews.has(name)) return previews.get(name);
        try {
            const p = await request(`canvases/preview?name=${encodeURIComponent(name)}`);
            previews.set(name, p);
            return p;
        } catch (err) {
            const fallback = { nodes: [], edges: [], error: err?.message || 'Preview error' };
            previews.set(name, fallback);
            return fallback;
        }
    }

    async function refresh() {
        data = await request('canvases');
        render();
    }

    async function openCanvas(name) {
        try {
            const res = await request('canvases', { op: 'open', name });
            if (res?.canvas) {
                location.hash = '#' + res.canvas;
                location.reload();
            }
        } catch (err) {
            toast?.(err.message || 'Could not open canvas', true);
        }
    }

    async function createCanvas(defaultPrefix = '') {
        const promptLabel = defaultPrefix
            ? `New canvas in "${defaultPrefix}" (e.g. ${defaultPrefix}/experiment)`
            : 'New project / canvas path (e.g. my-project/main)';
        const raw = await ask?.({
            title: 'New Canvas',
            message: promptLabel,
            value: defaultPrefix ? `${defaultPrefix}/untitled` : 'new-project/main',
            confirmLabel: 'Create',
        });
        const name = (raw || '').trim();
        if (!name) return;
        try {
            const res = await request('canvases', { op: 'create', name });
            if (res?.canvas) {
                location.hash = '#' + res.canvas;
                location.reload();
            }
        } catch (err) {
            toast?.(err.message || 'Could not create canvas', true);
        }
    }

    async function duplicateCanvas(name) {
        const raw = await ask?.({
            title: 'Duplicate Canvas',
            message: `Copy "${name}" to:`,
            value: `${name}-copy`,
            confirmLabel: 'Duplicate',
        });
        const target = (raw || '').trim();
        if (!target) return;
        try {
            await request('canvases', { op: 'duplicate', name, target });
            toast?.(`Duplicated to ${target}`);
            await refresh();
        } catch (err) {
            toast?.(err.message || 'Could not duplicate canvas', true);
        }
    }

    async function renameCanvas(name) {
        const raw = await ask?.({
            title: 'Rename / Move Canvas',
            message: `Move "${name}" to:`,
            value: name,
            confirmLabel: 'Move',
        });
        const target = (raw || '').trim();
        if (!target || target === name) return;
        try {
            await request('canvases', { op: 'move', name, target });
            toast?.(`Moved to ${target}`);
            await refresh();
        } catch (err) {
            toast?.(err.message || 'Could not rename canvas', true);
        }
    }

    function groupProjects(names) {
        const map = new Map();
        for (const name of names) {
            const proj = projectOf(name);
            if (!map.has(proj)) map.set(proj, []);
            map.get(proj).push(name);
        }
        return [...map.entries()].map(([project, canvases]) => ({ project, canvases }));
    }

    function renderHead() {
        titleArea.textContent = '';
        actions.textContent = '';
        toolbar.textContent = '';

        if (selectedProject === null) {
            const h1 = el('h1', 'home-title', 'Projects');
            const sub = el('span', 'home-subtitle', `${groupProjects(data.names).length} projects · ${data.names.length} canvases`);
            titleArea.append(h1, sub);

            const newProjBtn = button('+ New Project', () => createCanvas(''), false, 'home-primary-btn');
            const backBtn = button('Back to canvas', close, false, 'home-secondary-btn');
            actions.append(newProjBtn, backBtn);
        } else {
            const crumb = el('div', 'home-breadcrumb');
            const allBtn = button('← All Projects', () => {
                selectedProject = null;
                search.value = '';
                render();
            }, false, 'home-back-btn');
            const sep = el('span', 'home-crumb-sep', '/');
            const h1 = el('h1', 'home-title', selectedProject);
            crumb.append(allBtn, sep, h1);
            titleArea.append(crumb);

            const prefix = selectedProject === 'Root' ? '' : selectedProject;
            const newCanvasBtn = button('+ New Canvas', () => createCanvas(prefix), false, 'home-primary-btn');
            const backBtn = button('Back to canvas', close, false, 'home-secondary-btn');
            actions.append(newCanvasBtn, backBtn);
        }

        head.textContent = '';
        head.append(titleArea, actions);
        toolbar.append(search);
    }

    function renderProjectsLevel(q) {
        const projects = groupProjects(data.names).filter(({ project, canvases }) => {
            if (!q) return true;
            return project.toLowerCase().includes(q) || canvases.some(c => c.toLowerCase().includes(q));
        });

        if (!projects.length) {
            body.append(el('div', 'home-empty', q ? 'No matching projects or canvases.' : 'No projects yet. Create one to get started.'));
            return;
        }

        const grid = el('div', 'home-grid');
        for (const { project, canvases } of projects) {
            const card = el('article', 'home-project-card');
            card.tabIndex = 0;
            card.setAttribute('role', 'button');
            card.setAttribute('aria-label', `Open project ${project}`);

            const collage = el('div', 'home-project-collage');
            const sample = canvases.slice(0, 4);
            for (const cName of sample) {
                const slot = el('div', 'home-collage-slot');
                slot.append(el('div', 'home-svg-loading', '…'));
                collage.append(slot);
                fetchPreview(cName).then(preview => {
                    if (closed || selectedProject !== null) return;
                    slot.textContent = '';
                    slot.append(renderGraphSvg(preview, 'home-mini-svg'));
                });
            }

            const info = el('div', 'home-project-info');
            const nameRow = el('div', 'home-project-row');
            nameRow.append(el('strong', 'home-project-name', project));
            if (canvases.some(c => (data.running || []).includes(c))) {
                nameRow.append(el('span', 'home-badge-running', 'Running…'));
            }
            else if (canvases.includes(data.active)) {
                nameRow.append(el('span', 'home-badge-active', 'Active'));
            }
            const meta = el('div', 'home-project-meta', `${canvases.length} ${canvases.length === 1 ? 'canvas' : 'canvases'}`);
            info.append(nameRow, meta);

            card.append(collage, info);
            const enterProject = () => {
                selectedProject = project;
                search.value = '';
                render();
            };
            card.onclick = enterProject;
            card.onkeydown = e => {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    enterProject();
                }
            };
            grid.append(card);
        }
        body.append(grid);
    }

    function renderCanvasesLevel(q) {
        const allInProject = data.names.filter(n => projectOf(n) === selectedProject);
        const filtered = allInProject.filter(n => !q || n.toLowerCase().includes(q));

        if (!filtered.length) {
            body.append(el('div', 'home-empty', q ? 'No matching canvases in this project.' : 'This project has no canvases yet.'));
            return;
        }

        const grid = el('div', 'home-tiles-grid');
        for (const name of filtered) {
            const tile = el('article', 'home-canvas-tile');
            if (name === data.active) tile.classList.add('is-active');

            const previewBox = el('div', 'home-tile-preview');
            previewBox.append(el('div', 'home-svg-loading', 'Rendering preview…'));
            previewBox.onclick = () => openCanvas(name);

            const footer = el('div', 'home-tile-footer');
            const titleWrap = el('div', 'home-tile-title-wrap');
            const titleBtn = document.createElement('button');
            titleBtn.type = 'button';
            titleBtn.className = 'home-tile-name';
            titleBtn.textContent = canvasLabel(name, selectedProject);
            titleBtn.onclick = () => openCanvas(name);
            titleWrap.append(titleBtn);
            if ((data.running || []).includes(name)) {
                titleWrap.append(el('span', 'home-badge-running', 'Running…'));
            }
            else if (name === data.active) {
                titleWrap.append(el('span', 'home-badge-active', 'Active'));
            }

            const stats = el('div', 'home-tile-stats', 'Loading…');
            const tileActions = el('div', 'home-tile-actions');
            tileActions.append(
                button('Open', () => openCanvas(name), false, 'home-tile-open'),
                button('Duplicate', () => duplicateCanvas(name), false, 'home-tile-btn'),
                button('Rename', () => renameCanvas(name), false, 'home-tile-btn'),
            );

            footer.append(titleWrap, stats, tileActions);
            tile.append(previewBox, footer);
            grid.append(tile);

            fetchPreview(name).then(preview => {
                if (closed || selectedProject === null) return;
                previewBox.textContent = '';
                previewBox.append(renderGraphSvg(preview, 'home-tile-svg'));
                const nCount = (preview?.nodes || []).length;
                const eCount = (preview?.edges || []).length;
                stats.textContent = `${nCount} ${nCount === 1 ? 'block' : 'blocks'} · ${eCount} ${eCount === 1 ? 'wire' : 'wires'}`;
            });
        }
        body.append(grid);
    }

    function render() {
        renderHead();
        body.textContent = '';
        const q = search.value.trim().toLowerCase();
        if (selectedProject === null) renderProjectsLevel(q);
        else renderCanvasesLevel(q);
    }

    search.oninput = () => render();
    body.append(el('div', 'home-empty', 'Loading projects…'));
    renderHead();
    await refresh();
}
