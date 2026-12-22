// Presentation-only helpers shared by graph and MetaBlock surfaces.
export function icon(name, className = '') {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', `icon ${className}`);
    svg.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS(svg.namespaceURI, 'use');
    use.setAttribute('href', `/assets/icons.svg#${name}`);
    svg.append(use);
    return svg;
}

export function iconButton(button, name, label) {
    button.replaceChildren(icon(name));
    button.classList.add('icon-button');
    button.title = label;
    button.setAttribute('aria-label', label);
    return button;
}

export function roleIcon(kind) {
    return ({ group: 'group', meta: 'metablock', boundary: 'control', control: 'control' })[kind] || 'node_instance';
}

export function displayFunctionName(name) {
    return String(name).replace(/_[0-9a-f]{6}$/i, '');
}


// Shared wire geometry for root and nested graphs.
export function wireGeometry(ax, ay, bx, by, arrowSize = 6.5) {
    const vertical = Math.abs(bx - ax) < 80 && Math.abs(by - ay) >= 80;
    const direction = bx < ax ? -1 : 1;
    const verticalDirection = by < ay ? -1 : 1;
    const bend = Math.max(52, Math.abs(bx - ax) * .42);
    const controlX = vertical ? bx : bx - direction * bend;
    const controlY = vertical ? by - verticalDirection * bend : by;
    const startControlX = vertical ? ax : ax + direction * bend;
    const startControlY = vertical ? ay + verticalDirection * bend : ay;
    const angle = Math.atan2(by - controlY, bx - controlX);
    const wing = (side) => `${bx - arrowSize * Math.cos(angle + side * .5)} ${by - arrowSize * Math.sin(angle + side * .5)}`;
    return {
        curve: `M ${ax} ${ay} C ${startControlX} ${startControlY}, ${controlX} ${controlY}, ${bx} ${by}`,
        arrow: `M ${wing(-1)} L ${bx} ${by} L ${wing(1)}`,
    };
}

export function sampleWireGeometry(ax, ay, bx, by, steps = 24) {
    const vertical = Math.abs(bx - ax) < 80 && Math.abs(by - ay) >= 80;
    const direction = bx < ax ? -1 : 1;
    const verticalDirection = by < ay ? -1 : 1;
    const bend = Math.max(52, Math.abs(bx - ax) * .42);
    const p0 = [ax, ay], p3 = [bx, by];
    const p1 = vertical ? [ax, ay + verticalDirection * bend] : [ax + direction * bend, ay];
    const p2 = vertical ? [bx, by - verticalDirection * bend] : [bx - direction * bend, by];
    const points = [];
    for (let index = 0; index <= steps; index++) {
        const t = index / steps, u = 1 - t;
        points.push([
            u ** 3 * p0[0] + 3 * u ** 2 * t * p1[0] + 3 * u * t ** 2 * p2[0] + t ** 3 * p3[0],
            u ** 3 * p0[1] + 3 * u ** 2 * t * p1[1] + 3 * u * t ** 2 * p2[1] + t ** 3 * p3[1],
        ]);
    }
    return points;
}

// Routes are immutable point arrays for the lifetime of a draw. A fresh
// drawing creates new arrays, so old bounds become collectible with the paths.
const routeBounds = new WeakMap();
function boundsOf(path) {
    let box = routeBounds.get(path);
    if (!box) {
        let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
        for (const [x, y] of path) {
            left = Math.min(left, x);
            right = Math.max(right, x);
            top = Math.min(top, y);
            bottom = Math.max(bottom, y);
        }
        box = {left, top, right, bottom};
        routeBounds.set(path, box);
    }
    return box;
}

