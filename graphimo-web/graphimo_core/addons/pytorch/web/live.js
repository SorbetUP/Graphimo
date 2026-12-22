// Compose ByHand glyphs from FX nodes. Coordinates are local to each open scope.
window.liveDiagram = (graph, open, context = null, prefix = "", layout = "auto", codes = new Map()) => {
    const nodes = graph.nodes.slice(0, 2000);
    const scopeOwner = context && Object.keys(context.scopes).find(k => context.scopes[k] === graph);
    const esc = s => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;');
    const text = (value,y=5,x=0,cls='label',anchor='middle') =>
        `<text class="${cls}" text-anchor="${anchor}" x="${x}" y="${y}">${esc(value)}</text>`;
    const children = new Map();
    nodes.forEach((node,i) => {
        if (!children.has(node.parent)) children.set(node.parent, []);
        children.get(node.parent).push(i);
    });
    const fanout = new Map();
    nodes.forEach(node => node.inputs.forEach(src => fanout.set(src,(fanout.get(src) || 0)+1)));
    const symbols = {'+':'+',mul:'×',sub:'−',truediv:'÷',matmul:'@',MatMul:'@',add:'+'};
    const icons = {
        correlation:'<circle cx="-3" r="6"/><circle cx="3" r="6"/><path d="M0 -4V4"/>',
        attention:'<circle class="dot" cx="-7" cy="0" r="2"/><circle class="dot" cx="7" cy="-6" r="2"/><circle class="dot" cx="7" cy="6" r="2"/><path d="M-5 0L5-6M-5 0L5 6M7-4V4"/>',
        conv:'<rect x="-8" y="-8" width="16" height="16" rx="2"/><path d="M-3 -8V8M3 -8V8M-8 -3H8M-8 3H8"/>',
        embedding:'<rect x="-8" y="-8" width="16" height="16" rx="2"/><path d="M-8 -3H8M-8 3H8M-3 -8V8M3 -8V8"/>',
        ff:'<path d="M-8 6L-3 -6L2 6L7 -6"/>',
        norm:'<path d="M-8 -6H8M-8 0H8M-8 6H8M-5 -9V9M5 -9V9"/>',
        output:'<path d="M-8 -6H8L5 6H-5Z"/><circle class="dot" cx="-3" cy="-2" r="1.3"/><circle class="dot" cx="3" cy="2" r="1.3"/>',
        recurrent:'<path d="M-7 0A7 7 0 1 1 0 7M0 7L-3 3M0 7L4 4"/>',
        router:'<circle class="dot" cx="-7" cy="0" r="2"/><circle class="dot" cx="7" cy="-6" r="2"/><circle class="dot" cx="7" cy="6" r="2"/><path d="M-5 0H-1Q0 0 0-1V-6H5M0 0V6H5"/>',
        structure:'<rect x="-8" y="-7" width="13" height="10" rx="2"/><rect x="-5" y="-2" width="13" height="10" rx="2"/>',
    };
    function layerIcon(family, x, y) {
        return `<g class="layer-icon" transform="translate(${x} ${y})">${icons[family] || icons.structure}</g>`;
    }
    function kindFamily(kind) {
        if (/Attention|Indexer/.test(kind)) return 'attention';
        if (/Embedding/.test(kind)) return 'embedding';
        if (/Conv|Pool/.test(kind)) return 'conv';
        if (/Recurrent|RNN|LSTM|GRU/.test(kind)) return 'recurrent';
        if (/Linear|LM Head/.test(kind)) return 'output';
        if (/MLP|FeedForward/.test(kind)) return 'ff';
        if (/Norm/.test(kind)) return 'norm';
        if (/^(cat|stack|mean|sum|softmax|argsort|scatter|einsum|chunk|split|masked_fill)$/.test(kind)) return 'router';
        return 'structure';
    }
    function moduleFamily(index) {
        const kinds = [], seen = new Set();
        function visit(parent) {
            for (const child of children.get(parent) || []) {
                if (seen.has(child)) continue;
                seen.add(child);
                kinds.push(nodes[child].kind);
                if (nodes[child].widths) kinds.push('Linear');
                visit(child);
            }
        }
        visit(index);
        if (kinds.some(kind => /Attention|Indexer/.test(kind))) return 'attention';
        if (kinds.some(kind => /Embedding/.test(kind))) return 'embedding';
        if (kinds.some(kind => /Conv|Pool/.test(kind))) return 'conv';
        if (kinds.some(kind => /Recurrent|RNN|LSTM|GRU/.test(kind))) return 'recurrent';
        if (kinds.some(kind => /Linear|LM Head|MLP|FeedForward/.test(kind))) return 'output';
        if (kinds.some(kind => /Norm/.test(kind))) return 'norm';
        return 'structure';
    }
    function glyph(i) {
        const node = nodes[i], kind = node.kind, id = node.slot || prefix+'n'+i;
        const attrs = `data-id="${id}" data-kind="${esc(kind)}" data-owner="${esc(nodes[node.parent]?.kind || '')}" data-module="${esc(node.name)}"`;
        const title = node.title || (node.count ? (node.repeat || 'Group')+' × '+node.count : context?.names[kind] || kind);
        const sub = context && context.scopes[node.repeat || kind];
        if (context && node.line) context.lines[id] = [node.line-1];
        if (sub) context.blocks.push(id);
        const kids = children.has(i) || sub;
        const arity = `${node.inputs.length} in · ${fanout.get(i) || 0} out`;
        const tooltip = '<title>'+esc(`${node.name} · ${title}\n${kind} · ${arity}${node.detail ? ' · '+node.detail : ''}`)+'</title>';
        if (kids && open.has(id)) {
            const inner = sub ? window.liveDiagram(sub,open,{...context,nested:true},id+'-',layout,codes) : scope(i);
            const w = Math.max(inner.w+24, title.length*9+44,160), h = inner.h+54;
            return {w,h,svg:`<g class="group block titled fam-${moduleFamily(i)}" ${attrs}><rect class="frame" x="${-w/2}" width="${w}" height="${h}" rx="6"/></g>
                <g class="group-title fam-structure" ${attrs}>${tooltip}<rect class="face" x="${-w/2}" width="${w}" height="31" rx="6"/>
                <path class="rim" d="M${-w/2} 31h${w}"/>${text(title,20)}${text('−',20,w/2-13,'params fold-indicator')}</g>
                <g transform="translate(0 43)">${inner.svg}</g>`};
        }
        let family = 'structure', shape = 'kind-box', body, h=32, w=142, block='block';
        const curve = graph.curves[node.curve];
        const norm = /Norm/.test(kind);
        if (kind==='Input' || kind==='Output') {
            shape='kind-io'; h=32; w=Math.max(94,node.name.length*9+28);
            body=`<rect class="io-terminal" x="${-w/2}" width="${w}" height="${h}" rx="16"/>`+text(node.name,21,0,'io');
        } else if (node.widths || kind==='LM Head') {
            const [a,b] = node.widths || node.detail.split(' → ').map(Number);
            const top = a < b ? 13 : 46, base = a > b ? 13 : 46;
            shape='kind-box bare-shape'; family='output'; block='linear'; h=30;
            const label=kind+' '+a+' → '+b;
            w=2*(58+label.length*5.2);
            body=`<path class="face" d="M-${top} 0H${top}L${base} 30H-${base}Z"/>`+text(label,18,53,'bare-side','start');
            // Show individual units only when they fit the actual projection.
            if (Math.max(a,b)<=7) for (const [size,y,span] of [[a,3,top],[b,27,base]])
                for(let k=0;k<size;k++) body+=`<circle class="neuron" cx="${((k+.5)/size*2-1)*(span-3)}" cy="${y}" r="1.6" fill="var(--bh-fam-output)"/>`;
        } else if (curve) {
            family='ff'; shape='kind-box bare-plot'; block='activation'; h=38; w=158;
            const lo=Math.min(-.12,...curve), hi=Math.max(.12,...curve);
            const py=v=>36-(v-lo)*34/(hi-lo);
            const pts=curve.map((v,k)=>(k*38/(curve.length-1)-19)+','+py(v)).join(' ');
            body=`<g class="bare plot"><path class="axis" d="M-20 ${py(0)}h40M0 0v38"/><polyline class="curve g-curve" points="${pts}" fill="none"/></g>`+text(kind,23,24,'bare-side','start');
        } else if (Object.hasOwn(symbols,kind)) {
            block='operator'; family='operator'; shape='kind-op'; h=w=36;
            body='<circle class="face" cy="18" r="18"/>'+text(symbols[kind],23,0,'symbol');
        } else {
            const label = ({unflatten:'Split dimensions',flatten:'Flatten',chunk:'Split',narrow:'Slice',scatter:'Scatter',zeros_like:'Zeros',invert:'Invert mask',neg:'Negate',roll:'Roll',stack:'Stack',mean:'Mean',softmax:'Softmax',einsum:'Einsum',masked_fill:'Mask',argsort:'Sort',sum:'Sum',cat:'Concat'})[kind] || title;
            const summary = children.has(i) ? children.get(i).length + ' ops' : 'Module';
            const detail = node.detail || (kids && title !== kind ? kind : kids ? summary : '');
            family = kids ? moduleFamily(i) : kindFamily(kind);
            const correlation = /^(?:_?xcorr|correlation|cross_correlation)$/i.test(kind);
            const sequence = (children.get(i) || []).map(j => nodes[j]);
            block = kids ? 'module' : family;
            shape = 'kind-box layer-card';
            w = Math.max(158, label.length*9+68, detail.length*7+135);
            h = sequence.length ? 70 : 56;
            const left = -w/2, textX = left+40;
            body = `<rect class="face" x="${left}" width="${w}" height="${h}" rx="10"/>`+
                layerIcon(correlation ? 'correlation' : family,left+21,18)+
                text(label,23,textX,'label','start')+
                (detail?text(detail,44,left+12,'params','start'):'')+
                text(arity,44,w/2-10,'arity','end')+
                (kids?text('+',23,w/2-15,'params fold-indicator'):'');
            if (sequence.length) {
                const runs = [];
                for (const child of sequence) {
                    const hue = child.widths ? 'output' : kindFamily(child.kind);
                    if (runs.at(-1)?.hue !== hue) runs.push({hue, kinds:[]});
                    runs.at(-1).kinds.push(child.kind);
                }
                const pitch = (w-24)/sequence.length;
                let start = 0;
                for (const {hue,kinds} of runs) {
                    const span = pitch*kinds.length;
                    const info = kinds.join(' → ');
                    body += `<rect class="op-strip fam-${hue}" x="${left+12+start}" y="54" width="${span-Math.min(3,span*.16)}" height="5" rx="${Math.min(2,span*.2)}"><title>${esc(info)}</title></rect>`;
                    start += span;
                }
            }
        }
        if (node.variable && !node.widths && !curve && !norm && !kids) {
            const x = w/2 + 9;
            body += text(node.variable, h/2+3, x, 'bare-side','start');
            w += 20 + node.variable.length*11;
        }
        if (node.widths && node.line) body += text(node.name,29,53,'bare-side','start');
        if (node.detail && Object.hasOwn(symbols,kind)) body += text(node.detail,17,-24,'bare-side','end');
        return {w,h,svg:`<g class="node fam-${family} ${shape}" data-block="${block}" ${attrs}>${tooltip}<rect class="hit" fill="transparent" x="${-w/2}" width="${w}" height="${h}"/>${body}</g>`};
    }
    function decoratedGlyph(i, ids, parent) {
        const box = glyph(i);
        const module = nodes[i].name;
        const sequential = /^(?:\w+\.)*\d+$/.test(module) && !nodes[i].repeatStep;
        const first = nodes[i].kind === 'Input' && nodes[ids[1]]?.name === '0';
        const direct = nodes[i].module_call && !nodes[i].repeat && !/^\d+$/.test(module.split('.').at(-1));
        // Bundled scopes have source lines but no FX module_call flag.
        // Only offer unambiguous calls in the owning Python class.
        const owner = scopeOwner || nodes[parent]?.kind || '';
        const nestedCall = scopeOwner && context.calls?.get(owner+'.'+module) === owner &&
            !nodes[i].variable?.includes(',') && nodes[i].line && i !== ids.at(-1);
        if (nestedCall || (!context && (sequential || first || direct) && !nodes[parent]?.repeat)) {
            const key = first ? 'input' : module;
            box.svg += `<g class="insert-layer" transform="translate(0 ${box.h+13})"
                role="button" tabindex="0" aria-label="Insert after ${esc(key)}" data-insert-after="${esc(key)}" data-owner="${esc(owner)}">
                <rect x="-24" y="-12" width="48" height="24" fill="transparent"/>
                <circle r="9"/><path d="M-4 0H4M0 -4V4"/></g>`;
        }
        return box;
    }
    // Reuse a code at both ends, including when nested scopes have repeated node names.
    function linkCode({src, i, input}) {
        const key = prefix + [src, i, input].join(':');
        if (!codes.has(key)) {
            let code = '';
            for (let n = codes.size + 1; n; n = Math.floor((n-1)/26))
                code = String.fromCharCode(65 + (n-1)%26) + code;
            codes.set(key,code);
        }
        return codes.get(key);
    }
    function scope(parent) {
        let ids = children.get(parent) || [];
        const output=ids.find(i=>nodes[i].outputs);
        if (output!=null) {
            const used=new Set();
            function visit(i) {
                if (used.has(i) || !nodes[i]) return;
                used.add(i);
                nodes[i].inputs.forEach(visit);
            }
            visit(output);
            ids=ids.filter(i=>used.has(i));
        }
        if (window.layeredLayoutRequired(nodes, ids, layout))
            return window.layeredDiagram({nodes, ids, glyph:i=>decoratedGlyph(i, ids, parent), prefix, text, esc, linkCode});
        let y=0, width=0, drawing='', edges='';
        const boxes=new Map();
        for (const i of ids) {
            const box=decoratedGlyph(i, ids, parent);
            boxes.set(i,{top:y,bottom:y+box.h,cy:y+box.h/2,left:-box.w/2,right:box.w/2});
            drawing+=`<g transform="translate(0 ${y})">${box.svg}</g>`;
            width=Math.max(width,box.w);
            y+=box.h+26;
        }
        const steps=ids.filter(i=>nodes[i].repeatStep);
        if (steps.length) {
            const top=boxes.get(steps[0]).top-12, end=boxes.get(steps.at(-1)).bottom+12;
            drawing=`<rect class="step-region" x="${-width/2}" y="${top}" width="${width}" height="${end-top}" rx="7"/>`+
                text('× 4096',top+18,-width/2+8,'params','start')+drawing;
        }
        const links=[], dots=new Set();
        for (const [i,box] of boxes) for (const [input,src] of nodes[i].inputs.entries()) {
            const from=boxes.get(src)?.bottom;
            if (from!=null) links.push({i,src,input,from,to:box.top,source:boxes.get(src),target:box});
        }
        let skips=0;
        for (const {i,src,input,from,to,source,target} of links) {
            const skip=to-from>27;
            let path=`M0 ${from}`, arrow=`<path class="arrow" d="M0 ${to}l-3 -5h6Z"/>`;
            if (skip) {
                // Skip connections use side ports and two shared vertical
                // rails. Only short branches enter or leave a card.
                const sign=skips++%2?1:-1, rail=sign*(width/2+30), r=5;
                const sx=sign>0?source.right:source.left, tx=sign>0?target.right:target.left;
                const sy=source.cy, ty=target.cy;
                path=`M${sx} ${sy}H${rail-sign*r}Q${rail} ${sy} ${rail} ${sy+r}`+
                    `V${ty-r}Q${rail} ${ty} ${rail-sign*r} ${ty}H${tx}`;
                arrow=`<path class="arrow" transform="translate(${tx} ${ty}) rotate(${sign*90})" d="M0 0l-3 -5h6Z"/>`;
                const junction=`${src}:${sign}`;
                if (!dots.has(junction)) edges+=`<circle class="junction" cx="${sx}" cy="${sy}" r="2.2"/>`;
                dots.add(junction);
            } else path+=`V${to-5}`;
            const description = `${nodes[src].name} → ${nodes[i].name} · input ${input}`;
            edges+=`<path class="wire${skip?' skip':''}" data-from="${prefix}n${src}" data-to="${prefix}n${i}" data-input="${input}" d="${path}"><title>${esc(description)}</title></path>`+arrow;
        }
        return {w:width+(skips?76:0),h:Math.max(0,y-26),
            svg:'<g class="live-edges">'+edges+'</g>'+drawing};
    }
    if (context?.root && !prefix) return glyph(0);
    const root=scope(undefined);
    if (context?.nested) return root;
    const w=Math.max(338,root.w+24), h=root.h+36;
    const caption=graph.mode==='modules'?text('Module hierarchy',-5,0,'params'):'';
    return {w,h,vb:`${-w/2} -18 ${w} ${h}`,svg:caption+root.svg};
};
