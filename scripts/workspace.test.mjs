import assert from 'node:assert/strict';
import test from 'node:test';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { setTimeout as wait } from 'node:timers/promises';
import { createTestWorkspace, createOllamaFixture, waitFor } from './test-workspace.mjs';

test('workspace API lifecycle and restart', async t => {
  const ws = await createTestWorkspace();
  t.after(ws.close);
  await ws.start();
  const { api, cwd } = ws;
  let conversation;
  const model = 'local/workspace-demo';
  const detail = (conversationId = conversation.id) => api('/api/conversations/' + conversationId);
  const create = title => api('/api/conversations', 'POST', { title }, 201);
  const submit = (prompt, conv = conversation) => api('/api/run', 'POST', {
    prompt, conversation_id: conv.id, provider_ids: [model],
  }, 202);

  await t.test('bootstrap and conversation creation', async () => {
    const data = await api('/api/bootstrap');
    assert.equal(data.execution_mode, 'local_demo');
    assert(data.models.some(entry => entry.id === model));
    conversation = await create('回歸測試');
    assert.equal((await detail()).conversation.title, '回歸測試');
  });
  await t.test('unknown model rejected without adding message', async () => {
    await api('/api/run', 'POST', {
      prompt: 'hello', conversation_id: conversation.id, provider_ids: ['not-a-model'],
    }, 400);
    assert.equal((await detail()).messages.length, 0);
  });
  await t.test('project file listing and text preview', async () => {
    await writeFile(path.join(cwd, 'sample.txt'), '本機測試文件');
    const directory = await api('/api/files');
    assert(directory.entries.some(file => file.name === 'sample.txt'));
    assert(!directory.entries.some(file => file.name === 'data'));
    const file = await api('/api/file?path=sample.txt');
    assert.equal(file.content, '本機測試文件');
  });
  await t.test('Skill create, edit, disable and delete', async () => {
    const { skill } = await api('/api/skills', 'POST', { name: 'QA Notes', body: 'Test body' }, 201);
    const edited = await api('/api/skills/' + skill.slug, 'PUT', {
      content: skill.content.replace('Test body', 'Updated test body'),
    });
    assert.match(edited.skill.content, /Updated test body/);
    const disabled = await api('/api/skills/' + skill.slug, 'PUT', { enabled: false });
    assert.equal(disabled.skill.enabled, false);
    await api('/api/skills/' + skill.slug, 'DELETE');
    assert(!(await api('/api/skills')).skills.some(entry => entry.slug === skill.slug));
  });
  await t.test('local demo reply is labeled and saved after restart', async () => {
    const result = await submit('整理一段測試文字');
    const done = await waitFor(async () => {
      const state = await detail();
      return state.tasks[0]?.status === 'completed' && state;
    });
    assert.equal(done.tasks[0].id, result.tasks[0].id);
    assert.equal(done.messages[1].metadata.execution_mode, 'local_demo');
    assert.match(done.messages[1].content, /並未呼叫模型/);
    await ws.stop();
    await ws.start();
    assert.equal((await detail()).messages[1].id, done.messages[1].id);
  });
  await t.test('cancelled Skill task never writes and remains stopped after restart', async () => {
    const { tasks: [task] } = await submit('幫我做一個專門整理測試文件的 skill');
    await api('/api/tasks/' + task.id + '/cancel', 'POST', undefined, 202);
    assert.equal((await detail()).tasks[0].status, 'cancelled');
    await wait(2700);
    assert.equal((await detail()).messages.length, 3);
    await ws.stop();
    await ws.start();
    assert.equal((await detail()).tasks[0].status, 'cancelled');
  });
  await t.test('interrupted task is not silently resumed', async () => {
    const { tasks: [task] } = await submit('重啟中斷驗證');
    await ws.stop();
    await ws.start();
    const interrupted = (await detail()).tasks[0];
    assert.equal(interrupted.id, task.id);
    assert.equal(interrupted.status, 'failed');
    assert.match(interrupted.error, /重啟/);
  });
  await t.test('deleting conversation stops its task and removes its saved data', async () => {
    const conv = await create('刪除測試');
    const { tasks: [active] } = await submit('刪除測試訊息', conv);
    await api('/api/conversations/' + conv.id, 'DELETE');
    assert(!(await api('/api/bootstrap')).tasks.some(task => task.id === active.id));
    await api('/api/conversations/' + conv.id, 'GET', undefined, 404);
    const data = await readFile(path.join(cwd, 'data', 'workspace-state.json'), 'utf8');
    assert(!data.includes(conv.id));
    assert(!data.includes(active.id));
  });
});

