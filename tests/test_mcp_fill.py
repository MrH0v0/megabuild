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


def test_split_clone_rejects_overlap_before_loading_chunks(monkeypatch):
    def unexpected_load(*args):
        pytest.fail('Overlapping split clone should not load or write any chunks')

    monkeypatch.setattr(mcp.mc, 'loaded_area', unexpected_load)
    with pytest.raises(mcp.ToolError, match='overwrite a source slice'):
        mcp.t_clone(0, 2016, 300, 64, 2031, 331, 40, 2016, 300)


def test_clone_reports_partial_success_and_preserves_rejection(monkeypatch):
    monkeypatch.setattr(mcp.mc, 'loaded_area', lambda *args: nullcontext())
    monkeypatch.setattr(mcp.mc, 'cmds', lambda commands: [
        (commands[0], 'Successfully cloned 16896 block(s)'), (commands[1], 'That position is out of this world!'),
    ])
    with pytest.raises(mcp.ToolError, match='1/2 clone commands succeeded.*\n.*out of this world'):
        mcp.t_clone(0, 2016, 300, 64, 2031, 331, 160, 2016, 300)
