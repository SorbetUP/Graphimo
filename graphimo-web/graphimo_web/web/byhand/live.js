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
    const positions = new Map();
    const groups = new Set(nodes.map(n => n.parent));
    let y = 42, drawing = '', edges = '';
    nodes.forEach((node,i) => {
        const parent = positions.get(node.parent);
        if (parent && node.parent !== 0 && !open.has('n'+node.parent)) return;
        const x = hierarchy ? Math.min(115,24 + (node.name ? node.name.split('.').length*14 : 0)) : 52;
        const curve = graph.curves[node.curve];
        const h = node.widths ? 110 : curve ? 88 : 46;
        const group = hierarchy && groups.has(i);
        const title = node.kind;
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
        } else {
            art = group ? text(32,28,i===0 || open.has('n'+i)?'−':'+','fold')
                : `<circle cx="32" cy="23" r="6" class="neuron"/>`;
        }
        const labelX = curve || node.widths ? 110 : 52;
        const secondary = node.detail || (node.name !== title ? node.name.split('.').pop() : '');
        art += text(labelX,h/2+(secondary?-3:5),title.slice(0,25),'layer-title');
        if (secondary) art += text(labelX,h/2+15,secondary.slice(0,27),'layer-detail');
        drawing += `<g class="node live-layer" data-id="n${i}" transform="translate(${x} ${y})"><title>${escape(node.name+' · '+title)}</title><rect width="260" height="${h}" fill="transparent"/>${art}</g>`;
        positions.set(i,{x,y,h});
        if (parent) edges += `<path d="M${parent.x+10} ${parent.y+40} V${y+h/2} H${x-4}"/>`;
        for (const src of node.inputs) {
            const from = positions.get(src);
            if (!from) continue;
            const sy = from.y+from.h, lane = 12+(src%5)*7;
            const path = src === i-1 ? 'V'+(y-3) : `v8 H${lane} V${y-11} H98 v8`;
            edges += `<path d="M98 ${sy} ${path}"/><path d="M95 ${y-7} l3 4 3 -4"/>`;
        }
        y += h+(hierarchy?8:28);
    });
    const h = y+56;
    const label = hierarchy ? 'Module hierarchy' : 'PyTorch · FX';
    return {w:380,h,vb:'0 0 380 '+h,svg:text(48,22,label+(graph.nodes.length>500?' · first 500':''),'layer-detail')+
        '<g class="live-edges">'+edges+'</g>'+drawing};
};
