let token;
let canvasId;
let restartHandler = () => location.reload();
/** Called once when the server behind this page has been restarted. */
export function onRestart(handler) { restartHandler = handler; }

let restartSeen = false;
// A restarted server has a new token: this page, and possibly its code, are stale.
async function noticeRestart(response) {
    if (response.status !== 401 || restartSeen) return;
    let current;
    try {
        current = (await (await fetch('/api/bootstrap')).json()).token;
    } catch { return; }
    if (!current || current === token || restartSeen) return;
    restartSeen = true;
    restartHandler();
}

export async function initialize() {
    const r = await fetch('/api/bootstrap');
    if (!r.ok)
        throw Error('Cannot initialize Graphimo');
    const startup = await r.json();
    token = startup.token;
    canvasId = startup.canvas || null;
    return startup;
}
function authHeaders(extra = {}) {
    const headers = { 'X-Graphimo-Token': token, ...extra };
    if (canvasId)
        headers['X-Graphimo-Canvas'] = canvasId;
    return headers;
}
export async function request(path, data) {
    const options = { headers: authHeaders() };
    if (data !== undefined) {
        options.method = 'POST';
        options.headers['Content-Type'] = 'application/json';
        options.body = JSON.stringify(data);
    }
    const r = await fetch('/api/' + path, options);
    if (!r.ok) {
        await noticeRestart(r);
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
        const r = await fetch('/api/' + source, { headers: authHeaders() });
        if (!r.ok) {
            await noticeRestart(r);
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
    const qs = canvasId ? '?canvas=' + encodeURIComponent(canvasId) : '';
    const socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/terminal' + qs);
    socket.binaryType = 'arraybuffer';
    socket.addEventListener('open', () => socket.send(token));
    return socket;
}
