import { searchComponents } from './catalog.js';
import {openTerminal, endTerminal} from './terminal.js';
import { initialize, request, download } from './api.js';
import { renderMime, renderTable } from './renderers.js';
import { syncCustomWidgets, standardWidgets } from './custom-widgets.js';
import { icon, iconButton, roleIcon, routeWireAroundBoxes, sampleWireGeometry, edgePath, isTypePreview, upstreamPreview, displayFunctionName } from './appearance.js';
import { byId as $, element as el, ask } from './dom.js';
let state = null, selected = null, selectedIds = new Set(), pending = null, positions = {}, nodeSizes = {}, serverLayoutKeys = {}, pan = { x: 250, y: 100 }, zoom = .95, gesture = null, updating = false, dragging = false, lastGraph = '', lastInspector = '', lastRev = -1, noticeTimer, parallel = false;
let codeTarget = null, codeSaved = '', codeSaveTimer = null, codeSaveGeneration = 0;
let scopes = [], resultId = null, customPending = 0;
let drawer = null, category = 'all', tool = 'select', grid = true, wirePoint = null, artifactExpanded = null;
let presetCatalog = null, presetCatalogLoading = false, logMode = 'all';
let artifactItems = [], artifactNext = null, artifactLoaded = false, artifactLoading = false, artifactRequest = 0;
let viewportKey = null, initialFitPending = false, drawerCameraRestore = null, renderedLibraryCategory = null;
let trackpadUntil = 0;
const CARD_WIDTH = 260;
const MIN_ZOOM = .12;
const GRID_STEP = 30;
const snapPos = p => grid ? { x: Math.round(p.x / GRID_STEP) * GRID_STEP, y: Math.round(p.y / GRID_STEP) * GRID_STEP } : p;
// Same floor and ceiling the project stores for `layout`, so a size the pointer
// can reach is a size the reload can show back.
const RESIZE_MIN = { width: 260, height: 150 };
const RESIZE_MAX = { width: 1600, height: 1600 };
// Leave a little breathing room around the real node bounds. A value above
// 1 made Fit look fuller, but could tuck tall output cards under the dock.
const FIT_FILL = .96;
const isControl = d => /\b(?:ipywidgets|anywidget)\b/.test(d.source || '');
const visualKind = d => (!d.kind || d.kind === 'node') && isControl(d) ? 'control' : d.kind || 'node';

function showDrawer(name) {
    const previousDrawer = drawer;
    if (drawer === 'inspector' && name !== 'inspector' && codeSaveTimer) {
        clearTimeout(codeSaveTimer);
        codeSaveTimer = null;
        void saveBlockCode();
    }
    if (name && $('source-dialog').open) $('source-dialog').close();
    drawer = name;
    if (name) document.body.dataset.drawer = name;
    else delete document.body.dataset.drawer;
    for (const id of ['library', 'inspector', 'terminal'])
        $(id).classList.toggle('hidden', id !== name);
    // The dock's Add block button owns the library drawer, so it says whether
    // that drawer is open.
    $('add-tool').setAttribute('aria-expanded', String(name === 'library'));
    if (name === 'terminal') showOutput('logs');
    $('logs-btn').setAttribute('aria-expanded', String(name === 'terminal'));
    // Every right drawer has the same width: switching between them keeps the
    // camera still, and only entering or leaving one refits the cards.
    if (name && !previousDrawer) {
        if (!drawerCameraRestore)
            drawerCameraRestore = { pan: { ...pan }, zoom };
        // Keep every card in the drawable canvas area. The saved camera is
        // restored when the drawer closes, so this temporary fit is not saved.
        fit(true);
    }
    if (!name && previousDrawer) {
        const restore = drawerCameraRestore;
        if (restore) {
            pan = restore.pan;
            zoom = restore.zoom;
            transform();
        }
        drawerCameraRestore = null;
    }
}

function setTool(value) {
    architecture()?.pan(value === 'pan');
    tool = value;
    canvas.dataset.tool = value;
    for (const name of ['select', 'pan'])
        $(`${name}-tool`).setAttribute('aria-pressed', String(value === name));
}

function setCategory(value) {
    category = value;
    $('library').classList.toggle('is-history', value === 'artifacts');
    $('library').querySelector('.panel-heading strong').textContent = value === 'artifacts' ? 'History' : 'Library';
    $('library').querySelector('.library-tabs').classList.toggle('hidden', value === 'artifacts');
    $('history-tabs').classList.toggle('hidden', value !== 'artifacts');
    $('refresh-library').classList.toggle('hidden', value === 'artifacts');
    $('search').placeholder = value === 'artifacts' ? 'Search' : 'Search blocks…';
    document.querySelectorAll('[data-category]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.category === value)));
    $('palette').classList.toggle('hidden', value !== 'all');
    $('components').classList.toggle('hidden', value === 'all');
    $('new-function').parentElement.classList.toggle('hidden', value !== 'all');
    if (value === 'presets') $('search').placeholder = 'Search pipelines…';
    $('search').setAttribute('aria-label', $('search').placeholder.replace('…',''));
    renderLibrary();
}

function openLibrary() {
    showDrawer('library');
    $('search').focus();
}

async function customWidgetAction(payload) {
    customPending++;
    try {
        await request('widget', payload);
    }
    finally {
        customPending--;
        await refresh();
    }
}
const currentScope = () => scopes.at(-1);
const canvas = $('canvas'), world = $('world'), nodes = $('nodes'), svg = $('edges'), minimap = $('minimap'), minimapSvg = $('minimap-svg');
let minimapState = null, minimapDragOrigin = null, minimapDragging = false;
function toast(msg, error = false) {
    if (!msg)
        return;
    const t = $('notice');
    t.replaceChildren(document.createTextNode(msg));
    const needsReload = error && String(msg).includes('Reload from disk');
    if (needsReload) {
        const btn = el('button', 'toast-action', 'Reload from disk');
        btn.type = 'button';
        btn.onclick = async () => {
            t.classList.add('hidden');
            await safeAction('reload', {});
        };
        t.append(btn);
    }
    t.className = 'toast' + (error ? ' error' : '');
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => t.classList.add('hidden'), needsReload ? 12000 : 4500);
}
async function action(path, data = {}, opts = {}) {
    try {
        const scope = currentScope();
        if (['edit/undo', 'edit/redo', 'edit/source'].includes(path))
            data = {revision: state.revision, ...data};
        if (scope) {
            if (path.startsWith('edit/')) {
                path = 'group/' + path;
                data = { ...data, scope: scope.path };
            }
            else if (path === 'layout') {
                path = 'group/layout';
                data = { ...data, scope: scope.path };
            }
            else if (path === 'run') {
                data = { ...data, id: scope.owner.split('/')[0], force: true };
            }
        }
        const result = await request(path, data);
        if ((path.startsWith('edit/') || path.startsWith('group/edit/')) && !path.endsWith('/undo') && !path.endsWith('/redo')) {
            undoSources.push('graph');
            redoSources.length = 0;
        }
        await refresh(true);
        return result;
    }
    catch (e) {
        if (!opts.quiet)
            toast(e.message, true);
        throw e;
    }
}
function safeAction(path, data) {
    return action(path, data).catch(() => {
    });
}
function transform() {
    world.style.transform = `translate(${pan.x}px,${pan.y}px) scale(${zoom})`;
    $('zoom-label').textContent = Math.round(zoom * 100) + '%';
    let step = 30 * zoom;
    while (step < 20) step *= 2;
    canvas.style.backgroundSize = `${step}px ${step}px`;
    canvas.style.backgroundPosition = `${pan.x}px ${pan.y}px`;
    renderMinimap();
}
function renderMinimap() {
    if (!minimapSvg || minimap.hidden) return;
    const mw = minimapSvg.clientWidth, mh = minimapSvg.clientHeight;
    if (!mw || !mh) return;
    const canvasRect = canvas.getBoundingClientRect();
    const cw = canvasRect.width || innerWidth, ch = canvasRect.height || innerHeight;
    const viewLeft = -pan.x / zoom, viewTop = -pan.y / zoom;
    const viewW = cw / zoom, viewH = ch / zoom;
    let minX = viewLeft, minY = viewTop, maxX = viewLeft + viewW, maxY = viewTop + viewH;
    const nodeRects = [];
    if (state?.instances?.length) {
        let nMinX = Infinity, nMinY = Infinity, nMaxX = -Infinity, nMaxY = -Infinity;
        for (const n of state.instances) {
            const p = positions[n.id];
            if (!p) continue;
            const card = $('node-' + n.id);
            const w = Math.max(card?.offsetWidth || 0, nodeSizes[n.id]?.width || 0, CARD_WIDTH);
            const h = Math.max(card?.offsetHeight || 0, nodeSizes[n.id]?.height || 0, 120);
            nodeRects.push({ id: n.id, x: p.x, y: p.y, w, h });
            nMinX = Math.min(nMinX, p.x);
            nMinY = Math.min(nMinY, p.y);
            nMaxX = Math.max(nMaxX, p.x + w);
            nMaxY = Math.max(nMaxY, p.y + h);
        }
        if (nodeRects.length) {
            minX = Math.min(minX, nMinX - 80);
            minY = Math.min(minY, nMinY - 80);
            maxX = Math.max(maxX, nMaxX + 80);
            maxY = Math.max(maxY, nMaxY + 80);
        }
    }
    const worldW = Math.max(1, maxX - minX), worldH = Math.max(1, maxY - minY);
    const scale = Math.min(mw / worldW, mh / worldH);
    const offsetX = (mw - worldW * scale) / 2 - minX * scale;
    const offsetY = (mh - worldH * scale) / 2 - minY * scale;
    minimapState = { scale, offsetX, offsetY, cw, ch };
    minimapSvg.setAttribute('viewBox', `0 0 ${mw} ${mh}`);
    const ns = 'http://www.w3.org/2000/svg';
    const items = [];
    for (const r of nodeRects) {
        const rect = document.createElementNS(ns, 'rect');
        rect.setAttribute('class', 'minimap-node' + (selectedIds.has(r.id) ? ' selected' : ''));
        rect.setAttribute('x', (r.x * scale + offsetX).toFixed(1));
        rect.setAttribute('y', (r.y * scale + offsetY).toFixed(1));
        rect.setAttribute('width', Math.max(3, r.w * scale).toFixed(1));
        rect.setAttribute('height', Math.max(3, r.h * scale).toFixed(1));
        items.push(rect);
    }
    const vp = document.createElementNS(ns, 'rect');
    vp.setAttribute('class', 'minimap-viewport');
    vp.setAttribute('x', (viewLeft * scale + offsetX).toFixed(1));
    vp.setAttribute('y', (viewTop * scale + offsetY).toFixed(1));
    vp.setAttribute('width', Math.max(6, viewW * scale).toFixed(1));
    vp.setAttribute('height', Math.max(6, viewH * scale).toFixed(1));
    items.push(vp);
    minimapSvg.replaceChildren(...items);
}
function panFromMinimap(clientX, clientY) {
    if (!minimapSvg || minimap.hidden) return;
    if (!minimapState) renderMinimap();
    const mapping = minimapDragOrigin || minimapState;
    if (!mapping) return;
    const rect = minimapSvg.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const mx = Math.max(0, Math.min(rect.width, clientX - rect.left));
    const my = Math.max(0, Math.min(rect.height, clientY - rect.top));
    const wx = (mx - mapping.offsetX) / mapping.scale;
    const wy = (my - mapping.offsetY) / mapping.scale;
    pan = { x: mapping.cw / 2 - wx * zoom, y: mapping.ch / 2 - wy * zoom };
    transform();
}
function saveViewport() {
    if (!viewportKey) return;
    try { localStorage.setItem(viewportKey, JSON.stringify({ pan, zoom })); } catch { /* viewport still works for this session */ }
}
function restoreViewport(key) {
    try {
        const saved = JSON.parse(localStorage.getItem(key) || 'null');
        if (!saved || !Number.isFinite(saved.pan?.x) || !Number.isFinite(saved.pan?.y) || !Number.isFinite(saved.zoom)) return false;
        pan = saved.pan;
        zoom = Math.min(2, Math.max(MIN_ZOOM, saved.zoom));
        transform();
        return true;
    } catch { return false; }
}
function local(x, y) {
    return { x: (x - pan.x) / zoom, y: (y - pan.y) / zoom };
}
function setZoom(next, x = innerWidth / 2, y = innerHeight / 2) {
    drawerCameraRestore = null;
    next = Math.min(2, Math.max(MIN_ZOOM, next));
    const p = local(x, y);
    pan = { x: x - p.x * next, y: y - p.y * next };
    zoom = next;
    transform();
    saveViewport();
}
function fit(reserveDrawer = false) {
    if (!reserveDrawer)
        drawerCameraRestore = null;
    if (!state?.instances.length) {
        pan = { x: 32, y: 64 };
        zoom = 1;
        transform();
        if (!reserveDrawer)
            saveViewport();
        return;
    }
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const n of state.instances) {
        const p = positions[n.id], card = document.getElementById('node-' + n.id);
        // Prefer rendered dimensions. A resized card can grow beyond its
        // persisted size when rich output content sets a larger intrinsic
        // minimum; fitting only the saved rectangle strands that content.
        const width = Math.max(card?.offsetWidth || 0, nodeSizes[n.id]?.width || 0, CARD_WIDTH);
        const height = Math.max(card?.offsetHeight || 0, nodeSizes[n.id]?.height || 0, 200);
        minX = Math.min(minX, p.x);
        minY = Math.min(minY, p.y);
        maxX = Math.max(maxX, p.x + width);
        maxY = Math.max(maxY, p.y + height);
    }
    // Fit to the area not covered by floating chrome. Read the actual element
    // rectangles instead of assuming fixed toolbar/drawer dimensions so this
    // remains correct at narrow windows and with different drawer contents.
    const canvasRect = canvas.getBoundingClientRect();
    const visibleRect = selector => {
        const element = $(selector);
        return element && !element.classList.contains('hidden') && element.offsetWidth
            ? element.getBoundingClientRect() : null;
    };
    const projectRect = visibleRect('project-pill');
    const dockRect = document.querySelector('.dock')?.getBoundingClientRect() || null;
    const activeDrawerRect = reserveDrawer && drawer ? visibleRect(drawer) : null;
    const left = canvasRect.left + 32;
    const right = activeDrawerRect ? activeDrawerRect.left - 20 : canvasRect.right - 32;
    const top = Math.max(canvasRect.top + 24, (projectRect?.bottom || canvasRect.top + 40) + 16);
    const bottom = Math.min(canvasRect.bottom - 24, (dockRect?.top || canvasRect.bottom - 40) - 16);
    const w = Math.max(160, right - left), h = Math.max(120, bottom - top);
    const zoomLimit = reserveDrawer ? 1.0 : 1.1;
    const fill = reserveDrawer ? 1 : FIT_FILL;
    zoom = Math.min(zoomLimit, Math.max(MIN_ZOOM, Math.min(w / (maxX - minX + 60), h / (maxY - minY + 40)) * fill));
    pan = { x: left + (w - (maxX - minX) * zoom) / 2 - minX * zoom, y: top + (h - (maxY - minY) * zoom) / 2 - minY * zoom };
    transform();
    // Fit may follow an async layout hydration. Recompute connector routes
    // after the nodes have settled so obstacle bounds and routes share one
    // geometry snapshot.
    requestAnimationFrame(drawEdges);
    if (!reserveDrawer)
        saveViewport();
}
function layoutDefaults(instances, inputs) {
    const depths = {};
    for (const n of state.instances) {
        // Group boundary inputs are already placed left of the internal graph.
        // Counting them as a graph depth shifted the first real node onto the
        // output boundary card, hiding the block users came into the Group to edit.
        const incoming = (inputs.get(n.id) || []).filter(e => instances.get(e.source)?.definition?.kind !== 'boundary');
        depths[n.id] = incoming.length ? Math.max(...incoming.map(e => (depths[e.source] || 0) + 1)) : 0;
    }
    const rows = {};
    for (const n of state.instances) {
        const d = depths[n.id] || 0, row = rows[d] || 0;
        rows[d] = row + 1;
        const serverLayoutKey = JSON.stringify(n.position || null);
        if (!positions[n.id] || (!dragging && (n.position || serverLayoutKeys[n.id] !== serverLayoutKey)))
            positions[n.id] = n.position || { x: d * 325, y: row * 275 };
        // Polling may return the same saved layout while a resize is in flight.
        // Only hydrate dimensions when the server's layout actually changes;
        // otherwise preserve the user's live drag until the save is acknowledged.
        if (serverLayoutKeys[n.id] !== serverLayoutKey && !(gesture?.kind === 'resize' && gesture.id === n.id)) {
            nodeSizes[n.id] = { width: n.position?.width || CARD_WIDTH, height: n.position?.height || null };
            serverLayoutKeys[n.id] = serverLayoutKey;
        }
    }
}
function joinPorts(a, b) {
    const [out, input] = a.kind === 'out' ? [a, b] : [b, a];
    pending = wirePoint = null;
    renderNodes();
    if (out.kind !== input.kind)
        safeAction('edit/connect', {source:out.id, output:out.index, target:input.id, input:input.name});
}

function makeHandle(n, kind, name, index) {
    const h = el('button', `handle ${kind}`);
    h.id = kind === 'in' ? `in-${n.id}-${name}` : `out-${n.id}-${index}`;
    h.setAttribute('aria-label', kind === 'in' ? `Connect input ${name}` : `Connect output ${index + 1}`);
    h.title = h.getAttribute('aria-label');
    if (kind === 'in' && n.bindings[name] != null && n.bindings[name] !== '') h.classList.add('bound');
    const port = {id:n.id, kind, name, index, handle:h.id};
    h.port = port;
    h.onpointerdown = e => {
        e.stopPropagation();
        if (e.button !== 0 || state.busy) return;
        h.setPointerCapture(e.pointerId);
        let moved = false;
        h.onpointermove = move => {
            if (Math.hypot(move.clientX-e.clientX, move.clientY-e.clientY) < 4) return;
            moved = true;
            pending = port;
            h.classList.add('pending');
        };
        h.onlostpointercapture = end => {
            h.onpointermove = h.onlostpointercapture = null;
            if (!moved) return;
            h.onclick = click => { click.stopPropagation(); click.preventDefault(); };
            setTimeout(() => { h.onclick = choose; }, 0);
            const target = document.elementFromPoint(end.clientX, end.clientY)?.closest('.handle');
            h.classList.remove('pending');
            joinPorts(port, end.buttons === 0 && target?.port || port);
        };
    };
    function choose(e) {
        e.stopPropagation();
        if (pending && pending.kind !== kind) return joinPorts(pending, port);
        if (!pending && kind === 'in') {
            const unlink = h.parentElement.querySelector('.unlink');
            if (unlink) return unlink.focus({preventScroll:true});
        }
        pending = pending?.handle === h.id ? null : port;
        wirePoint = null;
        renderNodes();
    }
    h.onclick = choose;
    if (pending?.handle === h.id) h.classList.add('pending');
    return h;
}
function addWireControl(group, curve, input, unlink) {
    const hit = edgePath(group, curve, 'wire-hit');
    const cut = document.createElementNS(svg.namespaceURI, 'g');
    cut.setAttribute('class', 'wire-cut');
    const title = document.createElementNS(svg.namespaceURI, 'title');
    title.textContent = unlink.title;
    const circle = document.createElementNS(svg.namespaceURI, 'circle');
    circle.setAttribute('r', '11');
    cut.append(title, circle);
    edgePath(cut, 'M -4 -4 L 4 4 M -4 4 L 4 -4');
    group.append(cut);
    // Compute the midpoint only for the hovered wire, in world coordinates.
    hit.onpointerenter = () => {
        const point = hit.getPointAtLength(hit.getTotalLength() / 2);
        cut.setAttribute('transform', `translate(${point.x} ${point.y}) scale(${1 / zoom})`);
    };
    group.onpointerdown = event => {
        if (event.button === 0) event.stopPropagation();
    };
    hit.onclick = () => input.click();
    cut.onclick = () => unlink.click();
}
function drawEdges() {
    svg.replaceChildren();
    const wr = world.getBoundingClientRect();
    const blockers = (state?.instances || []).map(n => {
        const node = $(`node-${n.id}`);
        if (!node) return null;
        const rect = node.getBoundingClientRect();
        return {id: n.id, left: (rect.left - wr.left) / zoom, top: (rect.top - wr.top) / zoom,
            right: (rect.right - wr.left) / zoom, bottom: (rect.bottom - wr.top) / zoom};
    }).filter(Boolean);
    const byId = new Map(state.instances.map(n => [n.id, n]));
    const usedLanes = [], usedPaths = [];
    for (const e of state?.edges || []) {
        const a = $(`out-${e.source}-${e.output}`), b = $(`in-${e.target}-${e.input}`);
        if (!a || !b)
            continue;
        const ar = a.getBoundingClientRect(), br = b.getBoundingClientRect();
        const ax = (ar.x + ar.width / 2 - wr.x) / zoom, ay = (ar.y + ar.height / 2 - wr.y) / zoom, bx = (br.x + br.width / 2 - wr.x) / zoom, by = (br.y + br.height / 2 - wr.y) / zoom;
        const obstacles = blockers.filter(box => box.id !== e.source && box.id !== e.target);
        const route = routeWireAroundBoxes(ax, ay, bx, by, obstacles, 6.5, usedLanes, usedPaths);
        const {curve, arrow} = route;
        const minX = Math.min(ax, bx), maxX = Math.max(ax, bx);
        if (route.lane !== null)
            usedLanes.push({lane: route.lane, left: minX, right: maxX});
        usedPaths.push(route.points || sampleWireGeometry(ax, ay, bx, by));
        const classes = [];
        if (selectedIds.has(e.source) || selectedIds.has(e.target)) classes.push('highlight');
        if (byId.get(e.source)?.runtime.status !== 'valid') classes.push('stale');
        const style = classes.join(' ');
        const group = document.createElementNS(svg.namespaceURI, 'g');
        group.setAttribute('class', 'wire');
        group.dataset.source = e.source;
        group.dataset.target = e.target;
        svg.append(group);
        edgePath(group, curve, 'edge-halo');
        edgePath(group, curve, style);
        edgePath(group, arrow, style);
        const unlink = b.parentElement.querySelector('.unlink');
        if (unlink && !pending && !state.busy) addWireControl(group, curve, b, unlink);
    }
    if (pending && wirePoint) {
        const from = $(pending.handle);
        if (!from) return;
        const rect = from.getBoundingClientRect();
        let a = local(rect.x + rect.width / 2, rect.y + rect.height / 2);
        let b = local(wirePoint.x, wirePoint.y);
        if (pending.kind === 'in') [a,b] = [b,a];
        const bend = Math.max(52, Math.abs(b.x - a.x) * .42);
        const path = document.createElementNS(svg.namespaceURI, 'path');
        path.setAttribute('d', `M ${a.x} ${a.y} C ${a.x+bend} ${a.y}, ${b.x-bend} ${b.y}, ${b.x} ${b.y}`);
        path.setAttribute('class', 'highlight pending-wire');
        svg.append(path);
    }
}
function renderTrends(container, n) {
    const run = n.runtime.run_id;
    if (!run || n.runtime.historical || n.runtime.restored) return;
    const rows = n.history.filter(r => r.run_id === run && r.metrics);
    if (rows.length < 2) return;
    const last = rows.at(-1);
    for (const [name, value] of Object.entries(last.metrics)) {
        const points = rows.filter(r => Number.isFinite(r.metrics[name]));
        if (points.length < 2 || points.every(r => r.metrics[name] === r.step)) continue;
        const values = points.map(r => r.metrics[name]);
        const low = Math.min(...values), high = Math.max(...values);
        const row = el('div', 'step-trend');
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox', '0 0 90 24');
        svg.setAttribute('aria-hidden', 'true');
        const line = document.createElementNS(svg.namespaceURI, 'polyline');
        line.setAttribute('points', values.map((v, i) =>
            (2 + 86 * i / (values.length - 1)) + ',' + (high === low ? 12 : 22 - 20 * (v - low) / (high - low))).join(' '));
        svg.append(line);
        row.append(el('span', '', name + ' · ' + value.toPrecision(4)), svg);
        row.title = 'Step ' + last.step + ' · min ' + low + ' · max ' + high;
        container.append(row);
    }
}
// Only fetch visual records as they come into view. Never restore Python here.
const savedObserver = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
        if (!isIntersecting || !target.isConnected) continue;
        savedObserver.unobserve(target);
        target.loadPreview();
    }
});
customElements.define('saved-output', class extends HTMLElement {
    connectedCallback() { if (!this.started) savedObserver.observe(this); }
    disconnectedCallback() { savedObserver.unobserve(this); }
    async loadPreview() {
        if (this.started) return;
        this.started = true;
        try {
            const snapshot = await request('snapshot', {id:this.node.id, version:this.node.runtime.saved_preview});
            if (!this.isConnected) return;
            const runtime = {historical:true, status:'stale', outputs:snapshot.outputs, ports:snapshot.ports};
            renderOutputs(this, {...this.node, runtime}, false);
            requestAnimationFrame(drawEdges);
        } catch (error) {
            this.textContent = 'Preview unavailable · ' + error.message;
        }
    }
});

