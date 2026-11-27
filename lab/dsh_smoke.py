"""Verify DSH's real MCP bridge with a deterministic local chat-completions server."""
import base64
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
import subprocess
import sys
import threading

from PIL import Image

import lab
from smoke import has_geometry

NAMESPACE = 'mcp__minecraft__'
PROBE = 'LAB_DSH_PROBE_2031'
FILL = {'x1': 2, 'x2': 5, 'y1': 2031, 'y2': 2031, 'z1': 2, 'z2': 5, 'block': 'diamond_block'}
RENDER = dict(FILL, x1=0, x2=7, y1=2029, z1=0, z2=7)
del RENDER['block']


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
                return {'size': pic.size, 'bytes': len(data)}
    raise AssertionError('DSH model request did not include a decoded MCP PNG')


def run():
    calls = Counter()
    observed = {}
    errors = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            try:
                req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                delta, finish = self.reply(req)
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
            if count == 2:
                observed['image_on_model_wire'] = check_image(messages)
                return {'content': 'Verified MCP render attachment.'}, 'stop'
            assert count in (0, 1), f'Unexpected additional tool round {count}'
            target, arguments = [('fill', FILL), ('render', RENDER)][count]
            if count == 1:
                assert any('blocks changed' in str(m.get('content')) for m in messages), messages[-2:]
            return {'tool_calls': [{'index': 0, 'id': f'call_lab_{count}', 'type': 'function',
                                    'function': {'name': NAMESPACE + target,
                                                 'arguments': json.dumps(arguments)}}]}, 'tool_calls'

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as endpoint:
        thread = threading.Thread(target=endpoint.serve_forever, daemon=True)
        thread.start()
        dsh = lab.STATE / 'dsh/node_modules/@deepseek-ai/dsh/lib/bin.js'
        overlay = lab.STATE / 'dsh-minecraft.yml'
        test_overlay = lab.STATE / 'dsh-smoke.yml'
        lab.json_file(overlay, [{'insert': [{
            'id': 'mcp-minecraft',
            'name': '@deepseek-ai/dsh-mcp-client',
            'config': {'serverName': 'minecraft', 'transport': 'stdio', 'cwd': str(lab.ROOT),
                       'command': sys.executable, 'args': ['-X', 'utf8', '-u', lab.__file__, 'mcp'],
                       'startupTimeoutMs': 30_000, 'toolCallTimeoutMs': 240_000,
                       'failOnStartupError': True},
        }]}])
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
            env = dict(os.environ, DSH_HOME=str(lab.STATE / 'dsh-smoke-home'), LAB_DSH_FIXTURE_KEY='local')
            command = ['node', str(dsh), '--profile', 'headless', '--patch', str(overlay),
                       '--patch', str(test_overlay), '--', '--approval-policy', 'never',
                       f'{PROBE}: call the Minecraft fill and render tools for the disposable height probe']
            result = subprocess.run(command, cwd=lab.ROOT, env=env, encoding='utf-8',
                                    errors='replace', capture_output=True, timeout=120)
        finally:
            endpoint.shutdown()
            thread.join()
    report = dict(returncode=result.returncode, model_rounds=calls['model'], **observed, errors=errors)
    (lab.STATE / 'dsh-smoke-output.log').write_text(result.stdout + '\n' + result.stderr, encoding='utf-8')
    lab.json_file(lab.STATE / 'dsh-smoke.json', report)
    print(json.dumps(report, ensure_ascii=False))
    if result.returncode or errors or not observed:
        sys.exit(1)


if __name__ == '__main__':
    run()