function pathCrosses(a, b, routeEndpoints = null) {
    const first = boundsOf(a), second = boundsOf(b);
    if (first.right < second.left - 1e-8 || second.right < first.left - 1e-8 ||
        first.bottom < second.top - 1e-8 || second.bottom < first.top - 1e-8) return false;
    const orientation = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
    const onSegment = (p, q, r) => r[0] >= Math.min(p[0], q[0]) - 1e-8 && r[0] <= Math.max(p[0], q[0]) + 1e-8
        && r[1] >= Math.min(p[1], q[1]) - 1e-8 && r[1] <= Math.max(p[1], q[1]) + 1e-8;
    // During A* routing, `a` is one candidate grid segment rather than the
    // complete route. Ignore only the real route endpoints in that case;
    // treating every short grid-segment endpoint as a connector endpoint
    // makes crossings invisible to the router.
    const endpoints = routeEndpoints ? [...routeEndpoints, b[0], b.at(-1)] : [a[0], a.at(-1), b[0], b.at(-1)];
    const nearEndpoint = point => endpoints.some(end => Math.hypot(point[0] - end[0], point[1] - end[1]) < 30);
    for (let i = 1; i < a.length; i++) {
        for (let j = 1; j < b.length; j++) {
            const a0 = a[i - 1], a1 = a[i], b0 = b[j - 1], b1 = b[j];
            const o1 = orientation(a0, a1, b0), o2 = orientation(a0, a1, b1);
            const o3 = orientation(b0, b1, a0), o4 = orientation(b0, b1, a1);
            const intersects = (o1 * o2 < 0 && o3 * o4 < 0)
                || (Math.abs(o1) < 1e-8 && onSegment(a0, a1, b0))
                || (Math.abs(o2) < 1e-8 && onSegment(a0, a1, b1))
                || (Math.abs(o3) < 1e-8 && onSegment(b0, b1, a0))
                || (Math.abs(o4) < 1e-8 && onSegment(b0, b1, a1));
            if (intersects) {
                const denominator = (a1[0] - a0[0]) * (b1[1] - b0[1]) - (a1[1] - a0[1]) * (b1[0] - b0[0]);
                let point;
                if (Math.abs(denominator) > 1e-8) {
                    const t = ((b0[0] - a0[0]) * (b1[1] - b0[1]) - (b0[1] - a0[1]) * (b1[0] - b0[0])) / denominator;
                    point = [a0[0] + t * (a1[0] - a0[0]), a0[1] + t * (a1[1] - a0[1])];
                } else {
                    point = [b0, b1, a0, a1].find(candidate => onSegment(a0, a1, candidate) && onSegment(b0, b1, candidate));
                }
                if (point && !nearEndpoint(point)) return true;
            }
        }
    }
    return false;
}