function renderOutputs(container, n, expanded = false) {
    renderTrends(container, n);
    const ctx = { widgets: state.widgets || {}, disabled: state.busy || n.runtime.status !== 'valid', expanded, historical: !!n.runtime.restored || !!n.runtime.historical, resize: drawEdges, isDisabled: () => state.instances.find(x => x.id === n.id)?.runtime.status !== 'valid', customWidget: customWidgetAction, widget: (id, value, click) => safeAction('widget', { id, state: value, click }), control: (name, value) => safeAction('control', { id: n.id, name, value }) };
    const tables = n.runtime.ports?.filter(p => p.table) || [];
    for (const p of n.runtime.ports || []) {
        if (p.table) {
            container.append(renderTable(p.table, expanded));
        }
        else if (p.shape) {
            container.append(el('div', '', `${p.type} · ${p.shape.join(' × ')}${p.dtype ? ' · ' + p.dtype : ''}`));
        }
    }
    for (const o of n.runtime.outputs || []) {
        if (tables.length && o['text/html'] && !o._stream && String(o['text/html']).includes('<table'))
            continue;
        container.append(renderMime(o, ctx));
    }
    if (n.runtime.reason)
        container.append(el('div', 'notice', n.runtime.reason));
}
function focusHistoryBlock(id) { select(id); }
async function compareSeries(host, earlier, later, extra) {
    const keys = [earlier, later, ...extra];
    const colors = ['#358cf0','#e48122','#25a977','#c65d98','#8982eb'];
    while (colors.length < keys.length) colors.push(`hsl(${colors.length * 137.508} 60% 52%)`);
    const series = new Map();
    for (const [index,run_id] of keys.entries()) {
        if (!host.isConnected) return;
        const curves = await request('experiments/series', {run_id});
        for (const [key, points] of Object.entries(curves)) {
            if (!series.has(key)) series.set(key, new Map());
            series.get(key).set(index, new Map(points));
        }
    }
    const select = el('select');
    select.setAttribute('aria-label', 'Metric by step');
    for (const [key, pair] of [...series].sort(([a],[b]) => Number(a.startsWith('Kernel · '))-Number(b.startsWith('Kernel · ')))) if (pair.get(0)?.size && [...pair].some(([i,m]) => i && m.size)) select.add(new Option(key,key));
    const history = button('Download experiments JSON', async () => {
        history.disabled = true;
        try {
            const runs = [], sources = Object.create(null);
            for (const [index, run_id] of keys.entries()) {
                const {files, view, ...run} = await request('experiment', {run_id, source:true});
                sources[run.source] = files;
                run.series = Object.fromEntries([...series].filter(([, pair]) => pair.has(index))
                    .map(([key, pair]) => [key, [...pair.get(index)]]));
                runs.push(run);
            }
            download(new Blob([JSON.stringify({runs, sources})], {type:'application/json'}), 'experiments.json');
        } catch (error) { toast(error.message, true); }
        finally { history.disabled = false; }
    });
    history.title = 'Python sources, parameters, result references and numeric series. No binary artifacts.';
    if (!currentScope()) host.append(el('small', '', 'Frozen selection · large datasets saved in resources/experiments'), button('Add experiments to canvas', async event => {
        const add = event.currentTarget;
        add.disabled = true;
        try {
            const {id} = await action('experiments/block', {runs:keys, revision:state.revision, ...palettePoint()});
            $('result-dialog').close();
            focusHistoryBlock(id);
        } catch { add.disabled = false; }
    }));
    if (!select.length) { host.append(history); return; }
    const plot = el('canvas');
    plot.width = 900;
    plot.height = 300;
    plot.style.width = '100%';
    const caption = el('small');
    const delta = el('input');
    delta.type = 'checkbox';
    const label = el('label', '', 'Difference at shared steps');
    label.append(delta);
    function draw() {
        const [first, ...others] = keys.map((_,i) => series.get(select.value).get(i) || new Map());
        const lines = delta.checked ? others.map(line => new Map([...line]
            .filter(([x]) => first.has(x)).map(([x,y]) => [x,y-first.get(x)]))) : [first,...others];
        for (const [i,tag] of [...legend.children].entries()) {
            const count = delta.checked && !i ? first.size : lines[i-Number(delta.checked)].size;
            tag.textContent = keys[i].slice(0,8) + (delta.checked && !i ? ' · reference' :
                count ? ' · '+count+' pts' : ' · unavailable');
        }
        const ctx = plot.getContext('2d');
        ctx.clearRect(0,0,900,300);
        if (!lines.some(line => line.size)) {
            caption.textContent = 'No shared steps';
            return;
        }
        let left = Infinity, right = -Infinity, min = Infinity, max = -Infinity;
        for (const line of lines) for (const [x,y] of line) {
            left = Math.min(left,x); right = Math.max(right,x);
            min = Math.min(min,y); max = Math.max(max,y);
        }
        ctx.lineWidth = 4;
        lines.forEach((line,i) => {
            ctx.beginPath();
            ctx.strokeStyle = colors[i + Number(delta.checked)];
            for (const [x,y] of [...line].sort(([x],[y]) => x-y)) {
                const px = 12 + 876*(x-left)/(right-left || 1);
                const py = 285 - 270*(y-min)/(max-min || 1);
                ctx.lineTo(px,py);
                ctx.fillStyle = ctx.strokeStyle;
                ctx.fillRect(px-4,py-4,8,8);
            }
            ctx.stroke();
        });
        caption.textContent = (delta.checked ? (keys.length > 2 ? 'Each run − earlier' : 'Later − earlier') : 'Blue earlier · Orange later') +
            (select.value.startsWith('Kernel · ') ? ' · Elapsed seconds ' : select.value.includes(' · XY ') ? ' · X ' : ' · Steps ') + left + '–' + right + ' · Range ' + min.toPrecision(4) + '–' + max.toPrecision(4);
    }
    const legend = el('div');
    for (const [i,key] of keys.entries()) {
        const tag = el('span', '', key.slice(0,8));
        tag.style.cssText = 'display:inline-block;padding:0 6px;margin:6px;border-left:4px solid '+colors[i];
        legend.append(tag);
    }
    select.onchange = delta.onchange = draw;
    const save = button('Download series JSON', () => {
        const metric = select.value;
        const runs = keys.map((run_id,i) => {
            const points = series.get(metric).get(i);
            return {run_id, points:points ? [...points] : null};
        });
        download(new Blob([JSON.stringify({metric,runs})], {type:'application/json'}), 'series.json');
    });
    host.append(select, legend, plot, caption, label, save, history);
    draw();
}

