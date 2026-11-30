import asyncio
import json

import pytest
import app
from voice_protocol import event_name, response_data


@pytest.mark.parametrize('logical,wire', [
    ('get', 'db_get'), ('save', 'db_save'),
    ('state_mixer', 'monitor_state_mixer'), ('call', 'sip_call'),
    ('list_sip_status', 'sip_get_status'), ('sip_action', 'sip_action'),
    ('login', 'login'), ('authorize', 'authorize'),
])
def test_protocol_event_names(logical, wire):
    assert event_name(logical, 'rc') == wire
    assert event_name(logical, 'legacy') == logical


def test_unsupported_protocol():
    with pytest.raises(ValueError):
        event_name('get', 'unknown')


def test_rc_get_preserves_metadata():
    response = {'data': {'id': 'domain'}, 'type': 'domain'}
    assert response_data('get', response, 'rc')['result'] == {'id': 'domain'}
    assert 'result' not in response
    assert response_data('get', response, 'legacy') == response


def test_rpc_rc_correlation_and_normalization(monkeypatch):
    monkeypatch.setitem(app.SETTINGS, 'openvocs', {'protocol': 'rc'})

    class Socket:
        async def send(self, value):
            self.request = json.loads(value)
            assert self.request['event'] == 'db_get'
            assert self.request['parameter'] == {'type': 'domain', 'id': 'demo'}
            self.replies = [{'event': 'vad'}, {
                'uuid': self.request['uuid'],
                'response': {'data': {'id': 'demo'}, 'type': 'domain'}}]

        async def recv(self):
            return json.dumps(self.replies.pop(0))

    result = asyncio.run(app.rpc(Socket(), 'get', {'type': 'domain', 'id': 'demo'}))
    assert result['result'] == {'id': 'demo'}
