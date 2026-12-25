// Hosts Python: every /api request of the page is answered here.
const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.29.5/full/';
const WORKSPACE = '/workspace';
importScripts(PYODIDE + 'pyodide.js');

let pyodide, bridge;
const status = text => postMessage({ progress: text });
const sync = load => new Promise((done, fail) =>
    pyodide.FS.syncfs(load, error => error ? fail(error) : done()));

async function boot(seed) {
    status('Downloading Python…');
    pyodide = await loadPyodide({ indexURL: PYODIDE });
    status('Installing Graphimo…');
    await pyodide.loadPackage(['micropip', 'fastapi', 'ipython', 'cloudpickle', 'matplotlib']);
    await pyodide.pyimport('micropip').install('filelock');
    const archive = await (await fetch('graphimo.zip', { cache: 'no-cache' })).arrayBuffer();
    pyodide.unpackArchive(archive, 'zip', { extractDir: '/app' });
    // Canvases live in IndexedDB, so they survive a reload.
    pyodide.FS.mkdirTree(WORKSPACE);
    pyodide.FS.mount(pyodide.FS.filesystems.IDBFS, {}, WORKSPACE);
    await sync(true);
    if (!pyodide.FS.analyzePath(WORKSPACE + '/demo/.canvas-id').exists) {
        pyodide.FS.mkdirTree(WORKSPACE + '/demo');
        pyodide.FS.writeFile(WORKSPACE + '/demo/main.py', seed);
        pyodide.FS.writeFile(WORKSPACE + '/demo/.canvas-id', crypto.randomUUID().replaceAll('-', ''));
        await sync(false);
    }
    status('Starting…');
    pyodide.runPython("import sys; sys.path[:0] = ['/app']");
    bridge = pyodide.pyimport('browser');
    bridge.boot(WORKSPACE);
}

const ready = (async () => {
    const seed = await (await fetch('demo.py', { cache: 'no-cache' })).text();
    await boot(seed);
    postMessage({ ready: true });
})().catch(error => postMessage({ failed: String(error) }));

// Python is single threaded: one request or one graph run at a time.
let queue = ready;
const enqueue = task => { queue = queue.then(task).catch(error => console.error(error)); };

// A change is answered once it is stored, so closing the tab cannot lose it.
const save = () => sync(false).catch(error => console.error('Not saved', error));

async function runPending() {
    const sources = bridge.pending_sources();
    if (!sources) return;
    try {
        await pyodide.loadPackagesFromImports(sources);
    } catch (error) {
        console.warn('Some packages could not be loaded', error);
    }
    bridge.run_pending();
    await save();
}

onmessage = ({ data }) => enqueue(async () => {
    const { id, method, url, headers, body } = data;
    try {
        const py = pyodide.toPy(headers);
        const bytes = pyodide.toPy(body);
        const result = await bridge.request(method, url, py, bytes);
        const [status, sent, content] = result.toJs({ dict_converter: Object.fromEntries });
        result.destroy(); py.destroy(); bytes.destroy?.();
        if (method !== 'GET') await save();
        postMessage({ id, status, headers: sent, body: content });
        if (method !== 'GET') {
            // Let requests already queued be answered before the run blocks.
            setTimeout(() => enqueue(runPending), 50);
        }
    } catch (error) {
        postMessage({ id, status: 500, headers: { 'content-type': 'application/json' },
            body: new TextEncoder().encode(JSON.stringify({ detail: String(error) })) });
    }
});
