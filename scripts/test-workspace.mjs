import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, cp, rm, readFile, writeFile, mkdir } from 'node:fs/promises';
import net from 'node:net';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { setTimeout as wait } from 'node:timers/promises';

export async function createTestWorkspace({ ollamaPort } = {}) {
  const cwd = await mkdtemp(path.join(os.tmpdir(), 'aihub-qa-'));
  const entry = path.resolve('dist/server.js');
  for (const name of ['package.json', 'web']) {
    await cp(path.resolve(name), path.join(cwd, name), { recursive: true });
  }
  let child;
  let base;
  async function start() {
    const socket = net.createServer().listen(0, '127.0.0.1');
    await once(socket, 'listening');
    const port = socket.address().port;
    await new Promise(resolve => socket.close(resolve));
    base = `http://127.0.0.1:${port}`;
    let logs = '';
    child = spawn(process.execPath, [entry], {
      cwd, env: { ...process.env, PORT: String(port), HOST: '127.0.0.1', AIHUB_DATA_DIR: path.join(cwd, 'data'), AIHUB_AUTO_MODEL_SYNC: '0', ...(ollamaPort ? { AIHUB_OLLAMA_PORT: String(ollamaPort) } : {}) },
    });
    child.stdout.on('data', chunk => { logs += chunk; });
    child.stderr.on('data', chunk => { logs += chunk; });
    for (let attempt = 0; attempt < 60 && child.exitCode === null; attempt++) {
      if (logs.includes(`AI Hub running at ${base}/`)) return base;
      await wait(70);
    }
    throw new Error(logs || 'Server failed to start');
  }
  async function stop() {
    if (child && child.exitCode === null && child.signalCode === null) {
      const exited = once(child, 'close');
      child.kill();
      await exited;
    }
  }
  async function api(url, method = 'GET', body, status = 200) {
    const result = await fetch(base + url, {
      method, signal: AbortSignal.timeout(5000),
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await result.json();
    assert.equal(result.status, status, JSON.stringify(data));
    return data;
  }
  async function close() {
    await stop();
    await rm(cwd, { force: true, recursive: true, maxRetries: 3 });
  }
  return { start, stop, api, close, cwd };
}

export async function waitFor(callback, timeout = 7000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const value = await callback();
    if (value) return value;
    await wait(120);
  }
  throw new Error('Timed out waiting for expected state');
}

export async function createOllamaFixture() {
  const requests = [];
  let disconnected = false;
  const server = http.createServer(async (req, res) => {
    if (req.method === 'GET' && req.url === '/api/tags') {
      res.setHeader('Content-Type', 'application/json');
      res.end(JSON.stringify({ models: [{ name: 'qa:local' }] }));
      return;
    }
    if (req.method !== 'POST' || req.url !== '/api/chat') {
      res.writeHead(404).end();
      return;
    }
    let raw = '';
    for await (const chunk of req) raw += chunk;
    const body = JSON.parse(raw);
    requests.push(body);
    const text = body.messages.at(-1).content;
    if (text === 'long running') {
      res.on('close', () => { disconnected = true; });
      return;
    }
    if (text === 'missing model') {
      res.writeHead(404).end();
      return;
    }
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({ message: { role: 'assistant', content: '本機模型測試回覆：' + text } }));
  }).listen(0, '127.0.0.1');
  await once(server, 'listening');
  return {
    port: server.address().port,
    requests,
    isDisconnected: () => disconnected,
    close: async () => { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); },
  };
}
