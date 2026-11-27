"""Register the Minecraft MCP server in Codex and/or Claude.

    python install.py                  # install deps, register in every client found
    python install.py --codex          # only Codex
    python install.py --claude-desktop # only Claude Desktop (chat app)
    python install.py --print          # just show the config, change nothing

Claude Code needs nothing: it reads .mcp.json when opened in this folder.
"""
import glob, json, os, shutil, subprocess, sys, time, uuid
from pathlib import Path

from mcp_minecraft.worldfiles import atomic_write

ROOT = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(ROOT, 'mcp_minecraft', 'mcp_server.py')
PY = sys.executable
NAME = 'minecraft'
TOOL_TIMEOUT = 300  # first server start can take a while


def ensure_deps():
    try:
        import numpy, PIL  # noqa: F401
        print('[ok] numpy, Pillow')
    except ImportError:
        print('[..] installing numpy, Pillow')
        subprocess.check_call([PY, '-m', 'pip', 'install', '-r', os.path.join(ROOT, 'requirements.txt')])


def backup(path):
    if os.path.exists(path):
        b = f'{path}.bak-{time.strftime("%Y%m%d-%H%M%S")}-{uuid.uuid4().hex[:8]}'
        shutil.copy2(path, b)
        return b


# ------------------------------------------------------------------ Codex
def codex_home():
    return os.environ.get('CODEX_HOME') or os.path.join(os.path.expanduser('~'), '.codex')


def find_codex():
    c = shutil.which('codex')
    if c:
        return c
    la = os.environ.get('LOCALAPPDATA', '')
    hits = glob.glob(os.path.join(la, 'OpenAI', 'Codex', 'bin', '*', 'codex.exe'))
    return max(hits, key=os.path.getmtime) if hits else None


def codex_toml():
    srv = json.dumps(SERVER.replace('\\', '/'), ensure_ascii=False)
    py = json.dumps(PY.replace('\\', '/'), ensure_ascii=False)
    return (f'[mcp_servers.{NAME}]\n'
            f'command = {py}\n'
            f'args = [{srv}]\n'
            f'tool_timeout_sec = {TOOL_TIMEOUT}\n'
            f'env = {{ PYTHONIOENCODING = "utf-8" }}\n')


def _strip_section(text, header):
    """Remove a [section] (and its [section.sub] tables) from TOML text."""
    out, skip = [], False
    for line in text.splitlines(keepends=True):
        s = line.strip()
        if s.startswith('['):
            skip = s == header or s.startswith(header[:-1] + '.')
        if not skip:
            out.append(line)
    return ''.join(out)


def install_codex():
    home = codex_home()
    cfg = os.path.join(home, 'config.toml')
    codex = find_codex()
    if not codex and not os.path.isdir(home):
        print('[--] Codex not found, skipped')
        return
    b = backup(cfg)
    if codex:
        # Codex add replaces an existing entry itself. A separate remove can
        # lose the working registration if add fails.
        r = subprocess.run([codex, 'mcp', 'add', NAME, '--env', 'PYTHONIOENCODING=utf-8', '--', PY, SERVER],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print('[!!] codex mcp add failed:', r.stderr.strip() or r.stdout.strip())
            return False
        # add a longer tool timeout under the section codex just wrote
        text = open(cfg, encoding='utf-8').read()
        hdr = f'[mcp_servers.{NAME}]'
        if hdr in text and 'tool_timeout_sec' not in text.split(hdr, 1)[1].split('\n[', 1)[0]:
            text = text.replace(hdr, f'{hdr}\ntool_timeout_sec = {TOOL_TIMEOUT}', 1)
            atomic_write(Path(cfg), text.encode('utf-8'))
    else:
        os.makedirs(home, exist_ok=True)
        text = open(cfg, encoding='utf-8').read() if os.path.exists(cfg) else ''
        text = _strip_section(text, f'[mcp_servers.{NAME}]').rstrip() + '\n\n' + codex_toml()
        atomic_write(Path(cfg), text.encode('utf-8'))
    print(f'[ok] Codex: registered "{NAME}" in {cfg}' + (f' (backup: {os.path.basename(b)})' if b else ''))


# ------------------------------------------------------------------ Claude Desktop
def claude_desktop_cfg():
    if sys.platform == 'win32':
        return os.path.join(os.environ.get('APPDATA', ''), 'Claude', 'claude_desktop_config.json')
    if sys.platform == 'darwin':
        return os.path.expanduser('~/Library/Application Support/Claude/claude_desktop_config.json')
    return os.path.expanduser('~/.config/Claude/claude_desktop_config.json')


def claude_entry():
    return {'command': PY, 'args': [SERVER], 'env': {'PYTHONIOENCODING': 'utf-8'}}


def install_claude_desktop():
    cfg = claude_desktop_cfg()
    if not os.path.isdir(os.path.dirname(cfg)):
        print('[--] Claude Desktop not found, skipped')
        return
    data = {}
    if os.path.exists(cfg):
        try:
            data = json.loads(Path(cfg).read_text(encoding='utf-8'))
        except json.JSONDecodeError:
            print(f'[!!] {cfg} is not valid JSON, not touching it')
            return False
    if not isinstance(data, dict) or not isinstance(data.get('mcpServers', {}), dict):
        print(f'[!!] {cfg} must contain a JSON object with an optional mcpServers object')
        return False
    b = backup(cfg)
    data.setdefault('mcpServers', {})[NAME] = claude_entry()
    atomic_write(Path(cfg), json.dumps(data, indent=2, ensure_ascii=False).encode('utf-8'))
    print(f'[ok] Claude Desktop: registered "{NAME}" in {cfg}' + (f' (backup: {os.path.basename(b)})' if b else '')
          + ' - restart the app')


def main():
    args = set(sys.argv[1:])
    if '--print' in args:
        print('# Codex (~/.codex/config.toml):\n' + codex_toml())
        print('# Claude Desktop (claude_desktop_config.json -> "mcpServers"):')
        print(json.dumps({NAME: claude_entry()}, indent=2))
        print('\n# Claude Code: nothing to do, .mcp.json in this folder is picked up automatically.')
        return
    ensure_deps()
    only = args & {'--codex', '--claude-desktop'}
    failed = False
    if not only or '--codex' in only:
        failed = install_codex() is False
    if not only or '--claude-desktop' in only:
        failed = (install_claude_desktop() is False) or failed
    print('[ok] Claude Code: open Claude Code in this folder, .mcp.json is picked up automatically')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
