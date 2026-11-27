// Exercise both protocol eras with the standalone official TypeScript client.
import { mkdirSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const { values } = parseArgs({
  options: { 'sdk-root': { type: 'string' }, python: { type: 'string' } },
});
const sdkRoot = path.resolve(values['sdk-root'] ?? path.join(root, 'mcserver/lab/dsh'));
const python = values.python ?? path.join(root, '.venv/Scripts/python.exe');
const local = createRequire(path.join(sdkRoot, 'package.json'));
const { Client } = local('@modelcontextprotocol/client');
const { StdioClientTransport } = local('@modelcontextprotocol/client/stdio');
const evidence = path.join(root, 'mcserver/maintainer-audit');
const report = [];

for (const mode of ['legacy', 'auto']) {
  const fixture = path.join(evidence, 'sdk-fixture');
  const transport = new StdioClientTransport({
    command: python,
    args: ['-X', 'utf8', path.join(root, 'mcp_minecraft/mcp_server.py')],
    env: { MC_DIR: path.join(fixture, 'game'), MC_SERVER_DIR: path.join(fixture, 'server') },
    stderr: 'pipe',
  });
  const client = new Client({ name: 'maintainer-standalone-sdk', version: '1.0.0' },
    { versionNegotiation: { mode } });
  await client.connect(transport);
  try {
    const catalog = await client.listTools();
    const status = await client.callTool({ name: 'server_status' });
    const rejected = await client.callTool({ name: 'render', arguments: { view: 'top' } });
    const info = JSON.parse(status.content[0].text);
    const era = client.getProtocolEra();
    const protocols = client.getDiscoverResult()?.supportedVersions;
    if (era !== (mode === 'auto' ? 'modern' : 'legacy') || !catalog.tools.some(t => t.name === 'render') ||
        info.running !== false || rejected.isError !== true) {
      throw new Error(`Unexpected result for ${mode}: ${era}`);
    }
    report.push({ mode, era, protocols, tools: catalog.tools.length, server: client.getServerVersion(),
      offline: info.running === false, invalid_arguments: rejected.isError === true });
  } finally {
    await client.close();
  }
}

mkdirSync(evidence, { recursive: true });
writeFileSync(path.join(evidence, 'sdk-matrix.json'), JSON.stringify(report, null, 2) + '\n');
console.log(JSON.stringify(report));
