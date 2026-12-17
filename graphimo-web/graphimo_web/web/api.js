let token;
export async function initialize() {
    const r = await fetch('/api/bootstrap');
    if (!r.ok)
        throw Error('Cannot initialize Graphimo');
    const startup = await r.json();
    token = startup.token;
    return startup;
}
export async function request(path, data) {
    const options = { headers: { 'X-Graphimo-Token': token } };
    if (data !== undefined) {
        options.method = 'POST';
        options.headers['Content-Type'] = 'application/json';
        options.body = JSON.stringify(data);
    }
    const r = await fetch('/api/' + path, options);
    if (!r.ok) {
        let detail;
        try {
            detail = (await r.json()).detail;
        }
        catch {
            detail = r.statusText;
        }
        throw Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    }
    return r.json();
}

export async function download(source, filename) {
    let blob;
    if (source instanceof Blob) {
        blob = source;
    } else {
        const r = await fetch('/api/' + source, { headers: { 'X-Graphimo-Token': token } });
        if (!r.ok) {
            let detail = r.statusText;
            try { detail = (await r.json()).detail || detail; } catch { /* keep status text */ }
            throw Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
        }
        blob = await r.blob();
    }
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
}

export function terminalConnection() {
    const socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/terminal');
    socket.binaryType = 'arraybuffer';
    socket.addEventListener('open', () => socket.send(token));
    return socket;
}
