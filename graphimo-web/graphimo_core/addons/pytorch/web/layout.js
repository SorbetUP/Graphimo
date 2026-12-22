// Deterministic layered layout for graphs that actually branch.
window.layeredLayoutRequired = (nodes, ids, layout) => {
    if (layout === 'column' || ids.length < 2) return false;
    if (layout === 'layered') return true;
    const index = new Set(ids), fanout = new Map();
    for (const i of ids) for (const src of nodes[i].inputs) {
        if (index.has(src)) fanout.set(src, (fanout.get(src) || 0) + 1);
    }
    const roots = ids.filter(i => !nodes[i].inputs.some(src => index.has(src))).length;
    return roots > 1 || ids.some(i =>
        nodes[i].inputs.filter(src => index.has(src)).length > 1 || (fanout.get(i) || 0) > 1);
};

window.layeredDiagram = ({nodes, ids, glyph, prefix, text, esc}) => {
    const items = new Map(ids.map(i => [i, glyph(i)]));
    const index = new Map(ids.map((id, position) => [id, position]));
    const consumers = new Map(ids.map(i => [i, []]));
    for (const i of ids) for (const src of nodes[i].inputs) {
        if (consumers.has(src)) consumers.get(src).push(i);
    }

    const assigned = new Map();
    function assign(i, seen = new Set()) {
        if (assigned.has(i)) return assigned.get(i);
        if (seen.has(i)) return 0;
        const next = new Set(seen);
        next.add(i);
        const dependencies = nodes[i].inputs.filter(src => index.has(src));
        const value = dependencies.length ? 1 + Math.max(...dependencies.map(src => assign(src, next))) : 0;
        assigned.set(i, value);
        return value;
    }
    ids.forEach(i => assign(i));
    const layers = Array.from({length: Math.max(...assigned.values()) + 1}, () => []);
    ids.forEach(i => layers[assigned.get(i)].push(i));

    const gapX = 34, gapY = 110;
    function centers() {
        const result = new Map();
        for (const layer of layers) {
            let x = 0;
            for (const i of layer) {
                result.set(i, x + items.get(i).w / 2);
                x += items.get(i).w + gapX;
            }
        }
        return result;
    }

    // Alternate predecessor and successor barycenters to untangle parallel branches.
    for (let pass = 0; pass < 4; pass++) {
        const current = centers(), forward = pass % 2 === 0;
        const order = layers.map((_, i) => i);
        if (!forward) order.reverse();
        for (const layer of order) {
            if ((forward && layer === 0) || (!forward && layer === layers.length - 1)) continue;
            const scores = new Map();
            for (const i of layers[layer]) {
                const linked = forward ? nodes[i].inputs.filter(src => index.has(src)) : consumers.get(i);
                scores.set(i, linked.length
                    ? linked.reduce((sum, src) => sum + (current.get(src) ?? current.get(i)), 0) / linked.length
                    : current.get(i));
            }
            layers[layer].sort((a, b) => scores.get(a) - scores.get(b) || index.get(a) - index.get(b));
        }
    }

    const widths = layers.map(layer => layer.reduce((sum, i) => sum + items.get(i).w, 0) + gapX * (layer.length - 1));
    const heights = layers.map(layer => Math.max(...layer.map(i => items.get(i).h)));
    const totalHeight = heights.reduce((sum, height) => sum + height, 0) + gapY * (layers.length - 1);
    const maxWidth = Math.max(...widths);
    const boxes = new Map(), rows = [], drawing = [];
    let y = 0;
    layers.forEach((layer, level) => {
        const top = y, bottom = y + heights[level], cy = y + heights[level] / 2;
        rows.push({top, bottom});
        let x = -widths[level] / 2;
        for (const i of layer) {
            const item = items.get(i), nodeY = cy - item.h / 2;
            boxes.set(i, {
                layer: level, left: x, right: x + item.w,
                top: nodeY, bottom: nodeY + item.h, cx: x + item.w / 2, cy,
            });
            drawing.push(`<g transform="translate(${x + item.w / 2} ${nodeY})">${item.svg}</g>`);
            x += item.w + gapX;
        }
        y = bottom + gapY;
    });

    const steps = ids.filter(i => nodes[i].repeatStep);
    if (steps.length) {
        const selected = steps.map(i => boxes.get(i));
        const left = Math.min(...selected.map(box => box.left)) - 12;
        const right = Math.max(...selected.map(box => box.right)) + 12;
        const top = Math.min(...selected.map(box => box.top)) - 12;
        const bottom = Math.max(...selected.map(box => box.bottom)) + 12;
        drawing.unshift(`<rect class="step-region" x="${left}" y="${top}" width="${right-left}" height="${bottom-top}" rx="7"/>` +
            text('× 4096', top + 18, left + 8, 'params', 'start'));
    }

    const number = value => Math.round(value * 100) / 100;
    const pair = point => `${number(point.x)} ${number(point.y)}`;
    function rounded(points) {
        const pts = points.filter((point, i) => !i || point.x !== points[i-1].x || point.y !== points[i-1].y);
        if (pts.length === 2) return `M${pair(pts[0])}L${pair(pts[1])}`;
        let path = `M${pair(pts[0])}`;
        for (let i = 1; i < pts.length - 1; i++) {
            const previous = pts[i-1], current = pts[i], next = pts[i+1];
            const radius = Math.min(5,
                Math.hypot(current.x - previous.x, current.y - previous.y) / 2,
                Math.hypot(next.x - current.x, next.y - current.y) / 2);
            const before = {
                x: current.x - Math.sign(current.x - previous.x) * radius,
                y: current.y - Math.sign(current.y - previous.y) * radius,
            };
            const after = {
                x: current.x + Math.sign(next.x - current.x) * radius,
                y: current.y + Math.sign(next.y - current.y) * radius,
            };
            path += `L${pair(before)}Q${pair(current)} ${pair(after)}`;
        }
        return path + `L${pair(pts.at(-1))}`;
    }

    const links = [];
    for (const i of ids) for (const [input, src] of nodes[i].inputs.entries()) {
        if (boxes.has(src)) links.push({i, src, input, source: boxes.get(src), target: boxes.get(i)});
    }
    links.sort((a, b) => a.source.layer - b.source.layer || a.target.layer - b.target.layer ||
        a.source.cx - b.source.cx || a.target.cx - b.target.cx || a.input - b.input);

    function portLanes(key) {
        const groups = new Map();
        for (const link of links) {
            if (link.target.layer - link.source.layer < 2) continue;
            const group = key(link);
            if (!groups.has(group)) groups.set(group, []);
            groups.get(group).push(link);
        }
        const result = new Map();
        for (const group of groups.values()) group.forEach((link, index) => result.set(link, {
            offset: (index - (group.length - 1) / 2) * 16,
            order: index,
        }));
        return result;
    }
    const sourceLanes = portLanes(link => link.src), targetLanes = portLanes(link => link.i);
    const edges = [], dots = new Set();
    let minX = -maxWidth / 2, maxX = maxWidth / 2, minY = 0, maxY = totalHeight;
    const labelWidth = value => String(value).length * 5.4;
    for (const link of links) {
        const {i, src, input, source, target} = link;
        const sx = source.cx, sy = source.bottom, tx = target.cx, ty = target.top;
        const distance = target.layer - source.layer;
        const adjacent = distance === 1;
        if (!adjacent) {
            // Off-page references keep non-adjacent residual connections readable.
            const sourceName = nodes[src].title || nodes[src].name || nodes[src].kind;
            const targetName = nodes[i].title || nodes[i].name || nodes[i].kind;
            const sourceLane = sourceLanes.get(link), targetLane = targetLanes.get(link);
            const sourceX = sx + sourceLane.offset, targetX = tx + targetLane.offset;
            const sourceEnd = sy + 30 + sourceLane.order * 14;
            const targetStart = ty - 30 - targetLane.order * 14;
            const sourceLabel = `to ${targetName} [${input}]`;
            const targetLabel = `from ${sourceName} [${input}]`;
            const data = `data-from="${prefix}n${src}" data-to="${prefix}n${i}" data-input="${input}"`;
            const junction = `${src}:long`;
            if (!dots.has(junction)) edges.push(`<circle class="junction" cx="${sx}" cy="${sy}" r="2.2"/>`);
            dots.add(junction);
            minX = Math.min(minX, sourceX, targetX - 4 - labelWidth(targetLabel));
            maxX = Math.max(maxX, sourceX + 4 + labelWidth(sourceLabel), targetX);
            minY = Math.min(minY, targetStart);
            maxY = Math.max(maxY, sourceEnd + 4, targetStart + 14);
            edges.push(`<path class="wire skip connector" ${data} d="${rounded([
                {x:sx, y:sy}, {x:sx, y:sy + 8}, {x:sourceX, y:sy + 8}, {x:sourceX, y:sourceEnd},
            ])}"/>` +
                `<text class="connector-label" x="${number(sourceX + 4)}" y="${number(sourceEnd - 7)}" text-anchor="start">${esc(sourceLabel)}</text>`);
            edges.push(`<path class="wire skip connector" ${data} d="${rounded([
                {x:targetX, y:targetStart}, {x:targetX, y:ty - 8}, {x:tx, y:ty - 8}, {x:tx, y:ty},
            ])}"/>` +
                `<path class="arrow" transform="translate(${tx} ${ty})" d="M0 0l-3 -5h6Z"/>` +
                `<text class="connector-label" x="${number(targetX - 4)}" y="${number(targetStart + 12)}" text-anchor="end">${esc(targetLabel)}</text>`);
            continue;
        }
        // Route through the actual inter-row gap, including around expanded groups.
        const middle = (rows[source.layer].bottom + rows[target.layer].top) / 2;
        const path = rounded([{x:sx, y:sy}, {x:sx, y:middle}, {x:tx, y:middle}, {x:tx, y:ty}]);
        const description = `${nodes[src].name} → ${nodes[i].name} · input ${input}`;
        edges.push(`<path class="wire" data-from="${prefix}n${src}" data-to="${prefix}n${i}" data-input="${input}" d="${path}"><title>${esc(description)}</title></path>` +
            `<path class="arrow" transform="translate(${tx} ${ty})" d="M0 0l-3 -5h6Z"/>`);
    }

    const width = maxX - minX, height = maxY - minY, centerX = (minX + maxX) / 2;
    return {
        w: width,
        h: height,
        svg: `<g transform="translate(${number(-centerX)} ${number(-minY)})"><g class="live-edges">${edges.join('')}</g>${drawing.join('')}</g>`,
    };
};