function orthogonalPathAroundBoxes(start, end, boxes, clearance, usedPaths) {
    // Keep the routing margin below the connector's visible arrow size. A
    // larger fixed margin can engulf a port that sits just above a sibling
    // card, leaving no grid path and forcing the hidden direct-wire fallback.
    clearance = Math.min(12, Math.max(6, clearance + 2));
    const blockers = boxes.map(box => ({
        left: box.left - clearance, right: box.right + clearance,
        top: box.top - clearance, bottom: box.bottom + clearance,
    }));
    const xs = new Set([start[0], end[0]]), ys = new Set([start[1], end[1]]);
    for (const box of blockers) {
        xs.add(box.left); xs.add(box.right);
        ys.add(box.top); ys.add(box.bottom);
    }
    // Give each new route parallel tracks around already routed cables. The
    // blocker grid alone only contains card edges, so sibling branches can
    // otherwise be forced onto the same outside rail even when crossings are
    // penalized.
    for (const path of usedPaths) for (let i = 1; i < path.length; i++) {
        const a = path[i - 1], b = path[i];
        if (a[0] === b[0] && Math.max(Math.min(a[1], b[1]), Math.min(start[1], end[1]))
            < Math.min(Math.max(a[1], b[1]), Math.max(start[1], end[1]))) {
            for (const offset of [24, 48]) { xs.add(a[0] - offset); xs.add(a[0] + offset); }
        }
        if (a[1] === b[1] && Math.max(Math.min(a[0], b[0]), Math.min(start[0], end[0]))
            < Math.min(Math.max(a[0], b[0]), Math.max(start[0], end[0]))) {
            for (const offset of [24, 48]) { ys.add(a[1] - offset); ys.add(a[1] + offset); }
        }
    }
    const minX = Math.min(...xs), maxX = Math.max(...xs);
    const minY = Math.min(...ys), maxY = Math.max(...ys);
    xs.add(minX - clearance * 2); xs.add(maxX + clearance * 2);
    ys.add(minY - clearance * 2); ys.add(maxY + clearance * 2);
    const xValues = [...xs].sort((a, b) => a - b), yValues = [...ys].sort((a, b) => a - b);
    const width = xValues.length, height = yValues.length, count = width * height;
    const indexOf = (x, y) => x * height + y;
    const points = new Array(count), valid = new Uint8Array(count);
    for (let x = 0; x < width; x++) for (let y = 0; y < height; y++) {
        const index = indexOf(x, y), point = [xValues[x], yValues[y]];
        points[index] = point;
        valid[index] = Number((point[0] === start[0] && point[1] === start[1])
            || (point[0] === end[0] && point[1] === end[1])
            || !blockers.some(box => point[0] > box.left && point[0] < box.right
                && point[1] > box.top && point[1] < box.bottom));
    }
    const clearSegment = (a, b) => !blockers.some(box => {
        if (a[1] === b[1]) return a[1] > box.top && a[1] < box.bottom
            && Math.max(Math.min(a[0], b[0]), box.left) < Math.min(Math.max(a[0], b[0]), box.right);
        if (a[0] === b[0]) return a[0] > box.left && a[0] < box.right
            && Math.max(Math.min(a[1], b[1]), box.top) < Math.min(Math.max(a[1], b[1]), box.bottom);
        return false;
    });
    const parallelReusePenalty = (a, b) => {
        let penalty = 0;
        for (const path of usedPaths) for (let i = 1; i < path.length; i++) {
            const c = path[i - 1], d = path[i];
            if (a[0] === b[0] && c[0] === d[0]) {
                const separation = Math.abs(a[0] - c[0]);
                const shared = Math.max(0, Math.min(Math.max(a[1], b[1]), Math.max(c[1], d[1]))
                    - Math.max(Math.min(a[1], b[1]), Math.min(c[1], d[1])));
                if (separation < 49 && shared > 0) penalty += shared * (49 - separation) / 8;
            } else if (a[1] === b[1] && c[1] === d[1]) {
                const separation = Math.abs(a[1] - c[1]);
                const shared = Math.max(0, Math.min(Math.max(a[0], b[0]), Math.max(c[0], d[0]))
                    - Math.max(Math.min(a[0], b[0]), Math.min(c[0], d[0])));
                if (separation < 49 && shared > 0) penalty += shared * (49 - separation) / 8;
            }
        }
        return penalty;
    };
    const startX = xValues.indexOf(start[0]), startY = yValues.indexOf(start[1]);
    const endX = xValues.indexOf(end[0]), endY = yValues.indexOf(end[1]);
    const source = indexOf(startX, startY), target = indexOf(endX, endY);
    if (!valid[source] || !valid[target]) return null;
    const distance = new Float64Array(count); distance.fill(Infinity);
    const previous = new Int32Array(count); previous.fill(-1);
    const visited = new Uint8Array(count), queue = [];
    const heuristic = index => Math.abs(points[index][0] - end[0]) + Math.abs(points[index][1] - end[1]);
    const push = index => {
        const entry = { index, score: distance[index] + heuristic(index) };
        let child = queue.length;
        queue.push(entry);
        while (child > 0) {
            const parent = Math.floor((child - 1) / 2);
            if (queue[parent].score <= entry.score) break;
            queue[child] = queue[parent];
            child = parent;
        }
        queue[child] = entry;
    };
    const pop = () => {
        const first = queue[0], last = queue.pop();
        if (queue.length) {
            let parent = 0;
            while (true) {
                const left = parent * 2 + 1, right = left + 1;
                if (left >= queue.length) break;
                const child = right < queue.length && queue[right].score < queue[left].score ? right : left;
                if (queue[child].score >= last.score) break;
                queue[parent] = queue[child];
                parent = child;
            }
            queue[parent] = last;
        }
        return first.index;
    };
    distance[source] = 0;
    push(source);
    while (queue.length) {
        const current = pop();
        if (visited[current]) continue;
        visited[current] = 1;
        if (current === target) break;
        const x = Math.floor(current / height), y = current % height;
        const neighbors = [];
        if (x > 0) neighbors.push(indexOf(x - 1, y));
        if (x + 1 < width) neighbors.push(indexOf(x + 1, y));
        if (y > 0) neighbors.push(indexOf(x, y - 1));
        if (y + 1 < height) neighbors.push(indexOf(x, y + 1));
        for (const next of neighbors) {
            if (!valid[next] || visited[next] || !clearSegment(points[current], points[next])) continue;
            const length = Math.abs(points[current][0] - points[next][0]) + Math.abs(points[current][1] - points[next][1]);
            const crossingPenalty = usedPaths.some(path => pathCrosses([points[current], points[next]], path, [start, end])) ? 5000 : 0;
            const candidate = distance[current] + length + crossingPenalty
                + parallelReusePenalty(points[current], points[next]);
            if (candidate < distance[next]) {
                distance[next] = candidate;
                previous[next] = current;
                push(next);
            }
        }
    }
    if (!Number.isFinite(distance[target])) return null;
    const path = [];
    for (let at = target; at !== -1; at = previous[at]) path.push(points[at]);
    path.reverse();
    const simplified = path.filter((point, index) => {
        if (index === 0 || index === path.length - 1) return true;
        const before = path[index - 1], after = path[index + 1];
        return !((before[0] === point[0] && point[0] === after[0])
            || (before[1] === point[1] && point[1] === after[1]));
    });
    return simplified;
}

