const PALETTE = ['#5c7cfa', '#f76707', '#ae3ec9', '#20c997', '#e64980', '#339af0', '#fcc419', '#94d82d'];
const RUN_ADJ = ['brisk', 'calm', 'vivid', 'swift', 'amber', 'crisp', 'bold', 'clear', 'keen', 'warm', 'neat', 'pure', 'solar', 'lunar', 'solid', 'agile'];
const RUN_NOUN = ['comet', 'pulse', 'prism', 'ridge', 'spark', 'orbit', 'vector', 'delta', 'forge', 'drift', 'crest', 'beacon', 'flux', 'nexus', 'scope', 'trail'];

function runDisplayName(run) {
    if (run?.name && String(run.name).trim()) return String(run.name).trim();
    const id = String(run?.id || '000000');
    let h = 0;
    for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
    return `${RUN_ADJ[h % RUN_ADJ.length]}-${RUN_NOUN[(h >>> 4) % RUN_NOUN.length]}-${String(h % 97 + 3).padStart(2, '0')}`;
}

function ensureStyles() {
    const id = 'graphimo-experiments-css';
    if (document.getElementById(id)) return;
    const link = document.createElement('link');
    link.id = id;
    link.rel = 'stylesheet';
    link.href = '/addons/experiments/experiments.css';
    document.head.append(link);
}

function makePanelId() {
    return Math.random().toString(36).slice(2, 9);
}

