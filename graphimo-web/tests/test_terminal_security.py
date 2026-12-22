import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from graphimo_core.project import Project
from graphimo_core.server import create_app


@pytest.mark.skipif(os.name != 'posix', reason='Local PTY requires POSIX')
def test_terminal_requires_matching_origin_and_session(tmp_path):
    project_file = tmp_path / 'demo.py'
    project_file.write_text((Path(__file__).parents[1] / 'examples/demo.py').read_text())
    with TestClient(create_app(Project(project_file), token='session')) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect('/terminal', headers={'host':'localhost', 'origin':'http://other.invalid'}):
                pytest.fail('A foreign origin was accepted')
        with client.websocket_connect('/terminal', headers={'host':'localhost', 'origin':'http://localhost'}) as socket:
            socket.send_text('wrong')
            assert socket.receive()['code'] == 1008
