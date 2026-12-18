// Clean run comparison workspace opened directly from History.
const TONES = ['#68b5ff', '#f2b950', '#72d6a1', '#c65d98', '#8982eb', '#ff8585'];

function makePanelId() {
    return Math.random().toString(36).slice(2, 9);
}

export async function openComparison({button, el, toast, request, key, dialog, title, body, preselected = [], runDisplayName}) {
    const runs = await request('experiments');
    if (!runs.length) return toast('Run a block first to record an experiment.');

    const colorOf = new Map(runs.map((r, i) => [r.id, TONES[i % TONES.length]]));
    const seriesCache = new Map();
    const activeIds = new Set(
        Array.isArray(preselected) && preselected.length >= 1
            ? preselected.filter(id => runs.some(r => r.id === id))
            : runs.slice(0, 3).map(r => r.id)
    );
    if (!activeIds.size) activeIds.add(runs[0].id);

    const storageKey = (key || 'graphimo:history') + ':panels';
    let panels;
    try { panels = JSON.parse(localStorage.getItem(storageKey) || 'null'); } catch { panels = null; }
    if (!Array.isArray(panels) || !panels.length) {
        panels = [
            {id: makePanelId(), type: 'chart', metric: ''},
            {id: makePanelId(), type: 'diff'},
        ];
    }
    const savePanels = () => { try { localStorage.setItem(storageKey, JSON.stringify(panels)); } catch {} };

    function getSeries(runId) {
        if (!seriesCache.has(runId)) {
            seriesCache.set(runId, request('experiments/series', {run_id: runId}).catch(() => ({})));
        }
        return seriesCache.get(runId);
    }

    dialog.classList.add('cmp-dialog');
    title.textContent = 'History · Compare';

    const root = el('div', 'cmp-root');
    const bar = el('div', 'cmp-bar');
    const chips = el('div', 'cmp-chips');
    const actions = el('div', 'cmp-actions');

    const addRunSelect = el('select', 'cmp-add-run');
    addRunSelect.setAttribute('aria-label', 'Include run');
    addRunSelect.onchange = () => {
        if (addRunSelect.value) {
            activeIds.add(addRunSelect.value);
            addRunSelect.value = '';
            renderChips();
            renderPanels();
        }
    };

    const addWrap = el('div', 'cmp-add-wrap');
    const addMenu = el('div', 'cmp-add-menu');
    addMenu.hidden = true;
    const addBtn = button('+ Add Panel', () => { addMenu.hidden = !addMenu.hidden; });
    addBtn.classList.add('primary');
    for (const [type, label] of [['chart', 'Metric Chart'], ['table', 'Runs Table'], ['diff', 'Code & Block Diff']]) {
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
            for (const r of runs.filter(x => activeIds.has(x.id))) {
                const {files, view, ...rest} = await request('experiment', {run_id: r.id, source: true});
                exported.push({...rest, files, series: await getSeries(r.id)});
            }
            const blob = new Blob([JSON.stringify({runs: exported}, null, 2)], {type: 'application/json'});
            const url = URL.createObjectURL(blob);
            const a = el('a');
            a.href = url;
            a.download = 'runs-comparison.json';
            a.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
        } catch (e) { toast(e.message, true); }
        finally { exportBtn.disabled = false; }
    });

    actions.append(addRunSelect, exportBtn, addWrap);
    bar.append(chips, actions);

    const grid = el('div', 'cmp-panels');
    root.append(bar, grid);
    body.replaceChildren(root);

    function renderChips() {
        chips.replaceChildren();
        addRunSelect.replaceChildren(new Option('+ Run…', ''));
        for (const r of runs) {
            if (activeIds.has(r.id)) {
                const chip = el('button', 'cmp-chip');
                chip.type = 'button';
                const dot = el('span', 'cmp-dot');
                dot.style.background = colorOf.get(r.id);
                chip.append(dot, document.createTextNode(runDisplayName(r)), el('span', 'cmp-chip-x', '×'));
                chip.title = 'Remove from comparison';
                chip.onclick = () => {
                    if (activeIds.size <= 1) return;
                    activeIds.delete(r.id);
                    renderChips();
                    renderPanels();
                };
                chips.append(chip);
            } else {
                addRunSelect.add(new Option(runDisplayName(r), r.id));
            }
        }
        addRunSelect.hidden = addRunSelect.options.length <= 1;
    }

    async function renderChartPanel(panel, headActions, pBody) {
        const activeRuns = runs.filter(r => activeIds.has(r.id));
        const allSeries = await Promise.all(activeRuns.map(async r => [r, await getSeries(r.id)]));
        const metricSet = new Set();
        for (const [, curves] of allSeries) for (const m of Object.keys(curves || {})) metricSet.add(m);
        const metrics = [...metricSet].sort();

        const select = el('select');
        select.setAttribute('aria-label', 'Panel metric');
        for (const m of metrics) select.add(new Option(m, m));
        if (!panel.metric || !metricSet.has(panel.metric)) panel.metric = metrics[0] || '';
        select.value = panel.metric;
        select.onchange = () => { panel.metric = select.value; savePanels(); draw(); };
        headActions.prepend(select);

        const wrap = el('div', 'cmp-chart-wrap');
        const canvas = el('canvas', 'cmp-chart-canvas');
        const tooltip = el('div', 'cmp-chart-tip');
        tooltip.hidden = true;
        wrap.append(canvas, tooltip);

        const footer = el('div', 'cmp-chart-foot');
        const legend = el('div', 'cmp-legend');
        const deltaCheck = el('input');
        deltaCheck.type = 'checkbox';
        deltaCheck.checked = !!panel.delta;
        const deltaLbl = el('label', 'cmp-delta-toggle', 'Δ shared steps');
        deltaLbl.prepend(deltaCheck);
        deltaCheck.onchange = () => { panel.delta = deltaCheck.checked; savePanels(); draw(); };
        footer.append(legend, deltaLbl);
        pBody.append(wrap, footer);

        function draw(hoverRatio = null) {
            const dpr = window.devicePixelRatio || 1;
            const cssW = Math.max(320, wrap.clientWidth || 520);
            const cssH = 220;
            canvas.width = cssW * dpr;
            canvas.height = cssH * dpr;
            canvas.style.width = cssW + 'px';
            canvas.style.height = cssH + 'px';
            const ctx = canvas.getContext('2d');
            ctx.scale(dpr, dpr);
            ctx.clearRect(0, 0, cssW, cssH);

            legend.replaceChildren();
            if (!panel.metric) {
                ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue('--muted') || '#888';
                ctx.font = '12px system-ui, sans-serif';
                ctx.textAlign = 'center';
                ctx.fillText('No step metrics recorded on selected runs.', cssW / 2, cssH / 2);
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
                ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue('--muted') || '#888';
                ctx.font = '12px system-ui, sans-serif';
                ctx.textAlign = 'center';
                ctx.fillText('No points for ' + panel.metric, cssW / 2, cssH / 2);
                return;
            }

            let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
            for (const l of lines) for (const [x, y] of l.pts) {
                minX = Math.min(minX, x); maxX = Math.max(maxX, x);
                minY = Math.min(minY, y); maxY = Math.max(maxY, y);
            }
            const padL = 46, padR = 14, padT = 14, padB = 24;
            const W = cssW - padL - padR, H = cssH - padT - padB;
            const sx = x => padL + (maxX === minX ? W / 2 : (x - minX) / (maxX - minX) * W);
            const sy = y => padT + H - (maxY === minY ? H / 2 : (y - minY) / (maxY - minY) * H);

            const cs = getComputedStyle(document.documentElement);
            const lineCol = cs.getPropertyValue('--line') || '#36383b';
            const mutedCol = cs.getPropertyValue('--muted') || '#8e9299';

            ctx.font = '10px ui-monospace, monospace';
            ctx.fillStyle = mutedCol;
            ctx.strokeStyle = lineCol;
            ctx.lineWidth = 1;
            for (let i = 0; i <= 4; i++) {
                const yVal = minY + (maxY - minY) * (i / 4);
                const py = Math.round(sy(yVal)) + 0.5;
                ctx.save();
                ctx.setLineDash([3, 3]);
                ctx.beginPath();
                ctx.moveTo(padL, py);
                ctx.lineTo(cssW - padR, py);
                ctx.stroke();
                ctx.restore();
                ctx.textAlign = 'right';
                ctx.fillText(Number.isFinite(yVal) ? yVal.toPrecision(3) : '', padL - 6, py + 3);
            }

            ctx.textAlign = 'center';
            for (const xVal of [minX, (minX + maxX) / 2, maxX]) {
                ctx.fillText(String(Math.round(xVal * 100) / 100), sx(xVal), cssH - 6);
            }

            for (const l of lines) {
                ctx.strokeStyle = l.color;
                ctx.lineWidth = 2.2;
                ctx.lineJoin = 'round';
                ctx.lineCap = 'round';
                ctx.beginPath();
                l.pts.forEach(([x, y], idx) => {
                    if (idx === 0) ctx.moveTo(sx(x), sy(y));
                    else ctx.lineTo(sx(x), sy(y));
                });
                ctx.stroke();

                const item = el('span', 'cmp-legend-item');
                const dot = el('span', 'cmp-dot');
                dot.style.background = l.color;
                item.append(dot, document.createTextNode(runDisplayName(l.run)));
                legend.append(item);
            }

            if (hoverRatio !== null && hoverRatio >= 0 && hoverRatio <= 1) {
                const hx = padL + hoverRatio * W;
                const targetX = minX + hoverRatio * (maxX - minX);
                ctx.save();
                ctx.strokeStyle = mutedCol;
                ctx.setLineDash([2, 3]);
                ctx.beginPath();
                ctx.moveTo(hx, padT);
                ctx.lineTo(hx, padT + H);
                ctx.stroke();
                ctx.restore();

                const rows = [];
                for (const l of lines) {
                    let best = l.pts[0];
                    for (const p of l.pts) if (Math.abs(p[0] - targetX) < Math.abs(best[0] - targetX)) best = p;
                    ctx.fillStyle = l.color;
                    ctx.beginPath();
                    ctx.arc(sx(best[0]), sy(best[1]), 3.5, 0, Math.PI * 2);
                    ctx.fill();
                    rows.push(`${runDisplayName(l.run)}: ${best[1].toPrecision(4)} @ ${best[0]}`);
                }
                tooltip.textContent = rows.join('\n');
                tooltip.hidden = false;
            } else {
                tooltip.hidden = true;
            }
        }

        canvas.onmousemove = e => {
            const rect = canvas.getBoundingClientRect();
            const ratio = (e.clientX - rect.left - 46) / Math.max(1, rect.width - 60);
            draw(ratio >= 0 && ratio <= 1 ? ratio : null);
        };
        canvas.onmouseleave = () => draw(null);
        requestAnimationFrame(() => draw(null));
    }

    function renderTablePanel(pBody) {
        const activeRuns = runs.filter(r => activeIds.has(r.id));
        const wrap = el('div', 'cmp-table-wrap');
        const table = el('table', 'cmp-table');
        const thead = el('thead');
        thead.innerHTML = '<tr><th>Run</th><th>Status</th><th>Duration</th><th>Started</th><th>Group</th></tr>';
        const tbody = el('tbody');
        for (const r of activeRuns) {
            const tr = el('tr');
            const nameTd = el('td');
            const dot = el('span', 'cmp-dot');
            dot.style.background = colorOf.get(r.id);
            nameTd.append(dot, document.createTextNode(runDisplayName(r)));
            const dur = Number.isFinite(r.seconds) ? `${r.seconds.toFixed(2)} s` : '—';
            const started = r.started ? new Date(r.started * 1000).toLocaleString() : '—';
            tr.append(nameTd, el('td', '', r.status || '—'), el('td', '', dur), el('td', '', started), el('td', '', r.group || '—'));
            tbody.append(tr);
        }
        table.append(thead, tbody);
        wrap.append(table);
        pBody.append(wrap);
    }

    function renderDiffPanel(pBody) {
        const activeRuns = runs.filter(r => activeIds.has(r.id));
        const list = activeRuns.length >= 2 ? activeRuns : runs;
        const selRow = el('div', 'cmp-diff-selectors');
        const earlierSel = el('select');
        earlierSel.setAttribute('aria-label', 'Earlier');
        const laterSel = el('select');
        laterSel.setAttribute('aria-label', 'Later');
        for (const r of list) {
            earlierSel.add(new Option(runDisplayName(r), r.id));
            laterSel.add(new Option(runDisplayName(r), r.id));
        }
        earlierSel.selectedIndex = Math.min(1, list.length - 1);
        laterSel.selectedIndex = 0;
        selRow.append(el('span', 'hint', 'Earlier'), earlierSel, el('span', 'hint', 'vs'), laterSel);
        const diffBody = el('div', 'cmp-diff-body');
        pBody.append(selRow, diffBody);

        async function updateDiff() {
            diffBody.textContent = 'Loading…';
            try {
                const diff = await request('experiments/compare', {earlier: earlierSel.value, later: laterSel.value});
                diffBody.replaceChildren();
                const rows = el('div', 'cmp-diff-rows');
                const addRow = (k, v) => {
                    const row = el('div', 'cmp-diff-row');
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
                    const d = el('details', 'cmp-patch');
                    const pre = el('pre', '', diff.patch);
                    d.append(el('summary', '', 'Inspect Python changes'), pre);
                    diffBody.append(d);
                }
            } catch (e) { diffBody.textContent = e.message; }
        }
        earlierSel.onchange = laterSel.onchange = updateDiff;
        updateDiff();
    }

    function renderPanels() {
        grid.replaceChildren();
        for (const panel of panels) {
            const card = el('section', 'cmp-panel' + (panel.type === 'table' ? ' is-wide' : ''));
            const head = el('div', 'cmp-panel-head');
            const titleMap = {chart: 'Metric Chart', table: 'Runs Table', diff: 'Code & Block Diff'};
            head.append(el('span', 'cmp-panel-title', titleMap[panel.type] || 'Panel'));
            const headActions = el('div', 'cmp-panel-actions');
            const rm = button('×', () => {
                panels = panels.filter(p => p.id !== panel.id);
                savePanels();
                renderPanels();
            });
            rm.title = 'Remove panel';
            headActions.append(rm);
            head.append(headActions);

            const pBody = el('div', 'cmp-panel-body');
            card.append(head, pBody);
            grid.append(card);

            if (panel.type === 'chart') void renderChartPanel(panel, headActions, pBody);
            else if (panel.type === 'table') renderTablePanel(pBody);
            else if (panel.type === 'diff') renderDiffPanel(pBody);
        }
    }

    if (dialog.open) dialog.close();
    document.body.classList.add('cmp-active');
    dialog.addEventListener('close', () => {
        dialog.classList.remove('cmp-dialog');
        document.body.classList.remove('cmp-active');
    }, {once: true});

    renderChips();
    renderPanels();
    dialog.show();

    return {
        sync(nextIds) {
            if (!dialog.open || !dialog.classList.contains('cmp-dialog')) return;
            const valid = (nextIds || []).filter(id => runs.some(r => r.id === id));
            if (!valid.length) return;
            activeIds.clear();
            for (const id of valid) activeIds.add(id);
            renderChips();
            renderPanels();
        },
    };
}