export async function open({button, el, ask, toast, request, key, dialog, title, body, preselected = []}) {
    ensureStyles();
    const runs = await request('experiments');
    if (!runs.length) return toast('Run a block first to record an experiment.');

    const colorOf = new Map(runs.map((r, i) => [r.id, PALETTE[i % PALETTE.length]]));
    const seriesCache = new Map();
    const visibleIds = new Set(
        Array.isArray(preselected) && preselected.length >= 2
            ? preselected.filter(id => runs.some(r => r.id === id))
            : runs.slice(0, 8).map(r => r.id)
    );
    if (!visibleIds.size) visibleIds.add(runs[0].id);

    const storageKey = (key || 'graphimo:experiments') + ':panels';
    let panels;
    try {
        panels = JSON.parse(localStorage.getItem(storageKey) || 'null');
    } catch { panels = null; }
    if (!Array.isArray(panels) || !panels.length) {
        panels = [
            {id: makePanelId(), type: 'chart', metric: ''},
            {id: makePanelId(), type: 'table'},
            {id: makePanelId(), type: 'diff'},
        ];
    }
    function savePanels() {
        try { localStorage.setItem(storageKey, JSON.stringify(panels)); } catch {}
    }

    async function getSeries(runId) {
        if (!seriesCache.has(runId)) {
            seriesCache.set(runId, request('experiments/series', {run_id: runId}).catch(() => ({})));
        }
        return seriesCache.get(runId);
    }

    dialog.classList.add('exp-dialog');
    title.textContent = 'Experiments';

    const shell = el('div', 'exp-shell');
    const sidebar = el('aside', 'exp-sidebar');
    const sideHead = el('div', 'exp-sidebar-head');
    sideHead.append(el('span', '', `Runs (${runs.length})`));
    const sideCtrls = el('div', 'exp-sidebar-controls');
    const runSearch = el('input');
    runSearch.type = 'search';
    runSearch.placeholder = 'Search runs…';
    runSearch.setAttribute('aria-label', 'Search runs');

    const visBar = el('div', 'exp-vis-bar');
    const visCount = el('span', '', '');
    const visActions = el('div', 'exp-vis-actions');
    visActions.append(
        button('All', () => { for (const r of runs) visibleIds.add(r.id); renderSidebar(); renderPanels(); }),
        button('None', () => { visibleIds.clear(); renderSidebar(); renderPanels(); }),
    );
    visBar.append(visCount, visActions);
    sideCtrls.append(runSearch, visBar);
    const runList = el('div', 'exp-run-list');
    sidebar.append(sideHead, sideCtrls, runList);

    const main = el('div', 'exp-main');
    const topbar = el('div', 'exp-topbar');
    const topLeft = el('div', 'exp-topbar-left');
    const toggleRunsBtn = button('Runs', () => {
        shell.classList.toggle('runs-collapsed');
    });
    const panelCountLabel = el('span', 'hint', '');
    topLeft.append(toggleRunsBtn, panelCountLabel);

    const topRight = el('div', 'exp-topbar-right');
    const addWrap = el('div', 'exp-add-wrap');
    const addBtn = button('+ Add Panel', () => {
        addMenu.hidden = !addMenu.hidden;
    });
    addBtn.classList.add('primary');
    const addMenu = el('div', 'exp-add-menu');
    addMenu.hidden = true;
    for (const [type, label] of [['chart', 'Metric Chart'], ['table', 'Runs Table'], ['diff', 'Compare & Diff']]) {
        addMenu.append(button(label, () => {
            addMenu.hidden = true;
            panels.push({id: makePanelId(), type, metric: ''});
            savePanels();
            renderPanels();
        }));
    }
    addWrap.append(addBtn, addMenu);

    const exportBtn = button('Export JSON', async () => {
        exportBtn.disabled = true;
        try {
            const exported = [];
            for (const r of runs.filter(x => visibleIds.has(x.id))) {
                const {files, view, ...rest} = await request('experiment', {run_id: r.id, source: true});
                const curves = await getSeries(r.id);
                exported.push({...rest, files, series: curves});
            }
            const blob = new Blob([JSON.stringify({runs: exported}, null, 2)], {type: 'application/json'});
            const url = URL.createObjectURL(blob);
            const a = el('a');
            a.href = url;
            a.download = 'experiments.json';
            a.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
        } catch (e) { toast(e.message, true); }
        finally { exportBtn.disabled = false; }
    });

    topRight.append(exportBtn, addWrap);
    topbar.append(topLeft, topRight);

    const panelsGrid = el('div', 'exp-panels');
    main.append(topbar, panelsGrid);
    shell.append(sidebar, main);
    body.replaceChildren(shell);

    function renderSidebar() {
        const q = runSearch.value.trim().toLowerCase();
        visCount.textContent = `${visibleIds.size} visualized`;
        runList.replaceChildren();
        for (const run of runs) {
            const name = runDisplayName(run);
            if (q && !`${name} ${run.status} ${run.id} ${run.group || ''}`.toLowerCase().includes(q)) continue;
            const visible = visibleIds.has(run.id);
            const row = el('div', 'exp-run-row' + (visible ? '' : ' is-hidden'));
            const eye = button(visible ? '👁' : '○', () => {
                if (visibleIds.has(run.id)) visibleIds.delete(run.id);
                else visibleIds.add(run.id);
                renderSidebar();
                renderPanels();
            });
            eye.className = 'exp-eye';
            eye.title = visible ? 'Hide run' : 'Show run';
            const dot = el('span', 'exp-dot');
            dot.style.background = colorOf.get(run.id);
            const meta = el('div', 'exp-run-meta');
            const dur = Number.isFinite(run.seconds) ? `${run.seconds.toFixed(1)}s` : run.status;
            meta.append(el('span', 'exp-run-name', name), el('span', 'exp-run-sub', `${run.status} · ${dur}`));
            row.append(eye, dot, meta);
            row.onclick = e => {
                if (e.target === eye) return;
                eye.click();
            };
            runList.append(row);
        }
    }

    async function renderChartPanel(panel, headActions, panelBody) {
        const activeRuns = runs.filter(r => visibleIds.has(r.id));
        const allSeries = await Promise.all(activeRuns.map(async r => [r, await getSeries(r.id)]));
        const metricSet = new Set();
        for (const [, curves] of allSeries) {
            for (const m of Object.keys(curves || {})) metricSet.add(m);
        }
        const metrics = [...metricSet].sort();
        const select = el('select');
        select.setAttribute('aria-label', 'Panel metric');
        for (const m of metrics) select.add(new Option(m, m));
        if (!panel.metric || !metricSet.has(panel.metric)) panel.metric = metrics[0] || '';
        select.value = panel.metric;
        select.onchange = () => {
            panel.metric = select.value;
            savePanels();
            draw();
        };
        headActions.prepend(select);

        const deltaCheck = el('input');
        deltaCheck.type = 'checkbox';
        deltaCheck.checked = !!panel.delta;
        const deltaLabel = el('label', '', ' Difference at shared steps');
        deltaLabel.style.fontSize = '11px';
        deltaLabel.prepend(deltaCheck);
        deltaCheck.onchange = () => { panel.delta = deltaCheck.checked; savePanels(); draw(); };

        const chartWrap = el('div', 'exp-chart-wrap');
        const ns = 'http://www.w3.org/2000/svg';
        const svg = document.createElementNS(ns, 'svg');
        svg.setAttribute('class', 'exp-chart-svg');
        svg.setAttribute('viewBox', '0 0 600 240');
        const tooltip = el('div', 'exp-chart-tooltip');
        tooltip.hidden = true;
        chartWrap.append(svg, tooltip);
        const legend = el('div', 'exp-legend');
        panelBody.append(chartWrap, legend, deltaLabel);

        function draw() {
            svg.replaceChildren();
            legend.replaceChildren();
            if (!panel.metric) {
                panelBody.prepend(el('p', 'hint', 'No step metrics recorded on the visible runs yet.'));
                return;
            }
            const lines = allSeries.map(([r, curves]) => ({
                run: r,
                color: colorOf.get(r.id),
                pts: (curves[panel.metric] || []).slice().sort((a, b) => a[0] - b[0]),
            })).filter(l => l.pts.length);

            if (deltaCheck.checked && lines.length >= 2) {
                const base = new Map(lines[0].pts);
                for (let i = 1; i < lines.length; i++) {
                    lines[i].pts = lines[i].pts.filter(([x]) => base.has(x)).map(([x, y]) => [x, y - base.get(x)]);
                }
                lines.shift();
            }

            if (!lines.length) {
                const txt = document.createElementNS(ns, 'text');
                txt.setAttribute('x', '300');
                txt.setAttribute('y', '120');
                txt.setAttribute('text-anchor', 'middle');
                txt.setAttribute('class', 'exp-chart-axis');
                txt.textContent = 'No points for ' + panel.metric;
                svg.append(txt);
                return;
            }

            let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
            for (const l of lines) for (const [x, y] of l.pts) {
                minX = Math.min(minX, x); maxX = Math.max(maxX, x);
                minY = Math.min(minY, y); maxY = Math.max(maxY, y);
            }
            const padL = 48, padR = 14, padT = 14, padB = 26;
            const W = 600 - padL - padR, H = 240 - padT - padB;
            const sx = x => padL + (maxX === minX ? W / 2 : (x - minX) / (maxX - minX) * W);
            const sy = y => padT + H - (maxY === minY ? H / 2 : (y - minY) / (maxY - minY) * H);

            const grid = document.createElementNS(ns, 'g');
            grid.setAttribute('class', 'exp-chart-grid');
            for (let i = 0; i <= 4; i++) {
                const yVal = minY + (maxY - minY) * (i / 4);
                const py = sy(yVal);
                const gl = document.createElementNS(ns, 'line');
                gl.setAttribute('x1', String(padL));
                gl.setAttribute('x2', String(600 - padR));
                gl.setAttribute('y1', py.toFixed(1));
                gl.setAttribute('y2', py.toFixed(1));
                grid.append(gl);
                const lbl = document.createElementNS(ns, 'text');
                lbl.setAttribute('x', String(padL - 6));
                lbl.setAttribute('y', (py + 3).toFixed(1));
                lbl.setAttribute('text-anchor', 'end');
                lbl.setAttribute('class', 'exp-chart-axis');
                lbl.textContent = Number.isFinite(yVal) ? yVal.toPrecision(3) : '';
                svg.append(lbl);
            }
            svg.append(grid);

            for (const xVal of [minX, (minX + maxX) / 2, maxX]) {
                const lbl = document.createElementNS(ns, 'text');
                lbl.setAttribute('x', sx(xVal).toFixed(1));
                lbl.setAttribute('y', String(240 - 6));
                lbl.setAttribute('text-anchor', 'middle');
                lbl.setAttribute('class', 'exp-chart-axis');
                lbl.textContent = String(Math.round(xVal * 100) / 100);
                svg.append(lbl);
            }

            for (const l of lines) {
                const path = document.createElementNS(ns, 'path');
                path.setAttribute('fill', 'none');
                path.setAttribute('stroke', l.color);
                path.setAttribute('stroke-width', '2.2');
                path.setAttribute('d', l.pts.map(([x, y], idx) => `${idx === 0 ? 'M' : 'L'}${sx(x).toFixed(1)},${sy(y).toFixed(1)}`).join(' '));
                svg.append(path);

                const item = el('span', 'exp-legend-item');
                const dot = el('span', 'exp-dot');
                dot.style.background = l.color;
                item.append(dot, document.createTextNode(runDisplayName(l.run)));
                legend.append(item);
            }

            const hoverLine = document.createElementNS(ns, 'line');
            hoverLine.setAttribute('y1', String(padT));
            hoverLine.setAttribute('y2', String(padT + H));
            hoverLine.setAttribute('stroke', 'var(--muted)');
            hoverLine.setAttribute('stroke-dasharray', '2 2');
            hoverLine.style.display = 'none';
            svg.append(hoverLine);

            svg.onmousemove = e => {
                const rect = svg.getBoundingClientRect();
                const rx = ((e.clientX - rect.left) / rect.width) * 600;
                if (rx < padL || rx > 600 - padR) { tooltip.hidden = true; hoverLine.style.display = 'none'; return; }
                const targetX = minX + ((rx - padL) / W) * (maxX - minX);
                hoverLine.style.display = '';
                hoverLine.setAttribute('x1', rx.toFixed(1));
                hoverLine.setAttribute('x2', rx.toFixed(1));
                const rows = [];
                for (const l of lines) {
                    let best = l.pts[0];
                    for (const p of l.pts) if (Math.abs(p[0] - targetX) < Math.abs(best[0] - targetX)) best = p;
                    rows.push(`${runDisplayName(l.run)}: ${best[1].toPrecision(4)} @ ${best[0]}`);
                }
                tooltip.textContent = rows.join('\n');
                tooltip.style.whiteSpace = 'pre';
                tooltip.hidden = false;
            };
            svg.onmouseleave = () => { tooltip.hidden = true; hoverLine.style.display = 'none'; };
        }
        draw();
    }

    function renderTablePanel(panelBody) {
        const activeRuns = runs.filter(r => visibleIds.has(r.id));
        const wrap = el('div', 'exp-table-wrap');
        const table = el('table', 'exp-table');
        const thead = el('thead');
        thead.innerHTML = '<tr><th>Run</th><th>Status</th><th>Duration</th><th>Started</th><th>Group</th></tr>';
        const tbody = el('tbody');
        for (const r of activeRuns) {
            const tr = el('tr');
            const nameTd = el('td');
            const dot = el('span', 'exp-dot');
            dot.style.background = colorOf.get(r.id);
            dot.style.display = 'inline-block';
            dot.style.marginRight = '6px';
            nameTd.append(dot, document.createTextNode(runDisplayName(r)));
            const dur = Number.isFinite(r.seconds) ? `${r.seconds.toFixed(2)} s` : '—';
            const started = r.started ? new Date(r.started * 1000).toLocaleString() : '—';
            tr.append(nameTd, el('td', '', r.status || '—'), el('td', '', dur), el('td', '', started), el('td', '', r.group || '—'));
            tbody.append(tr);
        }
        table.append(thead, tbody);
        wrap.append(table);
        panelBody.append(wrap);
    }

    function renderDiffPanel(panelBody) {
        const selectors = el('div', 'exp-diff-selectors');
        const earlierSel = el('select');
        earlierSel.setAttribute('aria-label', 'Earlier');
        const laterSel = el('select');
        laterSel.setAttribute('aria-label', 'Later');
        for (const r of runs) {
            const label = `${runDisplayName(r)} · ${r.status}`;
            earlierSel.add(new Option(label, r.id));
            laterSel.add(new Option(label, r.id));
        }
        if (Array.isArray(preselected) && preselected.length >= 2) {
            earlierSel.value = preselected[preselected.length - 1];
            laterSel.value = preselected[0];
        } else {
            earlierSel.selectedIndex = Math.min(1, runs.length - 1);
            laterSel.selectedIndex = 0;
        }
        selectors.append(el('span', 'hint', 'Earlier'), earlierSel, el('span', 'hint', 'Later'), laterSel);
        const diffBody = el('div', '');
        panelBody.append(selectors, diffBody);

        async function updateDiff() {
            diffBody.textContent = 'Loading…';
            try {
                const diff = await request('experiments/compare', {earlier: earlierSel.value, later: laterSel.value});
                diffBody.replaceChildren();
                const rows = el('div', 'exp-diff-rows');
                const addRow = (k, v) => {
                    const row = el('div', 'exp-diff-row');
                    row.append(el('strong', '', k), el('span', '', v));
                    rows.append(row);
                };
                addRow('Python', diff.files.join(', ') || 'Unchanged');
                if (diff.canvas.length) addRow('Canvas', diff.canvas.join(', '));
                for (const [id, delta] of Object.entries(diff.blocks)) {
                    const detail = Object.entries(delta).filter(([k]) => !['version', 'run_id'].includes(k))
                        .map(([k, vals]) => `${k}: ${vals.map(v => v ?? '—').join(' → ')}`);
                    addRow(id, detail.join(' · ') || 'Unchanged');
                }
                diffBody.append(rows);
                if (diff.patch) {
                    const d = el('details');
                    const pre = el('pre', '', diff.patch);
                    pre.style.cssText = 'max-height:220px;overflow:auto;font-size:11px';
                    d.append(el('summary', '', 'Inspect Python changes'), pre);
                    diffBody.append(d);
                }
            } catch (e) { diffBody.textContent = e.message; }
        }
        earlierSel.onchange = laterSel.onchange = updateDiff;
        updateDiff();
    }

    function renderPanels() {
        panelCountLabel.textContent = `${panels.length} panel${panels.length === 1 ? '' : 's'}`;
        panelsGrid.replaceChildren();
        for (const panel of panels) {
            const card = el('section', 'exp-panel' + (panel.type === 'table' ? ' is-wide' : ''));
            const head = el('div', 'exp-panel-head');
            const titleMap = {chart: 'Metric Chart', table: 'Runs Table', diff: 'Compare & Diff'};
            head.append(el('span', 'exp-panel-title', titleMap[panel.type] || 'Panel'));
            const headActions = el('div', 'exp-panel-actions');
            const rm = button('×', () => {
                panels = panels.filter(p => p.id !== panel.id);
                savePanels();
                renderPanels();
            });
            rm.title = 'Remove panel';
            headActions.append(rm);
            head.append(headActions);

            const pBody = el('div', 'exp-panel-body');
            card.append(head, pBody);
            panelsGrid.append(card);

            if (panel.type === 'chart') void renderChartPanel(panel, headActions, pBody);
            else if (panel.type === 'table') renderTablePanel(pBody);
            else if (panel.type === 'diff') renderDiffPanel(pBody);
        }
    }

    runSearch.oninput = renderSidebar;
    dialog.addEventListener('close', () => {
        dialog.classList.remove('exp-dialog');
    }, {once: true});

    renderSidebar();
    renderPanels();
    dialog.showModal();
}