// Route skip/residual connections through the clearest horizontal channel,
// instead of letting a long Bézier pass through intermediate layer cards.
export function routeWireAroundBoxes(ax, ay, bx, by, boxes = [], arrowSize = 6.5, usedLanes = [], usedPaths = []) {
    const minX = Math.min(ax, bx), maxX = Math.max(ax, bx);
    const minY = Math.min(ay, by), maxY = Math.max(ay, by);
    const blockers = boxes.filter(box => box.right > minX + 12 && box.left < maxX - 12 && box.bottom > minY - 40 && box.top < maxY + 40);
    const direct = wireGeometry(ax, ay, bx, by, arrowSize);
    // Find a clear vertical channel even when the adjacent columns are staggered.
    // The two horizontal leads can occupy different gaps above and below a card.
    if (bx - ax >= 20) {
        const dy = by - ay, middle = (ax + bx) / 2;
        const inset = Math.min(16, (bx - ax) / 2);
        let left = ax + inset, right = bx - inset;
        const blocked = [], occupied = [];
        for (const box of boxes) {
            if (box.bottom < minY-8 || box.top > maxY+8 || box.right < ax || box.left > bx) continue;
            const lo = box.left-8, hi = box.right+8;
            if (ay >= box.top-8 && ay <= box.bottom+8) right = Math.min(right, lo);
            if (by >= box.top-8 && by <= box.bottom+8) left = Math.max(left, hi);
            blocked.push([lo, hi]);
        }
        if (left <= right) {
            for (const path of usedPaths) {
                for (let i=1; i<path.length; i++) {
                    const [x,y] = path[i-1], [xx,yy] = path[i];
                    if (x === xx && Math.min(y,yy) < maxY && Math.max(y,yy) > minY)
                        occupied.push(x);
                }
            }
            const preferred = Math.max(left, Math.min(right, middle - Math.sign(dy)*10));
            const candidates = [preferred, left, right, ...blocked.flat()];
            for (const v of occupied) candidates.push(v-10, v+10);
            let x, best = Infinity;
            for (const v of candidates) {
                if (v < left || v > right || blocked.some(([lo,hi]) => v > lo && v < hi)) continue;
                const score = Math.abs(v-preferred) + (occupied.some(u => Math.abs(u-v)<9) ? bx-ax : 0);
                if (score < best) { best = score; x = v; }
            }
            if (x !== undefined) {
                const r = Math.min(7, Math.abs(dy)/2), turn = Math.sign(dy)*r;
                const curve = `M ${ax} ${ay} H ${x-r} Q ${x} ${ay} ${x} ${ay+turn} V ${by-turn} Q ${x} ${by} ${x+r} ${by} H ${bx}`;
                const arrow = `M ${bx-arrowSize} ${by-arrowSize/2} L ${bx} ${by} L ${bx-arrowSize} ${by+arrowSize/2}`;
                return {curve, arrow, points:[[ax,ay],[x,ay],[x,by],[bx,by]], lane:null};
            }
        }
    }
    const directPoints = sampleWireGeometry(ax, ay, bx, by);
    const directCrossings = usedPaths.filter(path => pathCrosses(directPoints, path)).length;
    if (!blockers.length && !directCrossings) return { ...direct, lane: null, points: null };

    const direction = bx < ax ? -1 : 1;
    const startX = ax + direction * 14, endX = bx - direction * 14;
    const bounds = blockers;
    const top = Math.min(...bounds.map(box => box.top)), bottom = Math.max(...bounds.map(box => box.bottom));
    const clearance = Math.max(20, arrowSize * 2 + 8);
    const candidates = new Set(blockers.length
        ? [top - 18, bottom + 18, (ay + by) / 2]
        : [minY - clearance, maxY + clearance, (ay + by) / 2]);
    for (const box of blockers) {
        candidates.add(box.top - 14);
        candidates.add(box.bottom + 14);
    }
    if (!blockers.length) {
        for (const path of usedPaths) {
            const ys = path.map(point => point[1]);
            if (ys.length) {
                candidates.add(Math.min(...ys) - clearance);
                candidates.add(Math.max(...ys) + clearance);
            }
        }
    }
    const intervals = blockers.map(box => [box.top, box.bottom]).sort((a, b) => a[0] - b[0]);
    const merged = [];
    for (const interval of intervals) {
        const previous = merged.at(-1);
        if (previous && interval[0] <= previous[1]) previous[1] = Math.max(previous[1], interval[1]);
        else merged.push([...interval]);
    }
    for (let i = 1; i < merged.length; i++) {
        const gap = merged[i][0] - merged[i - 1][1];
        if (gap >= 10) candidates.add((merged[i][0] + merged[i - 1][1]) / 2);
    }
    const pointsFor = lane => [[ax, ay], [startX, ay], [startX, lane], [endX, lane], [endX, by], [bx, by]];
    const intersects = (a, b, box) => {
        if (a[1] === b[1]) return a[1] >= box.top && a[1] <= box.bottom && Math.max(Math.min(a[0], b[0]), box.left) < Math.min(Math.max(a[0], b[0]), box.right);
        return a[0] >= box.left && a[0] <= box.right && Math.max(Math.min(a[1], b[1]), box.top) < Math.min(Math.max(a[1], b[1]), box.bottom);
    };
    let best = null;
    for (const lane of candidates) {
        const points = pointsFor(lane);
        let collisions = 0, length = 0;
        for (let i = 1; i < points.length; i++) {
            length += Math.abs(points[i][0] - points[i - 1][0]) + Math.abs(points[i][1] - points[i - 1][1]);
            for (const box of boxes) if (intersects(points[i - 1], points[i], box)) collisions++;
        }
        const crossings = usedPaths.filter(path => pathCrosses(points, path)).length;
        const overlap = usedLanes.reduce((penalty, entry) => {
            const priorLane = typeof entry === 'number' ? entry : entry.lane;
            const priorLeft = typeof entry === 'number' ? -Infinity : entry.left;
            const priorRight = typeof entry === 'number' ? Infinity : entry.right;
            const sharedWidth = Math.max(0, Math.min(maxX, priorRight) - Math.max(minX, priorLeft));
            return penalty + (Math.abs(priorLane - lane) < 14 && sharedWidth > 20 ? 250 + sharedWidth * 2 : 0);
        }, 0);
        const score = collisions * 100000 + crossings * 100000 + length + overlap;
        if (!best || score < best.score) best = { lane, points, score };
    }
    const points = best.points;
    // A long clean detour is preferable to a short cable crossing model
    // layers. Fall back to the direct curve only when every candidate hits an
    // obstacle; the direct curve remains the safe fallback for dense graphs.
    if (best.score >= 100000) {
        const path = orthogonalPathAroundBoxes([ax, ay], [bx, by], blockers, clearance, usedPaths);
        if (!path || path.length < 2) return { ...direct, lane: null, points: null };
        const previous = path[path.length - 2];
        const angle = Math.atan2(by - previous[1], bx - previous[0]);
        const wing = side => `${bx - arrowSize * Math.cos(angle + side * .5)} ${by - arrowSize * Math.sin(angle + side * .5)}`;
        return {
            curve: 'M ' + path.map(point => point.join(' ')).join(' L '),
            arrow: `M ${wing(-1)} L ${bx} ${by} L ${wing(1)}`,
            lane: null,
            points: path,
        };
    }
    const curve = 'M ' + points.map(point => point.join(' ')).join(' L ');
    const previous = points[points.length - 2];
    const angle = Math.atan2(by - previous[1], bx - previous[0]);
    const wing = side => `${bx - arrowSize * Math.cos(angle + side * .5)} ${by - arrowSize * Math.sin(angle + side * .5)}`;
    return { curve, arrow: `M ${wing(-1)} L ${bx} ${by} L ${wing(1)}`, lane: best.lane, points };
}