test('malformed state is preserved and startup fails clearly', async t => {
  const ws = await createTestWorkspace();
  t.after(ws.close);
  const data = path.join(ws.cwd, 'data');
  const stateFile = path.join(data, 'workspace-state.json');
  await mkdir(data);
  await writeFile(stateFile, '{broken record');
  await assert.rejects(ws.start, /未覆寫原檔/);
  assert.equal(await readFile(stateFile, 'utf8'), '{broken record');
});

test('optional Ollama integration: discovery, scoped context, failure and cancellation', async t => {
  const mock = await createOllamaFixture();
  const ws = await createTestWorkspace({ ollamaPort: mock.port });
  t.after(async () => { await ws.close(); await mock.close(); });
  await ws.start();
  const { api } = ws;
  const first = await api('/api/conversations', 'POST', { title: 'alpha' }, 201);
  const second = await api('/api/conversations', 'POST', { title: 'beta' }, 201);
  const payload = (conv, prompt) => ({ prompt, conversation_id: conv.id, execution_mode: 'ollama_local', ollama_model: 'qa:local' });
  const run = (conv, prompt) => api('/api/run', 'POST', payload(conv, prompt), 202);
  const status = (conv, id) => api('/api/conversations/' + conv.id).then(result => result.tasks.find(t => t.id === id));
  const finish = (conv, id) => waitFor(async () => { const task = await status(conv, id); return task && task.status !== 'running' && task; });

  await t.test('requires successful discovery and refuses attachments', async () => {
    await api('/api/run', 'POST', payload(first, 'no discovery yet'), 400);
    assert.deepEqual(await api('/api/ollama/models'), { models: ['qa:local'] });
    await api('/api/run', 'POST', { ...payload(first, 'not attached'), selected_files: ['sample.txt'] }, 400);
    assert.equal(mock.requests.length, 0);
  });
  await t.test('real request path passes only intended local conversation context', async () => {
    const a = await run(first, 'alpha one');
    assert.equal((await finish(first, a.tasks[0].id)).status, 'completed');
    const b = await run(second, 'beta one');
    assert.equal((await finish(second, b.tasks[0].id)).status, 'completed');
    const c = await run(first, 'alpha two');
    assert.equal((await finish(first, c.tasks[0].id)).status, 'completed');
    assert.equal(c.usage_cost, 0);
    assert.deepEqual(mock.requests.at(-1).messages.map(m => m.content), ['alpha one', '本機模型測試回覆：alpha one', 'alpha two']);
  });
  await t.test('failed response and cancellation terminate cleanly', async () => {
    const missing = await run(first, 'missing model');
    assert.match((await finish(first, missing.tasks[0].id)).error, /找不到/);
    const long = await run(first, 'long running');
    await waitFor(() => mock.requests.some(r => r.messages.at(-1).content === 'long running'));
    await api('/api/run', 'POST', payload(first, 'another request'), 409);
    await api('/api/tasks/' + long.tasks[0].id + '/cancel', 'POST', undefined, 202);
    assert.equal((await status(first, long.tasks[0].id)).status, 'cancelled');
    await waitFor(mock.isDisconnected);
  });
});