async function openExperiments(preselected = []) {
    try {
        const runs = await request('experiments');
        if (!runs.length) return toast('Run a block first to record an experiment.');
        resultId = null;
        const body = $('result-body');
        $('result-title').textContent = 'Compare runs';
        const form = el('div', 'settings-body cmp-shell');
        const output = el('div', 'run-comparison');
        const topBar = el('div', 'cmp-top-bar');
        const selectorsRow = el('div', 'cmp-selectors');
        const actionsRow = el('div', 'cmp-bar-actions');
        const search = el('input', 'cmp-search');
        search.type = 'search';
        search.placeholder = 'Filter runs…';
        search.setAttribute('aria-label', 'Find runs');
        const selectedList = Array.isArray(preselected) ? preselected.filter(id => runs.some(r => r.id === id)) : [];
        const choices = ['Earlier', 'Later'].map((label, index) => {
            const row = el('label', 'cmp-select-pill');
            row.append(el('span', '', label));
            const select = el('select');
            select.setAttribute('aria-label', label);
            for (const run of runs)
                select.add(new Option(runDisplayName(run) + ' · ' + new Date(run.started * 1000).toLocaleString() + ' · ' + run.status + ' · ' + run.id.slice(0,8), run.id));
            if (selectedList.length >= 2) {
                select.value = selectedList[index === 0 ? selectedList.length - 1 : 0];
            } else {
                select.selectedIndex = Math.min(1-index, runs.length-1);
            }
            row.append(select);
            return select;
        });
        selectorsRow.append(choices[0].parentElement, el('span', 'cmp-vs', 'vs'), choices[1].parentElement, search);
        const overlays = el('select');
        overlays.multiple = true;
        overlays.size = Math.min(5,runs.length);
        overlays.setAttribute('aria-label','Additional runs');
        for (const option of choices[1].options) overlays.add(option.cloneNode(true));
        const more = el('details', 'cmp-popover');
        if (selectedList.length > 2) {
            more.open = true;
            for (const opt of overlays.options) opt.selected = selectedList.slice(1, -1).includes(opt.value);
        }
        more.append(el('summary','','Overlay additional runs'), overlays);
        actionsRow.append(more);
        if (!currentScope()) {
            const query = button('Add local history query', async () => {
                if (!await ask({title:'Read local run manifests?', message:'Run this block to refresh. Requires the local .graphimo runs folder. For portable data, add a frozen selection instead.'})) return;
                const {id} = await action('experiments/block', {local:true, revision:state.revision, ...palettePoint()});
                $('result-dialog').close();
                focusHistoryBlock(id);
            });
            actionsRow.append(query);
        }
        topBar.append(selectorsRow, actionsRow);
        form.append(topBar);
        overlays.onchange = () => update();
        let generation = 0;
        async function update() {
            const ticket = ++generation;
            const [earlier, later] = choices.map(field => field.value);
            output.textContent = 'Loading…';
            try {
                const diff = await request('experiments/compare', {earlier, later});
                if (ticket !== generation) return;
                output.replaceChildren();
                const earlierRun = runs.find(r => r.id === earlier);
                const run = runs.find(r => r.id === later);
                const earlierDur = Number.isFinite(earlierRun?.seconds) ? earlierRun.seconds : (Number.isFinite(earlierRun?.duration) ? earlierRun.duration : null);
                const laterDur = Number.isFinite(run?.seconds) ? run.seconds : (Number.isFinite(run?.duration) ? run.duration : null);

                // 1. Horizontal Run Timeline
                const timeline = el('div', 'cmp-timeline');
                const recentRuns = [...runs].slice(0, 8).reverse();
                for (const item of recentRuns) {
                    const isEarlier = item.id === earlier;
                    const isLater = item.id === later;
                    const failed = ['error', 'failed', 'interrupted'].includes(item.status);
                    const nodeBtn = el('button', 'cmp-tl-node' + (isEarlier ? ' is-earlier' : '') + (isLater ? ' is-later' : '') + (failed ? ' is-failed' : ''));
                    nodeBtn.type = 'button';
                    const durText = Number.isFinite(item.seconds) ? `${item.seconds.toFixed(1)} s` : (failed ? 'Failed' : item.status);
                    const dateText = item.started ? formatHistoryDay(item.started) : '';
                    nodeBtn.append(
                        el('span', 'cmp-tl-top', runDisplayName(item)),
                        el('span', 'cmp-tl-sub', durText),
                        el('span', 'cmp-tl-dot'),
                        el('span', 'cmp-tl-date', dateText),
                    );
                    nodeBtn.onclick = e => {
                        choices[e.shiftKey ? 0 : 1].value = item.id;
                        update();
                    };
                    timeline.append(nodeBtn);
                }
                output.append(timeline);

                // 2. Headline + KPI Cards
                const changed = Object.entries(diff.blocks).filter(([id,delta]) =>
                    state.instances.some(n => n.id === id) &&
                    ['signature','digest','status'].some(k => k in delta)).map(([id]) => id);
                const patchLines = (diff.patch || '').split('\n');
                const addedLines = patchLines.filter(l => l.startsWith('+') && !l.startsWith('+++')).length;
                const removedLines = patchLines.filter(l => l.startsWith('-') && !l.startsWith('---')).length;

                const hero = el('div', 'cmp-hero');
                const headlineBox = el('div', 'cmp-headline');
                let headlineText = `${runDisplayName(run)} vs ${runDisplayName(earlierRun)}`;
                if (earlierDur != null && laterDur != null && earlierDur > 0) {
                    const pct = Math.round(Math.abs(earlierDur - laterDur) / earlierDur * 100);
                    if (pct >= 1) {
                        headlineText = `${runDisplayName(run)} is ${pct}% ${laterDur <= earlierDur ? 'faster' : 'slower'} than ${runDisplayName(earlierRun)}`;
                    }
                }
                headlineBox.append(
                    el('h3', '', headlineText),
                    el('p', 'hint', `${changed.length} block${changed.length === 1 ? '' : 's'} changed · ${diff.files.length} file${diff.files.length === 1 ? '' : 's'} modified · status: ${run?.status || 'unknown'}`),
                );
                const kpis = el('div', 'cmp-kpis');
                const addKpi = (label, value, deltaText = '', tone = '') => {
                    const kpi = el('div', 'cmp-kpi');
                    kpi.append(el('span', 'cmp-kpi-label', label), el('strong', 'cmp-kpi-val', value));
                    if (deltaText) kpi.append(el('span', 'cmp-kpi-delta' + (tone ? ' ' + tone : ''), deltaText));
                    kpis.append(kpi);
                };
                if (laterDur != null) {
                    let deltaText = '';
                    let tone = '';
                    if (earlierDur != null) {
                        const d = laterDur - earlierDur;
                        deltaText = `${d <= 0 ? '▼' : '▲'} ${Math.abs(d).toFixed(1)} s ${d <= 0 ? 'faster' : 'slower'}`;
                        tone = d <= 0 ? 'is-good' : 'is-bad';
                    }
                    addKpi('Duration', `${laterDur.toFixed(1)} s`, deltaText, tone);
                }
                addKpi('Blocks changed', `${changed.length} / ${Object.keys(diff.blocks).length || state.instances.length}`);
                addKpi('Code diff', diff.patch ? `+${addedLines} −${removedLines}` : 'Unchanged', diff.files.join(', '));
                hero.append(headlineBox, kpis);
                output.append(hero);

                // 3. Chart Section (kept as direct <section> inside .run-comparison for tests)
                const chart = el('section', 'cmp-chart-card');
                output.append(chart);
                compareSeries(chart, earlier, later,
                    [...overlays.selectedOptions].map(o=>o.value).filter(k=>k!==earlier && k!==later)).catch(e => chart.textContent = e.message);

                // 4 & 5. Bottom 2-column grid (Details + Run metadata/branch)
                const bottomGrid = el('div', 'cmp-bottom-grid');
                const leftCol = el('div', 'cmp-col');
                const rightCol = el('div', 'cmp-col');
                const detailsCard = el('div', 'cmp-details');
                const line = (label, detail) => {
                    const row = el('div', 'cmp-detail-row');
                    row.append(el('strong', '', label), el('span', '', detail));
                    detailsCard.append(row);
                };
                for (const [name, values] of Object.entries(diff.observers || {}))
                    line('Observers · '+name,values.map(v=>JSON.stringify(v || {})).join(' → '));
                line('Parent', run.parent || 'No recorded parent');
                if (diff.canvas.length) line('Canvas', diff.canvas.join(', '));
                line('Python', diff.files.join(', ') || 'Unchanged');
                for (const [name, values] of Object.entries(diff.controls))
                    line(name, values.map(v => v ?? 'default').join(' → '));
                for (const [id, delta] of Object.entries(diff.blocks)) {
                    const name = state.instances.find(n => n.id === id)?.function || id;
                    const detail = Object.entries(delta).filter(([k]) => !['version','run_id'].includes(k))
                        .map(([k, values]) => ['signature','parents','digest'].includes(k)
                            ? ({signature:'Code changed', parents:'Inputs changed', digest:'Output changed'})[k]
                            : k + ' ' + values.map(v => v ?? '—').join(' → '));
                    line(name, detail.join(' · ') || 'Unchanged');
                }
                leftCol.append(detailsCard);

                if (diff.patch) {
                    const details = el('details', 'cmp-patch');
                    const patch = el('pre', '', diff.patch);
                    patch.style.cssText = 'max-height:40vh;overflow:auto;white-space:pre';
                    details.append(el('summary','','Inspect Python changes'), patch);
                    leftCol.append(details);
                }
                if (changed.length) leftCol.append(button('Select changed blocks on canvas', () => {
                    $('result-dialog').close();
                    showDrawer(null);
                    select(null,false);
                    for (const id of changed) select(id,false,true);
                    fit();
                }));

                const metaDetails = el('div', 'cmp-meta-details');
                metaDetails.append(el('strong', '', 'Edit run name & notes'));
                const fields = {};
                for (const key of ['name','group','note']) {
                    const row = el('label', '', key[0].toUpperCase()+key.slice(1));
                    const input = el(key === 'note' ? 'textarea' : 'input');
                    input.value = run[key] || '';
                    input.placeholder = key === 'name' ? runDisplayName(run) : '';
                    input.maxLength = 4096;
                    fields[key] = input;
                    row.append(input);
                    metaDetails.append(row);
                }
                metaDetails.append(button('Save run details', async () => {
                    try {
                        const values = Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value]));
                        Object.assign(run, await request('experiments/annotate',{run_id:later, fields:values, expected:run}));
                        for (const field of [...choices, overlays]) {
                            const option = [...field.options].find(o => o.value === later);
                            option.text = runDisplayName(run) + ' · ' + run.status + ' · ' + run.id.slice(0,8);
                        }
                        tree.querySelector('[data-run="'+later+'"]').textContent = runDisplayName(run)+' · '+run.status;
                        if (category === 'artifacts') renderLibrary();
                        toast('Run details saved');
                    } catch(e) { toast(e.message,true); }
                }, ['running','unfinished'].includes(run.status)));
                rightCol.append(metaDetails);

                const branchCard = el('div', 'cmp-branch-card');
                const restore = el('input');
                restore.type = 'checkbox';
                const restoreLabel = el('label','','Restore available results from this trusted run');
                restoreLabel.prepend(restore);
                if (run.canvas) branchCard.append(restoreLabel);
                if (run.canvas) branchCard.append(button('Branch from later graph', async () => {
                    const revision = state.revision;
                    if (!await ask({title:'Restore graph and start a branch?', message:'Replace managed Python, addon state, layout, controls and recorded observers. Observers can write files on the next run. Restoring values can execute saved Python. External data and the environment are excluded.', confirmLabel:'Restore graph'})) return;
                    try {
                        const report = await request('experiments/checkout', {run_id:later, revision, restore_results:restore.checked});
                        if (restore.checked) toast(report.restored.length+' restored · '+Object.keys(report.skipped).length+' unavailable');
                        $('result-dialog').close();
                        await refresh(true);
                        fit();
                    } catch (e) { toast(e.message, true); }
                }, state.busy));
                if (run.canvas) branchCard.append(button('Download graph + addon state', () =>
                    download('experiments/' + later + '/python?workspace=true', 'canvas-' + later + '.zip').catch(e => toast(e.message, true))));
                branchCard.append(button('Download later Python', () =>
                    download('experiments/' + later + '/python', 'graphimo-' + later + '.zip').catch(e => toast(e.message, true))));
                rightCol.append(branchCard);
                bottomGrid.append(leftCol, rightCol);
                output.append(bottomGrid);
            } catch (e) { if (ticket === generation) output.textContent = e.message; }
        }
        for (const field of choices) field.onchange = update;
        const tree = el('details', 'cmp-popover');
        tree.append(el('summary', '', 'Run lineage · ' + runs.length));
        const items = new Map();
        const children = new Map();
        const keys = new Set(runs.map(r => r.id));
        for (const run of runs) {
            const parent = keys.has(run.parent) ? run.parent : null;
            if (!children.has(parent)) children.set(parent, []);
            children.get(parent).push(run);
        }
        const stack = (children.get(null) || []).map(run => [run,0]);
        while (stack.length) {
            const [run, depth] = stack.pop();
            const item = button((depth ? '↳ ' : '') + runDisplayName(run) + ' · ' + run.status, () => {
                choices[1].value = run.id;
                choices[0].value = keys.has(run.parent) ? run.parent : run.id;
                tree.open = false;
                update();
            });
            item.style.cssText = 'display:block;margin-left:' + Math.min(depth,12)*10 + 'px';
            item.dataset.run = run.id;
            items.set(run.id, item);
            tree.append(item);
            for (const child of children.get(run.id) || []) stack.push([child,depth+1]);
        }
        search.oninput = () => {
            const query = search.value.toLowerCase().trim();
            tree.open = !!query;
            for (const [i,run] of runs.entries()) {
                const hide = ![run.id,run.name,run.group,run.note,run.status,run.parent,run.metrics,JSON.stringify(run.controls),JSON.stringify(run.variant),new Date(run.started*1000).toISOString().slice(0,10)].join(' ').toLowerCase().includes(query);
                for (const field of [...choices, overlays]) field.options[i].hidden = hide;
                items.get(run.id)?.classList.toggle('hidden',hide);
            }
        };
        actionsRow.append(tree);
        form.append(output);
        body.replaceChildren(form);
        $('result-dialog').classList.add('cmp-dialog');
        $('result-dialog').showModal();
        await update();
    } catch (e) { toast(e.message, true); }
}
// Save references, never a copy of runtime values or widget state.
function savedViews() {
    try {
        const entries = JSON.parse(localStorage.getItem(viewportKey + ':views') || '[]');
        return entries.filter(v => typeof v.name === 'string' && Array.isArray(v.ids));
    } catch { return []; }
}
function writeViews(entries) {
    try { localStorage.setItem(viewportKey + ':views', JSON.stringify(entries)); }
    catch { toast('Browser storage unavailable', true); return false; }
    return true;
}
$('save-view').onclick = async () => {
    const ids = resultId;
    const name = (await ask({title:'Save view on this device', value:'', confirmLabel:'Save'}))?.trim();
    if (!name || ids !== resultId) return;
    const views = savedViews();
    if (views.some(v => v.name === name)) {
        if (!await ask({title:'Replace ' + name + '?', confirmLabel:'Replace'})) return;
    }
    if (writeViews([{name, ids}, ...views.filter(v => v.name !== name)]))
        $('result-title').textContent = name;
};
$('saved-views').onclick = () => {
    resultId = null;
    $('result-title').textContent = 'Saved views';
    const list = el('div', 'settings-body');
    for (const {name, ids} of savedViews()) {
        const row = el('div', 'saved-view-row');
        const available = ids.filter(id => state.instances.some(n => n.id === id));
        row.append(button(name + ' · ' + available.length + '/' + ids.length, () => {
            resultId = ids;
            renderResultDialog();
        }, !available.length), button('Remove', async () => {
            if (await ask({title:'Remove ' + name + '?', confirmLabel:'Remove'})) {
                if (writeViews(savedViews().filter(v => v.name !== name))) row.remove();
                if (!list.childElementCount) $('result-dialog').close();
            }
        }));
        row.append(el('small', '', available.map(id => state.instances.find(n => n.id === id).function).join(' · ') || 'Blocks unavailable'));
        list.append(row);
    }
    $('result-body').replaceChildren(list);
    $('result-dialog').showModal();
};
function runLabel(id) {
    return /^[a-f0-9]{32}$/.test(id) ? id.slice(0, 8) : id;
}
function outputGrid(ids) {
    const grid = el('div', 'selected-outputs');
    for (const id of ids) {
        const n = state.instances.find(item => item.id === id);
        if (!n) continue;
        const section = el('section', 'selected-output');
        const title = displayFunctionName(n.function) + ' · ' + (n.runtime.historical ? 'historical' : n.runtime.status);
        const output = el('div', 'node-result');
        renderOutputs(output, n, true);
        for (const port of n.runtime.ports || []) {
            if (!port.table && !port.shape && port.text != null)
                output.append(el('pre', '', String(port.text)));
        }
        section.append(el('strong', '', title), output);
        grid.append(section);
    }
    return grid;
}
function renderResultDialog() {
    $('save-view').hidden = !Array.isArray(resultId);
    if (Array.isArray(resultId)) {
        const body = $('result-body');
        const grid = outputGrid(resultId);
        body.replaceChildren(grid);
        $('result-title').textContent = 'Selected outputs · ' + grid.childElementCount;
        return;
    }
    const n = state.instances.find(n => n.id === resultId);
    if (!n)
        return;
    const body = $('result-body');
    body.replaceChildren();
    const result = el('div', 'node-result');
    renderOutputs(result, n, true);
    body.append(result);
    $('result-title').textContent = displayFunctionName(n.function) + ' · Notebook outputs';
}
function openResult(n) {
    resultId = n.id;
    renderResultDialog();
    $('result-dialog').showModal();
}
function snapshotComparison(snapshot) {
    const diff = snapshot.comparison;
    const label = snapshot.run_id ? 'Run ' + runLabel(snapshot.run_id) : 'Snapshot ' + snapshot.id.slice(0, 8);
    const summary = el('div', 'snapshot-comparison');
    const latest = runLabel(diff?.latest_run_id) || diff?.latest_id?.slice(0, 8);
    summary.append(el('strong', '', latest ? label + ' → latest saved result ' + latest : label));
    if (diff) {
        const details = [
            diff.same_source ? 'Same code and settings' : 'Code or settings changed',
            diff.same_inputs ? 'Same upstream versions' : 'Upstream versions changed',
            diff.changed ? 'Displayed results changed' : 'Same displayed results',
        ];
        if (Number.isFinite(diff.delta_seconds))
            details.push((diff.delta_seconds > 0 ? '+' : '') + diff.delta_seconds.toFixed(2) + ' s');
        summary.append(el('div', '', details.join(' · ')));
    }
    return summary;
}
async function openSnapshotPreview(n, snapshot) {
    try {
        const result = await request('snapshot', { id: n.id, version: snapshot.id });
        // Only live results follow canvas refreshes.
        resultId = null;
        const body = $('result-body');
        body.replaceChildren();
        const previewNode = { ...n, runtime: { status: 'stale', historical: true, ports: result.ports || [], outputs: result.outputs || [], reason: '' } };
        const output = el('div', 'node-result');
        renderOutputs(output, previewNode, true);
        body.append(snapshotComparison(result));
        if (result.attachment) {
            const file = result.attachment;
            body.append(button('Download '+file.name+' · '+file.bytes+' bytes', () =>
                download('step-file/'+n.id+'/'+result.id,file.name).catch(e=>toast(e.message,true))));
            const location = el('pre');
            body.append(button('Use file in canvas', async () => {
                try {
                    const canvas = destination?.value;
                    const saved = await request('step-resource', {id:n.id, version:result.id, canvas});
                    location.textContent = saved.path + '\nRun ' + saved.run;
                } catch (error) { location.textContent = error.message; }
            }), location);
            let destination;
            if (collectionMode) {
                const {names, active} = await request('canvases');
                destination = el('select');
                destination.setAttribute('aria-label', 'Destination canvas');
                for (const name of names) destination.add(new Option(name, name, false, name === active));
                location.before(destination);
            }
        }
        for (const item of result.outputs || []) {
            const data = item['application/json'];
            if (data !== undefined) body.append(button('Download JSON', () =>
                download(new Blob([JSON.stringify(data)], {type:'application/json'}), result.id+'.json')));
            const plugin = addons.find(a => a.id === data?.viewer && a.snapshot_url);
            if (!plugin) continue;
            const frame = el('iframe');
            frame.title = plugin.title + ' snapshot';
            frame.style.cssText = 'border:0;width:100%;height: min(45vh,420px)';
            frame.onload = () => frame.contentWindow.renderSnapshot?.(data);
            frame.src = plugin.snapshot_url;
            body.append(frame);
        }
        body.append(output);
        const time = result.at ? new Date(result.at * 1000).toLocaleString() : 'unknown time';
        const duration = Number.isFinite(result.seconds) ? ` · ${result.seconds.toFixed(2)}s` : '';
        const count = (result.ports || []).length;
        const outputs = ` · ${count} output${count === 1 ? '' : 's'}`;
        $('result-title').textContent = `${displayFunctionName(n.function)} · ${result.step == null ? 'Snapshot' : 'Step ' + result.step} · ${time}${duration}${outputs}`;
        $('result-dialog').showModal();
    }
    catch (e) {
        toast(e.message, true);
    }
}
$('result-close').onclick = () => $('result-dialog').close();
$('result-dialog').onclose = () => {
    resultId = null;
    $('save-view').hidden = true;
    $('result-dialog').classList.remove('cmp-dialog');
};
function inlineInput(n, p, linked, instances) {
    if (linked) {
        const preview = upstreamPreview(instances, linked);
        const value = el('span', 'port-value', preview ? `(${preview})` : '');
        value.title = preview || 'Connected · no current value';
        return value;
    }
    if (n.definition.kind === 'boundary')
        return el('span', 'port-value', n.bindings[p.name] || '');
    let value = n.bindings[p.name] ?? p.default ?? '', type = p.annotation || '';
    const i = el('input', 'port-input-control');
    i.title = p.name + ' · Python expression';
    i.setAttribute('aria-label', 'Inline ' + p.name);
    i.disabled = state.busy;
    i.value = value;
    i.placeholder = 'unbound';
    if (type === 'bool' && ['True', 'False', ''].includes(value)) {
        i.type = 'checkbox';
        i.checked = value === 'True';
        i.onchange = () => safeAction('edit/binding', { id: n.id, input: p.name, expression: i.checked ? 'True' : 'False' });
    }
    else {
        i.onchange = () => safeAction('edit/binding', { id: n.id, input: p.name, expression: i.value });
        i.onkeydown = e => {
            if (e.key === 'Enter')
                i.blur();
        };
    }
    i.onpointerdown = e => e.stopPropagation();
    i.onclick = e => e.stopPropagation();
    return i;
}
let activeEditor, activeModel;
let openingModel = 0, graphTool = 'select';
function inModel() { return document.body.classList.contains('in-model'); }
function architecture() { return inModel() ? $('addon-frame').contentWindow?.architecture : null; }
function syncHistory() {
    $('undo').disabled = inModel() ? !architecture()?.canUndo : state.busy || !state.can_undo;
    $('redo').disabled = inModel() ? !architecture()?.canRedo : state.busy || !state.can_redo;
}
async function createArchitecture(addon) {
    const point = palettePoint();
    const result = await action('meta/create', {dialect: addon.id, name: addon.palette.default_name, options:addon.palette.options, parent:currentScope()?.path, ...point});
    select(result.instance);
    if (addon.palette.options) await action('run', {id:result.instance, cascade:false});
    const node = state.instances.find(n => n.id === result.instance);
    if (node) await openInterior(node);
}
async function openInterior(n) {
    if (n.definition.kind === 'group') return openNested(n);
    if (n.definition.kind !== 'meta') return openBlockCode(n.id);
    const generation = ++openingModel;
    try {
        const view = await request('meta/view', {id:n.definition.scope});
        if (generation !== openingModel || !state.instances.some(item => item.id === n.id)) return;
        const addon = addons.find(item => item.id === view.viewer);
        if (!addon?.viewer_url) throw Error('This architecture viewer is unavailable.');
        showDrawer(null);
        showMenu(false);
        graphTool = tool;
        setTool('select');
        document.body.classList.add('in-model');
        $('architecture').classList.remove('hidden');
        const frame = $('addon-frame');
        frame.onload = () => {
            if (!inModel()) return;
            activeModel = n.id;
            window.dispatchEvent(new Event('graphimo-route'));
            activeEditor = frame.contentWindow.attachModelEditor({...view, canvas:state.viewport_id},
                (current, source) => action('meta/edit/save_model', {
                    id: current.id, revision: current.revision, file_hash: current.file_hash, source
                }), () => action('run', {id:n.id, force:true, cascade:false}), highlightPython,
                data => request('meta/prepare', {id:view.id, ...data}), searchComponents, {
                    scopes: writableLibraries().filter(scope => scope !== 'Canvas'),
                    publish: (item, scope) => request('library/share', {
                        id:view.id, key:item.key, component:item.component, scope
                    })
                });
            activeEditor.refresh(n.runtime, state.busy);
            frame.contentWindow.addEventListener('model-navigation', syncHistory);
            frame.contentWindow.addEventListener('pointerdown', () => showMenu(false));
            syncHistory();
        };
        frame.title = addon.title;
        const viewer = new URL(addon.viewer_url, location.href);
        for (const [key, value] of Object.entries(view.viewer_options || {})) viewer.searchParams.set(key, value);
        frame.src = viewer.href;
        syncHistory();
    } catch (error) { toast(error.message, true); }
}
function exitArchitecture() {
    if (activeEditor?.dirty() && !confirm('Discard unsaved model edits?')) return false;
    if (activeEditor?.dirty()) activeEditor.discard?.();
    activeEditor = activeModel = null;
    window.dispatchEvent(new Event('graphimo-route'));
    openingModel++;
    showMenu(false);
    showDrawer(null);
    document.body.classList.remove('in-model');
    $('architecture').classList.add('hidden');
    $('addon-frame').onload = null;
    $('addon-frame').removeAttribute('src');
    setTool(graphTool);
    void refresh(true);
    transform();
    requestAnimationFrame(drawEdges);
    syncHistory();
}
$('model-back').onclick = $('model-exit').onclick = exitArchitecture;
$('model-fit').onclick = () => architecture()?.fit();
$('model-reset').onclick = () => architecture()?.reset();
$('model-menu').onclick = () => showMenu(false);

async function openNested(n) {
    if (n.definition.kind !== 'group')
        return;
    const old = currentScope();
    const entry = { path: n.definition.scope, owner: old ? old.owner + '/' + n.id : n.id };
    scopes.push(entry);
    try {
        await switchScope();
    }
    catch (e) {
        // A Group whose scope cannot be read must not leave the canvas pointing at
        // a scope it never loaded.
        scopes.pop();
        toast(e.message, true);
        await switchScope();
    }
}
async function switchScope() {
    positions = {};
    pending = null;
    selected = null;
    selectedIds = new Set();
    lastGraph = '';
    lastRev = -1;
    lastInspector = '';
    viewportKey = null;
    initialFitPending = false;
    showDrawer(null);
    await refresh(true);
    window.dispatchEvent(new Event('graphimo-route'));
}
$('scope-back').onclick = async () => {
    scopes.pop();
    await switchScope();
};
function clearSelection() {
    pending = wirePoint = null;
    window.getSelection()?.removeAllRanges();
    select(null);
}

async function resetGroupPorts(side) {
    const scope = currentScope();
    if (!scope || state.busy) return;
    const revision = state.revision;
    const label = side === 'both' ? 'inputs and outputs' : side;
    const confirmed = await ask({
        title: 'Reset group ' + label + '?',
        message: 'Remove these ports and their connections from every use of this group. Internal blocks stay in place. Undo restores the connections.',
        confirmLabel: 'Reset ' + label, danger: true,
    });
    if (!confirmed || currentScope() !== scope) return;
    if (await safeAction('edit/reset_ports', {side, revision})) {
        clearSelection();
        toast('Reset group ' + label + ' · Undo to restore');
    }
}

async function exposeGroupInputs(id) {
    const node = state.instances.find(item => item.id === id);
    const scope = currentScope();
    if (!scope || !node) return;
    const ports = node.definition.inputs;
    if (!ports.length) return toast('This block has no inputs to expose.');
    const data = {id};
    if (ports.every(port => Object.hasOwn(node.bindings, port.name))) {
        const wired = new Set(state.edges.filter(edge => edge.source === 'group_inputs' &&
            edge.target === id).map(edge => edge.input));
        const replace = ports.filter(port => !wired.has(port.name)).map(port => port.name);
        if (!replace.length) return toast('Already connected to Group inputs.');
        if (!await ask({title:'Make this an entry block?', confirmLabel:'Replace bindings',
            message:'Replace the current connections or values for '+replace.join(', ')+' with group inputs?',
            danger:true}) || scope !== currentScope()) return;
        data.replace = node.bindings;
    }
    const result = await safeAction('edit/expose_inputs', data);
    if (result) toast('Group inputs · '+result.inputs.join(', '));
}
async function addGroupInput() {
    const name = await ask({title:'Add group input', value:'features', confirmLabel:'Add input',
        message:'Connect the new port here. Supply its value on the parent graph.'});
    if (name) await safeAction('edit/add_input', {name});
}
async function addGroupOutput() {
    const name = await ask({title:'Add group output', value:'trained', confirmLabel:'Add output',
        message:'Connect a block inside this Group to the new port.'});
    if (name) await safeAction('edit/add_output', {name});
}
async function exposeGroupOutputs(id) {
    const node = state.instances.find(item => item.id === id);
    if (!currentScope() || !node) return;
    if (!node.definition.outputs.length) return toast('This block has no outputs to keep.');
    const result = await safeAction('edit/expose_outputs', {id});
    if (result) toast('Group outputs · ' + result.outputs.join(', '));
}
async function deleteBlocks(ids, confirm = false) {
    if (state.busy || !ids.length) return;
    const blocks = state.instances.filter(n => ids.includes(n.id) && n.definition.kind !== 'boundary');
    if (!blocks.length) return;
    const revision = state.revision;
    const label = blocks.length === 1 ? displayFunctionName(blocks[0].function) : blocks.length + ' blocks';
    if (confirm && !await ask({title:'Delete ' + label + '?', message:'Undo restores the blocks and connections.',
        confirmLabel:blocks.length === 1 ? 'Delete block' : 'Delete blocks', danger:true})) return;
    const result = await safeAction('edit/delete_many', {revision, ids:blocks.map(n => n.id)});
    if (result) {
        pending = wirePoint = null;
        select(null);
        toast('Deleted ' + label + ' · Undo to restore');
    }
}
$('new-group').onclick = async () => {
    const name = await ask({ title: 'Name this Group', message: 'It becomes one Block in this graph, and can be reused.', value: 'preprocessing', confirmLabel: 'Create Group' });
    if (!name)
        return;
    try {
        const point = palettePoint();
        const r = await action('group/create', { name, parent: currentScope()?.path });
        if (point) await action('layout', {id:r.instance, ...point});
        showDrawer(null);
        select(r.instance);
        fit();
    }
    catch {
    }
};
async function groupSelection() {
    if (selectedIds.size < 2 || currentScope()) return;
    const name = await ask({ title: `Group ${selectedIds.size} blocks`, message: 'The Group keeps the crossing inputs and outputs, and becomes one Block here.', value: 'research_pipeline', confirmLabel: 'Create Group' });
    if (!name) return;
    try {
        const result = await action('group/from-selection', { name, ids: [...selectedIds] });
        select(result.instance);
        toast(`Created Group Block from ${result.grouped.length} blocks`);
    } catch { /* action already reports the diagnostic */ }
}
function ensurePresetCatalog() {
    if (presetCatalog !== null || presetCatalogLoading) return;
    presetCatalogLoading = true;
    request('presets').then(value => {
        presetCatalog = value;
        if (category === 'presets') renderLibrary();
    }).catch(e => toast(e.message, true)).finally(() => { presetCatalogLoading = false; });
}
let historyTab = 'runs', historyRuns = [], historyRunsLoaded = false, historyRunsLoading = false;
const historySelectedRuns = new Set();
async function loadHistoryRuns() {
    if (historyRunsLoading) return;
    historyRunsLoading = true;
    try {
        historyRuns = await request('experiments');
        historyRunsLoaded = true;
    } catch {
        historyRuns = [];
        historyRunsLoaded = true;
    } finally {
        historyRunsLoading = false;
        if (category === 'artifacts' && historyTab === 'runs') renderLibrary();
    }
}
const RUN_ADJ = ['brisk', 'calm', 'vivid', 'swift', 'amber', 'crisp', 'bold', 'clear', 'keen', 'warm', 'neat', 'pure', 'solar', 'lunar', 'solid', 'agile'];
const RUN_NOUN = ['comet', 'pulse', 'prism', 'ridge', 'spark', 'orbit', 'vector', 'delta', 'forge', 'drift', 'crest', 'beacon', 'flux', 'nexus', 'scope', 'trail'];
function runDisplayName(run) {
    if (run?.name && String(run.name).trim()) return String(run.name).trim();
    const id = String(run?.id || '000000');
    let h = 0;
    for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
    return `${RUN_ADJ[h % RUN_ADJ.length]}-${RUN_NOUN[(h >>> 4) % RUN_NOUN.length]}-${String(h % 97 + 3).padStart(2, '0')}`;
}
function formatHistoryDay(unixSec) {
    if (!unixSec) return 'Recent';
    const d = new Date(unixSec * 1000);
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    const target = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
    const diffDays = Math.round((today - target) / 86400000);
    if (diffDays === 0) return 'Today';
    if (diffDays === 1) return 'Yesterday';
    if (diffDays > 1 && diffDays < 7) return d.toLocaleDateString(undefined, { weekday: 'long' });
    return d.toLocaleDateString();
}
document.querySelectorAll('#history-tabs button').forEach(btn => {
    btn.onclick = () => {
        historyTab = btn.dataset.historyTab;
        document.querySelectorAll('#history-tabs button').forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
        renderLibrary();
    };
});
async function loadArtifactPage(append = false) {
    if (artifactLoading) return;
    const requestId = ++artifactRequest;
    artifactLoading = true;
    try {
        const page = await request('artifacts', { limit: 64, ...(append && artifactNext ? { cursor: artifactNext } : {}) });
        if (requestId !== artifactRequest) return;
        artifactItems = append ? [...artifactItems, ...(page.items || [])] : (page.items || []);
        artifactNext = page.next_cursor || null;
        artifactLoaded = true;
    }
    catch (e) {
        if (requestId === artifactRequest) toast(e.message, true);
    }
    finally {
        if (requestId === artifactRequest) {
            artifactLoading = false;
            if (category === 'artifacts') renderLibrary();
        }
    }
}
function formatBytes(bytes) {
    const value = Number(bytes);
    if (!Number.isFinite(value) || value < 0) return 'size unavailable';
    if (value < 1024) return `${value} B`;
    const units = ['KiB', 'MiB', 'GiB', 'TiB'];
    let size = value / 1024, index = 0;
    while (size >= 1024 && index < units.length - 1) { size /= 1024; index++; }
    return `${size.toFixed(size < 10 ? 1 : 0)} ${units[index]}`;
}
// Resizing happens in block coordinates: the pointer moves in screen pixels, so
// its delta is divided by the zoom, and the result is snapped to an even pixel.
// The floor and the ceiling are the ones `layout` stores: a size the gesture can
// reach is a size the reload can give back.
let resizeKeyboard = null, resizeSaveTimer = 0, resizeFocusRestore = false;
const snapEven = value => Math.round(value / 2) * 2;
const resizeSize = (width, height) => ({
    width: snapEven(Math.min(RESIZE_MAX.width, Math.max(RESIZE_MIN.width, width))),
    height: snapEven(Math.min(RESIZE_MAX.height, Math.max(RESIZE_MIN.height, height))),
});
function liveNodeSize(id) {
    const card = $('node-' + id);
    // A card that was never resized stores no height: measure what it renders.
    if (nodeSizes[id])
        return { width: nodeSizes[id].width, height: nodeSizes[id].height || card?.offsetHeight || 0 };
    return { width: card?.offsetWidth || CARD_WIDTH, height: card?.offsetHeight || 0 };
}
function applyNodeSize(id, size) {
    nodeSizes[id] = size;
    const card = $('node-' + id);
    if (!card)
        return;
    card.style.width = `${size.width}px`;
    card.style.height = `${size.height}px`;
    card.classList.add('resized');
    const outputWrap = card.querySelector('.node-output-wrap');
    const result = outputWrap?.querySelector('.node-result');
    if (outputWrap && result)
        outputWrap.classList.toggle('has-overflow', result.scrollHeight > result.clientHeight + 2);
    // The size is announced, never painted on the card.
    const cue = card.querySelector('.node-resize .sr-only');
    if (cue)
        cue.textContent = `${Math.round(size.width)} × ${Math.round(size.height)}`;
    drawEdges();
    renderMinimap();
}
function persistNodeSize(id) {
    const size = nodeSizes[id], at = positions[id];
    if (!size || !at)
        return;
    safeAction('layout', { id, x: at.x, y: at.y, width: Math.round(size.width), height: Math.round(size.height) });
}
// Arrow keys can outpace the round trip: save once the burst is over, so the
// last size written is the last size pressed.
function scheduleNodeSizeSave(id) {
    clearTimeout(resizeSaveTimer);
    resizeSaveTimer = setTimeout(() => { resizeSaveTimer = 0; persistNodeSize(id); }, 220);
}
// Which cards show their previous run, and the snapshots already fetched for
// them. Both live outside the render because a card is rebuilt on every state
// push.
const comparing = new Set();
const previousRuns = new Map();

