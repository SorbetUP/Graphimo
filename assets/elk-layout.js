let elkPromise = null;

function loadElk() {
    if (elkPromise) return elkPromise;
    if (window.ELK) return Promise.resolve(new window.ELK());
    elkPromise = new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = '/Graphimo/assets/elk/elk.bundled.js';
        script.onload = () => {
            if (window.ELK) resolve(new window.ELK());
            else reject(new Error('ELK bundle loaded without window.ELK'));
        };
        script.onerror = () => {
            elkPromise = null;
            reject(new Error('Failed to load /assets/elk/elk.bundled.js'));
        };
        document.head.append(script);
    });
    return elkPromise;
}

function measureNode(id, fallbackWidth = 280, fallbackHeight = 160) {
    const el = document.getElementById('node-' + id);
    if (!el) return { width: fallbackWidth, height: fallbackHeight };
    const w = Math.max(200, Math.round(el.offsetWidth || fallbackWidth));
    const h = Math.max(100, Math.round(el.offsetHeight || fallbackHeight));
    return { width: w, height: h };
}

export async function autoLayoutWithElk(instances, edges, options = {}) {
    const elk = await loadElk();
    const validIds = new Set(instances.map(n => n.id));
    const children = instances.map(n => {
        const size = measureNode(n.id, n.width || 280, n.height || 160);
        return { id: n.id, ...size, ports: [], layoutOptions: {'elk.portConstraints': 'FIXED_POS'} };
    });
    // ELK must see the actual input order and the offsets of variable-height rows.
    const cards = new Map(children.map(c => [c.id, c]));
    const ports = new Set();
    function port(id, side, key) {
        const handle = document.getElementById(key);
        if (!handle) return id;
        if (!ports.has(key)) {
            const card = cards.get(id);
            const rect = document.getElementById('node-' + id).getBoundingClientRect();
            const r = handle.getBoundingClientRect();
            if (!rect.height) return id;
            const y = Math.round((r.top + r.height/2 - rect.top) * card.height / rect.height);
            card.ports.push({id:key, x:side === 'WEST' ? 0 : card.width, y, width:0, height:0,
                layoutOptions:{'elk.port.side':side}});
            ports.add(key);
        }
        return key;
    }
    const elkEdges = (edges || [])
        .filter(e => validIds.has(e.source) && validIds.has(e.target))
        .map((e, i) => ({ id: `e${i}`, sources: [port(e.source, 'EAST', `out-${e.source}-${e.output}`)],
            targets: [port(e.target, 'WEST', `in-${e.target}-${e.input}`)] }));

    const outDeg = new Map();
    for (const e of elkEdges) {
        const s = e.sources[0];
        outDeg.set(s, (outDeg.get(s) || 0) + 1);
    }
    const maxFanOut = Math.max(1, ...outDeg.values());
    const layerSpacing = options.layerSpacing ?? Math.min(240, 86 + Math.max(0, maxFanOut - 2) * 20);

    const graph = {
        id: 'root',
        layoutOptions: {
            'elk.algorithm': 'layered',
            'elk.direction': options.direction || 'RIGHT',
            'elk.edgeRouting': 'ORTHOGONAL',
            'elk.layered.crossingMinimization.strategy': 'LAYER_SWEEP',
            'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
            'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
            'elk.spacing.nodeNode': String(options.nodeSpacing ?? 34),
            'elk.layered.spacing.nodeNodeBetweenLayers': String(layerSpacing),
            'elk.spacing.edgeEdge': '16',
            'elk.spacing.edgeNode': '28',
        },
        children,
        edges: elkEdges,
    };

    const start = performance.now();
    const laid = await elk.layout(graph);
    const ms = Math.round((performance.now() - start) * 10) / 10;

    const ox = options.originX ?? 80;
    const oy = options.originY ?? 80;
    const positions = {};
    for (const c of laid.children || []) {
        positions[c.id] = { x: Math.round(ox + (c.x || 0)), y: Math.round(oy + (c.y || 0)) };
    }
    // Parallel stages (e.g. two training variants) read as rows. Keep ELK's
    // order and leave irregular or disconnected layouts to its compactor.
    const columns = new Map();
    for (const card of children) {
        const x = positions[card.id].x;
        if (!columns.has(x)) columns.set(x, []);
        columns.get(x).push(card);
    }
    const stages = [...columns.values()].sort((a,b) => positions[a[0].id].x - positions[b[0].id].x);
    const count = stages[0]?.length;
    if (graph.layoutOptions['elk.direction'] === 'RIGHT' && count > 1 && stages.length > 1 &&
        stages.every(stage => stage.length === count && stage.every(c => c.ports.length))) {
        const top = Math.min(...Object.values(positions).map(p => p.y));
        const bottom = Math.max(...children.map(c => positions[c.id].y + c.height));
        for (const stage of stages) stage.sort((a,b) => positions[a.id].y - positions[b.id].y);
        const sourceFor = new Map(elkEdges.map(e => [e.targets[0], e.sources[0]]));
        const spacing = options.nodeSpacing ?? 34;
        const proposed = new Map();
        let y = top;
        for (let i=0; i<count; i++) {
            // Align same-row ports. Measure the resulting row before placing
            // the next one so different input offsets cannot create overlaps.
            const row = stages.map(stage => stage[i]);
            const offsets = [0];
            for (let col=1; col<row.length; col++) {
                const prev = row[col-1];
                const input = row[col].ports.find(p => prev.ports.some(q => q.id === sourceFor.get(p.id)));
                const output = input && prev.ports.find(q => q.id === sourceFor.get(input.id));
                offsets.push(offsets.at(-1) + (output ? output.y - input.y : 0));
            }
            const origin = y - Math.min(...offsets);
            row.forEach((card,j) => proposed.set(card.id, origin + offsets[j]));
            y = Math.max(...row.map(card => proposed.get(card.id) + card.height)) + spacing;
        }
        // Avoid expanding the viewport for strongly asymmetric port arrangements.
        if (y - spacing - top <= (bottom-top)*1.12) {
            for (const [id, y] of proposed) positions[id].y = y;
        }
    }
    return { positions, ms };
}
