import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import net from 'node:net';
import path from 'node:path';
import { readFile } from 'node:fs/promises';

const target = path.resolve(process.argv[2] ?? '.');
const useBatch = process.platform === 'win32' && process.argv.includes('--windows-launcher');
const pkg = JSON.parse(await readFile(path.join(target, 'package.json'), 'utf8'));
const host = '127.0.0.1';
const probe = net.createServer().listen(0, host);
await once(probe, 'listening');
const { port } = probe.address();
await new Promise((resolve, reject) => probe.close(error => error ? reject(error) : resolve()));

const child = spawn(
  useBatch ? (process.env.ComSpec || 'cmd.exe') : process.execPath,
  useBatch ? ['/d', '/c', 'Start-AIHub.cmd'] : ['dist/server.js'],
  { cwd: target, env: { ...process.env, HOST: host, PORT: String(port), AIHUB_PORT: String(port) } }
);
const done = new Promise(resolve => child.once('close', resolve));
let error;
let log = '';
child.on('error', err => { error = err; });
for (const stream of [child.stdout, child.stderr]) {
  stream.on('data', chunk => { log = (log + chunk).slice(-4000); });
}
try {
  const origin = `http://${host}:${port}`;
  for (let attempt = 0; !log.includes(`AI Hub running at ${origin}/`); attempt++) {
    if (error) throw error;
    if (attempt >= 50 || child.exitCode !== null) throw new Error(`AI Hub failed to start:\n${log}`);
    await new Promise(resolve => setTimeout(resolve, 200));
  }
  const get = route => fetch(origin + route, { signal: AbortSignal.timeout(4500) });
  const health = await get('/api/health');
  assert.equal(health.status, 200);
  assert.deepEqual(await health.json(), { ok: true, version: pkg.version });
  const page = await get('/');
  assert.equal(page.status, 200);
  assert.match(await page.text(), /<title>AI Hub<\/title>/);
  const asset = await get('/styles.css');
  assert.equal(asset.status, 200);
  await asset.arrayBuffer();
  const boot = await get('/api/bootstrap');
  assert.equal(boot.status, 200);
  assert.equal((await boot.json()).version, pkg.version);
  console.log(`AI Hub ${pkg.version}: startup, health, homepage, CSS, bootstrap passed`);
} finally {
  if (child.pid && child.exitCode === null) {
    if (useBatch) spawnSync('taskkill.exe', ['/pid', String(child.pid), '/T', '/F']);
    else child.kill();
  }
  await done;
}
