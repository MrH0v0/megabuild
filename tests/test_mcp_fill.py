import sys
from contextlib import nullcontext
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp_minecraft'))
import mcp_server as mcp


@pytest.mark.parametrize(('output', 'is_error', 'changed'), [
    ('Successfully filled 1 block(s)', False, 1),
    ('No blocks were filled', False, 0),
    ('That position is out of this world!', True, 0),
    ('Cannot fill more than 32768 blocks', True, 0),
])
def test_fill_exposes_server_rejection(monkeypatch, output, is_error, changed):
    monkeypatch.setattr(mcp.mc, 'loaded_area', lambda *args: nullcontext())
    monkeypatch.setattr(mcp.mc, 'cmds', lambda commands: [(commands[0], output)])
    result = mcp.handle({'id': 1, 'method': 'tools/call', 'params': {
        'name': 'fill', 'arguments': dict(x1=0, y1=2032, z1=0, x2=0, y2=2032, z2=0, block='stone'),
    }})
    assert result['isError'] is is_error
    assert f'~{changed} blocks changed' in result['content'][0]['text']
    if is_error:
        assert output in result['content'][0]['text']
