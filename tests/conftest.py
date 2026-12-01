"""Shared temporary MegaBuild worksite for offline integration tests."""

import pytest


@pytest.fixture
def worksite(tmp_path, monkeypatch):
    from megabuild import mcp_server

    monkeypatch.setattr(mcp_server, 'AUDIT', tmp_path)
    run = tmp_path / 'demo'
    (run / 'server/world').mkdir(parents=True)
    mcp_server._json(run / 'site.json', {'bounds': [-8, 0, -8, 16, 20, 16]})
    return run
