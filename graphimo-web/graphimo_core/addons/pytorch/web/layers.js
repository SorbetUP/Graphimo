window.layerPicker = function (editor, prepare, apply, searchComponents, library) {
    const dialog = document.createElement('dialog');
    dialog.className = 'layer-picker';
    dialog.setAttribute('aria-label', 'Add PyTorch layer');
    dialog.innerHTML = `<form>
        <header><strong>Add layer</strong><button type="button" aria-label="Close">×</button></header>
        <input type="search" placeholder="Search torch.nn and saved layers" aria-label="Search layers">
        <div class="layer-list"></div>
        <label>Insert at<select aria-label="Insertion point"></select></label>
        <label>Arguments<input aria-label="Arguments" spellcheck="false"></label>
        <div class="layer-share" hidden><select aria-label="Share destination"></select><button type="button">Share copy</button></div>
        <small role="status"></small>
        <button type="submit">Add layer</button>
    </form>`;
    document.body.append(dialog);
    const get = selector => dialog.querySelector(selector);
    const list = get('.layer-list'), search = get('[type=search]'), target = get('select');
    const args = get('[aria-label=Arguments]'), status = get('small'), submit = get('[type=submit]');
    const favorites = ['Linear','ReLU','GELU','Sigmoid','SiLU','Dropout','LayerNorm','Conv2d','Embedding'];
    let items = [], positions = [], selected, source, generation = 0;
    const share = get('.layer-share'), destination = share.querySelector('select');
    for (const scope of library.scopes) destination.add(new Option(scope, scope));
    const publish = share.querySelector('button');
    publish.onclick = async () => {
        const item = selected, scope = destination.value;
        publish.disabled = true;
        try {
            await library.publish(item, scope);
            if (item === selected) status.textContent = 'Shared a copy in ' + scope;
        } catch (error) {
            if (item === selected) status.textContent = error.message;
        } finally { publish.disabled = false; }
    };
    function select(item) {
        share.hidden = !item.key || !library.scopes.length;
        selected = item;
        for (const row of list.children) row.setAttribute('aria-pressed', String(row.value === String(item.index)));
        args.value = item.args;
        if (item.name === 'Linear' && item.category !== 'Saved') {
            const widths = [...source.matchAll(/(?:torch\.)?nn\.Linear\(\s*\d+\s*,\s*(\d+)/g)];
            const width = positions[target.value]?.width || (target.value === '0' && widths.at(-1)?.[1]);
            if (width) args.value = 'in_features=' + width + ', out_features=' + width;
        }
        status.textContent = item.multi ? 'Multiple inputs required. Insert the constructor in the code and connect its inputs.' :
            item.category === 'Saved' ? 'Saved component' : 'torch.nn.' + item.name;
        submit.disabled = false;
        submit.textContent = item.multi ? 'Insert at cursor' : 'Add ' + item.name;
        target.disabled = item.multi;
    }
    function filter() {
        const query = search.value.toLowerCase().trim().replace(/^torch\.nn\./,'');
        list.replaceChildren();
        const matches = searchComponents(items, query);
        for (const item of matches) {
            const row = document.createElement('button');
            row.type = 'button';
            row.value = item.index;
            const label = document.createElement('span'), family = document.createElement('small');
            label.textContent = item.name + (item.category === 'Saved' ? '(' + item.args + ')' : '');
            family.textContent = item.category;
            row.append(label, family);
            row.onclick = () => select(item);
            list.append(row);
        }
        list.scrollTop = 0;
        if (matches.length) select(matches[0]);
        else { share.hidden = true; submit.disabled = true; status.textContent = 'No matching layer'; }
    }
    search.oninput = filter;
    target.onchange = () => select(selected);
    get('header button').onclick = () => dialog.close();
    dialog.onclose = () => { generation++; editor.focus(); };
    dialog.onkeydown = event => event.stopPropagation();
    get('form').onsubmit = async event => {
        event.preventDefault();
        if (submit.disabled) return;
        submit.disabled = true;
        const id = generation;
        try {
            const result = await prepare({source, layer:selected.index, component:selected.component, target:Number(target.value),
                args:args.value, cursor:editor.selectionStart});
            if (id !== generation) return;
            if (source !== editor.value) throw Error('Source changed. Reopen Add layer.');
            dialog.close();
            apply(result.source);
        } catch (e) { status.textContent = e.message; submit.disabled = false; }
    };
    const open = async (module = window.architecture.selectedModule, owner = null, edge = null) => {
        if (dialog.open) { dialog.close(); return; }
        source = editor.value;
        const id = ++generation;
        share.hidden = true;
        submit.disabled = search.disabled = true;
        list.replaceChildren();
        target.replaceChildren();
        items = [];
        search.value = args.value = '';
        status.textContent = 'Loading torch.nn…';
        dialog.showModal();
        try {
            const data = await prepare({source});
            if (id !== generation) return;
            data.targets.forEach((text,i) => target.add(new Option(text,String(i))));
            positions = data.positions;
            const head = data.targets.findIndex(t => t.endsWith('before LM Head'));
            const parts = module?.split('.') || [];
            const name = parts.pop();
            const wanted = name === 'input' ? 0 : Number(name) + 1;
            const matched = positions.findIndex(p => {
                if (edge) return p.edge === edge;
                if (p.gap != null) return p.gap === wanted && p.prefix === parts.join('.');
                return p.side === 'after' && p.module === name && (!owner || p.owner === owner);
            });
            if ((owner || edge) && matched < 0) throw Error('This insertion point changed. Reopen the diagram.');
            if (matched >= 0 || head >= 0) target.value = String(matched >= 0 ? matched : head);
            const rank = item => item.category === 'Saved' ? -1 : favorites.includes(item.name) ? favorites.indexOf(item.name) : 99;
            items = data.layers.map((item,index) => ({...item,index,signature:item.args})).sort((a,b) => rank(a)-rank(b));
            if (edge && (positions[matched].indices || positions[matched].width > 8192)) {
                // Preserve token IDs and avoid a vocabulary-sized dense matrix by default.
                items.sort((a,b) => Number(b.name === 'Identity') - Number(a.name === 'Identity'));
            }
            search.disabled = false;
            filter();
            search.focus();
        } catch (e) { status.textContent = e.message; }
    };
    document.addEventListener('click', event => {
        const insert = event.target.closest('[data-insert-after]');
        if (insert) open(insert.dataset.insertAfter, insert.dataset.owner, insert.dataset.edge);
    });
    return open;
};
