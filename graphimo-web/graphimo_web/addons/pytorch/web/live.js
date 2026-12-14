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
    const fork = nodes.findIndex((n,i) => n.inputs.includes(0) && n.inputs.includes(i-1) && i > 1);
    const axis = i => fork > 1 && i > 0 && i < fork && !open.size ? center+50 : center;
    function draw(i,y,depth) {
        const node = nodes[i], id = 'n'+i;
        const kids = children.get(i) || [];
        const expanded = kids.length && open.has(id);
        const curve = graph.curves[node.curve];
        const io = ['Input','Output'].includes(node.kind);
        const op = node.kind === '+';
        const title = node.count ? 'Group × '+node.count : node.kind.replace(/_\d+$/, '');
        const head = title === 'LM Head';
        const h = head ? 32 : node.widths ? 110 : curve ? 88 : io || op ? 26 : node.detail ? 44 : 34;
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
        const width = expanded ? Math.max(242, 264-depth*8) : glyph ? 228 : node.detail ? 156 : Math.max(140,title.length*8+28);
        const face = head ? '<path class="layer-face" d="M-12 1H12L46 31H-46Z"/>' :
            io ? '<rect x="-76" width="152" height="26" fill="transparent"/>' :
            op ? '<circle class="layer-face" r="13" cy="13"/>' :
            `<rect class="layer-face" x="${-width/2}" width="${width}" height="${bottom-y}" rx="7"/>`;
        const details = node.detail || '';
        const name = head ? text(54,13,title,'head-label') :
            text(glyph?4:0,h/2+(details?-3:5),io ? node.name : title,'layer-title');
        const label = head ? text(54,26,details,'head-label') :
            details ? text(glyph?4:0,h/2+14,details,'layer-detail') : '';
        const fold = kids.length ? text(width/2-13,h/2+4,expanded?'−':'+','fold') : '';
        const kind = io?'io':node.kind.includes('Embedding')?'embedding':head?'output':glyph?'glyph':'module';
        const rule = expanded ? line(-width/2,h,width/2,h,'group-rule') : '';
        const svg = `<g class="node live-layer ${kind} ${expanded?'expanded':''}" data-id="${id}" data-kind="${escape(node.kind).replaceAll('"','&quot;')}" transform="translate(${axis(i)} ${y})"><title>${escape(node.name+' · '+title)}</title>${face}${rule}<g transform="translate(-104 0)">${art}</g>${name}${label}${fold}</g>`;
        return {svg:svg+body,bottom};
    }
    const ends = new Map();
    let y = 25, edges = '', drawing = '';
    const roots = children.get(undefined) || [];
    const reachable = new Set();
    function visit(i) {
        if (reachable.has(i)) return;
        reachable.add(i);
        nodes[i].inputs.forEach(visit);
    }
    const output = roots.find(i => nodes[i].outputs);
    if (output != null) visit(output);
    for (const i of roots) {
        if (output != null && !reachable.has(i)) continue;
        const node = nodes[i], part = draw(i,y,0);
        drawing += part.svg;
        for (const src of node.inputs) {
            const start = ends.get(src);
            if (start == null) continue;
            const x = axis(src), target = axis(i);
            const elbow = y-12;
            const via = src !== i-1;
            const lane = src === 0 && !open.size ? 120 : src ? 326 : 10;
            const sign = lane > x ? 1 : -1;
            let path = 'M'+x+' '+start;
            if (via) {
                edges += `<circle cx="${x}" cy="${start+8}" r="2" fill="currentColor"/>`;
                path += `v8 H${lane-6*sign} q${6*sign} 0 ${6*sign} 6`;
                if (node.kind === '+') {
                    edges += `<path d="${path} V${y+7} q0 6 ${-6*sign} 6 H${target+14*sign}"/><path fill="currentColor" d="M${target+14*sign} ${y+13} l${6*sign} -3 v6Z"/>`;
                    continue;
                }
                path += ` V${elbow-6} q0 6 ${-6*sign} 6 H${target-6*sign} q${6*sign} 0 ${6*sign} 6`;
            } else if (x !== target) {
                const dx = Math.sign(target-x)*6;
                path += ` V${elbow-6} q0 6 ${dx} 6 H${target-dx} q${dx} 0 ${dx} 6`;
            }
            edges += `<path d="${path} V${y-3}"/><path fill="currentColor" d="M${target} ${y-1} l-3 -6 h6Z"/>`;

        }
        ends.set(i,part.bottom);
        y = part.bottom+28;
    }
    const h = y+57;
    const caption = hierarchy ? text(170,20,'Module hierarchy','layer-detail') : '';
    return {w:340,h,vb:'0 0 340 '+h,svg:caption+'<g class="live-edges">'+edges+'</g>'+drawing};
};
