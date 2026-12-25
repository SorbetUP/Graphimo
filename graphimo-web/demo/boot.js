// Send the page's API calls to the Python worker, then start the normal app.
const overlay = document.getElementById('demo-loading');
const note = overlay.querySelector('p');
const worker = new Worker(new URL('./worker.js', import.meta.url));
const waiting = new Map();
let sequence = 0;
let started;
const ready = new Promise((resolve, reject) => { started = { resolve, reject }; });

worker.onmessage = ({ data }) => {
    if (data.progress) note.textContent = data.progress;
    else if (data.ready) started.resolve();
    else if (data.failed) started.reject(Error(data.failed));
    else {
        const { resolve } = waiting.get(data.id);
        waiting.delete(data.id);
        const empty = [101, 204, 205, 304].includes(data.status);
        resolve(new Response(empty ? null : data.body, { status: data.status, headers: data.headers }));
    }
};

const network = window.fetch.bind(window);
window.fetch = async (input, options = {}) => {
    if (typeof input !== 'string' || !input.startsWith('/api/'))
        return network(input, options);
    const request = new Request(new URL(input, location.origin), options);
    const body = new Uint8Array(await request.arrayBuffer());
    const id = ++sequence;
    return new Promise(resolve => {
        waiting.set(id, { resolve });
        worker.postMessage({ id, method: request.method, url: input,
            headers: Object.fromEntries(request.headers), body });
    });
};

ready.then(async () => {
    await import('./assets/app.js');
    overlay.remove();
}).catch(error => {
    note.textContent = 'The demo could not start: ' + error.message;
    overlay.classList.add('failed');
});
