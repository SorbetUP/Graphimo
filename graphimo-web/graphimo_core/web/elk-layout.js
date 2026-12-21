let elkPromise = null;

function loadElk() {
    if (window.ELK) return Promise.resolve(new window.ELK());
    if (!elkPromise) {
        elkPromise = new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.src = '/assets/elk/elk.bundled.js';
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
    }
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
        return { id: n.id, width: size.width, height: size.height };
    });
    const elkEdges = (edges || [])
        .filter(e => validIds.has(e.source) && validIds.has(e.target))
        .map((e, i) => ({ id: `e${i}`, sources: [e.source], targets: [e.target] }));

    const outDeg = new Map();
    for (const e of elkEdges) {
        const s = e.sources[0];
        outDeg.set(s, (outDeg.get(s) || 0) + 1);
    }
    const maxFanOut = Math.max(1, ...outDeg.values());
    const layerSpacing = options.layerSpacing ?? Math.min(240, 96 + Math.max(0, maxFanOut - 2) * 20);

    const graph = {
        id: 'root',
        layoutOptions: {
            'elk.algorithm': 'layered',
            'elk.direction': options.direction || 'RIGHT',
            'elk.edgeRouting': 'ORTHOGONAL',
            'elk.layered.crossingMinimization.strategy': 'LAYER_SWEEP',
            'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
            'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
            'elk.spacing.nodeNode': String(options.nodeSpacing ?? 52),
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
    return { positions, ms };
}