export function edgePath(svg, d, className = '') {
    const path = document.createElementNS(svg.namespaceURI, 'path');
    path.setAttribute('d', d);
    if (className) path.setAttribute('class', className);
    svg.append(path);
    return path;
}
// Do not expose generated Python identifiers as connection values.
export function isTypePreview(port) {
    return port?.type && port.type !== 'str' && typeof port.text === 'string'
        && port.text.endsWith('.' + port.type) && /^[\w.]+$/.test(port.text);
}

export function upstreamPreview(instances, edge) {
    const runtime = (instances instanceof Map ? instances.get(edge.source) : instances.find(n => n.id === edge.source))?.runtime;
    if (!runtime || runtime.status !== 'valid') return '';
    const port = runtime.ports?.[edge.output];
    if (!port) return '';
    if (port.summary) return String(port.summary).slice(0, 120);
    if (port.shape) {
        const type = String(port.type || 'array').split('.').pop();
        const label = type === 'DataFrame' ? 'DF' : type;
        return `${label}·${port.shape.join('×')}`;
    }
    if (port.text !== undefined && port.text !== null && String(port.text) !== '') {
        const text = String(port.text);
        if (isTypePreview(port))
            return text.split('.').pop();
        return text.length > 120 ? text.slice(0, 117) + '…' : text;
    }
    return String(port.type || '').split('.').pop();
}

