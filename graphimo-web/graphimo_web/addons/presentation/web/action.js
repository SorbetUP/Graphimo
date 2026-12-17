// Saved views already capture ordering and membership. Keep only captions here.
export function open({views, button, el, nodes, outputGrid, key, dialog, title, body}) {
    const byId = new Map(nodes.map(node => [node.id, node]));
    const pages = views.filter(view => view.ids.some(id => byId.has(id))).reverse();
    if (!pages.length) pages.push({name:'Canvas', ids:[...byId.keys()]});
    let index = 0;
    const toolbar = el('div', 'panel-actions');
    const previous = button('←', () => show(index - 1));
    const next = button('→', () => show(index + 1));
    previous.setAttribute('aria-label', 'Previous view');
    next.setAttribute('aria-label', 'Next view');
    const caption = el('textarea');
    caption.placeholder = 'Add a caption';
    caption.setAttribute('aria-label', 'View caption');
    caption.style.width = '100%';
    caption.oninput = () => {
        try { localStorage.setItem(key + JSON.stringify(pages[index].name), caption.value); }
        catch { caption.setCustomValidity('Browser storage unavailable'); caption.reportValidity(); }
    };
    toolbar.append(previous, next);
    title.after(toolbar);
    function show(i) {
        if (!pages[i]) return;
        index = i;
        const page = pages[index];
        const navigating = toolbar.contains(document.activeElement);
        previous.disabled = !i;
        next.disabled = i === pages.length - 1;
        if (navigating) (next.disabled ? previous : next).focus();
        title.textContent = (i+1) + ' / ' + pages.length + ' · ' + page.name;
        caption.value = localStorage.getItem(key + JSON.stringify(page.name)) || '';
        body.replaceChildren(caption, outputGrid(page.ids));
        body.scrollTop = 0;
    }
    function navigate(event) {
        if (event.target.closest('input,textarea,select,[contenteditable],.node-result')) return;
        if (event.key === 'ArrowRight') show(index+1);
        if (event.key === 'ArrowLeft') show(index-1);
    }
    dialog.addEventListener('keydown', navigate);
    dialog.addEventListener('close', () => {
        toolbar.remove();
        dialog.removeEventListener('keydown', navigate);
    }, {once:true});
    show(0);
    dialog.showModal();
}
