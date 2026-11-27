"""Verify DSH's real MCP bridge with a deterministic local chat-completions server."""
import base64
from collections import Counter
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading

import numpy as np
from PIL import Image

import lab
from smoke import has_geometry

NAMESPACE = 'mcp__minecraft_audit__' if lab.INSTANCE == 'audit' else 'mcp__minecraft__'
PROBE = 'LAB_DSH_PROBE_2031'
FILL = {'x1': 2, 'x2': 5, 'y1': 2031, 'y2': 2031, 'z1': 2, 'z2': 5, 'block': 'diamond_block'}
RENDER = dict(FILL, x1=0, x2=7, y1=2029, z1=0, z2=7)
del RENDER['block']
PALETTE = ['air', 'quartz_block', 'amethyst_block']
TILE = np.array([[[1, 2]], [[2, 1]]], dtype=np.uint8)


def batch_args():
    paths = [sys.executable, lab.ROOT / 'lab/batch.py',
             lab.STATE / 'dsh-smoke-tile.npy', lab.STATE / 'dsh-smoke-palette.json']
    python, script, tile, palette = ("'" + str(path).replace("'", "''") + "'" for path in paths)
    return {
        'description': 'Write the disposable Minecraft probe tile',
        'command': f'& {python} -X utf8 {script} {tile} {palette} 2 2029 2; exit $LASTEXITCODE',
    }


def check_image(messages):
    for msg in reversed(messages):
        for part in msg['content'] if isinstance(msg.get('content'), list) else ():
            if part.get('type') != 'image_url':
                continue
            src = part['image_url']['url']
            if not src.startswith('data:image/png;base64,'):
                continue
            data = base64.b64decode(src.split(',', 1)[1], validate=True)
            with Image.open(io.BytesIO(data)) as pic:
                pic.load()
                assert pic.format == 'PNG'
                assert has_geometry(pic)
                return {'size': pic.size, 'bytes': len(data), 'sha256': sha256(data).hexdigest()}
    raise AssertionError('DSH model request did not include a decoded MCP PNG')


