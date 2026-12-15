(function () {
  'use strict';

  // Read the host's resolved theme, including explicit light/dark overrides.
  if (parent !== window) {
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
  let detail = '', targets = {};
  function enterScope(kind) {
    if (!useLayout || (kind && !Object.hasOwn(scopes,kind))) return;
    remember();
    detail = kind;
    view.selected = null;
    q('.canvas').scrollTo(0,0);
    view.manualZoom = false;
    render();
    notify();
  }
  const slots = ['input','embedding','deltalayer','engram','residual-4','deltalayer-2',
    'deltalayer-3','attentionlayer','layers','mixer','lm-head','output'];
  const expected = ['Input','Token Embedding','DeltaLayer','Engram','+','DeltaLayer',
    'DeltaLayer','AttentionLayer','ModuleList','Mixer','LM Head','Output'];
  const state = () => drawing || {w:300,h:300,vb:'0 0 300 300',svg:''};
  window.setArchitecture = (next, source, reference = false) => {
    graph = next;
    detail = '';
    view.manualZoom = false;
    // The clone's 128 layouts describe only the bundled, unchanged Qwen forward.
    useLayout = reference && next?.mode === 'overview' && next.nodes[8]?.count === 9 &&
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

    main.appendChild(split);
    bh.appendChild(main);
    alone.appendChild(bh);
    shell.appendChild(alone);
    root.appendChild(shell);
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
    bar.append(zoom, more);

    const canvas = el('div', { class: 'canvas', tabindex: '-1' });
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'bl-drawing scheme-classic');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', MODEL.label);
    canvas.appendChild(svg);
    const hint = el('span', { class: 'open-hint', 'aria-hidden': 'true', hidden: '' });
    diagram.append(bar, canvas, hint, el('select', {class:'outputs',hidden:'','aria-label':'Model output'}));
    section.append(diagram);

    const chooser = el('select', {class:'scope-picker',hidden:'','aria-label':'Inspect module'});
    chooser.add(new Option('Overview',''));
    for (const kind of Object.keys(scopes)) chooser.add(new Option(names[kind] || kind,kind));
    chooser.onchange = () => enterScope(chooser.value);
    const back = el('button',{class:'scope-back',hidden:'',title:'Return to architecture'},'←');
    back.onclick = () => enterScope('');
    diagram.append(chooser, back);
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

  function render() {
    const preserve = drawing && view.selected && view.manualZoom;
    const template = useLayout && !detail && graph.nodes[11].name === 'logits';
    const chooser = q('.scope-picker');
    chooser.hidden = !useLayout;
    chooser.value = detail;
    q('.scope-back').hidden = !detail;
    q('.outputs').hidden = !!detail || !graph?.nodes.some(n => n.outputs);
    q('.bh-diagram').classList.toggle('inspecting', !!detail);
    targets = {};
    BLOCKS.length = 0;
    const lines = {};
    if (detail) {
      const current = scopes[detail];
      current.nodes.forEach((node,i) => {
        const id = 'n'+i;
        if (node.line) lines[id] = [node.line-1];
        const kind = node.repeat || node.kind;
        if (Object.hasOwn(scopes,kind)) targets[id] = kind;
      });
      drawing = window.liveDiagram(current, new Set(), targets);
    } else if (template) {
      targets = inner;
      BLOCKS.push(...qwenLayout.blocks);
      const key = qwenLayout.blocks.map(id => view.open.has(id) ? '1' : '0').join('');
      drawing = qwenLayout.states[key];
    } else {
      graph?.nodes.forEach(node => {
        if (node.parent != null) BLOCKS.push('n'+node.parent);
      });
      drawing = graph ? window.liveDiagram(graph, view.open) : null;
    }
    BLOCKS.push(...Object.keys(targets));
    if (backend()) backend().map = detail ? lines : template ? layoutMap : liveMap || {};
    const section = q('section[aria-label="Diagram"]');
    if (!section) return;
    const st = state();
    const svg = section._svg;
    svg.setAttribute('viewBox', st.vb);
    svg.setAttribute('width', st.w);
    svg.setAttribute('height', st.h);
    svg.innerHTML = st.svg;
    if (template) for (const [id,kind] of Object.entries(inner)) {
      const el = svg.querySelector('g.node[data-id="'+id+'"]');
      if (!el) continue;
      el.dataset.scope = kind;
      const label = el.querySelector('.label');
      if (label && names[kind]) label.textContent = names[kind]+'  ›';
    }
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
    if (!preserve) { view.scale = null; section._canvas.scrollTo(0,0); }
    applyPaper();
    layout();
    if (view.selected) {
      qa('.lit').forEach(n => n.classList.remove('lit'));
      qa('[data-id="' + view.selected + '"]').forEach(n => {
        if (n.matches('g.node, g.group, g.group-title')) n.classList.add('lit');
      });
    }
    updateHint();
    syncCode();
    if (detail && !view.selected) {
      const first = scopes[detail].nodes.find(node => node.line);
      const row = first && q('.bh-code [data-i="'+(first.line-1)+'"]');
      const area = q('.model-source');
      if (row && area) area.scrollTo(0,Math.max(0,row.offsetTop-70));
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
    const top = canvas.clientWidth < 300 && useLayout ? 86 : detail ? 54 : TOP;
    const bottom = canvas.clientWidth < 500 ? BOTTOM : PAD;
    const availH = canvas.clientHeight - top - bottom;
    if (view.scale == null) {
      view.scale = Math.max(.05, Math.min(2, availW / st.w, detail && !fitAll ? Math.max(.94, availH / st.h) : availH / st.h));
    }
    const width = st.w * view.scale;
    // Keep the entire SVG in the scrollable area, including after a zoom.
    const inset = Math.max(PAD, (canvas.clientWidth - width) / 2);
    svg.style.width = width + 'px';
    canvas.style.padding = top+'px '+inset+'px '+bottom+'px';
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
    const next = dir > 0 ? LADDER.find(v => v > cur + 0.5) : [...LADDER].reverse().find(v => v < cur - 0.5);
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
      if (e.button !== 0) return;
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

    canvas.addEventListener('wheel', e => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      zoomStep(e.deltaY < 0 ? 1 : -1, e);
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
    if (detail) view.manualZoom = false;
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
      if (saved.output && picker.value !== saved.output && [...picker.options].some(o => o.value === saved.output)) {
        picker.value = saved.output;
        picker.onchange();
      }
      if (saved.split >= .15 && saved.split <= .85) splitTo(saved.split, false);
      if (useLayout && Object.hasOwn(scopes,saved.detail)) detail = saved.detail;
      view.open = new Set(saved.open.filter(id => BLOCKS.includes(id)));
      view.selected = /^[a-z0-9-]+$/i.test(saved.selected || '') ? saved.selected : null;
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
    get canRedo() { return redo.length > 0; },
    pan(value) { panOnly = value; q('section[aria-label="Diagram"]')._canvas.style.cursor = value ? 'grab' : ''; },
    reset() { remember(); detail = ""; view.open.clear(); view.selected = null; render(); },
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
    if (targets[id]) return enterScope(targets[id]);
    remember();
    if (view.open.has(id)) view.open.delete(id);
    else view.open.add(id);
    render();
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
    function clear() { qa('.node.hot,.group-title.hot,.bh-code .hot').forEach(n => n.classList.remove('hot')); }
    editor.addEventListener('pointermove', event => {
      clear();
      const area = q('.model-source');
      if (!area) return;
      const style = getComputedStyle(area);
      const line = Math.floor((event.clientY-area.getBoundingClientRect().top + area.scrollTop
        - parseFloat(style.paddingTop))/parseFloat(style.lineHeight));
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
      case '0':
        e.preventDefault();
        fit();
        break;
      case 'Escape':
        if (detail) enterScope(''); else select(null);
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
