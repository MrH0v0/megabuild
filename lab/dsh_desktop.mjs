// Add the lab MCP entry to an existing DSH Desktop profile without replacing its settings.
import { constants } from 'node:fs';
import { access, copyFile, readFile, rename, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { homedir } from 'node:os';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';

const lab = path.dirname(fileURLToPath(import.meta.url));
const root = path.dirname(lab);
const state = path.join(root, 'mcserver', 'lab');
const localRequire = createRequire(path.join(state, 'dsh', 'package.json'));
const { parseDocument, stringify } = localRequire('yaml');
const python = path.join(root, '.venv', 'Scripts', 'python.exe');
const target = path.resolve(process.argv[2] ?? path.join(homedir(), '.dsh', 'profiles', 'desktop', 'cordis.patch.yml'));
const id = 'mcp-minecraft-lab';
const entry = {
  id,
  name: '@deepseek-ai/dsh-mcp-client',
  config: {
    serverName: 'minecraft',
    transport: 'stdio',
    command: python,
    args: ['-X', 'utf8', '-u', path.join(lab, 'lab.py'), 'mcp'],
    cwd: root,
    startupTimeoutMs: 30_000,
    toolCallTimeoutMs: 240_000,
    failOnStartupError: true,
  },
};

function readRows(raw) {
  const doc = parseDocument(raw, { logLevel: 'silent' });
  const rows = doc.toJS();
  if (doc.errors.length || !Array.isArray(rows)) {
    throw new Error('Expected an existing DSH Desktop patch containing one YAML sequence');
  }
  return rows;
}

await access(python);
const original = await readFile(target, 'utf8');
const rows = readRows(original);
const entries = rows.flatMap((row) => [row, ...(row.insert ?? [])]);
const previous = entries.find((row) => row.id === id || row.config?.serverName === 'minecraft');
if (previous) {
  if (previous.id !== id || previous.config?.command !== python ||
      JSON.stringify(previous.config.args) !== JSON.stringify(entry.config.args)) {
    throw new Error('Desktop already has a different Minecraft MCP entry; inspect the existing entry first');
  }
  console.log('Desktop is already configured for this lab');
} else {
  const patch = stringify([{ insert: [entry] }]);
  const merged = rows.length ? `${original.trimEnd()}\n\n${patch}` : patch;
  const checked = readRows(merged);
  if (checked.length !== rows.length + 1 || checked.at(-1).insert[0].id !== id) {
    throw new Error('Could not append the lab entry');
  }
  const backup = `${target}.before-lab-${randomUUID()}.bak`;
  const staged = `${target}.${randomUUID()}.tmp`;
  await copyFile(target, backup, constants.COPYFILE_EXCL);
  await writeFile(staged, merged, { encoding: 'utf8', flag: 'wx' });
  if (await readFile(target, 'utf8') !== original) {
    throw new Error('Desktop settings changed during editing; retry against the new settings');
  }
  await rename(staged, target);
  console.log(`Minecraft MCP added to DSH Desktop. Backup: ${backup}`);
}
