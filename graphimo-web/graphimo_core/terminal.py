"""One local pseudo-terminal per authenticated browser connection."""
import asyncio
import os
import secrets
import struct
import sys
from fastapi import WebSocket, WebSocketDisconnect


async def serve_terminal(socket: WebSocket, root, token):
    host = socket.headers.get('host', '')
    if (host.split(':')[0] not in ('localhost', '127.0.0.1')
            or socket.headers.get('origin') != 'http://' + host or os.name != 'posix'):
        await socket.close()
        return
    await socket.accept()
    try:
        supplied = await asyncio.wait_for(socket.receive_text(), 5)
    except (asyncio.TimeoutError, WebSocketDisconnect):
        return
    if not secrets.compare_digest(supplied.encode(), token.encode()):
        await socket.close(code=1008)
        return

    import pty
    import termios
    import fcntl
    master, slave = pty.openpty()
    shell = os.environ.get('SHELL') or '/bin/sh'
    # Acquire the controlling tty in the child, never in the server process.
    bootstrap = ('import os,fcntl,termios,sys; fcntl.ioctl(0,termios.TIOCSCTTY,0); '
                 'os.execv(sys.argv[1],[sys.argv[1],"-i"])')
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, '-I', '-c', bootstrap, shell, cwd=root,
            stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
            env={**os.environ, 'TERM': 'xterm-256color'})
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(slave)
    loop = asyncio.get_running_loop()
    os.set_blocking(master, False)

    async def pump():
        ready = asyncio.Event()
        loop.add_reader(master, ready.set)
        try:
            while True:
                ready.clear()
                try:
                    data = os.read(master, 16384)
                except BlockingIOError:
                    await ready.wait()
                    continue
                except OSError:
                    break
                if not data:
                    break
                await socket.send_bytes(data)
        finally:
            loop.remove_reader(master)

    async def input_stream():
        while True:
            msg = await socket.receive_json()
            if 'size' in msg:
                rows, cols = (max(1, min(int(n), 1000)) for n in msg['size'])
                fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))
            else:
                data = memoryview(msg['data'].encode())
                while data:
                    try:
                        data = data[os.write(master, data):]
                    except BlockingIOError:
                        await asyncio.sleep(.01)

    tasks = [asyncio.create_task(fn()) for fn in (pump, input_stream)]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        os.close(master)
        try:
            await asyncio.wait_for(proc.wait(), 1)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
        if socket.client_state.name == 'CONNECTED':
            await socket.close()
