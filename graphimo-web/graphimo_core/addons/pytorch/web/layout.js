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

    const gapX = 130, gapY = 34;
    function centers() {
        const result = new Map();
        for (const layer of layers) {
            let y = 0;
            for (const i of layer) {
                result.set(i, y + items.get(i).h / 2);
                y += items.get(i).h + gapY;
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

    const widths = layers.map(layer => Math.max(...layer.map(i => items.get(i).w)));
    const heights = layers.map(layer => layer.reduce((sum, i) => sum + items.get(i).h, 0) + gapY * (layer.length - 1));
    const totalWidth = widths.reduce((sum, width) => sum + width, 0) + gapX * (layers.length - 1);
    const maxHeight = Math.max(...heights);
    const boxes = new Map(), columns = [], drawing = [];
    let x = -totalWidth / 2;
    layers.forEach((layer, level) => {
        const left = x, right = x + widths[level], cx = x + widths[level] / 2;
        columns.push({left, right});
        let y = (maxHeight - heights[level]) / 2;
        for (const i of layer) {
            const item = items.get(i);
            boxes.set(i, {
                layer: level, left: cx - item.w / 2, right: cx + item.w / 2,
                top: y, bottom: y + item.h, cy: y + item.h / 2,
            });
            drawing.push(`<g transform="translate(${cx} ${y})">${item.svg}</g>`);
            y += item.h + gapY;
        }
        x = right + gapX;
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
        a.source.cy - b.source.cy || a.target.cy - b.target.cy || a.input - b.input);

    function portOffsets(key) {
        const groups = new Map();
        for (const link of links) {
            if (link.target.layer - link.source.layer < 2) continue;
            const group = key(link);
            if (!groups.has(group)) groups.set(group, []);
            groups.get(group).push(link);
        }
        const result = new Map();
        for (const group of groups.values())
            group.forEach((link, index) => result.set(link, (index - (group.length - 1) / 2) * 16));
        return result;
    }
    const sourceOffsets = portOffsets(link => link.src), targetOffsets = portOffsets(link => link.i);
    const edges = [], dots = new Set();
    let minY = 0, maxY = maxHeight;
    for (const link of links) {
        const {i, src, input, source, target} = link;
        const sx = source.right, sy = source.cy, tx = target.left, ty = target.cy;
        const distance = target.layer - source.layer;
        const adjacent = distance === 1;
        if (!adjacent) {
            // Off-page references keep non-adjacent residual connections readable.
            const sourceName = nodes[src].title || nodes[src].name || nodes[src].kind;
            const targetName = nodes[i].title || nodes[i].name || nodes[i].kind;
            const sourceY = sy + (sourceOffsets.get(link) || 0);
            const targetY = ty + (targetOffsets.get(link) || 0);
            const sourceEnd = sx + 30, targetStart = tx - 30;
            const data = `data-from="${prefix}n${src}" data-to="${prefix}n${i}" data-input="${input}"`;
            const junction = `${src}:long`;
            if (!dots.has(junction)) edges.push(`<circle class="junction" cx="${sx}" cy="${sy}" r="2.2"/>`);
            dots.add(junction);
            minY = Math.min(minY, sourceY - 16, targetY - 16);
            maxY = Math.max(maxY, sourceY + 8, targetY + 8);
            edges.push(`<path class="wire skip connector" ${data} d="${rounded([
                {x:sx, y:sy}, {x:sx + 8, y:sy}, {x:sx + 8, y:sourceY}, {x:sourceEnd, y:sourceY},
            ])}"/>` +
                `<text class="connector-label" x="${number(sourceEnd + 4)}" y="${number(sourceY - 7)}" text-anchor="start">to ${esc(targetName)} [${input}]</text>`);
            edges.push(`<path class="wire skip connector" ${data} d="${rounded([
                {x:targetStart, y:targetY}, {x:tx - 8, y:targetY}, {x:tx - 8, y:ty}, {x:tx, y:ty},
            ])}"/>` +
                `<path class="arrow" transform="translate(${tx - 8} ${targetY}) rotate(-90)" d="M0 0l-3 -5h6Z"/>` +
                `<text class="connector-label" x="${number(targetStart - 4)}" y="${number(targetY - 7)}" text-anchor="end">from ${esc(sourceName)} [${input}]</text>`);
            continue;
        }
        // An expanded group can be much wider than its siblings. Route in
        // the actual inter-column gap, not between the two node edges.
        const middle = (columns[source.layer].right + columns[target.layer].left) / 2;
        const path = rounded([{x:sx, y:sy}, {x:middle, y:sy}, {x:middle, y:ty}, {x:tx, y:ty}]);
        const description = `${nodes[src].name} → ${nodes[i].name} · input ${input}`;
        edges.push(`<path class="wire" data-from="${prefix}n${src}" data-to="${prefix}n${i}" data-input="${input}" d="${path}"><title>${esc(description)}</title></path>` +
            `<path class="arrow" transform="translate(${tx} ${ty}) rotate(-90)" d="M0 0l-3 -5h6Z"/>`);
    }

    return {
        w: totalWidth,
        h: maxY - minY,
        svg: `<g transform="translate(0 ${-minY})"><g class="live-edges">${edges.join('')}</g>${drawing.join('')}</g>`,
    };
};
