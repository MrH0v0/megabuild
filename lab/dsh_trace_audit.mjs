// Summarize render attachments in a saved DSH v4 journal without printing message bodies.
import { readFileSync } from 'node:fs';
import { zstdDecompressSync } from 'node:zlib';

if (!process.argv[2]) throw new Error('Usage: node lab/dsh_trace_audit.mjs <session.v4.jsonl.zstd>');
const source = readFileSync(process.argv[2]);
const events = [];
for (let pos = 0; pos < source.length;) {
  const begin = pos;
  if (source.readUInt32LE(pos) !== 0xfd2fb528) throw new Error(`Invalid Zstandard frame at ${pos}`);
  const header = source[pos + 4];
  const single = Boolean(header & 32);
  const checksum = Boolean(header & 4);
  const dict = header & 3;
  const size = header >> 6;
  pos += 5 + Number(!single) + (dict === 3 ? 4 : dict) + (size ? 1 << size : Number(single));
  for (;;) {
    const block = source.readUIntLE(pos, 3);
    const type = (block >> 1) & 3;
    if (type === 3) throw new Error(`Invalid Zstandard block at ${pos}`);
    pos += 3 + (type === 1 ? 1 : block >> 3);
    if (block & 1) break;
  }
  if (checksum) pos += 4;
  if (pos > source.length) throw new Error('Incomplete journal frame. Copy a stable journal first.');
  for (const line of zstdDecompressSync(source.subarray(begin, pos)).toString('utf8').trim().split('\n')) {
    if (line) events.push(JSON.parse(line));
  }
}

const results = new Map(events.filter(e => e.type === 'tool/result')
  .map(e => [e.data.message?.toolCallId ?? e.data.message?.source?.callId, e.data.message]));
const turns = new Map();
for (const { data } of events.filter(e => e.type === 'tool/call' && e.data.name.endsWith('__render'))) {
  const turn = turns.get(data.turn) ?? { calls: 0, withImage: 0, views: {}, images: [], missing: [] };
  turns.set(data.turn, turn);
  turn.calls++;
  const args = typeof data.arguments === 'string' ? JSON.parse(data.arguments) : data.arguments;
  const view = args?.view ?? 'iso';
  turn.views[view] = (turn.views[view] ?? 0) + 1;
  const result = results.get(data.callId);
  const content = result?.content ?? [];
  const images = content.filter(c => c.type === 'image').map(c => c.attachment);
  const saved = content.find(c => c.type === 'text' && c.text?.startsWith('saved: '))?.text.slice(7);
  if (images.length) turn.withImage++;
  else {
    const missingBounds = ['x1', 'y1', 'z1', 'x2', 'y2', 'z2'].filter(key => !Number.isInteger(args?.[key]));
    const sizeError = content.some(c => c.type === 'text' && /too (large|big)|max[ .0-9]+M/i.test(c.text));
    turn.missing.push({ view, missingBounds, isError: result?.isError ?? null, sizeError });
  }
  for (const im of images) {
    if (im) turn.images.push({ width: im.width, height: im.height, bytes: im.bytes, path: saved });
  }
}
for (const [turn, value] of turns) {
  const paths = new Map();
  for (const image of value.images) {
    if (!image.path) continue;
    paths.set(image.path, (paths.get(image.path) ?? 0) + 1);
  }
  const dims = value.images.filter(im => im.width && im.height);
  console.log(JSON.stringify({ turn, calls: value.calls, withImage: value.withImage, views: value.views,
    missing: value.missing,
    duplicatedSavedPaths: [...paths.values()].filter(n => n > 1).length,
    shortEdgeRange: dims.length ? [Math.min(...dims.map(im => Math.min(im.width, im.height))),
      Math.max(...dims.map(im => Math.min(im.width, im.height)))] : null,
    byteRange: dims.length ? [Math.min(...dims.map(im => im.bytes)), Math.max(...dims.map(im => im.bytes))] : null }));
}
