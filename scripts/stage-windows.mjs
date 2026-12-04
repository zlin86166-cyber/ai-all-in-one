import { cpSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import path from 'node:path';

const [destination, executable, license] = process.argv.slice(2);
if (!destination || !executable || !license) {
  throw new Error('Usage: node scripts/stage-windows.mjs DEST WINDOWS_NODE_EXE NODE_LICENSE');
}
const sha256 = '1a86b01b32f129527aaf4226c334a8f75a0d318fd021c9f05112f3b8bac08c25';
if (createHash('sha256').update(readFileSync(executable)).digest('hex') !== sha256) {
  throw new Error('Windows Node.js v24.23.0 x64 checksum mismatch');
}
mkdirSync(destination, { recursive: false });
for (const entry of ['dist', 'web', 'node_modules', 'package.json', 'package-lock.json']) {
  cpSync(entry, path.join(destination, entry), { recursive: true });
}
for (const name of ['Start-AIHub.cmd', 'README.zh-TW.txt']) {
  const contents = readFileSync(path.join('packaging', 'windows', name), 'utf8');
  writeFileSync(path.join(destination, name), contents.replace(/\r?\n/g, '\r\n'), 'utf8');
}
mkdirSync(path.join(destination, 'runtime'));
cpSync(executable, path.join(destination, 'runtime', 'node.exe'));
cpSync(license, path.join(destination, 'runtime', 'Node-LICENSE.txt'));
