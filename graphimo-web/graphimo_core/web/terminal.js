import {terminalConnection} from './api.js';

let current;
export function openTerminal() {
    if (current) { current.term.focus(); return; }
    const host = document.getElementById('term-screen');
    const term = new Terminal({
        fontSize: 12, cursorBlink: true, scrollback: 3000,
        theme: {background:'#19191e', foreground:'#eeeef5', cursor:'#bea1ff'},
    });
    const fit = new FitAddon.FitAddon();
    term.loadAddon(fit);
    term.open(host);
    const socket = terminalConnection();
    const send = msg => { if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(msg)); };
    term.onData(data => send({data}));
    term.onResize(({rows, cols}) => send({size:[rows, cols]}));
    socket.onopen = () => send({size:[term.rows,term.cols]});
    socket.onmessage = event => term.write(new Uint8Array(event.data));
    socket.onclose = () => term.writeln('\r\nSession ended. Use ↻ to restart.');
    const observer = new ResizeObserver(() => fit.fit());
    observer.observe(host);
    current = {term, socket, observer};
    fit.fit();
    term.focus();
}
export function endTerminal() {
    if (!current) return;
    const {term, socket, observer} = current;
    current = null;
    observer.disconnect();
    socket.onclose = socket.onmessage = null;
    socket.close();
    term.dispose();
}
