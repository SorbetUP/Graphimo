// Deterministic top-down layout for graphs that actually branch.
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

    const gapX = 34, gapY = 120, lineHeight = 14;
    const referenceKey = (src, i, input) => `${src}:${i}:${input}`;
    const references = new Map();
    for (const i of ids) for (const [input, src] of nodes[i].inputs.entries()) {
        if (index.has(src) && assigned.get(i) - assigned.get(src) > 1)
            references.set(referenceKey(src, i, input), {src, i, input});
    }

    const number = value => Math.round(value * 100) / 100;
    const pair = point => `${number(point.x)} ${number(point.y)}`;
    const name = i => nodes[i].title || nodes[i].name || nodes[i].kind;
    const labelWidth = value => String(value).length * 5.4;
    const referenceBase = (ref, outgoing) => outgoing
        ? `to ${name(ref.i)} [${ref.input}]`
        : `from ${name(ref.src)} [${ref.input}]`;
    function referenceValue(ref, outgoing, refs) {
        const base = referenceBase(ref, outgoing);
        const duplicate = refs.some(other => other !== ref && referenceBase(other, outgoing) === base);
        return duplicate ? `${base} · n${outgoing ? ref.i : ref.src}` : base;
    }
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

    function build() {
        const slots = new Map();
        for (const i of ids) {
            const incoming = [...references.values()].filter(ref => ref.i === i);
            const outgoing = [...references.values()].filter(ref => ref.src === i);
            const left = incoming.length ? 12 + Math.max(...incoming.map(ref =>
                labelWidth(referenceValue(ref, false, incoming)))) : 0;
            const right = outgoing.length ? 12 + Math.max(...outgoing.map(ref =>
                labelWidth(referenceValue(ref, true, outgoing)))) : 0;
            slots.set(i, {incoming, outgoing, left, right, w:left + items.get(i).w + right});
        }

        function centers() {
            const result = new Map();
            for (const layer of layers) {
                let x = 0;
                for (const i of layer) {
                    result.set(i, x + slots.get(i).w / 2);
                    x += slots.get(i).w + gapX;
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

        const widths = layers.map(layer => layer.reduce((sum, i) => sum + slots.get(i).w, 0) + gapX * (layer.length - 1));
        const heights = layers.map(layer => Math.max(...layer.map(i => {
            const item = items.get(i), slot = slots.get(i);
            return Math.max(item.h, slot.incoming.length * lineHeight + 16, slot.outgoing.length * lineHeight + 16);
        })));
        const totalHeight = heights.reduce((sum, height) => sum + height, 0) + gapY * (layers.length - 1);
        const maxWidth = Math.max(...widths);
        const boxes = new Map(), rows = [], drawing = [];
        let y = 0;
        layers.forEach((layer, level) => {
            const top = y, bottom = y + heights[level], cy = y + heights[level] / 2;
            rows.push({top, bottom});
            let x = -widths[level] / 2;
            for (const i of layer) {
                const item = items.get(i), slot = slots.get(i);
                const left = x + slot.left, cx = left + item.w / 2, nodeY = cy - item.h / 2;
                const box = {layer:level, left, right:left + item.w, top:nodeY, bottom:nodeY + item.h, cx, cy};
                boxes.set(i, box);
                drawing.push(`<g transform="translate(${cx} ${nodeY})">${item.svg}</g>`);
                for (const direction of ['incoming', 'outgoing']) {
                    const refs = slot[direction], outgoing = direction === 'outgoing';
                    refs.forEach((ref, refIndex) => {
                        const value = referenceValue(ref, outgoing, refs);
                        const labelY = cy + (refIndex - (refs.length - 1) / 2) * lineHeight + 3;
                        const tickY = labelY - 3;
                        const labelX = outgoing ? box.right + 8 : box.left - 8;
                        const tick = outgoing
                            ? `M${number(box.right)} ${number(tickY)}H${number(box.right + 4)}`
                            : `M${number(box.left - 4)} ${number(tickY)}H${number(box.left)}`;
                        const data = `data-from="${prefix}n${ref.src}" data-to="${prefix}n${ref.i}" data-input="${ref.input}"`;
                        const description = `${name(ref.src)} → ${name(ref.i)} · input ${ref.input}`;
                        drawing.push(`<g class="reference" ${data}><title>${esc(description)}</title>` +
                            `<path class="reference-tick" d="${tick}"/>` +
                            `<text class="connector-label reference-label" x="${number(labelX)}" y="${number(labelY)}" text-anchor="${outgoing ? 'start' : 'end'}">${esc(value)}</text></g>`);
                    });
                }
                x += slot.w + gapX;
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

        const links = [];
        for (const i of ids) for (const [input, src] of nodes[i].inputs.entries()) {
            if (boxes.has(src)) links.push({i, src, input, source:boxes.get(src), target:boxes.get(i)});
        }
        links.sort((a, b) => a.source.layer - b.source.layer || a.target.layer - b.target.layer ||
            a.source.cx - b.source.cx || a.target.cx - b.target.cx || a.input - b.input);

        return {rows, boxes, drawing, links, width:maxWidth, height:totalHeight};
    }

    function route(result) {
        const direct = result.links.filter(link => link.target.layer - link.source.layer === 1 &&
            !references.has(referenceKey(link.src, link.i, link.input)));
        function portOffsets(key) {
            const groups = new Map();
            for (const link of direct) {
                const group = key(link);
                if (!groups.has(group)) groups.set(group, []);
                groups.get(group).push(link);
            }
            const offsets = new Map();
            for (const [node, group] of groups) {
                const spacing = group.length > 1 ? Math.max(12, Math.min(16, (items.get(node).w - 16) / (group.length - 1))) : 0;
                group.forEach((link, index) => offsets.set(link, (index - (group.length - 1) / 2) * spacing));
            }
            return offsets;
        }
        const sourcePorts = portOffsets(link => link.src), targetPorts = portOffsets(link => link.i);
        const laneGroups = new Map();
        for (const link of direct) {
            const key = `${link.source.layer}:${link.target.layer}`;
            if (!laneGroups.has(key)) laneGroups.set(key, []);
            laneGroups.get(key).push(link);
        }
        for (const group of laneGroups.values()) {
            group.sort((a, b) => a.source.cx - b.source.cx || a.target.cx - b.target.cx || a.input - b.input);
            group.forEach((link, index) => {
                const top = result.rows[link.source.layer].bottom, bottom = result.rows[link.target.layer].top;
                link.laneY = top + (bottom - top) * (index + 1) / (group.length + 1);
            });
        }

        const geometries = new Map();
        for (const link of direct) {
            const {source, target} = link;
            const sx = source.cx + sourcePorts.get(link), sy = source.bottom;
            const tx = target.cx + targetPorts.get(link), ty = target.top;
            const points = [{x:sx, y:sy}, {x:sx, y:link.laneY}, {x:tx, y:link.laneY}, {x:tx, y:ty}]
                .filter((point, index, all) => !index || point.x !== all[index-1].x || point.y !== all[index-1].y);
            geometries.set(link, {link, sx, sy, tx, ty, points});
        }
        const epsilon = 1e-6;
        const orient = (a, b, c) => (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
        const onSegment = (a, b, p) => p.x >= Math.min(a.x, b.x) - epsilon && p.x <= Math.max(a.x, b.x) + epsilon &&
            p.y >= Math.min(a.y, b.y) - epsilon && p.y <= Math.max(a.y, b.y) + epsilon;
        function segmentsCross(a, b, c, d) {
            const o1 = orient(a, b, c), o2 = orient(a, b, d), o3 = orient(c, d, a), o4 = orient(c, d, b);
            if (((o1 > epsilon && o2 < -epsilon) || (o1 < -epsilon && o2 > epsilon)) &&
                ((o3 > epsilon && o4 < -epsilon) || (o3 < -epsilon && o4 > epsilon))) return true;
            return (Math.abs(o1) <= epsilon && onSegment(a, b, c)) || (Math.abs(o2) <= epsilon && onSegment(a, b, d)) ||
                (Math.abs(o3) <= epsilon && onSegment(c, d, a)) || (Math.abs(o4) <= epsilon && onSegment(c, d, b));
        }
        function pathsCross(a, b) {
            const first = geometries.get(a).points, second = geometries.get(b).points;
            for (let i = 0; i < first.length - 1; i++) for (let j = 0; j < second.length - 1; j++)
                if (segmentsCross(first[i], first[i+1], second[j], second[j+1])) return true;
            return false;
        }

        const kept = [], edges = [];
        let changed = false;
        const ordered = [...direct].sort((a, b) => a.source.layer - b.source.layer || a.target.layer - b.target.layer ||
            a.source.cx - b.source.cx || a.target.cx - b.target.cx || a.input - b.input);
        for (const link of ordered) {
            const conflict = kept.some(other => other.source.layer === link.source.layer &&
                other.target.layer === link.target.layer && pathsCross(link, other));
            if (conflict) {
                references.set(referenceKey(link.src, link.i, link.input), {src:link.src, i:link.i, input:link.input});
                changed = true;
                continue;
            }
            kept.push(link);
            const geometry = geometries.get(link), {i, src, input} = link;
            const path = rounded(geometry.points);
            const description = `${nodes[src].name} → ${nodes[i].name} · input ${input}`;
            edges.push(`<path class="wire" data-from="${prefix}n${src}" data-to="${prefix}n${i}" data-input="${input}" d="${path}"><title>${esc(description)}</title></path>` +
                `<path class="arrow" transform="translate(${geometry.tx} ${geometry.ty})" d="M0 0l-3 -5h6Z"/>`);
        }
        return {edges, changed};
    }

    const maxPasses = ids.reduce((sum, i) => sum + nodes[i].inputs.length, 0) + 1;
    let result, routed;
    for (let pass = 0; pass < maxPasses; pass++) {
        result = build();
        routed = route(result);
        if (!routed.changed) break;
    }

    return {
        w: result.width,
        h: result.height,
        svg: `<g class="live-edges">${routed.edges.join('')}</g>${result.drawing.join('')}`,
    };
};
