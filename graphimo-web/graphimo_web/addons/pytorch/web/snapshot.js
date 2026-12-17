// Measured calls, not inferred connections. Reuse the live layer glyphs.
window.renderSnapshot = data => {
    const root = document.getElementById('root');
    const theme = parent.getComputedStyle(parent.document.documentElement);
    document.documentElement.style.colorScheme = theme.colorScheme;
    for (const [name,source] of Object.entries({bg:'bg',surface:'surface',fg:'ink',muted:'muted'}))
        root.style.setProperty('--bh-'+name,theme.getPropertyValue('--'+source));
    root.replaceChildren();
    root.style.cssText = 'overflow:auto;height:100vh;background:var(--bh-bg);color:var(--bh-fg)';
    function format(value) {
        return Number.isFinite(value) ? value.toPrecision(4) : '—';
    }
    for (const [name,row] of Object.entries(data.layers || {})) {
        if (typeof row?.kind !== 'string') continue;
        const node = {name,kind:row.kind,inputs:[]};
        const shape = row.weight?.shape;
        if (row.kind === 'Linear' && Array.isArray(shape) && shape.length === 2 &&
            shape.every(n => Number.isSafeInteger(n) && n > 0)) node.widths = [...shape].reverse();
        const figure = window.liveDiagram({nodes:[node],curves:{}}, new Set());
        const panel = document.createElement('details');
        panel.className = 'bh-diagram';
        panel.style.cssText = 'height:auto;padding:8px;display:block;border-bottom:1px solid var(--bh-muted)';
        const title = document.createElement('summary');
        title.style.cursor = 'pointer';
        const dims = a => Array.isArray(a) ? a.join(' × ') : '—';
        title.textContent = name+' · '+row.kind+' · '+dims(row.input)+' → '+dims(row.activation?.shape)+' · '+format(row.host_ms)+' ms host';
        panel.append(title);
        const chart = document.createElementNS('http://www.w3.org/2000/svg','svg');
        chart.setAttribute('class','bl-drawing scheme-classic');
        chart.setAttribute('viewBox',figure.vb);
        chart.style.height = '70px';
        chart.innerHTML = figure.svg;
        panel.append(chart);
        for (const key of ['input_sample','activation','weight','gradient']) {
            const item = row[key];
            if (!Array.isArray(item?.sample)) continue;
            const line = document.createElement('p');
            line.textContent = (key === 'input_sample' ? 'input' : key)+' · sampled RMS '+format(item.rms)+' · ['+item.sample.map(format).join(', ')+']';
            if (Number.isFinite(item.zero_fraction)) line.textContent += ' · '+(100*item.zero_fraction).toFixed(1)+'% zeros';
            if (item.nonfinite) line.textContent += ' · '+item.nonfinite+' non-finite';
            if (item.std === 0) line.textContent += ' · constant sample';
            if (Number.isFinite(item.std)) line.textContent += ' · σ '+format(item.std);
            panel.append(line);
        }
        panel.open = !root.childElementCount;
        root.append(panel);
    }
};