// Visual hints only. Never infer execution or cache semantics from a name.
export function blockRole(kind, name, inputs, outputs) {
    if (kind !== 'node') return [kind, roleIcon(kind)];
    const verb = name.toLowerCase().split('_')[0];
    if (['plot','visualize','chart','draw','display'].includes(verb)) return ['chart','chart'];
    if (['table','summary','report','summarize'].includes(verb) || /_table$/.test(name)) return ['table','grid'];
    if (['load','fetch','read','download','import'].includes(verb) || !inputs) return ['source','database'];
    if (['save','write','export','publish'].includes(verb) || !outputs) return ['sink','ordinary_python'];
    return ['function','code'];
}

// Keep distinct calls, even when two branches share weights. Edges in the
// module overview express reachability through omitted functional operations.
export function architectureMiniature(graph) {
    if (!Array.isArray(graph?.nodes) || !graph.nodes.length) return null;
    const roots = graph.nodes.filter(n => n && n.parent == null);
    const modules = roots.length > 12 && roots.some(n => n.module_call);
    const rows = [], frontier = new Map();
    const io = n => n.kind === 'Input' || n.kind === 'Output';
    for (const [i, node] of graph.nodes.entries()) {
        if (!node || node.parent != null) continue;
        const parents = new Set();
        for (const j of Array.isArray(node.inputs) ? node.inputs : []) {
            for (const p of frontier.get(j) || []) parents.add(p);
        }
        if (modules && !io(node) && !node.module_call) {
            frontier.set(i, parents);
            continue;
        }
        const depth = Array.from(parents).reduce((d, p) => Math.max(d, p.depth+1), 0);
        const cell = {node, depth, parents, children:[]};
        for (const parent of parents) parent.children.push(cell);
        (rows[depth] ??= []).push(cell);
        frontier.set(i, [cell]);
    }
    if (!rows.length) return null;

    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    function draw(tag, attrs, text) {
        const part = document.createElementNS(svg.namespaceURI, tag);
        for (const [key, value] of Object.entries(attrs)) part.setAttribute(key, value);
        if (text) part.textContent = text;
        svg.append(part);
        return part;
    }
    const visible = rows.slice(0, 7);
    const partial = rows.length > visible.length || rows.some(row => row.length > 5)
        || (graph.mode !== 'modules' && !roots.some(n => n.kind === 'Output'));
    const label = [partial && 'Partial trace', modules ? 'Module overview' : 'Architecture'].filter(Boolean).join(' · ');
    svg.setAttribute('class', 'architecture-mini');
    svg.setAttribute('role','img');
    svg.setAttribute('aria-label', label);
    svg.dataset.partial = String(partial);
    svg.dataset.modules = String(modules);
    svg.setAttribute('viewBox', '0 0 240 ' + (visible.length * 28));
    draw('title', {}, label);
    const cells = [];
    function position(row) {
        const pitch = Math.min(93, 234 / row.length);
        row.forEach((cell, index) => {
            cell.x = 120 + (index-(row.length-1)/2)*pitch;
            cell.y = 14 + cell.depth*28;
            cell.width = Math.min(82, pitch-6);
        });
    }
    for (const row of visible) {
        position(row.slice(0, 5));
        cells.push(...row.slice(0, 5));
    }
    // Place shared inputs between the branches they feed.
    const center = c => {
        const next = c.children.filter(n => n.x != null);
        return next.length ? next.reduce((v,n) => v+n.x,0)/next.length : c.x;
    };
    position(visible[0].slice(0, 5).sort((a,b) => center(a)-center(b)));
    for (const cell of cells) {
        for (const parent of cell.parents) {
            if (parent.x == null) continue;
            const fork = parent.children.length > 1 && io(parent.node);
            const start = parent.x + (fork ? Math.sign(cell.x-parent.x)*parent.width*.24 : 0);
            const y = parent.y+14;
            const via = cell.depth === parent.depth+1 ? '' :
                'H' + (cell.x < 120 ? 2 : 238) + 'V' + (cell.y-14);
            draw('path', {d:'M'+start+' '+(parent.y+8)+'V'+y+via+'H'+cell.x+'V'+(cell.y-8),
                fill:'none', stroke:'var(--muted)', 'stroke-width':1.3, 'stroke-linejoin':'round'});
        }
    }
    for (const {node, x, y, width} of cells) {
        const name = String(node.title || node.name || node.kind).split('.').pop();
        const title = /^\d+$/.test(name) ? node.kind : name;
        const size = Math.floor((width-8)/5.7);
        const color = io(node) ? 'var(--muted)' : node.widths ? 'var(--role-color)' :
            node.title ? 'var(--primary)' : 'var(--green)';
        draw('rect', {x:x-width/2, y:y-8.5, width, height:17, rx:io(node)?8.5:4,
            fill:'color-mix(in srgb,'+color+' 15%,var(--surface))', stroke:color, 'stroke-width':1});
        draw('text', {x, y:y+3.5, 'text-anchor':'middle', fill:'var(--ink)', 'font-size':10,
            'font-weight':600}, title.length > size ? title.slice(0,size-1)+'…' : title);
    }
    return svg;
}

// Compare source expressions, not evaluated objects or saved runtime values.
export function variantInputs(instances) {
    const first = new Map(), differences = new Map();
    for (const n of instances) {
        const previous = first.get(n.function);
        if (!previous) {
            first.set(n.function, n);
            continue;
        }
        const names = differences.get(n.function) || [];
        for (const input of n.definition.inputs) {
            const value = block => block.bindings?.[input.name] ?? input.default;
            if (value(previous) !== value(n) && !names.includes(input.name)) names.push(input.name);
        }
        differences.set(n.function, names);
    }
    return differences;
}
