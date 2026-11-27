// Add the lab MCP entry to an existing DSH Desktop profile without replacing its settings.
import { constants } from 'node:fs';
import { access, copyFile, readFile, rename, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { homedir } from 'node:os';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';

const lab = path.dirname(fileURLToPath(import.meta.url));
const root = path.dirname(lab);
const state = path.join(root, 'mcserver', 'lab');
const localRequire = createRequire(path.join(state, 'dsh', 'package.json'));
const { parseDocument } = localRequire('yaml');
const python = path.join(root, '.venv', 'Scripts', 'python.exe');
const { values: { audit }, positionals } = parseArgs({ options: { audit: { type: 'boolean' } }, allowPositionals: true });
if (positionals.length > 1) throw new Error('Usage: node lab/dsh_desktop.mjs [--audit] [profile-path]');
const target = path.resolve(positionals[0] ?? path.join(homedir(), '.dsh', 'profiles', 'desktop', 'cordis.patch.yml'));
const id = audit ? 'mcp-minecraft-audit' : 'mcp-minecraft-lab';
const serverName = audit ? 'minecraft_audit' : 'minecraft';
const entry = {
  id,
  name: '@deepseek-ai/dsh-mcp-client',
  config: {
    serverName,
    transport: 'stdio',
    command: python,
    args: ['-X', 'utf8', '-u', path.join(lab, 'lab.py'), 'mcp'],
    cwd: root,
    ...audit && { env: { MC_LAB_INSTANCE: 'audit' } },
    startupTimeoutMs: 30_000,
    toolCallTimeoutMs: 240_000,
    failOnStartupError: true,
  },
};

function readPatch(raw) {
  const doc = parseDocument(raw, { logLevel: 'silent' });
  if (doc.errors.length || !Array.isArray(doc.toJS())) {
    throw new Error('Expected an existing DSH Desktop patch containing one YAML sequence');
  }
  return doc;
}

await access(python);
const original = await readFile(target, 'utf8');
const document = readPatch(original);
const rows = document.toJS();
const entries = rows.flatMap((row) => [row, ...(row.insert ?? [])]);
const previous = entries.find((row) => row.id === id || row.config?.serverName === serverName);
if (previous) {
  if (previous.id !== id || previous.config?.command !== python ||
      JSON.stringify(previous.config.args) !== JSON.stringify(entry.config.args) ||
      previous.config.env?.MC_LAB_INSTANCE !== entry.config.env?.MC_LAB_INSTANCE) {
    throw new Error('Desktop already has a different Minecraft MCP entry; inspect the existing entry first');
  }
  console.log('Desktop is already configured for this lab');
} else {
  document.add({ insert: [entry] });
  const merged = document.toString();
  const checked = readPatch(merged).toJS();
  if (checked.length !== rows.length + 1 || checked.at(-1).insert[0].id !== id ||
      JSON.stringify(checked.slice(0, -1)) !== JSON.stringify(rows)) {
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