function previousPanel(n, snapshot) {
    const panel = el('div', 'node-compare-panel');
    const when = snapshot.at ? new Date(snapshot.at * 1000).toLocaleTimeString() : 'previous run';
    const seconds = Number.isFinite(snapshot.seconds) ? ` · ${snapshot.seconds.toFixed(2)} s` : '';
    const delta = Number.isFinite(n.runtime?.iteration?.delta_seconds)
        ? ` (${n.runtime.iteration.delta_seconds >= 0 ? '+' : ''}${n.runtime.iteration.delta_seconds.toFixed(2)} s)`
        : '';
    const run = snapshot.run_id ? ` · pipeline ${runLabel(snapshot.run_id)}` : '';
    panel.append(el('div', 'node-compare-head', `Previous · ${when}${seconds}${delta}${run}`));
    const body = el('div', 'node-result node-compare-body');
    // `historical` keeps widgets inert: an old picture must not accept a click
    // that would be sent to the live kernel.
    renderOutputs(body, {
        ...n,
        runtime: {
            ...n.runtime,
            ports: snapshot.ports || [],
            outputs: snapshot.outputs || [],
            reason: '',
            historical: true,
            restored: true,
        },
    });
    if (!body.childNodes.length)
        body.append(el('div', 'hint', 'No captured output in previous run.'));
    panel.append(body);
    return panel;
}

async function toggleComparison(n) {
    if (comparing.has(n.id)) {
        comparing.delete(n.id);
        renderNodes();
        return;
    }
    const previous = n.runtime?.iteration?.previous_id;
    if (!previous)
        return;
    comparing.add(n.id);
    const key = `${n.id}:${previous}`;
    if (!previousRuns.has(key)) {
        try {
            previousRuns.set(key, await request('snapshot', { id: n.id, version: previous }));
        }
        catch (e) {
            comparing.delete(n.id);
            toast(e.message, true);
            return;
        }
    }
    renderNodes();
}

function cardWidgets(outputs) {
    const models = {};
    function visit(id) {
        const model = state.widgets?.[id];
        if (!model || model._esm || Object.hasOwn(models, id)) return;
        models[id] = model;
        for (const child of model.children || [])
            if (typeof child === 'string' && child.startsWith('IPY_MODEL_')) visit(child.slice(10));
    }
    for (const output of outputs || []) visit(output['application/vnd.jupyter.widget-view+json']?.model_id);
    return models;
}

function renderNodes() {
    if (!state || dragging)
        return;
    // A saved size re-renders the card, which replaces the handle; keep the
    // keyboard where the person left it.
    const focusNode = document.activeElement?.classList?.contains('node-resize')
        ? [...nodes.children].find(c => c.contains(document.activeElement))?.id || '' : '';
    const previousCards = new Map([...nodes.children].map(c => [c.id, c]));
    const instances = new Map(state.instances.map(n => [n.id, n]));
    const inputs = new Map();
    for (const edge of state.edges) {
        if (!inputs.has(edge.target)) inputs.set(edge.target, []);
        inputs.get(edge.target).push(edge);
    }
    layoutDefaults(instances, inputs);
    for (const n of state.instances) {
        const p = positions[n.id], d = n.definition, r = n.runtime;
        const existing = previousCards.get('node-' + n.id);
        previousCards.delete('node-' + n.id);
        const incoming = inputs.get(n.id) || [];
        const inputPreviews = incoming.map(e => upstreamPreview(instances, e));
        const cardKey = JSON.stringify([inputPreviews, currentScope()?.owner, n.position, n.definition, n.bindings, n.runtime, n.history.at(-1)?.id, comparing.has(n.id), previousRuns.size, incoming, pending, cardWidgets(r.outputs), !n.runtime.outputs?.some(o => o['application/vnd.jupyter.widget-view+json'] && state.widgets?.[o['application/vnd.jupyter.widget-view+json'].model_id]?._esm) && state.busy]);
        if (existing?.dataset.renderKey === cardKey) {
            existing.classList.toggle('selected', selectedIds.has(n.id));
            existing.style.left = p.x + 'px';
            existing.style.top = p.y + 'px';
            existing.querySelectorAll('.node-run,.port-input-control').forEach(e => e.disabled = state.busy || (e.classList.contains('node-run') && ['blocked', 'disabled'].includes(r.status)));
            continue;
        }
        const card = el('article', 'node' + (selectedIds.has(n.id) ? ' selected' : ''));
        card.id = 'node-' + n.id;
        card.dataset.renderKey = cardKey;
        // A block the current run has not reached yet reads as queued rather than
        // as its previous state: during a run the graph shows the run. A block that
        // already finished keeps its result.
        const shownStatus = state.busy && !['running', 'valid'].includes(r.status) && (state.queued || []).includes(n.id) ? 'queued' : r.status;
        card.dataset.status = shownStatus;
        card.dataset.kind = visualKind(d);
        card.style.left = p.x + 'px';
        card.style.top = p.y + 'px';
        const size = nodeSizes[n.id] || { width: CARD_WIDTH, height: null };
        card.style.width = `${size.width}px`;
        if (size.height) { card.style.height = `${size.height}px`; card.classList.add('resized'); }
        const head = el('div', 'node-header');
        // No role glyph: the role colour lives inside the block itself. The state
        // word stays in the DOM for assistive tech but is never painted.
        // The accessible word is the state that is painted, so the DOM and the
        // screen never disagree.
        const status = ['running', 'error', 'stale', 'blocked', 'disabled', 'queued'].includes(shownStatus) || r.historical ? el('span', 'node-status sr-only') : null;
        if (status)
            status.append(el('span', '', r.historical ? 'historical' : shownStatus));
        const heading = el('div', 'node-heading');
        const title = el('strong', '', displayFunctionName(n.function));
        title.title = n.function;
        heading.append(title);
        if (d.kind === 'meta') {
            title.textContent = displayFunctionName(n.function).replace(/^build_/, '');
            heading.append(el('small', 'meta-caption', 'Architecture · MetaBlock'));
        }
        // What the last rerun changed, and what it cost. Absent until a block has a
        // run with a fingerprint: "not run yet" must not read as "nothing changed".
        if (d.kind !== 'group' && r.iteration?.caption) {
            const previous = r.iteration.previous_id;
            const on = Boolean(previous) && comparing.has(n.id);
            const line = el(
                previous ? 'button' : 'small',
                'node-iteration' + (r.iteration.changed === true ? ' changed' : '') + (on ? ' on' : ''),
                r.iteration.caption,
            );
            const run = r.iteration.run_id ? ` · pipeline run ${runLabel(r.iteration.run_id)}` : '';
            line.title = (r.iteration.tooltip || r.iteration.caption) + run;
            if (previous) {
                line.type = 'button';
                line.setAttribute('aria-expanded', String(on));
                line.addEventListener('pointerdown', e => e.stopPropagation());
                line.addEventListener('click', e => {
                    e.stopPropagation();
                    toggleComparison(n);
                });
            }
            heading.append(line);
        }
        head.append(heading);
        if (status) head.append(status);
        const quick = el('div', 'node-quick');
        const displayName = displayFunctionName(n.function);
        if (d.kind === 'meta' || d.kind === 'group') {
            const openLabel = 'Open ' + d.kind;
            const open = iconButton(el('button', 'node-open'), 'arrow', openLabel);
            open.title = openLabel;
            open.onclick = e => {
                e.stopPropagation();
                openInterior(n);
            };
            quick.append(open);
        }
        if (d.kind === 'boundary') {
            const side = n.id === 'group_inputs' ? 'inputs' : 'outputs';
            const empty = side === 'inputs' ? !d.outputs.length : state.group.return === 'None';
            const reset = button('Reset', () => resetGroupPorts(side), state.busy || empty, 'reset-ports');
            reset.setAttribute('aria-label', 'Reset group ' + side);
            head.append(reset);
        }
        if (!['boundary', 'group'].includes(d.kind)) {
            const run = iconButton(el('button', 'node-run'), 'play', 'Run ' + displayName);
            run.title = 'Run ' + displayName;
            run.disabled = state.busy || ['blocked', 'disabled'].includes(r.status);
            run.addEventListener('pointerdown', e => e.stopPropagation());
            run.addEventListener('click', e => {
                e.stopPropagation();
                safeAction('run', { id: n.id, parallel });
            });
            quick.append(run);
        }
        if (d.kind !== 'meta' && d.kind !== 'boundary') {
            const inspect = iconButton(el('button'), 'code', 'Open code for ' + displayName);
            inspect.onclick = e => { e.stopPropagation(); openBlockCode(n.id); };
            quick.append(inspect);
        }
        if (d.kind !== 'boundary') {
            const remove = iconButton(el('button', 'danger'), 'trash', 'Delete ' + displayName);
            remove.disabled = state.busy;
            remove.onclick = async e => {
                e.stopPropagation();
                await deleteBlocks(selectedIds.has(n.id) ? [...selectedIds] : [n.id], true);
            };
            quick.append(remove);
        }
        head.append(quick);
        card.append(head);
        head.addEventListener('pointerdown', e => {
            if (e.button !== 0 || e.target.closest('button') || tool === 'pan')
                return;
            e.stopPropagation();
            if (e.shiftKey) return;
            if (!selectedIds.has(n.id)) select(n.id, false);
            const ids = selectedIds.has(n.id) ? [...selectedIds] : [n.id];
            const origins = Object.fromEntries(ids.map(id => [id, { ...positions[id] }]));
            gesture = { kind: 'nodes', revision: state.revision, ids, x: e.clientX, y: e.clientY, origins, moved: false };
            dragging = true;
            head.setPointerCapture(e.pointerId);
        });
        card.addEventListener('click', e => {
            if (tool !== 'pan' && !e.target.closest('input,button,select,textarea,.node-result')) {
                if (e.shiftKey) select(n.id, true, true);
                else if (!selectedIds.has(n.id)) select(n.id);
            }
        });
        card.addEventListener('dblclick', e => {
            if (!e.target.closest('.node-header')) return;
            if (d.kind === 'group' || d.kind === 'meta') openInterior(n);
            else openBlockCode(n.id);
        });
        const body = el('div', 'node-body');
        // A block with nothing to hand in or out gets no port row at all: an empty
        // row with a lone `?` reads as a broken port.
        const rows = d.inputs.length || d.outputs.length ? Math.max(d.inputs.length, d.outputs.length) : 0;
        for (let index = 0; index < rows; index++) {
            const row = el('div', 'port-row');
            const input = d.inputs[index], output = d.outputs[index];
            const left = el('div', 'port input'), right = el('div', 'port output');
            if (input) {
                const inputName = el('span', 'port-name', input.name);
                inputName.title = input.name;
                inputName.setAttribute('aria-label', `Input ${input.name}`);
                const linked = incoming.find(e => e.input === input.name);
                left.append(makeHandle(n, 'in', input.name), inputName, inlineInput(n, input, linked, instances));
                if (linked && !pending) {
                    const unlink = el('button', 'unlink', '×');
                    unlink.title = `Disconnect ${displayName} · ${input.name}`;
                    unlink.setAttribute('aria-label', unlink.title);
                    unlink.disabled = state.busy;
                    unlink.onpointerdown = event => event.stopPropagation();
                    unlink.onclick = async event => {
                        event.stopPropagation();
                        if (state.busy || pending) return;
                        try {
                            await action('edit/binding', { id: n.id, input: input.name, expression: '' });
                            toast('Disconnected · Undo to reconnect');
                        } catch { /* action displays the error */ }
                    };
                    left.append(unlink);
                    left.querySelector('.handle').title = 'Show disconnect button';
                }
                const hint = linked ? upstreamPreview(instances, linked) || 'connected' : n.bindings[input.name] ?? input.default ?? 'unbound';
                left.title = `${input.name}: ${input.annotation || 'untyped'} = ${hint}`;
            }
            if (output) {
                const value = r.ports?.[index];
                // An untyped port used to fall back to a lone `?` on the row, which
                // reads as a broken port. Unknown means: show the port name.
                const type = value?.type || output.annotation || '';
                const preview = value?.text;
                const shortType = type ? String(type).split('.').pop() : '';
                const table = value?.table;
                const summary = value?.shape
                    ? `${shortType}·${value.shape.join('×')}`
                    : table
                        ? `${shortType}·${table.total_rows ?? table.rows?.length ?? 0}×${table.columns?.length ?? 0}`
                        : null;
                const qualifiedType = isTypePreview(value);
                // Prefer the live value in the canvas. Port names and backend
                // expressions remain available on hover for diagnostics.
                // The port name is the returned expression, which can be a whole list
                // comprehension: only a short identifier reads as a label on the card.
                const readable = /^[A-Za-z_]\w{0,23}$/.test(output.name || '') ? output.name : d.outputs.length > 1 ? `result ${index + 1}` : 'result';
                // A Group boundary hands names in and out: on `Group inputs` the name is
                // the whole point, the type is context.
                const label = ['boundary','group'].includes(d.kind)
                    ? readable
                    : value?.summary || summary || (preview && preview !== type && !qualifiedType ? preview : shortType || readable);
                const valueLabel = el('span', 'port-value', label);
                const detail = String(value?.summary || preview || output.name || label);
                valueLabel.title = detail;
                valueLabel.dataset.tooltip = detail;
                valueLabel.setAttribute('aria-label', detail);
                right.append(valueLabel, makeHandle(n, 'out', output.name, index));
                right.title = `${type || 'untyped'} · ${output.name}${preview ? ` = ${preview}` : ''}`;
            }
            row.append(left, right);
            body.append(row);
        }
        card.append(body);
        if (n.id === 'group_outputs') {
            card.append(button('+ Group output', () => {
                if (pending?.kind !== 'out') return addGroupOutput();
                const port = pending;
                pending = wirePoint = null;
                safeAction('edit/connect', {source:port.id, output:port.index, target:n.id, append_output:true, input:'new_output'});
                renderNodes();
            }, state.busy, 'add-group-input'), el('small','drop-caption','Drop a block here to keep its outputs'));
        }
        if (n.id === 'group_inputs') {
            const add = button('+ Group input', addGroupInput, state.busy, 'add-group-input');
            card.append(add, el('small','drop-caption','Drop a block here to expose its free inputs'));
        }
        if (r.saved_preview && !currentScope()) {
            const label = button('Saved · not live', () => openSnapshotPreview(n, {id:r.saved_preview}), false, 'saved-label');
            const preview = el('saved-output', 'saved-output node-result');
            preview.node = n;
            card.append(label, preview);
        } else if (d.kind !== 'group' && (r.outputs?.length || r.ports?.some(p => p.shape || p.table) || r.reason)) {
            const outputWrap = el('div', 'node-output-wrap');
            const result = el('div', 'node-result');
            const expand = iconButton(el('button', 'node-expand'), 'fit', 'Open full output');
            expand.onclick = e => {
                e.stopPropagation();
                openResult(n);
            };
            renderOutputs(result, n);
            const cue = el('div', 'node-output-cue');
            cue.append(el('span', '', 'Scroll to explore'), expand);
            outputWrap.append(result, cue);
            card.append(outputWrap);
            // The preview has a fixed viewport. Show the scroll/expand cue only
            // when content actually extends beyond it; measure after insertion.
            requestAnimationFrame(() => {
                if (result.isConnected)
                    outputWrap.classList.toggle('has-overflow', result.scrollHeight > result.clientHeight + 2);
            });
        }
        const previous = r.iteration?.previous_id;
        if (previous && comparing.has(n.id) && previousRuns.has(`${n.id}:${previous}`))
            card.append(previousPanel(n, previousRuns.get(`${n.id}:${previous}`)));
        const resize = el('button', 'node-resize');
        resize.type = 'button';
        resize.setAttribute('aria-label', `Resize ${displayName}`);
        resize.title = 'Resize block: drag, or arrows ±8, Shift ±32, Escape cancels';
        const resizeCue = el('span', 'sr-only');
        resizeCue.setAttribute('aria-live', 'polite');
        resizeCue.setAttribute('aria-atomic', 'true');
        resize.append(resizeCue);
        // The gesture starts from the box the card actually paints. A remembered
        // size can disagree with the rendered one, and that disagreement was the
        // jump on the first pixel of a drag.
        resize.addEventListener('pointerdown', e => {
            if (e.button !== 0)
                return;
            e.preventDefault();
            e.stopPropagation();
            select(n.id, false);
            const box = card.getBoundingClientRect();
            gesture = { kind: 'resize', id: n.id, x: e.clientX, y: e.clientY, origin: { width: box.width / zoom, height: box.height / zoom }, moved: false };
            card.classList.add('resizing');
            resize.setPointerCapture(e.pointerId);
        });
        resize.addEventListener('focus', () => {
            if (resizeFocusRestore && resizeKeyboard?.id === n.id)
                return;
            resizeKeyboard = { id: n.id, ...liveNodeSize(n.id) };
        });
        resize.addEventListener('keydown', e => {
            if (e.key === 'Escape') {
                if (resizeKeyboard?.id !== n.id)
                    return;
                e.preventDefault();
                e.stopPropagation();
                // Cancel: back to the size the handle had when it took focus.
                applyNodeSize(n.id, resizeSize(resizeKeyboard.width, resizeKeyboard.height));
                clearTimeout(resizeSaveTimer);
                resizeSaveTimer = 0;
                persistNodeSize(n.id);
                return;
            }
            const step = e.shiftKey ? 32 : 8;
            const move = { ArrowRight: [step, 0], ArrowLeft: [-step, 0], ArrowDown: [0, step], ArrowUp: [0, -step] }[e.key];
            if (!move)
                return;
            e.preventDefault();
            e.stopPropagation();
            if (resizeKeyboard?.id !== n.id)
                resizeKeyboard = { id: n.id, ...liveNodeSize(n.id) };
            const from = liveNodeSize(n.id);
            applyNodeSize(n.id, resizeSize(from.width + move[0], from.height + move[1]));
            scheduleNodeSizeSave(n.id);
        });
        card.append(resize);
        if (existing)
            existing.replaceWith(card);
        else
            nodes.append(card);
    }
    for (const c of previousCards.values())
        c.remove();
    if (focusNode) {
        const card = [...nodes.children].find(c => c.id === focusNode);
        const handle = card?.querySelector('.node-resize');
        if (handle && document.activeElement !== handle) {
            // Flag the restore so the fresh handle keeps the size the keyboard
            // started from, and Escape still means "the size before the keys".
            resizeFocusRestore = true;
            handle.focus({ preventScroll: true });
            resizeFocusRestore = false;
        }
    }
    requestAnimationFrame(drawEdges);
    renderMinimap();
}
function updateGroupSelectionControl() {
    const control = $('group-selection');

    const nested = Boolean(currentScope());
    const enough = selectedIds.size >= 2;
    const busy = Boolean(state?.busy);
    control.disabled = !enough || nested || busy;
    control.hidden = control.disabled;
}
function select(id, render = true, additive = false) {
    if (additive) {
        if (selectedIds.has(id)) selectedIds.delete(id);
        else if (id) selectedIds.add(id);
    } else {
        selectedIds = new Set(id ? [id] : []);
    }
    selected = selectedIds.values().next().value || null;
    updateGroupSelectionControl();
    if (!selected && drawer === 'inspector') showDrawer(null);
    lastInspector = '';
    if (render)
        renderNodes();
    else
        for (const c of nodes.children)
            c.classList.toggle('selected', selectedIds.has(c.id.slice(5)));
    if (drawer === 'inspector') renderInspector(true);
}
function button(text, handler, disabled = false, cls = '') {
    const b = el('button', cls, text);
    b.disabled = disabled;
    b.addEventListener('click', handler);
    return b;
}
function importedModuleSourceDetails(n) {
    const details = el('details', 'imported-module-details');
    const summary = el('summary', 'imported-module-summary', 'Show full module source');
    const source = el('pre', 'imported-code-source imported-module-source', 'Expand to load the module source.');
    source.setAttribute('aria-label', `Full Python module source for ${n.function}`);
    details.append(summary, source);
    let loading = false, loaded = false;
    details.addEventListener('toggle', async () => {
        if (!details.open || loading || loaded) return;
        loading = true;
        source.textContent = 'Loading module source…';
        try {
            const result = await request('source/module', {
                id: n.id,
                ...(currentScope() ? { scope: currentScope().path } : {}),
            });
            source.textContent = result.source;
            summary.textContent = `Full module · ${result.source_path}`;
            details.dataset.entry = result.entry;
            loaded = true;
        }
        catch (error) {
            source.textContent = error.message || 'Could not load module source.';
        }
        finally {
            loading = false;
        }
    });
    return details;
}
function renderInspector(force = false) {
    const n = state?.instances.find(x => x.id === (codeTarget || selected));
    if (drawer !== 'inspector') return;
    if (!n) { showDrawer(null); return; }
    if (!force && $('inspector-content').contains(document.activeElement) && document.activeElement.matches('textarea'))
        return;
    const key = JSON.stringify([n.id, n.function, n.definition.source, n.runtime.status, state.busy]);
    if (!force && key === lastInspector)
        return;
    lastInspector = key;
    $('inspector-title').textContent = 'Code';
    const c = $('inspector-content');
    c.replaceChildren();
    if (n.definition.kind === 'boundary') {
        c.append(el('p', 'hint code-message', 'Group boundary code is defined by the group interface.'));
        return;
    }
    if (n.definition.imported) {
        if (n.definition.kind === 'group' && n.definition.source) {
            const copyMessage = n.definition.editable_copy
                ? `Project-local Group copy from ${n.definition.source_path || 'an imported module'}. The original module is unchanged.`
                : `This Group comes from ${n.definition.source_path || 'an imported module'}. Create a project-local copy to edit it without changing the original.`;
            c.append(el('p', 'hint code-message', copyMessage));
            const source = el('pre', 'imported-code-source', n.definition.source);
            source.setAttribute('aria-label', `Python source for ${n.function}`);
            c.append(source);
            c.append(importedModuleSourceDetails(n));
            if (!n.definition.editable_copy) {
                c.append(button('Create editable copy', async () => {
                    try {
                        codeTarget = n.id;
                        await action('edit/fork', { id: n.id });
                        renderInspector(true);
                    } catch { /* action already reports the diagnostic */ }
                }, state.busy, 'primary'));
            }
            c.append(button('Open group', () => openNested(n), false, 'primary'));
            return;
        }
        if (!n.definition.editable_copy) {
            c.append(el('p', 'hint code-message', `This block is defined in ${n.definition.source_path || 'an imported module'}. Create a project-local copy to edit it without changing the original.`));
            c.append(importedModuleSourceDetails(n));
            c.append(button('Create editable copy', async () => {
                try {
                    codeTarget = n.id;
                    await action('edit/fork', { id: n.id });
                    renderInspector(true);
                } catch { /* action already reports the diagnostic */ }
            }, state.busy, 'primary'));
            return;
        }
    }
    if (n.definition.imported)
        c.append(importedModuleSourceDetails(n));
    const source = n.definition.source.startsWith('# graphimo:node') ? n.definition.source : '# graphimo:node\n' + n.definition.source;
    const sourceFunctionName = n.definition.imported ? (n.definition.entry || n.function) : n.function;
    const functionLabel = el('div', 'code-function-label', displayFunctionName(n.function));
    functionLabel.title = sourceFunctionName;
    const wrapButton = el('button', 'code-wrap-toggle', 'Wrap');
    wrapButton.setAttribute('aria-pressed', 'true');
    if (!n.definition.imported && !currentScope()) {
        functionLabel.append(button('Rename', async () => {
            const name = await ask({title:'Rename Python function', value:n.function,
                message:'Updates all blocks using this function.', confirmLabel:'Rename'});
            if (!name || name === n.function || !editor.isConnected) return;
            if (!/^[A-Za-z_]\w*$/.test(name)) return toast('Enter a Python identifier.', true);
            editor.value = editor.value.replace(/^(\s*(?:async\s+)?def\s+)\w+/m, (_, prefix) => prefix + name);
            editor.dispatchEvent(new Event('input'));
        }));
    }
    functionLabel.append(wrapButton);
    const shell = el('div', 'code-editor-shell');
    shell.classList.add('wrapped');
    const gutter = el('div', 'code-line-numbers');
    const highlight = el('div', 'code-highlight');
    const editor = el('textarea', 'block-code-editor');
    const paintCode = () => {
        const source = editor.value;
        const context = document.createElement('canvas').getContext('2d');
        context.font = getComputedStyle(editor).font;
        const charWidth = Math.max(1, context.measureText('M').width);
        const columns = Math.max(1, Math.floor((editor.clientWidth - 28) / charWidth));
        const numbers = [];
        for (const [index, line] of source.split('\n').entries()) {
            const visualRows = shell.classList.contains('wrapped') ? Math.max(1, Math.ceil(line.length / columns)) : 1;
            numbers.push(String(index + 1));
            for (let row = 1; row < visualRows; row++) numbers.push('');
        }
        gutter.textContent = numbers.join('\n');
        highlight.innerHTML = highlightPython(source) + (source.endsWith('\n') ? ' ' : '');
    };
    const syncCodeScroll = () => {
        highlight.style.transform = `translate(${-editor.scrollLeft}px, ${-editor.scrollTop}px)`;
        gutter.scrollTop = editor.scrollTop;
    };
    editor.setAttribute('aria-label', 'Python code for ' + n.function);
    editor.spellcheck = false;
    editor.disabled = state.busy;
    editor.value = source;
    editor.wrap = 'soft';
    editor.addEventListener('scroll', syncCodeScroll, { passive: true });
    wrapButton.addEventListener('click', () => {
        const wrapped = shell.classList.toggle('wrapped');
        wrapButton.setAttribute('aria-pressed', String(wrapped));
        editor.wrap = wrapped ? 'soft' : 'off';
        paintCode();
        syncCodeScroll();
    });
    codeSaved = source;
    const draftKey = 'graphimo-draft:' + viewportKey + ':' + n.id;
    editor.dataset.draftKey = draftKey;
    $('code-status').textContent = 'Saved';
    try {
        const draft = JSON.parse(localStorage.getItem(draftKey));
        if (draft && draft.text !== source && draft.base === source) {
            editor.value = draft.text;
            $('code-status').textContent = 'Recovered draft';
        } else if (draft && draft.text !== source) {
            localStorage.setItem(draftKey + ':conflict:' + crypto.randomUUID(), draft.text);
            localStorage.removeItem(draftKey);
        }
        for (const key of Object.keys(localStorage)) {
            if (!key.startsWith(draftKey + ':conflict:')) continue;
            const recovery = el('details', 'draft-recovery');
            const previous = el('textarea');
            previous.readOnly = true;
            previous.setAttribute('aria-label', 'Previous local draft');
            previous.value = localStorage.getItem(key);
            recovery.append(el('summary', '', 'Source changed · Review local draft'), previous,
                button('Select text', () => previous.select()),
                button('Discard draft', async () => {
                    if (!await ask({title:'Discard this local draft?', confirmLabel:'Discard'})) return;
                    localStorage.removeItem(key);
                    recovery.remove();
                }));
            c.append(recovery);
        }
    } catch { /* storage unavailable */ }
    $('code-run').disabled = state.busy || ['blocked', 'disabled'].includes(n.runtime.status);
    editor.addEventListener('input', () => {
        paintCode();
        try {
            if (editor.value === codeSaved) localStorage.removeItem(draftKey);
            else localStorage.setItem(draftKey, JSON.stringify({base:codeSaved, text:editor.value}));
        } catch { toast('Draft storage unavailable', true); }
        $('code-status').textContent = 'Unsaved';
        if (codeSaveTimer) clearTimeout(codeSaveTimer);
        codeSaveTimer = setTimeout(() => { codeSaveTimer = null; void saveBlockCode(); }, 600);
    });
    editor.addEventListener('blur', () => {
        if (codeSaveTimer) {
            clearTimeout(codeSaveTimer);
            codeSaveTimer = null;
            void saveBlockCode();
        }
    });
    editor.addEventListener('keydown', e => {
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
            e.preventDefault();
            if (codeSaveTimer) clearTimeout(codeSaveTimer);
            codeSaveTimer = null;
            void saveBlockCode();
        }
        if (e.key === 'Tab') {
            e.preventDefault();
            const start = editor.selectionStart, end = editor.selectionEnd;
            editor.setRangeText('    ', start, end, 'end');
            editor.dispatchEvent(new Event('input', { bubbles: true }));
        }
    });
    const status = el('div', 'code-editor-status', 'Ln 1, Col 1 · Python · 4 spaces');
    const updateCursorStatus = () => {
        const before = editor.value.slice(0, editor.selectionStart);
        const lines = before.split('\n');
        status.textContent = `Ln ${lines.length}, Col ${lines.at(-1).length + 1} · Python · 4 spaces`;
    };
    editor.addEventListener('keyup', updateCursorStatus);
    editor.addEventListener('click', updateCursorStatus);
    editor.addEventListener('input', updateCursorStatus);
    shell.append(gutter, highlight, editor);
    c.append(functionLabel, shell, status);
    paintCode();
    syncCodeScroll();
}

