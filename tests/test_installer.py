import json
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install


def test_codex_failed_add_leaves_previous_config_in_place(tmp_path, monkeypatch):
    cfg = tmp_path / 'config.toml'
    original = b'[mcp_servers.minecraft]\ncommand = "previous"\n'
    cfg.write_bytes(original)
    monkeypatch.setattr(install, 'codex_home', lambda: str(tmp_path))
    monkeypatch.setattr(install, 'find_codex', lambda: 'codex-fixture')
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=1, stdout='', stderr='fixture error')

    monkeypatch.setattr(install.subprocess, 'run', run)
    assert install.install_codex() is False
    assert [call[1:3] for call in calls] == [['mcp', 'add']]
    assert cfg.read_bytes() == original
    backup, = tmp_path.glob('config.toml.bak-*')
    assert backup.read_bytes() == original


def test_claude_installer_preserves_other_entries_and_backups(tmp_path, monkeypatch):
    cfg = tmp_path / 'claude_desktop_config.json'
    cfg.write_text(json.dumps({'mcpServers': {'existing': {'command': 'other'}}, 'theme': 'dark'}))
    monkeypatch.setattr(install, 'claude_desktop_cfg', lambda: str(cfg))
    install.install_claude_desktop()
    install.install_claude_desktop()
    data = json.loads(cfg.read_text(encoding='utf-8'))
    assert data['theme'] == 'dark'
    assert data['mcpServers']['existing'] == {'command': 'other'}
    assert data['mcpServers']['minecraft'] == install.claude_entry()
    assert len(list(tmp_path.glob('*.bak-*'))) == 2
