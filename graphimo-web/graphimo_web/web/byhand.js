/* Adapted from byhand-clone/app.js: draw each Graphimo element with the
 * clone's SVG vocabulary instead of replaying its captured model states. */
const NS = 'http://www.w3.org/2000/svg';
function svg(tag, attrs = {}, text = null) {
    const node = document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== null) node.textContent = text;
    return node;
}

export function byhandNode(element, type, label, detail) {
    const family = element.kind === 'embedding' ? 'embedding'
        : element.kind.includes('attention') ? 'attention'
        : type === 'linear' ? 'ff' : type === 'norm' ? 'norm'
        : type === 'io' ? 'output' : 'structure';
    const kind = type === 'io' ? 'kind-io' : type === 'op' ? 'kind-op' : 'kind-box';
    const drawing = svg('svg', {class: 'bl-drawing scheme-classic byhand-node', viewBox: '0 0 180 52', 'aria-hidden': 'true'});
    const group = svg('g', {class: `node ${kind} fam-${family}`, 'data-id': element.id, 'data-block': element.kind});
    group.append(svg('rect', {class: 'face', x: 1, y: 1, width: 178, height: 50, rx: type === 'op' ? 25 : 4}));
    const main = type === 'op' ? ({add: '+', multiply: '⊙', scale: '×'}[element.kind] || label) : label;
    const caption = String(main || '');
    const title = svg('title', {}, caption);
    group.append(title);
    group.append(svg('text', {class: type === 'io' ? 'io' : type === 'op' ? 'symbol' : 'label', x: 90, y: detail ? 21 : 30, 'text-anchor': 'middle'}, caption.length > 23 ? caption.slice(0, 22) + '…' : caption));
    if (detail) group.append(svg('text', {class: 'params', x: 90, y: 39, 'text-anchor': 'middle'}, String(detail)));
    drawing.append(group);
    return drawing;
}

// The clone's keyboard navigation is scoped to the workbench, never the main canvas.
export function bindByhandKeys(work, {zoom, fit, clear, pan}) {
    work.addEventListener('keydown', e => {
        if (e.target.closest('input, textarea, select, button, [contenteditable="true"]')) return;
        switch (e.key) {
        case '+': case '=': e.preventDefault(); zoom(1); break;
        case '-': case '_': e.preventDefault(); zoom(-1); break;
        case '0': e.preventDefault(); fit(); break;
        case 'Escape': e.preventDefault(); e.stopPropagation(); clear(); break;
        case 'ArrowLeft': case 'ArrowRight': case 'ArrowUp': case 'ArrowDown':
            e.preventDefault(); pan(e.key); break;
        }
    });
    work.addEventListener('wheel', e => {
        if (!e.ctrlKey && !e.metaKey) return;
        e.preventDefault(); zoom(e.deltaY < 0 ? 1 : -1);
    }, {passive: false});
}