def run():
    calls = Counter()
    observed = {}
    errors = []
    lab.STATE.mkdir(parents=True, exist_ok=True)
    np.save(lab.STATE / 'dsh-smoke-tile.npy', TILE)
    lab.json_file(lab.STATE / 'dsh-smoke-palette.json', PALETTE)
    bounds = RENDER
    if lab.INSTANCE == 'audit':
        bounds = dict(RENDER, view='perspective', max_px=640,
                      camera={'position': [3.5, 2035, 11], 'target': [3.5, 2030, 3.5]})
    render_dir = lab.SERVER / 'renders'
    render_paths_before = set(render_dir.glob('*.png'))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            try:
                req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                try:
                    delta, finish = self.reply(req)
                except AssertionError as exc:
                    errors.append(str(exc))
                    delta, finish = {'content': 'Local test fixture assertion failed.'}, 'stop'
                common = {'id': 'chatcmpl-lab', 'created': 0, 'model': req['model']}
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                for body, reason in [({'role': 'assistant'}, None), (delta, None), ({}, finish)]:
                    chunk = dict(common, object='chat.completion.chunk',
                                 choices=[{'index': 0, 'delta': body, 'finish_reason': reason}])
                    self.wfile.write(f'data: {json.dumps(chunk)}\n\n'.encode())
                self.wfile.write(b'data: [DONE]\n\n')
            except Exception as exc:
                errors.append(str(exc))
                self.send_error(500, 'Local test fixture assertion failed')

        def reply(self, req):
            names = {tool.get('function', {}).get('name') for tool in req.get('tools', [])}
            if NAMESPACE + 'render' not in names:
                return {'content': 'Lab smoke'}, 'stop'
            messages = req['messages']
            assert any(PROBE in str(m.get('content')) for m in messages if m['role'] == 'user')
            count = calls['model']
            calls['model'] += 1
            if count == 3:
                image = check_image(messages)
                paths = set(render_dir.glob('*.png')) - render_paths_before
                source = next((p for p in paths if sha256(p.read_bytes()).hexdigest() == image['sha256']), None)
                assert source is not None, 'DSH image bytes differ from the saved MCP render'
                observed['image_on_model_wire'] = dict(image, source_png=source.name)
                return {'content': 'Verified MCP tools, batch shell, and render attachment.'}, 'stop'
            assert count in (0, 1, 2), f'Unexpected additional tool round {count}'
            target, arguments = [(NAMESPACE + 'fill', FILL), ('pwsh', batch_args()),
                                 (NAMESPACE + 'render', bounds)][count]
            tool_messages = [str(m.get('content')) for m in messages if m['role'] == 'tool']
            assert target in names, f'DSH does not expose {target}'
            if count == 1:
                assert 'blocks changed' in tool_messages[-1], 'Missing fill result'
            if count == 2:
                assert '"error_count": 0' in tool_messages[-1], 'Batch failed: ' + tool_messages[-1][:600]
                reader = lab.mc.WorldReader()
                for dx, dz in np.ndindex((2, 2)):
                    expected = 'minecraft:' + PALETTE[TILE[dx, 0, dz]]
                    assert reader.block(2 + dx, 2029, 2 + dz) == expected, 'Batch write did not persist'
                observed['batch_blocks_verified'] = TILE.size
            return {'tool_calls': [{'index': 0, 'id': f'call_lab_{count}', 'type': 'function',
                                    'function': {'name': target,
                                                 'arguments': json.dumps(arguments)}}]}, 'tool_calls'

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as endpoint:
        thread = threading.Thread(target=endpoint.serve_forever, daemon=True)
        thread.start()
        dsh = lab.INSTALL / 'dsh/node_modules/@deepseek-ai/dsh/lib/bin.js'
        overlay = lab.STATE / 'dsh-minecraft.yml'
        test_overlay = lab.STATE / 'dsh-smoke.yml'
        lab.json_file(overlay, [])
        install_overlay = ['node', str(lab.ROOT / 'lab/dsh_desktop.mjs')]
        if lab.INSTANCE == 'audit':
            install_overlay.append('--audit')
        subprocess.run([*install_overlay, str(overlay)], check=True, capture_output=True, timeout=15)
        lab.json_file(test_overlay, [
            {'id': 'agent-default-model', 'config': {'provider': 'lab-fixture', 'model': 'lab-vision'}},
            {'id': 'session-title-llm', 'disabled': True},
            {'id': 'llm-pi-ai', 'config': {'providers': {
                'lab-fixture': {'apiKeyEnv': 'LAB_DSH_FIXTURE_KEY', 'api': 'openai-completions',
                                'baseURL': f'http://127.0.0.1:{endpoint.server_port}/v1',
                                'models': [{'id': 'lab-vision', 'input': ['text', 'image']}]}
            }}},
        ])
        try:
            # Restrict the shell to the runtime folder and put its Windows ACL temp
            # workspace alongside it, where it cannot inherit the shell's workspace grant.
            with TemporaryDirectory(prefix='mcb-dsh-smoke-', dir=lab.STATE.parent) as sandbox_temp:
                env = dict(os.environ, DSH_HOME=str(lab.STATE / 'dsh-smoke-home'),
                           LAB_DSH_FIXTURE_KEY='local', TEMP=sandbox_temp, TMP=sandbox_temp)
                command = ['node', str(dsh), '--profile', 'headless', '--patch', str(overlay),
                           '--patch', str(test_overlay), '--', '--approval-policy', 'never',
                           f'{PROBE}: run the fill, batch and render checks in the disposable Minecraft world']
                result = subprocess.run(command, cwd=lab.STATE, env=env, encoding='utf-8',
                                        errors='replace', capture_output=True, timeout=120)
        finally:
            endpoint.shutdown()
            thread.join()
    report = dict(returncode=result.returncode, model_rounds=calls['model'], **observed, errors=errors)
    (lab.STATE / 'dsh-smoke-output.log').write_text(result.stdout + '\n' + result.stderr, encoding='utf-8')
    lab.json_file(lab.STATE / 'dsh-smoke.json', report)
    print(json.dumps(report, ensure_ascii=False))
    if result.returncode or errors or not {'image_on_model_wire', 'batch_blocks_verified'} <= observed.keys():
        sys.exit(1)


if __name__ == '__main__':
    run()
