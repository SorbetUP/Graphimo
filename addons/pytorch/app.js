(function () {
  'use strict';

  // Read the host's resolved theme, including explicit light/dark overrides.
  const embedded = parent !== window;
  if (embedded) {
    const host = parent.document.documentElement;
    function syncTheme() {
      const source = getComputedStyle(host);
      const root = document.documentElement;
      root.style.colorScheme = source.colorScheme;
      for (const key of ['bg','surface','line','ink','grid','primary','primary-soft','muted','green','orange','red'])
        root.style.setProperty('--' + key, source.getPropertyValue('--' + key));
      root.classList.add('embedded');
    }
    syncTheme();
    const observer = new MutationObserver(syncTheme);
    observer.observe(host, {attributes:true, attributeFilter:['data-theme']});
    window.addEventListener('pagehide', () => observer.disconnect());
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', syncTheme);
  }

  const MODEL = {label:'PyTorch', blocks:[]};
  const CODE = window.BYHAND_CODE;
  const BLOCKS = MODEL.blocks;
  const LADDER = [25, 33, 50, 67, 80, 100, 125, 150, 200];
  const PAD = 13.8, TOP = PAD, BOTTOM = 50;


  const params = new URLSearchParams(location.search);
  const stacked = params.get('stack') === '1';

  function backendKey() {
    const code = params.get('code');
    if (!code) return null;
    if (code === 'pytorch') {
      if (params.get('flavor') === 'hf') return 'pytorch-hf';
      if (params.get('einsum') === 'no') return 'pytorch-plain';
      return 'pytorch';
    }
    if (code === 'jax') return 'jax';
    if (code === 'mlx') return 'mlx';
    return null;
  }

  const view = {
    open: new Set(),
    scale: null,
    selected: null,
    paper: false,
    heads: true,
    present: !embedded && params.get('present') === '1',
    layout: ['auto', 'column', 'layered'].includes(params.get('layout')) ? params.get('layout') : 'auto',
    backend: backendKey(),
    sizes: (params.get('sizes') || '').split(',').map(Number).filter(n => n > 0),
  };

  const root = document.getElementById('root');
  const q = sel => root.querySelector(sel);
  const qa = sel => [...root.querySelectorAll(sel)];
  let graph = null, drawing, useLayout = false, liveMap;
  const qwenLayout = window.BYHAND_MODEL;
  const layoutMap = backendKey() && CODE.backends[backendKey()].map;
  const scopes = window.QWEN_SCOPES;
  const inner = {sublayer:'Sublayer', 'sublayer-2':'Sublayer_2', 'sublayer-3':'Sublayer',
    'sublayer-4':'Sublayer_2', 'sublayer-5':'Sublayer', 'sublayer-6':'Sublayer_2',
    'sublayer-7':'Sublayer_3', 'sublayer-8':'Sublayer_2', 'layers-2':'DeltaLayer',
    'attentionlayer-2':'AttentionLayer'};
  const names = {Sublayer:'Delta path', Sublayer_2:'Expert path', Sublayer_3:'Attention path'};
  let expanded = false, detail = '';
  const positions = new Map();
  function switchScope(kind) {
    const canvas = q('.canvas');
    positions.set(detail, {selected:view.selected, scale:view.manualZoom ? view.scale : null,
      x:canvas.scrollLeft, y:canvas.scrollTop});
    remember();
    detail = kind;
    const saved = positions.get(kind);
    view.selected = saved?.selected || null;
    view.manualZoom = false;
    render();
    if (saved?.scale) {
      view.scale = saved.scale;
      view.manualZoom = true;
      layout();
    }
    if (saved) canvas.scrollTo(saved.x,saved.y);
    notify();
  }
  function toggleAll() {
    remember();
    const prefix = detail ? 'focus-'+detail+'-' : '';
    const ids = new Set();
    function collect(kind,id) {
      ids.add(id);
      scopes[kind].nodes.forEach((node,i) => {
        const child = node.repeat || node.kind;
        if (Object.hasOwn(scopes,child)) collect(child,id+'-n'+i);
      });
    }
    if (!useLayout) {
      BLOCKS.forEach(id => ids.add(id));
    } else if (!detail) {
      qwenLayout.blocks.forEach(id => ids.add(id));
      for (const [id,kind] of Object.entries(inner)) collect(kind,id);
    } else scopes[detail].nodes.forEach((node,i) => {
      const kind = node.repeat || node.kind;
      if (Object.hasOwn(scopes,kind)) collect(kind,prefix+'n'+i);
    });
    const close = [...ids].every(id => view.open.has(id));
    for (const id of ids) view.open[close?'delete':'add'](id);
    view.selected = null;
    view.manualZoom = false;
    render();
  }
  const slots = ['input','embedding','deltalayer','engram','residual-4','deltalayer-2',
    'deltalayer-3','attentionlayer','layers','mixer','lm-head','output'];
  const expected = ['Input','Token Embedding','DeltaLayer','Engram','+','DeltaLayer',
    'DeltaLayer','AttentionLayer','ModuleList','Mixer','LM Head','Output'];
  const state = () => drawing || {w:300,h:300,vb:'0 0 300 300',svg:''};
  const callOwners = new Map();
  window.setArchitecture = (next, source, reference = false) => {
    graph = next;
    callOwners.clear();
    if (reference) {
      // Only offer named module calls present in this verified source.
      let owner;
      const root = source.match(/return\s+(\w+)\(\)\s*$/)?.[1];
      for (const line of source.split('\n')) {
        const cls = line.match(/^class\s+(\w+)/);
        if (cls) owner = cls[1];
        for (const [,field] of line.matchAll(/\bself\.(\w+)\s*\(/g)) {
          const key = owner === root ? field : owner+'.'+field;
          callOwners.set(key, callOwners.has(key) ? null : owner);
        }
      }
    }
    detail = '';
    positions.clear();
    view.manualZoom = false;
    // The clone's 128 layouts describe only the bundled, unchanged Qwen forward.
    useLayout = !!qwenLayout && reference && next?.mode === 'overview' && next.nodes[8]?.count === 9 &&
      expected.every((kind,i) => next.nodes[i]?.kind === kind);
    const picker = q('.outputs');
    const output = next?.nodes.find(n => n.outputs);
    picker.hidden = !output;
    picker.replaceChildren();
    if (output) {
      for (const key of Object.keys(output.outputs)) picker.add(new Option(key,key));
      picker.value = output.name;
      picker.onchange = () => {
        output.name = picker.value;
        output.inputs = output.outputs[picker.value];
        view.selected = null;
        view.open.clear();
        render();
        fit();
      };
    }
    undo.length = redo.length = BLOCKS.length = 0;
    view.selected = null;
    view.open.clear();
    const lines = source.split('\n');
    const map = {};
    next?.nodes.forEach((node,i) => {
      const name = node.name.split('.').pop();
      const owner = next.nodes[node.parent]?.kind;
      const start = owner ? lines.findIndex(line => line.startsWith('class '+owner+'(')) : -1;
      const matches = [], fallback = [];
      for (let j=Math.max(start,0); j<lines.length; j++) {
        const line = lines[j];
        if (start>=0 && j>start && /^(class |def )/.test(line)) break;
        const field = name && line.indexOf('self.'+name);
        if (name && field >= 0 && !/\w/.test(line.charAt(field+5+name.length))) matches.push(j);
        else if (line.includes('nn.'+node.kind+'(') || line.includes('class '+node.kind+'(')
          || (node.curve && line.toLowerCase().includes('.'+node.kind.toLowerCase()+'('))) fallback.push(j);
      }
      if (matches.length || fallback.length) map['n'+i] = matches.length ? matches : fallback;
    });
    liveMap = map;
    render();
    notify();
  };
  const backend = () => (view.backend ? CODE.backends[view.backend] : null);

  function el(tag, attrs, html) {
    const node = document.createElement(tag);
    if (attrs) for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (html != null) node.innerHTML = html;
    return node;
  }

  // ---------- shell ----------

  function build() {
    root.textContent = '';
    const shell = el('div', { class: 'shell bh', 'data-density': 'comfort' });
    if (view.heads) shell.classList.add('bh-heads-on');
    const alone = el('div', { class: 'diagram-alone' });
    const bh = el('div', { class: 'bh byhand' });
    const main = el('main');
    const split = el('div', { class: stacked ? 'split column' : 'split row' });

    const panes = [];
    if (view.backend) {
      panes.push(diagramPane());
      panes.push(codePane(view.backend));
    } else {
      panes.push(diagramPane());
    }

    panes.forEach((pane, i) => {
      const part = el('div', { class: 'part' });
      const share = view.sizes[i] || 1 / panes.length;
      part.style.flex = share + ' 1 0px';
      part.appendChild(pane);
      split.appendChild(part);
      if (i < panes.length - 1) split.appendChild(divider());
    });

    if (panes.length === 2) {
      const toggle = el('button', {class:'fold-code', type:'button', 'aria-expanded':'true', 'aria-label':'Toggle model code'}, '›');
      toggle.title = 'Collapse code';
      toggle.onclick = () => {
        const folded = split.classList.toggle('code-folded');
        toggle.setAttribute('aria-expanded', String(!folded));
        toggle.textContent = folded ? '‹' : '›';
        toggle.title = folded ? 'Expand code' : 'Collapse code';
        window.dispatchEvent(new Event('resize'));
      };
      split.append(toggle);
    }
    main.appendChild(split);
    bh.appendChild(main);
    alone.appendChild(bh);
    shell.appendChild(alone);
    root.appendChild(shell);
    document.body.classList.toggle('presenting', view.present);
  }

  function divider() {
    const d = el('div', { class: 'divider', role: 'separator', tabindex: '0', 'aria-orientation': 'vertical', 'aria-valuenow': '50' });
    d.addEventListener('pointerdown', startDivider);
    d.addEventListener('keydown', e => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      e.preventDefault();
      const parts = qa('.split > .part');
      if (parts.length < 2) return;
      const delta = e.key === 'ArrowLeft' ? -0.02 : 0.02;
      splitTo(Math.max(0.15, Math.min(0.85, (parseFloat(parts[0].style.flex) || 0.5) + delta)), true);
    });
    return d;
  }

  function splitTo(ratio, commit) {
    q('.split').dataset.resized = 'true';
    const parts = qa('.split > .part');
    parts.forEach((p, i) => { p.style.flex = (i === 0 ? ratio : 1 - ratio) + ' 1 0px'; });
    layout();
    if (commit) {
      const url = new URL(location.href);
      url.searchParams.set('sizes', [ratio, 1 - ratio].map(n => n.toFixed(2)).join(','));
      history.replaceState(null, '', url);
    }
  }

  function startDivider(e) {
    e.preventDefault();
    const rect = q('.split').getBoundingClientRect();
    const ratioAt = x => Math.max(0.15, Math.min(0.85, (x - rect.left) / rect.width));
    const move = ev => splitTo(ratioAt(ev.clientX), false);
    const up = ev => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      splitTo(ratioAt(ev.clientX), true);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
  }

  // ---------- panes ----------

  function togglePresentation() {
    view.present = !view.present;
    document.body.classList.toggle('presenting', view.present);
    const button = q('.present-toggle');
    button.textContent = view.present ? 'Exit presentation' : 'Present';
    button.setAttribute('aria-pressed', String(view.present));
    qa('.export-action').forEach(button => button.hidden = !view.present);
    fit();
  }

  let exportTimer;
  function exportStatus(message) {
    const status = q('.export-status');
    if (!status) return;
    status.textContent = message;
    clearTimeout(exportTimer);
    exportTimer = setTimeout(() => status.textContent = '', 2500);
  }

  async function runExport(format, button) {
    const section = q('section[aria-label="Diagram"]');
    const current = state();
    const output = q('.outputs')?.value || graph?.nodes.find(node => node.outputs)?.name || MODEL.label;
    const filename = output.replace(/[^a-z0-9_-]+/gi, '-').replace(/^-+|-+$/g, '') || 'pytorch';
    button.disabled = true;
    exportStatus('Preparing ' + format.toUpperCase() + '…');
    try {
      await window.exportDiagram(section._svg, {
        format, filename: filename + '-architecture', width: current.w, height: current.h,
        viewBox: current.vb, background: getComputedStyle(document.body).backgroundColor,
      });
      exportStatus(format.toUpperCase() + ' downloaded');
    } catch (error) {
      console.error(error);
      exportStatus('Export failed');
    } finally {
      button.disabled = false;
    }
  }

  function diagramPane() {
    const section = el('section', { class: 'slot', 'aria-label': 'Diagram', 'data-pane': '0' });
    section.append(el('div', { class: 'pane-head' }, '<span class="which fixed">Diagram' + CODE.heads.diagram + '</span>'));

    const diagram = el('div', { class: 'bh-diagram' });
    const bar = el('div', { class: 'bar' });
    const zoom = el('span', { class: 'zoom', role: 'group', 'aria-label': 'Zoom' });
    const out = el('button', { type: 'button', 'aria-label': 'Zoom out', title: 'Zoom out (−)' }, '−');
    const pct = el('button', { type: 'button', class: 'pct', title: 'Fit to the panel (0)' }, '100%');
    const inn = el('button', { type: 'button', 'aria-label': 'Zoom in', title: 'Zoom in (+)' }, '+');
    out.addEventListener('click', () => zoomStep(-1));
    inn.addEventListener('click', () => zoomStep(1));
    pct.addEventListener('click', fit);
    zoom.append(out, pct, inn);

    const present = el('button', {
      class: 'present-toggle', type: 'button', 'aria-pressed': String(view.present),
      title: 'Presentation mode (P)',
    }, view.present ? 'Exit presentation' : 'Present');
    present.onclick = togglePresentation;
    const exportSvg = el('button', {class: 'export-action', type: 'button'}, 'Export SVG');
    const exportPng = el('button', {class: 'export-action', type: 'button'}, 'Export PNG');
    exportSvg.hidden = exportPng.hidden = !embedded && !view.present;
    exportSvg.onclick = () => runExport('svg', exportSvg);
    exportPng.onclick = () => runExport('png', exportPng);
    const exportStatusLabel = el('span', {class: 'export-status', role: 'status', 'aria-live': 'polite'});

    const more = el('span', { class: 'more' });
    const dots = el('button', { type: 'button', class: 'dots', 'aria-haspopup': 'menu', 'aria-expanded': 'false', 'aria-label': 'More options', title: 'More options' }, '⋮');
    const menu = el('div', { class: 'menu', role: 'menu', 'aria-label': 'Diagram options', hidden: '' });
    const paperItem = menuItem('Paper direction (bottom up)', 'Draw the input at the bottom and the output at the top, as the papers do', view.paper, () => {
      view.paper = !view.paper;
      paint(paperItem, view.paper);
      applyPaper();
      updateHint();
    });
    const headsItem = menuItem('Heads', null, view.heads, () => {
      view.heads = !view.heads;
      q('.shell').classList.toggle('bh-heads-on', view.heads);
      paint(headsItem, view.heads);
    });
    menu.append(paperItem, headsItem);
    dots.addEventListener('click', e => {
      e.stopPropagation();
      const open = menu.hasAttribute('hidden');
      menu.toggleAttribute('hidden', !open);
      dots.setAttribute('aria-expanded', String(open));
    });
    document.addEventListener('click', () => {
      menu.setAttribute('hidden', '');
      dots.setAttribute('aria-expanded', 'false');
    });
    more.append(dots, menu);
    if (embedded) menu.append(exportSvg, exportPng);
    else bar.append(present, exportSvg, exportPng);
    bar.append(exportStatusLabel, zoom, more);

    const canvas = el('div', { class: 'canvas', tabindex: '-1' });
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'bl-drawing scheme-classic');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', MODEL.label);
    canvas.appendChild(svg);
    const hint = el('span', { class: 'open-hint', 'aria-hidden': 'true', hidden: '' });
    const outputs = el('select', {class:'outputs',hidden:'','aria-label':'Model output'});
    const readout = el('div', {class:'link-readout', role:'status'});
    diagram.append(bar, canvas, hint, readout);
    section.append(diagram);

    const tools = el('div',{class:'scope-tools',hidden:''});
    const chooser = el('select',{class:'scope-picker','aria-label':'Inspect module'});
    chooser.add(new Option('Overview',''));
    for (const kind of Object.keys(scopes)) chooser.add(new Option(names[kind] || kind,kind));
    chooser.onchange = () => switchScope(chooser.value);
    const all = el('button',{class:'expand-all',type:'button'});
    all.onclick = toggleAll;
    tools.append(chooser,outputs,all);
    diagram.append(tools);
    section._canvas = canvas;
    section._svg = svg;
    section._hint = hint;
    section._pct = pct;
    bindCanvas(section);
    return section;
  }

  function menuItem(label, title, checked, onClick) {
    const b = el('button', { type: 'button', role: 'menuitemcheckbox', 'aria-checked': String(checked) });
    if (title) { b.title = title; b.setAttribute('tabindex', '-1'); }
    b.innerHTML = '<span class="tick" aria-hidden="true">' + (checked ? '✓' : '') + '</span>' + label;
    b.addEventListener('click', e => { e.stopPropagation(); onClick(); });
    return b;
  }

  function paint(button, checked) {
    button.setAttribute('aria-checked', String(checked));
    button.querySelector('.tick').textContent = checked ? '✓' : '';
  }

  function codePane(key) {
    const b = CODE.backends[key];
    const section = el('section', { class: 'slot', 'aria-label': b.title, 'data-pane': '1' });
    section.append(el('div', { class: 'pane-head' }, '<strong>PyTorch</strong><span>Qwen4-35B-A3B</span>'));
    section.append(el('div', { class: 'bh-code-host' }, b.html));
    return section;
  }

  // ---------- diagram render ----------

  // Insert the traced children into the original ByHand coordinate system.
  // Compute every offset against the pristine SVG so toggles never accumulate drift.
  function expandInline(svg, st, lines) {
    const groups = [...svg.querySelectorAll('.group > .frame')];
    const placed = [...svg.querySelectorAll(':scope > g[data-id]')].flatMap(el => {
      const match = /translate\(([-.\d]+)px,\s*([-.\d]+)px\)/.exec(el.style.transform);
      return match ? [{el,x:+match[1],y:+match[2]}] : [];
    });
    const inserts = [];
    for (const {el,x,y} of placed) {
      const slot = el.dataset.id, kind = inner[slot];
      if (!kind) continue;
      const title = names[kind] || (slot==='layers-2' ? 'DeltaLayer × 3' : kind);
      el.dataset.scope = kind;
      const label = el.querySelector('.label');
      if (label && names[kind]) label.textContent = title+' +';
      if (!view.open.has(slot)) continue;
      const h = +el.querySelector('.face').getAttribute('height');
      const box = window.liveDiagram({nodes:[{slot,kind,title,name:kind,inputs:[]}], curves:{}},
        view.open, {root:true, scopes, names, lines, calls:callOwners, blocks:BLOCKS});
      inserts.push({el,x,y,top:y-h/2,delta:box.h-h,box});
    }
    if (!inserts.length) return;
    expanded = true;
    const shift = y => inserts.reduce((n,item) => n+(item.y<y ? item.delta : 0),y);
    const [left] = st.vb.split(' ').map(Number);
    let min = left, max = left+st.w;
    for (const frame of groups) {
      const style = frame.style, top = parseFloat(style.y), bottom = top+parseFloat(style.height);
      const center = parseFloat(style.x)+parseFloat(style.width)/2;
      style.y = shift(top)+'px';
      style.height = shift(bottom)-shift(top)+'px';
      const inside = inserts.filter(item => item.y>top && item.y<bottom);
      if (!inside.length) continue;
      const width = Math.max(...inside.map(item => item.box.w))+20;
      style.x = center-width/2+'px';
      style.width = width+'px';
      min = Math.min(min,center-width/2-36);
      max = Math.max(max,center+width/2+36);
      const title = placed.find(p => p.el.dataset.id===frame.parentNode.dataset.id);
      if (title) {
        const bar = title.el.querySelector('.bar');
        bar.removeAttribute('clip-path');
        bar.style.x = -width/2+'px';
        bar.style.width = width+'px';
        title.el.querySelector('.rim').setAttribute('d','M'+(-width/2)+' 16h'+width);
      }
    }
    for (const {el,x,y} of placed) el.style.transform = 'translate('+x+'px,'+shift(y)+'px)';
    for (const path of svg.querySelectorAll('.edge path')) {
      // ByHand routes use absolute M/L/Q pairs. Keep the token bypass outside DeltaLayer.
      const d = path.getAttribute('d');
      if (inserts.some(i => i.y<265) && d.startsWith('M169,30') && !d.endsWith('219.9,56')) {
        const end = d.match(/([\d.]+),([\d.]+)$/);
        if (end && +end[2]>264) {
          const x = +end[1], y = shift(+end[2]), lane = min+10;
          path.setAttribute('d',`M169,30 V37 Q169,43 163,43 H${lane+6} Q${lane},43 ${lane},49 V${y-18} Q${lane},${y-12} ${lane+6},${y-12} H${x-6} Q${x},${y-12} ${x},${y-6} V${y}`);
          continue;
        }
      }
      path.setAttribute('d',d.replace(/,(-?[\d.]+)/g,(_,y)=>','+shift(+y)));
    }
    for (const dot of svg.querySelectorAll('.edge circle')) dot.setAttribute('cy',shift(+dot.getAttribute('cy')));
    for (const item of inserts) {
      item.el.outerHTML = `<g class="inline-detail" transform="translate(${item.x} ${shift(item.top)})">${item.box.svg}</g>`;
    }
    const w=max-min,h=shift(st.h);
    drawing={w,h,vb:`${min} 0 ${w} ${h}`};
    svg.setAttribute('viewBox',drawing.vb);
    svg.setAttribute('width',w);
    svg.setAttribute('height',h);
  }

  // Compare ports and paths in the same coordinate system. Group transforms,
  // zoom and the width of side labels must not shift the insertion target.
  function placeInsertions(svg) {
    const root = svg.getCTM().inverse();
    const wires = [...svg.querySelectorAll('g.edge.data path, g.edge.skip path')].map(path => {
      const matrix = root.multiply(path.getCTM());
      const length = path.getTotalLength();
      const at = distance => path.getPointAtLength(distance).matrixTransform(matrix);
      return {at, length, start:at(0), end:at(length), skip:path.parentNode.classList.contains('skip')};
    });
    function bounds(node) {
      const face = node?.querySelector('.hit, .face, .frame');
      if (!face) return null;
      const box = face.getBBox(), matrix = root.multiply(face.getCTM());
      const point = y => new DOMPoint(box.x + box.width/2,y).matrixTransform(matrix);
      return {top:point(box.y),bottom:point(box.y+box.height)};
    }
    function add(node, wire, distance, edge, owner) {
      const name = node.dataset.module;
      const anchor = wire.at(distance).matrixTransform(svg.getCTM()).matrixTransform(node.getCTM().inverse());
      const plus = document.createElementNS(svg.namespaceURI, 'g');
      plus.setAttribute('class','insert-layer');
      plus.setAttribute('role','button');
      plus.setAttribute('tabindex','0');
      plus.setAttribute('aria-label', edge ? 'Insert on '+edge.replace(':',' → ') : 'Insert after '+name);
      plus.dataset.insertAfter = name;
      if (edge) plus.dataset.edge = edge;
      if (owner) node.dataset.owner = plus.dataset.owner = owner;
      plus.setAttribute('transform', 'translate('+anchor.x+' '+anchor.y+')');
      plus.innerHTML = '<rect x="-16" y="-13" width="32" height="26" fill="transparent"/><circle r="9"/><path d="M-4 0H4M0 -4V4"/>';
      node.append(plus);
    }
    // Locate the wire crossing the gap between the two outer bounds. An
    // expanded group's internal path can start several pixels inside its frame.
    const cards = slots.map(id => svg.querySelector('g:is(.node,.group)[data-id="'+id+'"]'));
    const boxes = cards.map(bounds);
    for (const [i, source] of cards.entries()) {
      if (!boxes[i]) continue;
      for (const [j, target] of cards.entries()) {
        if (!boxes[j] || !graph.nodes[j].inputs.includes(i)) continue;
        const edge = source.dataset.module+':'+target.dataset.module;
        const from = boxes[i].bottom, to = boxes[j].top;
        const skip = edge === 'DeltaLayer:add';
        const candidates = wires.filter(w => w.skip === skip && w.start.y >= from.y-12 &&
          w.start.y <= from.y+10 && w.end.y >= to.y-4 && w.end.y <= to.y+48);
        const wire = candidates.sort((a,b) => Math.abs(a.end.y-to.y)-Math.abs(b.end.y-to.y))[0];
        if (!wire) continue;
        let lo=0, hi=wire.length;
        const y = j === i+1 ? (from.y+to.y)/2 : from.y+16;
        for (let k=0;k<16;k++) {
          const mid=(lo+hi)/2;
          if (wire.at(mid).y < y) lo=mid; else hi=mid;
        }
        const distance = skip ? Math.min(42,wire.length/2) : edge === 'ids:Engram' ? 34 : (lo+hi)/2;
        add(source,wire,distance,edge,callOwners.get(source.dataset.module));
      }
    }
    for (const node of svg.querySelectorAll('g.node[data-module^="Mixer."]')) {
      const owner = callOwners.get(node.dataset.module);
      const bottom = bounds(node)?.bottom;
      if (!bottom || !owner) continue;
      const wire = wires.find(w => Math.hypot(w.start.x-bottom.x,w.start.y-bottom.y)<3);
      if (wire) add(node,wire,Math.min(13,wire.length/2),null,owner);
    }
  }

  function highlightConnections() {
    const svg = q('svg.bl-drawing');
    if (!svg) return;
    const id = view.selected;
    svg.classList.toggle('has-selection', Boolean(id));
    // Keep the internals of an expanded selection readable.
    for (const group of svg.querySelectorAll('g.group[data-id]'))
      group.parentElement.classList.toggle('inspecting', group.dataset.id === id);
    for (const wire of svg.querySelectorAll('.live-edges .wire')) {
      const connected = Boolean(id && (wire.dataset.from === id || wire.dataset.to === id));
      wire.classList.toggle('connected', connected);
      wire.nextElementSibling?.classList.toggle('connected', connected);
    }
    for (const reference of svg.querySelectorAll('.reference')) {
      const connected = Boolean(id && (reference.dataset.from === id || reference.dataset.to === id));
      reference.classList.toggle('connected', connected);
    }
  }

  function render() {
    const preserve = drawing && view.selected && view.manualZoom;
    const template = useLayout && !detail && graph.nodes[11].name === 'logits';
    q('.scope-picker').value = detail;
    q('.outputs').hidden = useLayout || !graph?.nodes.some(n => n.outputs && Object.keys(n.outputs).length > 1);
    BLOCKS.length = 0;
    expanded = false;
    const lines = {...layoutMap};
    if (detail) {
      expanded = true;
      drawing = window.liveDiagram(scopes[detail],view.open,{scopes, names, lines, calls:callOwners, blocks:BLOCKS},'focus-'+detail+'-',view.layout);
    } else if (template) {
      BLOCKS.push(...Object.keys(inner));
      BLOCKS.push(...qwenLayout.blocks);
      const key = qwenLayout.blocks.map(id => view.open.has(id) ? '1' : '0').join('');
      drawing = qwenLayout.states[key];
    } else {
      graph?.nodes.forEach(node => {
        if (node.parent != null) BLOCKS.push('n'+node.parent);
      });
      drawing = graph ? window.liveDiagram(graph, view.open, null, '', view.layout) : null;
    }
    if (backend()) backend().map = template || detail ? lines : liveMap || {};
    const section = q('section[aria-label="Diagram"]');
    if (!section) return;
    const st = state();
    const svg = section._svg;
    svg.setAttribute('viewBox', st.vb);
    svg.setAttribute('width', st.w);
    svg.setAttribute('height', st.h);
    svg.innerHTML = st.svg;
    if (template) expandInline(svg, st, lines);
    if (template) slots.forEach((id,i) => {
      for (const element of svg.querySelectorAll('[data-id="'+id+'"]')) {
        element.dataset.kind = graph.nodes[i].kind;
        element.dataset.module = graph.nodes[i].name;
      }
    });
    if (template) {
      for (const [slot, name] of [['linear-47','Mixer.share_linear1'], ['linear-48','Mixer.share_linear2']]) {
        const node = graph.nodes.find(n => n.name === name);
        const element = svg.querySelector('[data-id="'+slot+'"]');
        if (!element || !node?.widths) continue;
        element.dataset.module = name;
        element.dataset.kind = node.kind;
        element.querySelector('.bare-side').textContent = node.kind+' '+node.widths.join(' → ');
      }
    }
    if (template) placeInsertions(svg);
    const split = q('.split');
    if (!split.dataset.resized && split.classList.contains('row') && svg.querySelector('.reference')) {
      const parts = qa('.split > .part');
      if (parts.length === 2 && view.sizes.every(size => size === .5)) {
        const share = Math.min(.72, Math.max(.5, 1 - 400 / innerWidth));
        parts[0].style.flexGrow = share;
        parts[1].style.flexGrow = 1 - share;
      }
    }
    const refs = [...svg.querySelectorAll('.reference')];
    const readout = section.querySelector('.link-readout');
    readout.textContent = '';
    for (const strip of svg.querySelectorAll('.op-strip')) {
      strip.onmouseenter = () => { readout.textContent = strip.querySelector('title').textContent; };
      strip.onmouseleave = () => { readout.textContent = ''; };
    }
    for (const ref of refs) {
      const trace = on => {
        readout.textContent = on ? ref.querySelector('text').textContent + '   ' +
          ref.getAttribute('aria-label') : '';
        svg.querySelector(`.trace-route[data-code="${ref.querySelector('text').textContent}"]`)?.classList.toggle('traced', on);
        for (const other of refs) {
          if (other.dataset.from === ref.dataset.from && other.dataset.to === ref.dataset.to &&
              other.dataset.input === ref.dataset.input) other.classList.toggle('traced', on);
        }
        for (const node of svg.querySelectorAll('g[data-id]')) {
          if ([ref.dataset.from,ref.dataset.to].includes(node.dataset.id)) node.classList.toggle('endpoint', on);
        }
      };
      ref.onmouseenter = ref.onfocus = () => {
        for (const active of svg.querySelectorAll('.traced, .endpoint'))
          active.classList.remove('traced', 'endpoint');
        trace(true);
      };
      ref.onmouseleave = ref.onblur = () => {
        if (ref.classList.contains('traced')) trace(false);
      };
    }
    const all = q('.expand-all');
    qa('.export-action').forEach(button => button.disabled = !graph);
    all.hidden = !BLOCKS.length;
    q('.scope-tools').hidden = !useLayout && !BLOCKS.length && q('.outputs').hidden;
    q('.scope-picker').hidden = !useLayout;
    if (!useLayout && view.open.size) expanded = true;
    const closed = BLOCKS.some(id => !view.open.has(id));
    all.title = closed ? 'Expand all' : 'Collapse all';
    all.setAttribute('aria-label',all.title);
    all.textContent = closed ? '⊞' : '⊟';
    if (!preserve) { view.scale = null; section._canvas.scrollTo(0,0); }
    applyPaper();
    layout();
    if (expanded && !preserve) section._canvas.scrollLeft = (section._canvas.scrollWidth-section._canvas.clientWidth)/2;
    if (view.selected) {
      qa('.lit').forEach(n => n.classList.remove('lit'));
      qa('[data-id="' + view.selected + '"]').forEach(n => {
        if (n.matches('g.node, g.group, g.group-title')) n.classList.add('lit');
      });
    }
    highlightConnections();
    updateHint();
    syncCode();
    if (detail && !view.selected) {
      const first = scopes[detail].nodes.find(node=>node.line);
      const row = first && q('.bh-code [data-i="'+(first.line-1)+'"]');
      if (row) q('.model-source')?.scrollTo(0,Math.max(0,row.offsetTop-70));
    }
  }

  function applyPaper() {
    const svg = q('svg.bl-drawing');
    if (!svg || !view.paper) return;
    const st = state();
    const NS = 'http://www.w3.org/2000/svg';
    const wrap = document.createElementNS(NS, 'g');
    wrap.setAttribute('transform', 'translate(0,' + st.h + ') scale(1,-1)');
    while (svg.firstChild) wrap.appendChild(svg.firstChild);
    svg.appendChild(wrap);

    // Mirror the drawing, then flip every positioned piece back so its own
    // contents keep their order and orientation. Bare glyphs mirror whole.
    const handled = new Set();
    for (const node of wrap.querySelectorAll('[style*="transform: translate"]')) {
      const m = /translate\(([-\d.]+)px,\s*([-\d.]+)px\)/.exec(node.style.transform || '');
      if (!m) continue;
      if (/\bbare-/.test(node.getAttribute('class') || '')) {
        node.querySelectorAll('text[y]').forEach(t => {
          t.setAttribute('transform', 'scale(1,-1)');
          handled.add(t);
        });
        continue;
      }
      node.style.transform = '';
      node.style.transformOrigin = '';
      node.setAttribute('transform', 'translate(' + m[1] + ',' + m[2] + ') scale(1,-1)');
      node.dataset.flipped = '1';
      node.querySelectorAll('text').forEach(t => handled.add(t));
    }
    for (const text of wrap.querySelectorAll('text[y]')) {
      if (handled.has(text) || text.hasAttribute('transform') || text.closest('[data-flipped]')) continue;
      const y = parseFloat(text.getAttribute('y')) || 0;
      if (y) text.setAttribute('transform', 'translate(0,' + y + ') scale(1,-1)');
    }
  }

  function layout(fitAll = false) {
    const section = q('section[aria-label="Diagram"]');
    if (!section) return;
    const st = state();
    const canvas = section._canvas;
    const svg = section._svg;
    const availW = canvas.clientWidth - PAD * 2;
    // The bottom toolbar only covers the diagram in narrow layouts.
    const layered = !!svg.querySelector('.reference');
    const top = layered ? 58 : TOP;
    const bottom = layered || canvas.clientWidth < 500 ? BOTTOM : PAD;
    const availH = canvas.clientHeight - top - bottom;
    if (view.scale == null) {
      const wide = st.w > st.h * 1.4;
      const minimum = expanded && !fitAll ? (wide ? .50 : .80) : .005;
      view.scale = Math.max(minimum, Math.min(2, availW / st.w, availH / st.h));
    }
    const width = st.w * view.scale;
    // Keep the entire SVG in the scrollable area, including after a zoom.
    const inset = Math.max(PAD, (canvas.clientWidth - width) / 2);
    svg.style.width = width + 'px';
    const offset = layered ? Math.max(0, (availH-st.h*view.scale)/2) : 0;
    canvas.style.padding = (top+offset)+'px '+inset+'px '+bottom+'px';
    section._pct.textContent = Math.round(view.scale * 100) + '%';
  }

  function fit() {
    view.manualZoom = false;
    q('.canvas').scrollTo(0,0);
    view.scale = null;
    layout(true);
    updateHint();
  }

  function zoomStep(dir, event) {
    const canvas = q('.canvas');
    const box = canvas.getBoundingClientRect();
    const svg = canvas.querySelector('svg');
    const before = svg.getBoundingClientRect();
    const cx = event ? event.clientX : box.left + box.width/2;
    const cy = event ? event.clientY : box.top + box.height/2;
    const cur = (view.scale || 1) * 100;
    const next = event ? Math.min(300, Math.max(Math.min(cur, 10), cur * Math.exp(dir))) : dir > 0 ? LADDER.find(v => v > cur + 0.5) : [...LADDER].reverse().find(v => v < cur - 0.5);
    if (!next) return;
    const ratio = next / cur;
    view.manualZoom = true;
    view.scale = next / 100;
    layout();
    const after = svg.getBoundingClientRect();
    canvas.scrollBy(after.left + (cx-before.left)*ratio - cx,
                    after.top + (cy-before.top)*ratio - cy);
    updateHint();
  }

  // ---------- interactions ----------

  function bindCanvas(section) {
    const canvas = section._canvas;
    canvas.addEventListener('scroll', updateHint);
    canvas.addEventListener('pointerdown', e => {
      if (e.button > 1 || e.target.closest('[data-insert-after]')) return;
      if (e.button === 1) e.preventDefault();
      const startX = e.clientX;
      const startY = e.clientY;
      const baseX = canvas.scrollLeft;
      const baseY = canvas.scrollTop;
      let moved = false;
      const move = ev => {
        const dx = ev.clientX - startX;
        const dy = ev.clientY - startY;
        if (!moved && Math.abs(dx) + Math.abs(dy) > 3) {
          moved = true;
          canvas.classList.add('panning');
        }
        if (!moved) return;
        canvas.scrollTo(baseX - dx, baseY - dy);
      };
      const up = () => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        canvas.classList.remove('panning');
        if (!moved && !panOnly) {
          const node = e.target.closest('g.node[data-id], g.group-title[data-id], g.group[data-id]');
          select(node ? node.dataset.id : null);
        }
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
    });

    let panUntil = 0;
    canvas.addEventListener('wheel', e => {
      const pinch = e.ctrlKey || e.metaKey;
      const now = performance.now();
      if (!pinch && (e.deltaX || (!e.deltaMode && (Math.abs(e.deltaY)<48 || now < panUntil)))) {
        panUntil = now + 220;
        e.preventDefault();
        canvas.scrollBy(e.deltaX, e.deltaY);
        return;
      }
      if (!pinch && (canvas.scrollHeight > canvas.clientHeight || e.shiftKey)) return;
      e.preventDefault();
      zoomStep(-Math.max(-120,Math.min(120,e.deltaY*(e.deltaMode?16:1))) * (pinch ? .008:.0012), e);
    }, { passive: false });

    canvas.addEventListener('dblclick', e => {
      if (panOnly) return;
      const node = e.target.closest('g.node[data-id], g.group-title[data-id]');
      if (node && BLOCKS.includes(node.dataset.id)) {
        select(node.dataset.id);
        toggle();
      }
    });
  }

  // Only expose navigation to the embedding Graphimo canvas.
  const undo = [], redo = [];
  let panOnly = false;
  function snapshot() { return {detail, open: [...view.open], selected: view.selected}; }
  function notify() {
    window.dispatchEvent(new CustomEvent('model-navigation'));
  }
  function remember() {
    undo.push(snapshot());
    if (undo.length > 100) undo.shift();
    redo.length = 0;
    notify();
  }
  function navigate(from, to) {
    if (!from.length) return;
    to.push(snapshot());
    const previous = from.pop();
    detail = previous.detail;
    view.open = new Set(previous.open);
    view.selected = previous.selected;
    render();
    notify();
  }
  window.architecture = {
    position() {
      const canvas = q('.canvas');
      return {...snapshot(), scale:view.manualZoom ? view.scale : null,
        output:q('.outputs').value, split:parseFloat(q('.part').style.flex),
        x:canvas.scrollLeft, y:canvas.scrollTop};
    },
    restore(saved) {
      const picker = q('.outputs');
      if (!useLayout && saved.output && picker.value !== saved.output && [...picker.options].some(o => o.value === saved.output)) {
        picker.value = saved.output;
        picker.onchange();
      }
      if (saved.split >= .15 && saved.split <= .85) splitTo(saved.split, false);
      if (useLayout && Object.hasOwn(scopes,saved.detail)) detail = saved.detail;
      view.open = new Set(saved.open.filter(id => BLOCKS.includes(id) || (useLayout && /^[a-z0-9_-]+$/i.test(id))));
      view.selected = /^[a-z0-9_-]+$/i.test(saved.selected || '') ? saved.selected : null;
      render();
      if (saved.scale > 0 && saved.scale <= 2) {
        view.scale = saved.scale;
        view.manualZoom = true;
        layout();
      }
      q('.canvas').scrollTo(saved.x,saved.y);
      updateHint();
    },
    fit, previous: () => navigate(undo, redo), next: () => navigate(redo, undo),
    get canUndo() { return undo.length > 0; },
    get selectedOwner() {
      const current = view.selected && q('.node.lit[data-module], .group-title.lit[data-module]');
      return current?.dataset.owner || null;
    },
    get selectedModule() {
      const current = view.selected && q('.node.lit[data-module], .group-title.lit[data-module]');
      return current?.dataset.module;
    },
    get canRedo() { return redo.length > 0; },
    pan(value) { panOnly = value; q('section[aria-label="Diagram"]')._canvas.style.cursor = value ? 'grab' : ''; },
    reset() { remember(); detail = ''; positions.clear(); view.open.clear(); view.selected = null; render(); },
  };

  function select(id) {
    if (id !== view.selected) remember();
    view.selected = id;
    qa('.lit').forEach(n => n.classList.remove('lit'));
    if (id) {
      qa('[data-id="' + id + '"]').forEach(n => {
        if (n.matches('g.node, g.group, g.group-title')) n.classList.add('lit');
      });
    }
    highlightConnections();
    updateHint();
    syncCode();
  }

  function updateHint() {
    const section = q('section[aria-label="Diagram"]');
    if (!section) return;
    const hint = section._hint;
    const id = view.selected;
    if (!id || !BLOCKS.includes(id)) {
      hint.setAttribute('hidden', '');
      return;
    }
    const target = q('g.group-title[data-id="' + id + '"], g.node[data-id="' + id + '"]');
    if (!target) {
      hint.setAttribute('hidden', '');
      return;
    }
    const diagram = section.querySelector('.bh-diagram').getBoundingClientRect();
    const rect = target.getBoundingClientRect();
    hint.innerHTML = '<kbd>↵ Enter</kbd> to ' + (view.open.has(id) ? 'close' : 'open');
    if (diagram.right - rect.right < 26) {
      hint.setAttribute('hidden', '');
      return;
    }
    if (diagram.right - rect.right < 104) hint.innerHTML = '<kbd>↵</kbd>';
    hint.removeAttribute('hidden');
    hint.style.left = rect.right - diagram.left + 6 + 'px';
    hint.style.top = rect.top - diagram.top + rect.height / 2 - 9.5 + 'px';
  }

  function toggle() {
    const id = view.selected;
    if (!id || !BLOCKS.includes(id)) return;
    const canvas = q('.canvas');
    const anchor = () => q('g.group-title[data-id="'+id+'"], g.node[data-id="'+id+'"]')?.getBoundingClientRect();
    const before = anchor();
    const wasExpanded = expanded;
    remember();
    if (view.open.has(id)) view.open.delete(id);
    else view.open.add(id);
    render();
    const after = anchor();
    if (before && after && (expanded || wasExpanded)) {
      const bounds = canvas.getBoundingClientRect();
      const y = Math.max(bounds.top+48,Math.min(before.top,bounds.bottom-110));
      canvas.scrollBy(after.left+after.width/2 - (bounds.left+bounds.width/2),after.top-y);
    }
  }

  // ---------- code sync ----------

  function syncCode() {
    const b = backend();
    if (!b) return;
    const code = q('.bh-code .code');
    if (!code) return;
    code.querySelectorAll('div.sel').forEach(d => d.classList.remove('sel'));
    const lines = (b.map && b.map[view.selected]) || [];
    if (!lines.length) return;
    let last = null;
    for (const i of lines) {
      const line = code.querySelector('div[data-i="' + i + '"]');
      if (!line) continue;
      line.classList.add('sel');
      last = line;
    }
    if (last) {
      const first = code.querySelector('div.sel');
      const end = last.offsetTop + last.offsetHeight;
      const target = end - first.offsetTop < code.clientHeight
        ? (first.offsetTop + end - code.clientHeight) / 2
        : first.offsetTop - 2 * first.offsetHeight;
      code.scrollTop = Math.max(0, Math.min(target, code.scrollHeight - code.clientHeight));
    }
  }

  function bindCodeHover() {
    const editor = q('.bh-code');
    let lastLine;
    function clear() { lastLine = null; qa('.node.hot,.group-title.hot,.bh-code .hot').forEach(n => n.classList.remove('hot')); }
    editor.addEventListener('pointermove', event => {
      const area = q('.model-source');
      if (!area) return;
      const style = getComputedStyle(area);
      const line = Math.floor((event.clientY-area.getBoundingClientRect().top + area.scrollTop
        - parseFloat(style.paddingTop))/parseFloat(style.lineHeight));
      if (line === lastLine) return;
      clear();
      lastLine = line;
      for (const [id,lines] of Object.entries(backend().map)) {
        if (!lines.includes(line)) continue;
        q('.bh-code [data-i="'+line+'"]')?.classList.add('hot');
        qa('.node[data-id="'+id+'"],.group-title[data-id="'+id+'"]').forEach(n => n.classList.add('hot'));
      }
    });
    editor.addEventListener('pointerleave', clear);
  }

  // ---------- keyboard ----------

  document.addEventListener('keydown', e => {
    if (e.target.matches('[data-insert-after]') && ['Enter',' '].includes(e.key)) {
      e.preventDefault();
      e.target.dispatchEvent(new MouseEvent('click', {bubbles:true}));
      return;
    }
    if (e.target.matches('input, textarea, [role=separator]') || (e.target.matches('select') && e.key !== 'Escape')) return;
    switch (e.key) {
      case 'Enter':
        if (view.selected && BLOCKS.includes(view.selected)) {
          e.preventDefault();
          toggle();
        }
        break;
      case '+': case '=':
        e.preventDefault();
        zoomStep(1);
        break;
      case '-': case '_':
        e.preventDefault();
        zoomStep(-1);
        break;
      case 'p':
        if (!embedded && !e.ctrlKey && !e.metaKey && !e.altKey) {
          e.preventDefault();
          togglePresentation();
        }
        break;
      case '0':
        e.preventDefault();
        fit();
        break;
      case 'Escape':
        select(null);
        break;
      case 'ArrowLeft': case 'ArrowRight': case 'ArrowUp': case 'ArrowDown':
        if (q('.canvas')) {
          e.preventDefault();
          const x = e.key === 'ArrowLeft' ? -40 : e.key === 'ArrowRight' ? 40 : 0;
          const y = e.key === 'ArrowUp' ? -40 : e.key === 'ArrowDown' ? 40 : 0;
          q('.canvas').scrollBy(x,y);
          updateHint();
        }
        break;
    }
  });

  window.addEventListener('resize', () => {
    layout();
    updateHint();
  });

  build();
  render();
  bindCodeHover();
})();
