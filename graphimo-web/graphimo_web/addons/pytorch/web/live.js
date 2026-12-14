// All labels pass through textContent before joining the SVG markup.
window.liveDiagram = (graph, open) => {
    const escape = value => {
        const span = document.createElement('span');
        span.textContent = value;
        return span.innerHTML;
    };
    const line = (x,y,u,v,cls='') => `<line class="${cls}" x1="${x}" y1="${y}" x2="${u}" y2="${v}"/>`;
    const text = (x,y,value,cls='') => `<text x="${x}" y="${y}" class="${cls}">${escape(value)}</text>`;
    const nodes = graph.nodes.slice(0,500);
    const hierarchy = graph.mode === 'modules';
    const children = new Map();
    nodes.forEach((node,i) => {
        if (!children.has(node.parent)) children.set(node.parent, []);
        children.get(node.parent).push(i);
    });
    const center = 170;
    function draw(i,y,depth) {
        const node = nodes[i], id = 'n'+i;
        const kids = children.get(i) || [];
        const expanded = kids.length && open.has(id);
        const curve = graph.curves[node.curve];
        const io = ['Input','Output'].includes(node.kind);
        const op = node.kind === '+';
        const title = node.count ? 'Group × '+node.count : node.kind.replace(/_\d+$/, '');
        const h = node.widths ? 110 : curve ? 88 : io || op ? 26 : node.detail ? 44 : 34;
        let art = '';
        if (node.widths) {
            const [a,b] = node.widths;
            const points = size => Array.from({length:Math.min(size,7)}, (_,k) => 55+(k-(Math.min(size,7)-1)/2)*13);
            const left = points(a), right = points(b);
            for (const u of left) for (const v of right) art += line(6,u,84,v,'synapse');
            for (const [cx, ys] of [[6,left],[84,right]]) for (const cy of ys)
                art += `<circle class="neuron" cx="${cx}" cy="${cy}" r="4.6"/>`;
            node.detail = a+' → '+b+(node.bias?' · bias':'');
        } else if (curve) {
            const lo = Math.min(-.12,...curve), hi = Math.max(.12,...curve);
            const py = n => 75-(n-lo)*62/(hi-lo);
            art = line(0,py(0),92,py(0),'axis') + line(46,8,46,80,'axis');
            const points = curve.map((v,k) => (92*k/(curve.length-1))+','+py(v));
            art += `<polyline class="curve" points="${points.join(' ')}"/>`;
        }
        let body = '', bottom = y+h;
        if (expanded) {
            for (const child of kids) {
                const part = draw(child,bottom+9,depth+1);
                bottom = part.bottom;
                body += part.svg;
            }
            bottom += 10;
        }
        const glyph = node.widths || curve;
        const width = expanded ? Math.max(246,304-depth*16) : glyph ? 228 : Math.min(228,Math.max(156,title.length*8+32));
        const face = io ? '' : op ? '<circle class="layer-face" r="13" cy="13"/>' :
            `<rect class="layer-face" x="${-width/2}" width="${width}" height="${bottom-y}" rx="7"/>`;
        const details = node.detail || '';
        const name = text(glyph?4:0,h/2+(details?-3:5),io ? node.name : title, 'layer-title');
        const label = details ? text(glyph?4:0,h/2+14,details,'layer-detail') : '';
        const fold = kids.length ? text(width/2-14, h/2+4,expanded?'−':'+','fold') : '';
        const kind = io?'io':node.kind.includes('Embedding')?'embedding':node.kind==='MatMul'?'output':glyph?'glyph':'module';
        const svg = `<g class="node live-layer ${kind}" data-id="${id}" data-kind="${escape(node.kind).replaceAll('"','&quot;')}" transform="translate(${center} ${y})"><title>${escape(node.name+' · '+node.kind)}</title>${face}<g transform="translate(-104 0)">${art}</g>${name}${label}${fold}</g>`;
        return {svg:svg+body,bottom};
    }
    const ends = new Map();
    let y = 52, edges = '', drawing = '';
    for (const i of children.get(undefined) || []) {
        const node = nodes[i], part = draw(i,y,0);
        drawing += part.svg;
        for (const src of node.inputs) {
            const start = ends.get(src);
            if (start == null) continue;
            const lane = src%2 ? 4+(src%3)*5 : 336-(src%3)*5;
            const path = src === i-1 ? '' : `v7 H${lane} V${y-8} H${center}`;
            edges += `<path d="M${center} ${start} ${path} V${y-2} m-3 -4 l3 4 3 -4"/>`;
            if (path) edges += `<circle cx="${center}" cy="${start+7}" r="2" fill="currentColor"/>`;
        }
        ends.set(i,part.bottom);
        y = part.bottom+23;
    }
    const h = y+57;
    const caption = hierarchy ? text(170,30,'Module hierarchy','layer-detail') : '';
    return {w:340,h,vb:'0 0 340 '+h,svg:caption+'<g class="live-edges">'+edges+'</g>'+drawing};
};