function highlightPython(source) {
    const escape = value => value.replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
    const token = /(#.*$|"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|@[A-Za-z_]\w*|\b(?:async|await|and|as|assert|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield|True|False|None)\b|\b\d+(?:\.\d+)?\b)/gm;
    let html = '', last = 0, match;
    while ((match = token.exec(source))) {
        html += escape(source.slice(last, match.index));
        const value = match[0];
        const kind = value.startsWith('#') ? 'comment' : value.startsWith('"') || value.startsWith("'") ? 'string' : value.startsWith('@') ? 'decorator' : /^\d/.test(value) ? 'number' : 'keyword';
        html += `<span class="syntax-${kind}">${escape(value)}</span>`;
        last = token.lastIndex;
    }
    return html + escape(source.slice(last));
}

async function saveBlockCode() {
    const editor = $('inspector-content').querySelector('.block-code-editor');
    const n = state?.instances.find(x => x.id === codeTarget);
    if (!editor || !n || editor.value === codeSaved) return;
    const generation = ++codeSaveGeneration;
    const source = editor.value;
    $('code-status').textContent = 'Saving…';
    try {
        await action('edit/function', { name: n.function, instance_id: n.id, source, expected_source: codeSaved });
        if (generation !== codeSaveGeneration) return;
        try {
            const key = editor.dataset.draftKey;
            const draft = JSON.parse(localStorage.getItem(key));
            if (draft?.text === source) localStorage.removeItem(key);
            else if (draft?.base === codeSaved) localStorage.setItem(key, JSON.stringify({...draft, base:source}));
        } catch { /* disk save succeeded */ }
        if (!editor.isConnected) return;
        codeSaved = source;
        if (editor.value !== source) return;
        $('code-status').textContent = 'Saved';
    }
    catch (error) {
        if (generation === codeSaveGeneration) {
            $('code-status').textContent = 'Error';
            toast('Could not save block code: ' + error.message, true);
        }
    }
}

async function openBlockCode(id) {
    const n = state?.instances.find(x => x.id === id);
    if (!n) return;
    selected = id;
    selectedIds = new Set([id]);
    codeTarget = id;
    lastInspector = '';
    showDrawer('inspector');

    // Opening source is an explicit request to edit this block. Imported
    // Python nodes get a project-local copy first; their package/module source
    // remains untouched and the copied function is immediately editable.
    if (n.definition.imported && n.definition.kind === 'node' && !n.definition.editable_copy) {
        $('inspector-content').replaceChildren(el('p', 'hint code-message', 'Preparing a local editable copy…'));
        try {
            await action('edit/fork', { id });
        } catch {
            return;
        }
    }

    renderNodes();
    renderInspector(true);
    const editor = $('inspector-content').querySelector('.block-code-editor');
    if (editor) {
        editor.focus();
        requestAnimationFrame(() => {
            editor.scrollLeft = 0;
            editor.scrollTop = 0;
            editor.dispatchEvent(new Event('scroll'));
        });
    }
}
async function placeControl(label, expression) {
    if (!state || state.busy) return;
    const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
    const name = `${slug}_${Date.now().toString(36)}`;
    const block = `# graphimo:node\ndef ${name}():\n    import ipywidgets as w\n    return ${expression}\n\n\n`;
    const source = state.source || '';
    const marker = currentScope() ? source.indexOf('# graphimo:group') : source.search(/^if __name__\s*==/m);
    if (marker < 0) {
        toast('Cannot place a control in this scope.', true);
        return;
    }
    const point = local((innerWidth - (drawer ? $(drawer).offsetWidth : 0)) / 2, innerHeight / 2);
    showDrawer(null);
    try {
        await action('edit/source', { source: source.slice(0, marker) + block + source.slice(marker) });
        const result = await action('edit/add', { function: name, x: point.x, y: point.y });
        select(result.id);
        if (!currentScope()) await action('run', {id:result.id, cascade:false});
    }
    catch {
        // action() already reports the service error to the user.
    }
}
const olderSnapshots = new Map();
function writableLibraries() {
    return Object.keys(libraries).filter(scope => !scope.startsWith('Addon · '));
}
function renderLibrary() {
    const q = $('search').value.toLowerCase(), list = $('components');
    if (renderedLibraryCategory !== category) {
        list.scrollTop = 0;
        renderedLibraryCategory = category;
    }
    if (category === 'all') {
        renderPalette();
        return;
    }
    list.replaceChildren();
    if (category === 'artifacts') {
        if (historyTab === 'files') {
            if (!artifactLoaded && !artifactLoading) void loadArtifactPage();
            const refreshArtifacts = button(artifactLoading ? 'Loading…' : 'Refresh files', () => loadArtifactPage(false), artifactLoading, 'artifact-refresh');
            list.append(refreshArtifacts);
            const matchingArtifacts = artifactItems.filter(item => `${item.artifact_id} ${item.kind}`.toLowerCase().includes(q));
            for (const artifact of matchingArtifacts) {
                const card = el('div', 'artifact-record');
                const fullId = artifact.artifact_id || 'Unknown artifact';
                const visibleId = fullId.length > 24 ? `${fullId.slice(0, 12)}…${fullId.slice(-8)}` : fullId;
                const id = el('div', 'artifact-id', visibleId);
                id.title = fullId;
                id.setAttribute('aria-label', `Artifact ID ${fullId}`);
                id.tabIndex = 0;
                const pins = Array.isArray(artifact.pins) && artifact.pins.length ? ' · pinned' : '';
                const detail = el('small', '', `${artifact.kind || 'artifact'} · ${formatBytes(artifact.size_bytes)}${pins}`);
                const created = artifact.created_unix ? new Date(artifact.created_unix * 1000).toLocaleString() : 'Date unavailable';
                const copy = button('Copy ID', async () => {
                    try { await navigator.clipboard.writeText(fullId); toast('Artifact ID copied'); }
                    catch { window.getSelection().selectAllChildren(id); toast('ID selected · use Copy'); }
                });
                card.append(detail, copy, id, el('small', '', created));
                list.append(card);
            }
            if (artifactLoading && !artifactItems.length) list.append(el('p', 'hint', 'Loading files…'));
            else if (!matchingArtifacts.length) list.append(el('p', 'hint', q ? 'No matching files' : 'No stored files yet.'));
            if (artifactNext) list.append(button(artifactLoading ? 'Loading…' : 'Load more files', () => loadArtifactPage(true), artifactLoading, 'artifact-more'));
            return;
        }

        if (!historyRunsLoaded && !historyRunsLoading) void loadHistoryRuns();
        const matchingRuns = historyRuns.filter(r =>
            `${runDisplayName(r)} ${r.name || ''} ${r.status || ''} ${r.id || ''}`.toLowerCase().includes(q));
        let lastDay = '';
        let dayGroup = null;
        for (const run of matchingRuns) {
            const day = formatHistoryDay(run.started);
            if (day !== lastDay) {
                lastDay = day;
                list.append(el('div', 'history-day-label', day));
                dayGroup = el('div', 'history-run-list');
                list.append(dayGroup);
            }
            const selectedOrder = [...historySelectedRuns].indexOf(run.id);
            const isSelected = selectedOrder !== -1;
            const card = el('button', 'history-run-card' + (isSelected ? ' is-selected' : ''));
            card.type = 'button';
            if (isSelected) card.dataset.tone = String(selectedOrder % 3);
            card.setAttribute('aria-pressed', String(isSelected));
            card.onclick = () => {
                if (historySelectedRuns.has(run.id)) historySelectedRuns.delete(run.id);
                else historySelectedRuns.add(run.id);
                renderLibrary();
            };
            const check = el('span', 'history-run-check', isSelected ? '✓' : '');
            const info = el('div', 'history-run-info');
            info.append(el('span', 'history-run-title', runDisplayName(run)));
            const meta = el('span', 'history-run-meta');
            const hhmm = run.started ? new Date(run.started * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '--:--';
            const dur = Number.isFinite(run.seconds) ? `${run.seconds.toFixed(1)} s` : (Number.isFinite(run.duration) ? `${run.duration.toFixed(1)} s` : null);
            const failed = run.status === 'error' || run.status === 'failed' || run.status === 'interrupted';
            if (failed) {
                meta.append(document.createTextNode(`${hhmm} · `), el('span', 'history-run-fail', 'Failed'), document.createTextNode(dur ? ` after ${dur}` : ''));
            } else {
                const outs = Number.isFinite(run.outputs) ? ` · ${run.outputs} output${run.outputs === 1 ? '' : 's'}` : '';
                meta.textContent = `${hhmm}${dur ? ' · ' + dur : ''}${outs}`;
            }
            info.append(meta);
            card.append(check, info);
            dayGroup.append(card);
        }
        if (historyRunsLoading && !historyRuns.length) list.append(el('p', 'hint', 'Loading runs…'));

        list.append(el('div', 'artifact-section-title', 'Run snapshots'));
        let matches = 0;
        for (const n of state?.instances || []) {
            const byName = `${n.function} ${displayFunctionName(n.function)}`.toLowerCase().includes(q);
            const previous = n.history_before && olderSnapshots.get(n.id);
            const current = previous && previous.anchor === n.history_before;
            const records = current ? [...previous.items, ...n.history] : n.history;
            const before = current ? previous.before : n.history_before;
            const history = byName ? records : records.filter(record =>
                [record.run_id, record.id].some(id => id?.toLowerCase().includes(q)));
            if (!history.length && !before) continue;
            matches++;
            const entry = el('div', 'artifact-entry');
            const expanded = artifactExpanded === n.id;
            const displayName = displayFunctionName(n.function);
            const b = button(`${displayName} · ${history.length} snapshots`, () => {
                artifactExpanded = expanded ? null : n.id;
                renderLibrary();
            }, false, 'component');
            b.setAttribute('aria-expanded', String(expanded));
            b.prepend(icon('history'));
            entry.append(b);
            if (expanded) {
                for (const snapshot of [...history].reverse()) {
                    const when = snapshot.at ? new Date(snapshot.at * 1000).toLocaleString() : 'Unknown time';
                    const duration = Number.isFinite(snapshot.seconds) ? ` · ${snapshot.seconds.toFixed(2)}s` : '';
                    const count = (snapshot.ports || []).length;
                    const outputs = snapshot.step != null ? ' · Step ' + snapshot.step : ` · ${count} output${count === 1 ? '' : 's'}`;
                    const restore = snapshot.attachment ? ' · '+snapshot.attachment.name : snapshot.restorable ? '' : ' · preview only';
                    const run = snapshot.run_id
                        ? `Run ${runLabel(snapshot.run_id)} · `
                        : snapshot.id ? `Snapshot ${snapshot.id.slice(0, 8)} · ` : '';
                    const item = button(`${run}${when}${outputs}${duration}${restore}`, () => openSnapshotPreview(n, snapshot), false, 'artifact-snapshot');
                    item.setAttribute('aria-label', `Open snapshot ${displayName} ${when} · ${run}${outputs}`);
                    item.title = `${snapshot.id || 'Snapshot'} · ${snapshot.reason || `${displayName} · ${when}`}`;
                    entry.append(item);
                }
                if (before) entry.append(button('Older snapshots', async event => {
                    const target = event.currentTarget;
                    target.disabled = true;
                    try {
                        const page = await request('history', { id: n.id, before });
                        if (!target.isConnected) return;
                        olderSnapshots.set(n.id, { anchor: n.history_before, before: page.before,
                            items: [...page.items, ...(current ? previous.items : [])] });
                        renderLibrary();
                    } catch (error) {
                        target.disabled = false;
                        toast(error.message, true);
                    }
                }, false, 'artifact-more'));
            }
            list.append(entry);
        }
        if (!matches) list.append(el('p', 'hint', q ? 'No matching snapshots' : 'Run a block to create result snapshots.'));
        if (!currentScope()) {
            const compareWrap = el('div', 'history-compare-wrap');
            const nSel = historySelectedRuns.size;
            const cta = button(nSel >= 2 ? `Compare ${nSel} runs` : 'Compare runs', () => openExperiments([...historySelectedRuns]), false, 'history-compare-cta');
            cta.setAttribute('aria-label', 'Compare runs');
            compareWrap.append(cta);
            list.append(compareWrap);
        }
        return;
    }
    if (category === 'presets') {
        ensurePresetCatalog();
        for (const preset of presetCatalog || []) {
            const stages = preset.stages || [];
            const steps = stages.flat();
            if (![preset.name, preset.description, preset.requirements, ...steps].join(' ').toLowerCase().includes(q)) continue;
            const card = el('details', 'preset-card');
            const title = el('summary');
            title.append(el('strong', '', preset.name), el('small', 'preset-requirements', preset.requirements));
            card.append(title, el('p', 'preset-description', preset.description));
            if (steps.length) {
                const flow = el('ol', 'pipeline-steps');
                for (const stage of stages) {
                    const row = el('li');
                    for (const name of stage) row.append(el('span', '', name.replaceAll('_', ' ')));
                    flow.append(row);
                }
                card.append(flow);
            }
            const add = button(steps.length ? 'Add ' + steps.length + ' blocks' : 'Add pipeline', async () => {
                add.disabled = true;
                try {
                    const bottom = Math.max(0, ...state.instances.map(n =>
                        positions[n.id].y + Math.max(200, $('node-' + n.id)?.offsetHeight || 0)));
                    const result = await request('presets/install', {id:preset.id, top:bottom + 100});
                    await refresh(true);
                    showDrawer(null);
                    if (result.ids?.[0]) select(result.ids[0]);
                    requestAnimationFrame(() => { fit(false); saveViewport(); });
                    toast(preset.name + ' added');
                } catch (e) { toast(e.message, true); }
                finally { add.disabled = false; }
            }, state?.busy || !!currentScope(), 'preset-install');
            add.prepend(icon('plus'));
            card.append(add);
            list.append(card);
        }
        if (!list.children.length) list.append(el('p','hint', presetCatalog ? 'No matching pipeline' : 'Loading pipelines…'));
        if (currentScope()) list.prepend(el('p','hint','Return to the main canvas to add a pipeline.'));
        return;
    }
    if (category === 'controls') {
        for (const [label, [expression]] of Object.entries(PALETTE_CONTROLS)) {
            if (!label.toLowerCase().includes(q)) continue;
            const b = button(label, () => placeControl(label, expression), state?.busy, 'component');
            b.setAttribute('aria-label', `Place control · ${label}`);
            b.title = `Place ${label} control`;
            b.prepend(icon('control'));
            list.append(b);
        }
    }
    for (const d of state?.definitions || []) {
        const kind = d.kind === 'group' ? 'presets' : d.kind === 'meta' ? 'meta' : isControl(d) ? 'controls' : 'nodes';
        if (kind !== category) continue;
        if (!d.name.toLowerCase().includes(q))
            continue;
        const b = el('button', 'component');
        b.append(icon(roleIcon(visualKind(d))), el('span', '', d.name), icon('plus', 'component-add'));
        b.setAttribute('aria-label', `Add ${d.name}`);
        b.title = d.diagnostic || d.source;
        b.disabled = state.busy;
        b.addEventListener('click', async () => {
            const p = local((innerWidth - (drawer ? $(drawer).offsetWidth : 0)) / 2, innerHeight / 2);
            showDrawer(null);
            try {
                const r = await action('edit/add', { function: d.name, x: p.x, y: p.y });
                select(r.id);
            }
            catch {
            }
        });
        list.append(b);
    }
    if (!list.childElementCount) list.append(el('p', 'hint', q ? 'No matching components' : 'No components in this category yet.'));
}
// The run says what it is doing. Starting the kernel is the long silent part of a
// cold run, so the phase comes from the server and the counts from the queue it
// published before the kernel was touched.
function showRunState() {
    const label = $('run-state');
    if (!state.busy) {
        label.classList.add('hidden');
        label.textContent = '';
        return;
    }
    const queued = state.queued || [];
    const done = queued.filter(id => state.instances.find(n => n.id === id)?.runtime.status === 'valid').length;
    const text = state.phase === 'running' && queued.length
        ? `running ${Math.min(done + 1, queued.length)} of ${queued.length}`
        : (state.phase || 'running');
    label.classList.remove('hidden');
    if (label.textContent !== text)
        label.textContent = text;
}
// ─── The add-block palette ──────────────────────────────────────────────────
// Adding a block is a search, not a list. One query filters on the block name,
// its family and its description; the keyboard alone selects and places. Only
// the types the engine can really create are offered here: a node of the graph,
// a widget control or a group.
let addons = [], libraries = {}, collectionMode = false;
const PALETTE_FAMILIES = { function: 'Function', control: 'Control', group: 'Group', metablock: 'MetaBlock' };
const PALETTE_CONTROLS = {
    Slider: ['w.FloatSlider(value=0.5, min=0, max=1)', 'Float slider 0–1, returns the live value.'],
    'Range Slider': ['w.IntRangeSlider(value=(25, 75), min=0, max=100, description="Range")', 'Integer range slider 0–100.'],
    'Number Input': ['w.IntText(value=0, description="Number")', 'Integer field for a fixed number.'],
    Select: ['w.Dropdown(options=["A", "B"])', 'Dropdown with two options.'],
    Checkbox: ['w.Checkbox(value=True)', 'Boolean toggle.'],
    'Text Input': ['w.Text(value="")', 'Free-text field.'],
    'Run Trigger': ['w.Button(description="Run", button_style="primary")', 'Button that triggers a run.'],
};
const PALETTE_SECTIONS = [
    { id: 'control', title: 'Controls', hint: '' },
    { id: 'function', title: 'Functions', hint: 'No graph function yet.' },
    { id: 'metablock', title: 'MetaBlocks', hint: '' },
    { id: 'group', title: 'Groups', hint: 'Right-click two selected blocks to group them.' },
];
const canvasAddons = new Map();
let paletteActive = 0, paletteVisible = [];
const paletteCollapsed = new Set();

function paletteDocLine(source) {
    // The definition source travels with the state, so a docstring is readable
    // here without touching the engine.
    const match = /def\s+[^()]*\([\s\S]*?\)\s*(?:->\s*[^:\n]+)?:\s*(?:\n\s*)?("""|''')([\s\S]*?)\1/.exec(source || '');
    return match ? (match[2].trim().split('\n')[0] || '').trim() : '';
}
function paletteSignature(d) {
    const inputs = (d.inputs || []).map(port => port.name).join(', ');
    // An output port without an annotation only carries its return expression,
    // which is too long for a card: say `value` instead of inventing a type.
    const outputs = (d.outputs || []).map(port => port.annotation || 'value');
    return `(${inputs}) → ${outputs.length ? outputs.join(', ') : 'None'}`;
}
function palettePlural(count, word) {
    return `${count} ${word}${count === 1 ? '' : 's'}`;
}
function paletteDescription(d, family) {
    const doc = paletteDocLine(d.source);
    if (doc)
        return doc;
    if (d.diagnostic)
        return d.diagnostic;
    if (d.imported && d.source_path)
        return `Imported from ${d.source_path}`;
    const ports = `${palettePlural((d.inputs || []).length, 'input')} · ${palettePlural((d.outputs || []).length, 'output')}`;
    return `${PALETTE_FAMILIES[family]} block · ${ports}`;
}
function palettePoint() {
    const center = local(innerWidth / 2, innerHeight / 2);
    const origin = { x: center.x - CARD_WIDTH / 2, y: center.y - 75 };
    const occupied = [...nodes.children].map(card => ({
        x: card.offsetLeft, y: card.offsetTop, w: card.offsetWidth, h: card.offsetHeight,
    }));
    const gap = 30;
    const clampToGrid = value => grid ? Math.round(value / GRID_STEP) * GRID_STEP : value;
    const candidates = [origin];
    for (const box of occupied) {
        candidates.push({x:box.x, y:box.y + box.h + gap}, {x:box.x, y:box.y - 150 - gap},
            {x:box.x + box.w + gap, y:box.y}, {x:box.x - CARD_WIDTH - gap, y:box.y});
    }
    const distance = p => Math.hypot(p.x - origin.x, p.y - origin.y);
    return candidates.sort((a,b) => distance(a) - distance(b))
        .map(p => ({x:clampToGrid(p.x), y:clampToGrid(p.y)}))
        .find(p => occupied.every(box => p.x >= box.x + box.w + 12 || p.x + CARD_WIDTH + 12 <= box.x
            || p.y >= box.y + box.h + 12 || p.y + 162 <= box.y));
}
async function palettePlaceDefinition(d) {
    const p = palettePoint();
    const r = await action('edit/add', { function: d.name, x: p.x, y: p.y });
    select(r.id);
}
function paletteEntries() {
    const entries = [];
    for (const d of state?.definitions || []) {
        if (d.kind === 'meta') continue;
        const family = d.kind === 'group' ? 'group' : isControl(d) ? 'control' : 'function';
        entries.push({
            key: `${family}:${d.name}`,
            family,
            name: displayFunctionName(d.name),
            signature: paletteSignature(d), preview:d.source,
            description: paletteDescription(d, family),
            place: () => palettePlaceDefinition(d),
        });
    }
    if ($('search').value.trim()) for (const [label, [expression, description]] of Object.entries(PALETTE_CONTROLS)) {
        entries.push({key: 'control:' + label, family:'control', name:label, signature:'', description, place:() => placeControl(label, expression)});
    }
    if (!currentScope()) for (const [scope, names] of Object.entries(libraries)) for (const name of names) {
        if (state?.definitions.some(d => d.name === name)) continue;
        const add = async linked => {
            const result = await action('library/add', {name, scope, linked, ...palettePoint()});
            select(result.id);
        };
        const entry = {key: scope + ':' + name, scope, family: 'function', name: displayFunctionName(name),
            signature: '', description: scope + ' · Independent copy', place: () => add(false)};
        if (scope.startsWith('Project · ')) entries.push({...entry, key: 'link:' + entry.key,
            signature: 'import ' + name, description: scope + ' · Shared import', place: () => add(true)});
        entries.push(entry);
    }
    for (const addon of addons) {
        if (!addon.palette) continue;
        for (const palette of [addon.palette, ...(addon.palette.variants || [])]) {
            const key = palette === addon.palette ? addon.id : addon.id + ':' + palette.default_name;
            if (addon.viewer_url) {
                entries.push({...palette, key, family:'metablock', place:() => createArchitecture({...addon, palette})});
            } else if (canvasAddons.has(addon.id)) {
                entries.push({...palette, key, family:'metablock', place:() => canvasAddons.get(addon.id).place(palette, palettePoint())});
            }
        }
    }
    return entries;
}
function paletteSections(query) {
    const q = query.trim().toLowerCase();
    const entries = searchComponents(paletteEntries()
        .filter(e => q || e.family !== 'control')
        .map(e => ({...e, category:PALETTE_FAMILIES[e.family]})), q);
    const sections = PALETTE_SECTIONS.map(section => ({
        ...section,
        entries: entries.filter(entry => entry.family === section.id),
    }));
    return sections.filter(s => s.entries.length);
}
function paletteCard(entry, indexable, showFamily) {
    const card = el('button', 'palette-card');
    card.type = 'button';
    card.disabled = state.busy;
    card.dataset.paletteEntry = entry.key;
    card.dataset.family = entry.family;
    if (entry.scope) card.dataset.scope = entry.scope;
    if (entry.preview) card.title = entry.preview;
    card.dataset.index = String(indexable ? paletteVisible.length : -1);
    card.setAttribute('aria-label', `${entry.name} · ${PALETTE_FAMILIES[entry.family]} · ${entry.description}`);
    const body = el('span', 'palette-body');
    body.append(el('span', 'palette-name', entry.name), el('code', 'palette-signature', entry.signature), el('span', 'palette-description', entry.description));
    const badge = el('span', 'palette-dot');
    badge.append(icon(entry.family === 'function' ? 'code' : entry.family));
    card.append(badge, body);
    // The section already names the family; only a mixed list spells it out.
    if (showFamily)
        card.append(el('span', 'palette-family', PALETTE_FAMILIES[entry.family]));
    if (indexable) {
        paletteVisible.push(entry);
        card.addEventListener('pointerenter', () => {
            paletteActive = Number(card.dataset.index);
            paletteHighlight();
        });
    }
    card.addEventListener('click', () => {
        closePalette();
        Promise.resolve(entry.place()).catch(() => {
            // action() already reports the service error to the user.
        });
    });
    return card;
}
function paletteHighlight(scroll = false) {
    for (const card of $('palette-sections').querySelectorAll('.palette-card')) {
        const active = Number(card.dataset.index) === paletteActive && Number(card.dataset.index) >= 0;
        card.classList.toggle('is-active', active);
        card.setAttribute('aria-current', String(active));
        if (active && scroll)
            card.scrollIntoView({ block: 'nearest' });
    }
}
function renderPalette() {
    if (category !== 'all')
        return;
    const search = $('search').value;
    const sections = paletteSections(search);
    const list = $('palette-sections');
    list.replaceChildren();
    paletteVisible = [];
    paletteActive = 0;
    let total = 0;
    for (const section of sections) {
        total += section.entries.length;
        const collapsed = !search.trim() && paletteCollapsed.has(section.id);
        const block = el('div', 'palette-section');
        block.dataset.section = section.id;
        block.dataset.collapsed = String(collapsed);
        block.dataset.count = String(section.entries.length);
        const head = el('button', 'palette-section-head');
        head.type = 'button';
        head.setAttribute('aria-expanded', String(!collapsed));
        head.append(el('span', 'palette-caret', '▾'), el('span', '', section.title), el('span', 'palette-section-count', String(section.entries.length)));
        head.addEventListener('click', () => {
            if (collapsed)
                paletteCollapsed.delete(section.id);
            else
                paletteCollapsed.add(section.id);
            renderPalette();
            $('search').focus();
        });
        block.append(head);
        if (!collapsed) {
            const items = el('div', 'palette-items');
            items.dataset.section = section.id;
            if (!section.entries.length)
                items.append(el('p', 'hint palette-hint', section.hint));
            for (const entry of section.entries)
                items.append(paletteCard(entry, true, section.id === 'recent'));
            block.append(items);
        }
        list.append(block);
    }
    $('palette-count').textContent = total ? `${total} block${total === 1 ? '' : 's'}` : 'No block';
    const empty = $('palette-empty');
    empty.classList.toggle('hidden', Boolean(total));
    empty.textContent = `No block for “${search.trim()}”`;
    paletteHighlight();
    const panel = $('palette');
    panel.dataset.total = String(total);
    panel.dataset.visible = String(paletteVisible.length);
}
function paletteMove(delta) {
    if (!paletteVisible.length)
        return;
    paletteActive = (paletteActive + delta + paletteVisible.length) % paletteVisible.length;
    paletteHighlight(true);
}
function paletteActivate() {
    if (state.busy) return;
    const entry = paletteVisible[paletteActive];
    if (!entry)
        return;
    closePalette();
    Promise.resolve(entry.place()).catch(() => {
        // action() already reports the service error to the user.
    });
}
function openPalette() {
    if (!state)
        return;
    $('search').value = '';
    setCategory('all');
    openLibrary();
}
function closePalette() {
    if (drawer === 'library')
        showDrawer(null);
}
function togglePalette() {
    if (drawer === 'library') {
        showDrawer(null);
        return;
    }
    openPalette();
}
// The search field is the only input: typing filters, the keyboard places.
$('search').addEventListener('keydown', e => {
    if (category !== 'all')
        return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        paletteMove(e.key === 'ArrowDown' ? 1 : -1);
    }
    else if (e.key === 'Enter') {
        e.preventDefault();
        paletteActivate();
    }
});
async function refresh(force = false) {
    if (updating) {
        if (!force)
            return;
        while (updating)
            await new Promise(r => setTimeout(r, 25));
    }
    updating = true;
    try {
        const prev = state, scope = currentScope();
        state = scope ? await request('group/view', { scope: scope.path, owner: scope.owner }) : await request('state');
        const nextViewportKey = 'graphimo-viewport:' + JSON.stringify([state.viewport_id || state.name, scope?.path || 'root']);
        if (viewportKey !== nextViewportKey) {
            viewportKey = nextViewportKey;
            initialFitPending = !restoreViewport(viewportKey);
        }
        activeEditor?.refresh(state.instances.find(item => item.id === activeModel)?.runtime, state.busy);
        $('project-name').textContent = state.name;
        syncHistory();
        $('project-menu-label').textContent = state.name;
        $('project-pill').classList.toggle('hidden', !scope);
        $('scope-back').classList.toggle('hidden', !scope);
        $('new-group').disabled = state.busy;
        $('stop').disabled = !state.busy;
        showRunState();
        $('new-function').disabled = state.busy;
        $('reset').disabled = state.busy;
        if (state.notice && state.notice !== prev?.notice)
            toast(state.notice, true);
        const activeIds = new Set(state.instances.map(n => n.id));
        selectedIds = new Set([...selectedIds].filter(id => activeIds.has(id)));
        if (!activeIds.has(selected)) {
            selected = selectedIds.values().next().value || null;
            if (drawer === 'inspector') showDrawer(null);
        }
        updateGroupSelectionControl();
        if (inModel() && !force) {
            if (drawer === 'terminal') renderLogs();
            lastGraph = null;
            return;
        }
        const key = JSON.stringify([scope?.path, state.revision, state.busy, state.instances.map(n => [n.id, n.runtime, n.position, n.history.at(-1)?.id]), state.edges, standardWidgets(state.widgets)]);
        syncCustomWidgets(state.widgets, state.busy);
        if (customPending)
            return;
        if ((force || key !== lastGraph) && !dragging && gesture?.kind !== 'resize' && !(!force && document.activeElement?.matches('input,textarea,select') && document.activeElement?.closest('.node-result,.port-input-control,.result-dialog'))) {
            lastGraph = key;
            renderNodes();
            if (initialFitPending) {
                initialFitPending = false;
                const fitKey = viewportKey;
                requestAnimationFrame(() => {
                    if (fitKey !== viewportKey) return;
                    fit();
                    saveViewport();
                });
            }
            renderInspector();
            if (resultId && $('result-dialog').open)
                renderResultDialog();
        }
        const stepsChanged = category === 'artifacts' && drawer === 'library' && state.instances.some(
            (n, i) => n.history.at(-1)?.id !== prev?.instances[i]?.history.at(-1)?.id);
        if (force || state.revision !== lastRev || state.busy !== prev?.busy || stepsChanged) {
            lastRev = state.revision;
            renderLibrary();
        }
        if (drawer === 'terminal') renderLogs();
    }
    catch (e) {
        toast(e.message, true);
    }
    finally {
        updating = false;
    }
}
let lastLogView;
const logImages = new Map();
function appendLogImage(row, key, actor) {
    if (!logImages.has(key)) {
        logImages.set(key, request('log-image/' + key).catch(() => null));
        if (logImages.size > 8) logImages.delete(logImages.keys().next().value);
    }
    logImages.get(key).then(data => {
        if (!row.isConnected || !data?.src) return;
        const img = el('img', 'log-image');
        img.alt = actor + ' output';
        img.onload = () => {
            if ($('pref-follow').checked) $('log-text').scrollTop = $('log-text').scrollHeight;
        };
        img.src = data.src;
        row.append(img);
    });
}
function renderLogRows(rows, empty) {
    const list = $('log-text');
    const key = JSON.stringify([empty, rows.map(({item, actor, detail}) => [item.at, item.kind, actor, detail])]);
    if (key === lastLogView) return;
    lastLogView = key;
    list.classList.toggle('empty', !rows.length);
    if (!rows.length) { list.textContent = empty; return; }
    const fragment = document.createDocumentFragment();
    const recent = new Set(rows.filter(r => r.item.image).slice(-8).map(r => r.item.image));
    for (const {item, actor, detail} of rows) {
        const row = el('span', 'log-row');
        row.dataset.kind = item.kind || '';
        if (item.kind === 'run_end') {
            row.dataset.outcome = item.text === 'Run completed' ? 'success'
                : item.text === 'Run failed' ? 'failure' : 'other';
        }
        const time = item.at ? new Date(item.at * 1000).toLocaleTimeString([], { hour12: false }) : '';
        row.append(el('time', '', time), el('strong', '', '[' + actor + ']'), ' ', el('span', 'log-detail', String(detail ?? '')));
        if ($('pref-images').checked && recent.has(item.image)) appendLogImage(row, item.image, actor);
        fragment.append(row);
    }
    list.replaceChildren(fragment);
    if ($('pref-follow').checked) list.scrollTop = list.scrollHeight;
}
function renderLogs() {
    const usage = $('kernel-usage'), sample = state?.resources;
    usage.hidden = !sample;
    if (sample) {
        const parts = ['Kernel', (sample.rss / 1048576).toFixed(0) + ' MiB RSS', sample.cpu_seconds + ' s CPU'];
        if (Number.isFinite(sample.cpu_pct)) parts.push(sample.cpu_pct.toFixed(1) + '% CPU');
        if (Number.isFinite(sample.threads)) parts.push(sample.threads + ' threads');
        if (Number.isFinite(sample.ram_available)) parts.push((sample.ram_available/1024).toFixed(1) + ' GiB available');
        if (sample.accelerators) {
            const metrics = Object.entries(sample.accelerators);
            if (!metrics.length) parts.push('GPU unavailable');
            for (const [label, value] of metrics) parts.push(label + ' ' + value.toFixed(1));
        }
        usage.textContent = parts.join(' · ');
    }
    const allLogs = state?.logs || [];
    const runKinds = new Set(['run_start', 'run_end', 'run_error', 'node_start', 'node_end', 'node_error']);
    const visibleLogs = logMode === 'runs' ? allLogs.filter(l => runKinds.has(l.kind)) : allLogs;
    if (logMode === 'events') {
        const eventLabels = {
            run_start: 'Run started', run_error: 'Run failed',
            node_start: 'Block started', node_end: 'Block completed', node_error: 'Block failed',
            stdout: 'stdout', stderr: 'stderr', 'application.action.completed': 'Action completed',
        };
        const rows = visibleLogs.map(item => {
            const actorName = state.instances.find(n => n.id === item.node)?.function;
            const actor = actorName ? displayFunctionName(actorName) : item.node === 'system' ? 'Graphimo' : item.node || 'Runtime';
            const kind = String(item.kind || item.type || 'event');
            const label = kind === 'run_end' ? item.text || 'Run ended' : eventLabels[kind] || kind.replace(/[._-]+/g, ' ');
            let detail = item.action || item.text || item.message || item.error || '';
            if (typeof detail === 'string' && detail.toLowerCase().startsWith(label.toLowerCase()))
                detail = detail.slice(label.length).replace(/^[\s·:—-]+/, '');
            if (kind === 'node_start' && String(detail).trim().toLowerCase() === 'started')
                detail = '';
            const run = item.run_id && ['run_start', 'run_end', 'run_error', 'agent'].includes(kind) ? ` · ${String(item.run_id).slice(0, 8)}` : '';
            return { item, actor, detail: label + (detail ? ' · ' + detail : '') + run };
        });
        renderLogRows(rows, 'No events recorded yet.');
        $('logs-filter-runs').setAttribute('aria-pressed', 'false');
        $('logs-filter-all').setAttribute('aria-pressed', 'false');
        $('logs-filter-events').setAttribute('aria-pressed', 'true');
        return;
    }
    const rows = visibleLogs.map(item => {
        const name = state.instances.find(n => n.id === item.node)?.function;
        const actor = name ? displayFunctionName(name) : item.node === 'system' ? 'Graphimo' : item.node || 'Runtime';
        const run = item.kind?.startsWith('run_');
        return { item, actor: run ? 'Run · ' + (item.run_id || '').slice(0, 8) : actor, detail: item.text };
    });
    renderLogRows(rows, allLogs.length && logMode === 'runs' ? 'No run summary events yet. Choose All to inspect every event.' : 'No runs yet. Run a block to see its output here.');
    $('logs-filter-runs').setAttribute('aria-pressed', String(logMode === 'runs'));
    $('logs-filter-all').setAttribute('aria-pressed', String(logMode === 'all'));
    $('logs-filter-events').setAttribute('aria-pressed', 'false');
}
canvas.addEventListener('pointerdown', e => {
    if (e.target.closest('.node, .drawer, .popup-menu, button, input, textarea, select, dialog') || (e.button !== 0 && e.button !== 1)) return;
    e.preventDefault();
    // Clicking the empty canvas ends the keyboard resize session: Escape must not
    // later restore a size from a gesture the person already left.
    resizeKeyboard = null;
    if (tool === 'select' && e.button === 0) {
        const box = el('div', 'selection-marquee');
        document.body.append(box);
        gesture = { kind: 'marquee', x: e.clientX, y: e.clientY, additive: e.shiftKey, box, moved: false };
    } else {
        gesture = { kind: 'pan', x: e.clientX, y: e.clientY, origin: { ...pan }, moved: false };
        canvas.classList.add('panning');
    }
    canvas.setPointerCapture(e.pointerId);
});
const boundaryCards = () => ['node-group_inputs', 'node-group_outputs']
    .map(id => document.getElementById(id)).filter(Boolean);
// A block dropped on a boundary card becomes a port of the Group: on
// `Group inputs` it exposes what the block needs, on `Group outputs` it keeps
// what the block produces. Dropping the same block again adds nothing.
function boundaryDrop(g, e) {
    if (!g.moved || state.busy || g.ids.length !== 1 ||
        ['group_inputs','group_outputs'].includes(g.ids[0])) return null;
    for (const card of boundaryCards()) {
        const rect = card.getBoundingClientRect();
        if (e.clientX >= rect.left && e.clientX <= rect.right &&
            e.clientY >= rect.top && e.clientY <= rect.bottom)
            return { card, side: card.id === 'node-group_inputs' ? 'inputs' : 'outputs' };
    }
    return null;
}
function showDropTarget(drop) {
    for (const card of boundaryCards())
        card.classList.toggle('drop-active', drop?.card === card);
}
window.addEventListener('pointermove', e => {
    if (pending) { wirePoint = { x: e.clientX, y: e.clientY }; drawEdges(); }
    if (!gesture)
        return;
    const dx = e.clientX - gesture.x, dy = e.clientY - gesture.y;
    if (Math.abs(dx) + Math.abs(dy) > 4)
        gesture.moved = true;
    if (gesture.kind === 'pan') {
        pan = { x: gesture.origin.x + dx, y: gesture.origin.y + dy };
        transform();
    }
    else if (gesture.kind === 'nodes') {
        showDropTarget(boundaryDrop(gesture, e));
        for (const id of gesture.ids) {
            const origin = gesture.origins[id];
            const p = { x: origin.x + dx / zoom, y: origin.y + dy / zoom };
            positions[id] = p;
            const card = $('node-' + id);
            if (card) { card.style.left = p.x + 'px'; card.style.top = p.y + 'px'; }
        }
        drawEdges();
        renderMinimap();
    }
    else if (gesture.kind === 'marquee') {
        const left = Math.min(gesture.x, e.clientX), top = Math.min(gesture.y, e.clientY);
        const width = Math.abs(e.clientX - gesture.x), height = Math.abs(e.clientY - gesture.y);
        Object.assign(gesture.box.style, { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` });
    }
    else if (gesture.kind === 'resize') {
        // Screen delta over zoom, snapped to an even pixel: the card follows the
        // pointer instead of stepping away from it.
        applyNodeSize(gesture.id, resizeSize(gesture.origin.width + dx / zoom, gesture.origin.height + dy / zoom));
    }
});
window.addEventListener('pointerup', e => {
    if (!gesture)
        return;
    const g = gesture;
    gesture = null;
    canvas.classList.remove('panning');
    if (g.kind === 'nodes') {
        dragging = false;
        showDropTarget(null);
        const drop = boundaryDrop(g, e);
        if (drop) {
            Object.assign(positions, g.origins);
            const id = g.ids[0];
            const card = $('node-' + id);
            card.style.left = positions[id].x + 'px';
            card.style.top = positions[id].y + 'px';
            drawEdges();
            renderMinimap();
            void (drop.side === 'inputs' ? exposeGroupInputs(id) : exposeGroupOutputs(id));
            return;
        }
        if (g.moved) {
            for (const id of g.ids) {
                if (grid && positions[id]) {
                    positions[id] = snapPos(positions[id]);
                    const card = $('node-' + id);
                    if (card) { card.style.left = positions[id].x + 'px'; card.style.top = positions[id].y + 'px'; }
                }
            }
            drawEdges();
            renderMinimap();
            const moved = Object.fromEntries(g.ids.map(id => [id, positions[id]]));
            void action('layout', { positions: moved, revision: g.revision }).catch(() => {
                Object.assign(positions, g.origins);
                void refresh(true);
            });
        }
        else
            renderNodes();
    }
    else if (g.kind === 'marquee') {
        g.box.remove();
        const rect = { left: Math.min(g.x, e.clientX), right: Math.max(g.x, e.clientX), top: Math.min(g.y, e.clientY), bottom: Math.max(g.y, e.clientY) };
        const next = g.additive ? new Set(selectedIds) : new Set();
        if (g.moved) for (const card of nodes.children) {
            const r = card.getBoundingClientRect();
            if (r.right >= rect.left && r.left <= rect.right && r.bottom >= rect.top && r.top <= rect.bottom) next.add(card.id.slice(5));
        }
        selectedIds = next;
        selected = selectedIds.values().next().value || null;
        updateGroupSelectionControl();
        renderNodes();
    }
    else if (g.kind === 'resize') {
        $('node-' + g.id)?.classList.remove('resizing');
        if (g.moved)
            persistNodeSize(g.id);
        else renderNodes();
    }
    else if (!g.moved) {
        pending = null;
        select(null);
    }
    if (g.kind === 'pan' && g.moved) { drawerCameraRestore = null; saveViewport(); }
});
window.addEventListener('pointercancel', () => {
    showDropTarget(null);
    gesture?.box?.remove();
    if (gesture?.kind === 'resize')
        $('node-' + gesture.id)?.classList.remove('resizing');
    gesture = null;
    dragging = false;
    canvas.classList.remove('panning');
});
canvas.addEventListener('wheel', e => {
    // Drawers are mounted inside #canvas. Let their lists/editors scroll
    // normally instead of treating those wheel events as canvas zoom.
    if (e.target.closest('.drawer, .popup-menu, .node-result, button, input, textarea, select'))
        return;
    e.preventDefault();
    const unit = e.deltaMode === WheelEvent.DOM_DELTA_LINE ? 16
        : e.deltaMode === WheelEvent.DOM_DELTA_PAGE ? innerHeight : 1;
    const delta = Math.max(-120, Math.min(120, e.deltaY * unit));
    const pinch = e.ctrlKey || e.metaKey;
    const now = performance.now();
    if (!pinch && !e.deltaMode && (e.deltaX || Math.abs(delta) < 48 || now < trackpadUntil))
        trackpadUntil = now + 180;
    if (!pinch && (e.shiftKey || now < trackpadUntil)) {
        pan.x -= (e.deltaX || (e.shiftKey ? e.deltaY : 0)) * unit;
        if (!e.shiftKey) pan.y -= e.deltaY * unit;
        drawerCameraRestore = null;
        transform();
        saveViewport();
    } else if (delta) {
        setZoom(zoom * Math.exp(-delta * (pinch ? .008 : .0012)), e.clientX, e.clientY);
    }
}, { passive: false });
window.addEventListener('resize', () => { drawEdges(); renderMinimap(); });
const mapToggle = $('map-toggle');
function setMapVisible(visible) {
    minimap.hidden = !visible;
    mapToggle.setAttribute('aria-pressed', String(visible));
    mapToggle.title = visible ? 'Hide minimap' : 'Show minimap';
    if (visible) renderMinimap();
}
try { if (localStorage.getItem('graphimo-map-hidden') === 'true') setMapVisible(false); } catch { /* use initial visibility */ }
mapToggle.onclick = () => {
    setMapVisible(minimap.hidden);
    try { localStorage.setItem('graphimo-map-hidden', String(minimap.hidden)); } catch { /* session only */ }
};
minimap?.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    minimapDragging = true;
    minimapDragOrigin = minimapState ? { ...minimapState } : null;
    minimap.setPointerCapture(e.pointerId);
    panFromMinimap(e.clientX, e.clientY);
});
minimap?.addEventListener('pointermove', e => {
    if (!minimapDragging) return;
    panFromMinimap(e.clientX, e.clientY);
});
minimap?.addEventListener('pointerup', () => {
    if (!minimapDragging) return;
    minimapDragging = false;
    minimapDragOrigin = null;
    drawerCameraRestore = null;
    saveViewport();
});
minimap?.addEventListener('pointercancel', () => {
    minimapDragging = false;
    minimapDragOrigin = null;
});
$('search').addEventListener('input', renderLibrary);
$('refresh-library').onclick = () => refresh(true);
$('collapse-library').onclick = () => showDrawer(null);
$('select-tool').onclick = () => setTool('select');
$('pan-tool').onclick = () => setTool('pan');
$('add-tool').onclick = () => { if (inModel()) activeEditor?.addLayer(); else togglePalette(); };
$('close-inspector').onclick = () => showDrawer(null);
document.querySelectorAll('[data-category]').forEach(b => b.onclick = () => setCategory(b.dataset.category));
function showMenu(open) {
    if (open) $('saved-views').hidden = !savedViews().length;
    $('more-menu').classList.toggle('hidden', !open || inModel());
    $('model-menu').classList.toggle('hidden', !open || !inModel());
    $('more-btn').setAttribute('aria-expanded', String(open));
}
$('more-btn').onclick = () => showMenu($('more-btn').getAttribute('aria-expanded') !== 'true');
document.addEventListener('pointerdown', e => {
    if (!e.target.closest('#more-menu,#more-btn,#model-menu')) showMenu(false);
});
$('more-menu').addEventListener('click', e => { if (e.target.closest('button')) showMenu(false); });
$('group-selection').onclick = () => void groupSelection();
let runningCases = false;
async function runCases(node) {
    const {id} = node;
    const revision = state.revision;
    const port = node.definition.inputs[0].name;
    const fresh = el('input');
    fresh.type = 'checkbox';
    const option = el('label');
    option.append(fresh, ' Fresh Python kernel per case (files remain shared)');
    $('ask-input').after(option);
    const raw = await ask({title:'Run variants · '+node.function, confirmLabel:'Run',
        message:'JSON array of input overrides. Each run starts from the original bindings. Use "$previous.loss" for the previous final loss. The last case stays on the canvas.',
        value:JSON.stringify([{[port]:1},{[port]:2}])});
    option.remove();
    if (!raw || runningCases) return;
    runningCases = true;
    try {
        const cases = JSON.parse(raw);
        if (!Array.isArray(cases) || !cases.length || cases.some(c => !c || typeof c !== 'object' ||
            Array.isArray(c) || Object.keys(c).some(k => !node.definition.inputs.some(p => p.name === k))))
            throw Error('Expected a list of objects with input names.');
        const group = 'Variants '+crypto.randomUUID();
        await request('experiments/variant',{id,cases,revision,group,fresh:fresh.checked});
        toast('Variants started · You can close this tab');
    } catch (error) { toast(error.message,true); }
    finally { runningCases = false; await refresh(true); }
}

const contextMenu = $('context-menu');
function closeContext() { contextMenu.classList.add('hidden'); }
document.addEventListener('pointerdown', e => { if (!contextMenu.contains(e.target)) closeContext(); });
window.addEventListener('resize', closeContext);
contextMenu.addEventListener('click', closeContext);
canvas.addEventListener('contextmenu', e => {
    if (e.target.closest('input,textarea,select,.node-result')) return;
    e.preventDefault();
    showMenu(false);
    const card = e.target.closest('.node');
    if (card && !selectedIds.has(card.id.slice(5))) select(card.id.slice(5));
    const node = selectedIds.size === 1 ? state.instances.find(n => n.id === selected) : null;
    const multi = selectedIds.size > 1;
    updateGroupSelectionControl();
    $('context-title').textContent = node ? displayFunctionName(node.function) : multi ? selectedIds.size + ' selected' : 'Canvas';
    $('context-run').hidden = !node || node.definition.kind === 'boundary';
    $('context-run').disabled = state.busy || ['blocked', 'disabled'].includes(node?.runtime.status);
    $('context-run').onclick = () => safeAction('run', {id:node.id, parallel});
    $('context-observers').hidden = !!currentScope() || !node || node.definition.kind === 'boundary';
    $('context-observers').disabled = state.busy;
    $('context-observers').onclick = async () => {
        try {
            const id = node.id, revision = state.revision;
            const {settings, examples} = await request('observers',{id});
            if (!Object.keys(examples).length && !Object.keys(settings).length) return toast('No observers enabled');
            const value = await ask({title:'Observe · '+node.function, value:JSON.stringify(settings),
                message:'Set options for the next run. Use {} to disable. Examples: '+
                    Object.entries(examples).map(([k,v])=>JSON.stringify({[k]:v})).join(' or '),
                confirmLabel:'Apply'});
            if (value === null) return;
            await request('observers',{id,revision,expected:settings,settings:JSON.parse(value)});
            await refresh(true);
            toast('Observation settings updated');
        } catch (error) { toast(error.message,true); }
    };
    $('context-variants').hidden = !!currentScope() || !node?.definition.inputs.length || node.definition.kind === 'boundary';
    $('context-variants').disabled = runningCases || state.busy;
    $('context-variants').onclick = () => runCases(node);
    $('context-open').hidden = !node || node.definition.kind === 'boundary';
    $('context-open').textContent = node && ['group','meta'].includes(node.definition.kind) ? 'Open block' : 'Edit code';
    $('context-open').onclick = () => openInterior(node);
    $('context-save').hidden = !!currentScope() || node?.definition.kind !== 'node' || node.definition.imported;
    $('context-save').onclick = async () => {
        try {
            const save = async scope => {
                try {
                    libraries = await request('library/save', {name: node.function, scope});
                    $('result-dialog').close();
                    renderLibrary();
                    toast('Saved to ' + scope);
                } catch (error) { toast(error.message, true); }
            };
            $('result-title').textContent = 'Share ' + node.function;
            const choices = el('div', 'settings-body');
            choices.append(el('small', '', 'Other canvases can insert an independent copy. Existing code stays unchanged.'));
            for (const scope of writableLibraries()) choices.append(button(scope, () => save(scope)));
            $('result-body').replaceChildren(choices);
            $('result-dialog').showModal();
        } catch (error) { toast(error.message, true); }
    };
    $('context-history').hidden = !node?.history.length || !!currentScope();
    $('context-history').onclick = () => {
        artifactExpanded = node.id;
        $('search').value = node.function;
        setCategory('artifacts');
        openLibrary();
        $('components').querySelector('[aria-expanded=true]')?.focus();
    };
    $('context-outputs').hidden = !multi;
    $('context-outputs').onclick = () => {
        resultId = state.instances.filter(n => selectedIds.has(n.id)).map(n => n.id);
        renderResultDialog();
        $('result-dialog').showModal();
    };
    $('context-clear').hidden = !selectedIds.size && !pending;
    $('context-clear').onclick = clearSelection;
    const deletable = state.instances.filter(n => selectedIds.has(n.id) && n.definition.kind !== 'boundary');
    $('context-delete').hidden = !deletable.length;
    $('context-delete').disabled = state.busy;
    $('context-delete').textContent = deletable.length > 1 ? 'Delete ' + deletable.length + ' blocks' : 'Delete block';
    $('context-delete').onclick = () => deleteBlocks(deletable.map(n => n.id), true);
    $('context-ports').hidden = !currentScope();
    $('context-ports').disabled = state.busy || !state.group || (!state.group.inputs.length && state.group.return === 'None');
    $('context-ports').onclick = () => resetGroupPorts('both');
    $('context-add').hidden = Boolean(card || multi);
    $('context-add').onclick = openPalette;
    contextMenu.classList.remove('hidden');
    contextMenu.style.left = Math.max(6, Math.min(e.clientX, innerWidth-contextMenu.offsetWidth-6))+'px';
    contextMenu.style.top = Math.max(6, Math.min(e.clientY, innerHeight-contextMenu.offsetHeight-6))+'px';
});
$('undo').onclick = () => inModel() ? architecture()?.previous() : safeAction('edit/undo', {});
$('redo').onclick = () => inModel() ? architecture()?.next() : safeAction('edit/redo', {});
const themes = ['system', 'light', 'dark'];
let theme = 'system';
try { theme = localStorage.getItem('graphimo-theme') || 'system'; } catch { /* browser storage may be disabled */ }
if (!themes.includes(theme)) theme = 'system';
function applyTheme() {
    document.documentElement.dataset.theme = theme;
}
applyTheme();
for (const [id, glyph, label] of [
    ['select-tool','select','Select (V)'], ['pan-tool','hand','Pan (H)'], ['add-tool','plus','Add block (B)'],
    ['refresh-library','reload','Refresh library'], ['more-btn','more','More actions'],
    ['logs-btn','terminal','Logs and terminal'],
    ['stop','stop','Interrupt kernel'], ['collapse-library','close','Close library'], ['close-inspector','close','Close code'], ['code-run','play','Run block'],
    ['close-source','close','Close code'], ['close-settings','close','Close settings'],
    ['result-close','close','Close output']
]) iconButton($(id), glyph, label);
$('stop').append('Interrupt kernel');
for (const [id, glyph] of Object.entries({
    'artifacts-action':'library', 'group-selection': 'group', 'export-python': 'ordinary_python',
    settings: 'settings',
})) $(id).prepend(icon(glyph));
$('stop').onclick = () => safeAction('interrupt', {});
function showOutput(view) {
    const shell = view === 'terminal';
    $('show-terminal').setAttribute('aria-pressed', String(shell));
    $('show-logs').setAttribute('aria-pressed', String(!shell));
    $('shell-body').classList.toggle('hidden', !shell);
    $('logs').classList.toggle('hidden', shell);
    if (shell) openTerminal();
    else {
        renderLogs();
        $('log-text').scrollTop = $('log-text').scrollHeight;
    }
}
$('show-logs').onclick = () => showOutput('logs');
$('show-terminal').onclick = () => showOutput('terminal');
$('logs-btn').onclick = () => showDrawer(drawer === 'terminal' ? null : 'terminal');
$('close-term').onclick = () => showDrawer(null);
$('restart-term').onclick = async () => {
    if (await ask({title:'Restart shell?', message:'This ends the current terminal session.', confirmLabel:'Restart'})) {
        endTerminal();
        if (drawer === 'terminal' && !$('shell-body').classList.contains('hidden')) openTerminal();
    }
};
$('artifacts-action').onclick = () => { $('search').value = ''; setCategory('artifacts'); openLibrary(); };
$('logs-filter-runs').onclick = () => { logMode = 'runs'; renderLogs(); };
$('logs-filter-all').onclick = () => { logMode = 'all'; renderLogs(); };
$('logs-filter-events').onclick = () => { logMode = 'events'; renderLogs(); };
function buildGraphExport() {
    const scope = currentScope();
    return {
        name: state?.name || 'Graphimo',
        scope: scope?.path || null,
        instances: (state?.instances || []).map(n => {
            const pos = positions[n.id] || n.position;
            return {
                id: n.id,
                function: n.function,
                variable: n.variable,
                bindings: n.bindings || {},
                position: pos ? { x: pos.x, y: pos.y } : null,
                size: liveNodeSize(n.id),
                status: n.runtime?.status || null,
            };
        }),
        edges: (state?.edges || []).map(e => ({ ...e })),
    };
}
$('logs-export').onclick = () => {
    const payload = { project: state?.name || 'Graphimo', exported_at: new Date().toISOString(), events: state?.logs || [] };
    void download(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }), 'graphimo-logs.json');
};
$('export-python').onclick = async () => {
    showMenu(false);
    try {
        await download('export/python', 'graphimo-python-project.zip');
        toast('Portable Python project downloaded.');
    }
    catch (e) { toast(e.message, true); }
};
$('code-run').onclick = () => codeTarget && safeAction('run', { id: codeTarget, parallel });
$('close-source').onclick = () => $('source-dialog').close();
$('close-inspector').onclick = () => showDrawer(null);
let sourceBase;
$('save-source').onclick = async () => {
    try {
        if (sourceBase.scope !== currentScope()?.path)
            throw new Error('Return to the original graph before saving this draft.');
        await action('edit/source', { revision: sourceBase.revision, source: $('source-editor').value });
        $('source-dialog').close();
    }
    catch (e) {
        $('source-error').textContent = e.message;
    }
};
function openSource(newFn = false, template = null) {
    if (!state || $('source-dialog').open) return;
    sourceBase = {revision: state.revision, scope: currentScope()?.path};
    let s = state.source;
    if (newFn) {
        const name = 'node_' + Date.now().toString(36);
        const block = template || `# graphimo:node\ndef ${name}(value: float = 1.0) -> float:\n    return value * 2\n\n\n`;
        const i = currentScope() ? s.indexOf('# graphimo:group') : s.search(/^if __name__\s*==/m);
        if (i < 0) { toast('Cannot locate the graph entry point.', true); return; }
        s = s.slice(0, i) + block + s.slice(i);
    }
    $('source-editor').value = s;
    $('source-error').textContent = '';
    showDrawer(null);
    $('source-dialog').show();
    $('source-editor').focus();
}
$('new-function').onclick = () => openSource(true);
function savePreference(name, value) {
    try { localStorage.setItem('graphimo-' + name, String(value)); } catch { /* session only */ }
}
for (const name of ['grid', 'images', 'follow']) {
    const field = $('pref-' + name);
    field.checked = true;
    try { field.checked = localStorage.getItem('graphimo-' + name) !== 'false'; } catch { /* defaults */ }
    field.onchange = () => {
        savePreference(name, field.checked);
        lastLogView = null;
        renderLogs();
    };
}
function applyGrid() {
    grid = $('pref-grid').checked;
    canvas.classList.toggle('no-grid', !grid);
}
applyGrid();
$('pref-grid').onchange = () => {
    applyGrid();
    savePreference('grid', grid);
};
$('settings-dialog').addEventListener('click', e => {
    if (e.target.closest('#project-tools button')) $('settings-dialog').close();
}, true);
$('pref-map').onchange = () => mapToggle.onclick();
$('pref-theme').onchange = e => {
    theme = e.target.value;
    savePreference('theme', theme);
    applyTheme();
};
$('settings').onclick = () => {
    $('pref-theme').value = theme;
    $('pref-grid').checked = grid;
    $('pref-map').checked = !minimap.hidden;
    $('settings-dialog').showModal();
    const input = $('python-path'), apply = $('apply-python'), msg = $('python-message');
    apply.disabled = input.disabled = true;
    msg.textContent = '';
    request('interpreter').then(info => {
        input.value = info.current;
        input.disabled = false;
        $('python-options').replaceChildren(...[info.default, ...info.choices].map(path => new Option(path, path)));
        input.oninput = () => { apply.disabled = state.busy || !input.value || input.value === info.current; };
        apply.onclick = async () => {
            const python = input.value;
            if (!await ask({title:'Switch interpreter?', message:python + ' will run Python code. Live objects will be released. Disk checkpoints remain.', confirmLabel:'Switch'})) return;
            input.disabled = apply.disabled = true;
            try {
                info = await action('interpreter', {python}, {quiet:true});
                input.value = info.current;
                msg.textContent = 'Saved. The next run will use this interpreter.';
            } catch (error) { msg.textContent = error.message; }
            finally { input.disabled = false; input.oninput(); }
        };
    }).catch(error => { msg.textContent = error.message; });
};
$('close-settings').onclick = () => $('settings-dialog').close();
$('parallel').onchange = e => {
    parallel = e.target.checked;
};
$('reset').onclick = async () => {
    const ok = await ask({ title: 'Reset the Python kernel?', message: 'Live objects are released. Disk checkpoints remain available.', confirmLabel: 'Reset kernel', danger: true });
    if (!ok)
        return;
    safeAction('reset', {});
    $('settings-dialog').close();
};
$('run-force').onclick = () => {
    safeAction('run', { force: true, parallel });
    $('settings-dialog').close();
};
let copiedBlocks, lastCopiedAddon;
const undoSources = [], redoSources = [];
async function pasteBlocks() {
    if (!copiedBlocks || copiedBlocks.scope !== currentScope()?.path)
        return toast('Copy blocks in this graph first.');
    const {ids} = copiedBlocks;
    const offset = ++copiedBlocks.count * 54;
    const layout = {};
    for (const id of ids) {
        const pos = positions[id];
        if (!pos) return toast('Copy the blocks again.');
        layout[id] = {x:pos.x + offset, y:pos.y + offset};
    }
    const result = await safeAction('edit/duplicate', {ids, layout});
    if (!result) return;
    selectedIds = new Set(Object.values(result.copies));
    selected = selectedIds.values().next().value;
    renderNodes();
    updateGroupSelectionControl();
}
window.addEventListener('keydown', e => {
    if (e.target.closest('#terminal')) return;
    if (inModel() && ['a','b'].includes(e.key.toLowerCase()) && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        activeEditor?.addLayer();
        return;
    }
    if (e.key === 'Escape' && !contextMenu.classList.contains('hidden')) { closeContext(); return; }
    if (document.body.classList.contains('in-model')) {
        if (e.key === 'Escape') exitArchitecture();
        return;
    }
    if (e.key === 'Escape') {
        if ($('source-dialog').open) { $('source-dialog').close(); return; }
        if (document.querySelector('dialog[open]')) return;
        pending = null;
        wirePoint = null;
        showMenu(false);
        showDrawer(null);
        select(null);
        for (const ctrl of canvasAddons.values()) ctrl.onEscape?.();
        return;
    }
    const editing = e.target.closest('input,textarea,select,[contenteditable]');
    if ((e.metaKey || e.ctrlKey) && !editing && !document.querySelector('dialog[open]')) {
        const key = e.key.toLowerCase();
        if (['a','c','v'].includes(key) && !e.altKey) {
            if (key === 'c' && window.getSelection()?.toString()) return;
            e.preventDefault();
            const ids = state.instances.filter(n => n.definition.kind !== 'boundary' &&
                (key === 'a' || selectedIds.has(n.id))).map(n => n.id);
            if (key === 'a') {
                selectedIds = new Set(ids);
                selected = ids[0] || null;
                updateGroupSelectionControl();
                // Selection changes styles only. Preserve the existing routes and cut controls.
                for (const card of nodes.children)
                    card.classList.toggle('selected', selectedIds.has(card.id.slice(5)));
                for (const wire of svg.querySelectorAll('g.wire')) {
                    const highlight = selectedIds.has(wire.dataset.source) || selectedIds.has(wire.dataset.target);
                    for (const line of wire.querySelectorAll(':scope > path:not(.wire-hit, .edge-halo)'))
                        line.classList.toggle('highlight', highlight);
                }
                renderMinimap();
            } else if (key === 'c') {
                lastCopiedAddon = null;
                if (ids.length) {
                    copiedBlocks = {scope:currentScope()?.path, ids, count:0};
                    toast('Copied ' + ids.length + (ids.length === 1 ? ' block' : ' blocks'));
                } else {
                    for (const ctrl of canvasAddons.values()) {
                        if (ctrl.onCopy?.()) { lastCopiedAddon = ctrl; break; }
                    }
                }
            } else if (key === 'v' && !e.repeat) {
                if (lastCopiedAddon) lastCopiedAddon.onPaste?.();
                else pasteBlocks();
            }
            return;
        }
        if (key === 'z' && !e.shiftKey) {
            e.preventDefault();
            const top = undoSources.at(-1);
            if (top && top !== 'graph' && canvasAddons.get(top)?.onUndo?.()) {
                undoSources.pop();
                redoSources.push(top);
            } else {
                if (top === 'graph') undoSources.pop();
                redoSources.push('graph');
                safeAction('edit/undo', {});
            }
        } else if ((key === 'z' && e.shiftKey) || key === 'y') {
            e.preventDefault();
            const top = redoSources.at(-1);
            if (top && top !== 'graph' && canvasAddons.get(top)?.onRedo?.()) {
                redoSources.pop();
                undoSources.push(top);
            } else {
                if (top === 'graph') redoSources.pop();
                undoSources.push('graph');
                safeAction('edit/redo', {});
            }
        }
        return;
    }
    if (editing || document.querySelector('dialog[open]') || e.metaKey || e.ctrlKey || e.altKey) return;
    const key = e.key.toLowerCase();
    if (key === 'delete' || key === 'backspace') {
        e.preventDefault();
        if (!e.repeat) {
            if (!selectedIds.size) {
                for (const ctrl of canvasAddons.values()) if (ctrl.onDelete?.()) return;
            }
            deleteBlocks([...selectedIds]);
        }
        return;
    }
    if (key === 'v') { e.preventDefault(); setTool('select'); }
    if (key === 'h') { e.preventDefault(); setTool('pan'); }
    if (key === 'a') { e.preventDefault(); togglePalette(); }
    if (key === 'b') { e.preventDefault(); togglePalette(); }
    if (key === 'enter' && selected && !e.target.closest('button,a,[role="button"],[role="link"]')) {
        e.preventDefault();
        const selectedNode = state?.instances.find(node => node.id === selected);
        if (selectedNode && ['group','meta'].includes(selectedNode.definition.kind))
            openInterior(selectedNode);
        else
            openBlockCode(selected);
    }
    if (e.shiftKey && e.code === 'Digit1') fit(!!drawer);
    if (e.shiftKey && e.code === 'Digit2') setZoom(1);
});
try {
    setTool('select');
    setCategory(category);
    let startup = await initialize();
    const [target, ...route] = location.hash.slice(1).split('/');
    if (startup.collection && /^[a-f0-9]{32}$/.test(target) && target !== startup.canvas) {
        await request('canvases', {op:'open', canvas:target});
        startup = await initialize();
    }
    collectionMode = startup.collection;
    if (collectionMode) {
        $('project-menu-label').after(button('Canvases', async () => {
            const editor = $('inspector-content').querySelector('.block-code-editor');
            if (codeSaveTimer || (editor && editor.value !== codeSaved))
                return toast('Save your changes and wait for execution to finish', true);
            try {
                const {browse} = await import('./canvases.js');
                await browse({request, el, button, ask, readOnly:state.busy});
            } catch (error) { toast(error.message, true); }
        }));
    }
    $('project-menu-label').after(button('Addons', async () => {
        try {
            const settings = await request('addon-settings');
            const form = el('div', 'addon-manager');
            const sources = el('div', 'addon-sources');
            const search = el('input');
            search.type = 'search';
            search.placeholder = 'Search installed addons';
            search.setAttribute('aria-label', search.placeholder);
            const list = el('div', 'addon-list');
            const empty = el('p', 'hint', 'No matching addons');
            form.append(search, list, empty, sources);
            search.oninput = () => {
                let matches = 0;
                for (const row of list.children) {
                    row.hidden = !row.textContent.toLowerCase().includes(search.value.trim().toLowerCase());
                    if (!row.hidden) matches++;
                }
                empty.hidden = !!matches;
            };
            const disabled = new Set(settings.disabled);
            async function changePackage(data) {
                try {
                    const approved = await request('addon-package', data);
                    const message = [approved.environment, approved.package,
                        (approved.installed || 'absent') + ' → ' + (approved.version || 'removed'),
                        approved.sha256, 'Applies to all projects in this environment. Addons run with your permissions.'].join('\n');
                    if (!await ask({title:'Confirm package change', message, confirmLabel:data.operation})) return;
                    await request('addon-package', {...data, approved});
                    $('result-dialog').close();
                    toast('Package changed. Restart Graphimo to reload addons.');
                } catch (error) { toast(error.message, true); }
            }
            sources.append(button('Install or update from wheel', async () => {
                const wheel = await ask({title:'Trusted local addon', message:'Absolute .whl path. Dependencies must already be installed.', value:''});
                if (wheel) await changePackage({operation:'install', wheel});
            }));
            const local = el('div', 'addon-folders');
            const renderFolders = folders => {
                local.replaceChildren();
                for (const folder of folders) {
                    local.append(el('small', '', folder),
                        button('Remove folder', () => changeFolder('remove', folder)));
                }
            };
            async function changeFolder(operation, folder) {
                const prompt = operation === 'add'
                    ? 'Trust this code for all projects? It will run with your permissions.'
                    : 'Stop loading this folder? Its files will be kept.';
                if (!await ask({title:'Local addon', message:prompt + '\n' + folder,
                    confirmLabel:operation === 'add' ? 'Trust folder' : 'Remove'})) return;
                try {
                    renderFolders(await request('addon-folder', {operation, folder}));
                    toast('Restart Graphimo to apply local addon changes.');
                } catch (error) { toast(error.message, true); }
            }
            renderFolders(settings.folders);
            sources.append(button('Add local folder', async () => {
                const folder = await ask({title:'Local addon folder', message:'Absolute path containing manifest.json', value:''});
                if (folder) await changeFolder('add', folder);
            }), local);
            if (settings.dev) sources.append(button('Reload interface', () => location.reload()));
            for (const item of settings.items) {
                const label = el('label');
                const input = el('input');
                input.type = 'checkbox';
                input.disabled = item.locked;
                input.checked = !item.locked && !disabled.has(item.id);
                input.onchange = () => input.checked ? disabled.delete(item.id) : disabled.add(item.id);
                const row = el('div', 'addon-row');
                const title = addons.find(a => a.id === item.id)?.title;
                input.setAttribute('aria-label', item.id);
                label.append(el('strong', '', title || item.id), input);
                row.append(label);
                if (title && title !== item.id) row.append(el('small', '', item.id));
                list.append(row);
                if (item.requires?.length) row.append(el('small', '', 'Requires ' + item.requires.join(', ')));
                if (item.package) row.append(button('Uninstall ' + item.package.name + ' ' + item.package.version,
                    () => changePackage({operation:'uninstall', name:item.package.name})));
                if (item.error || item.locked) row.append(el('small', '', item.error || 'Disabled by server'));
            }
            search.oninput();
            form.append(el('small', '', 'Applies when you reopen this canvas or restart the server.'),
                button('Save preferences', async () => {
                    try {
                        await request('addon-settings', {disabled:[...disabled], expected:settings.disabled});
                        $('result-dialog').close();
                        toast('Preferences saved for next open');
                    } catch (error) { toast(error.message, true); }
                }));
            $('result-title').textContent = 'Canvas addons';
            $('result-body').replaceChildren(form);
            $('result-dialog').showModal();
        } catch (error) { toast(error.message, true); }
    }));
    addons = await request('addons').catch(() => []);
    const makeCamera = () => ({
        get: () => ({ pan: { ...pan }, zoom }),
        set: (nextPan, nextZoom) => { pan = { ...nextPan }; zoom = nextZoom; transform(); },
        bounds: ids => {
            const targets = (ids?.length ? ids : state.instances.map(n => n.id))
                .map(id => {
                    const p = positions[id];
                    if (!p) return null;
                    const card = $('node-' + id);
                    const w = Math.max(card?.offsetWidth || 0, nodeSizes[id]?.width || 0, CARD_WIDTH);
                    const h = Math.max(card?.offsetHeight || 0, nodeSizes[id]?.height || 0, 120);
                    return { x: p.x, y: p.y, w, h };
                }).filter(Boolean);
            if (!targets.length) return null;
            const minX = Math.min(...targets.map(r => r.x));
            const minY = Math.min(...targets.map(r => r.y));
            const maxX = Math.max(...targets.map(r => r.x + r.w));
            const maxY = Math.max(...targets.map(r => r.y + r.h));
            return { x: minX, y: minY, width: maxX - minX, height: maxY - minY };
        },
    });
    for (const addon of addons) {
        if (!addon.action) continue;
        const item = button(addon.action, async () => {
            try {
                resultId = null;
                const module = await import('/addons/' + addon.id + '/action.js');
                await module.open({
                    views:savedViews(), button, el, ask, toast, request,
                    nodes:state.instances, outputGrid, renderOutputs, renderMime,
                    key:viewportKey + ':' + addon.id,
                    dialog:$('result-dialog'), title:$('result-title'), body:$('result-body'),
                    canvasEl:$('canvas'), worldEl:world, camera:makeCamera(),
                });
            } catch (error) { toast(error.message, true); }
        });
        if (addon.action_location === 'settings') {
            $('project-tools-group').hidden = false;
            $('project-tools').append(item);
        }
        else $('saved-views').after(item);
    }
    libraries = await request('library').catch(() => ({}));
    await refresh(true);
    for (const addon of addons) {
        if (!addon.palette || addon.viewer_url) continue;
        import('/addons/' + addon.id + '/action.js').then(async module => {
            if (typeof module.mount !== 'function') return;
            const ctrl = await module.mount({
                worldEl:world, canvasEl:$('canvas'),
                button, el, toast, request, renderMime,
                getZoom:() => zoom, camera:makeCamera(),
                clearNodeSelection:() => select(null),
                onMutate:() => { undoSources.push(addon.id); redoSources.length = 0; },
            });
            if (ctrl) {
                canvasAddons.set(addon.id, ctrl);
                if (drawer === 'library') renderPalette();
            }
        }).catch(error => toast(error.message, true));
    }
    const canvas = state.viewport_id;
    const destination = () => '#' + [canvas, ...scopes.map(s => s.owner.split('/').at(-1)), activeModel].filter(Boolean).join('/');
    if (target === canvas) {
        for (const id of route) {
            const node = state.instances.find(n => n.id === id);
            if (!node || !['group','meta'].includes(node.definition.kind)) break;
            const depth = scopes.length;
            await openInterior(node);
            if (node.definition.kind === 'meta' || scopes.length === depth) break;
        }
    }
    function remember() {
        try {
            localStorage.setItem('graphimo-work:' + viewportKey, JSON.stringify({
                ids:[...selectedIds], drawer, codeTarget, query:$('search').value, category,
            }));
        } catch { /* private browsing */ }
    }
    if (!inModel()) {
        let saved;
        try { saved = JSON.parse(localStorage.getItem('graphimo-work:' + viewportKey)); } catch {}
        if (saved) {
            selectedIds = new Set(state.instances.filter(n => saved.ids?.includes(n.id)).map(n => n.id));
            selected = selectedIds.values().next().value || null;
            renderNodes();
            if (saved.drawer === 'inspector' && state.instances.some(n => n.id === saved.codeTarget)) {
                codeTarget = saved.codeTarget;
                showDrawer('inspector');
                renderInspector(true);
            } else if (saved.drawer === 'library') {
                $('search').value = saved.query || '';
                setCategory(saved.category);
                openLibrary();
            } else if (saved.drawer === 'terminal') showDrawer('terminal');
        }
    }
    history.replaceState(null, '', destination());
    window.addEventListener('pagehide', remember);
    window.addEventListener('hashchange', () => location.reload());
    window.addEventListener('graphimo-route', () => {
        if (location.hash !== destination()) history.pushState(null, '', destination());
    });
    let idleTicks = 0;
    setInterval(() => {
        if (!state?.busy && drawer !== 'terminal' && !customPending &&
            ++idleTicks % (document.hidden ? 20 : inModel() ? 5 : 3)) return;
        void refresh();
    }, 650);
}
catch (e) {
    toast(e.message, true);
}
