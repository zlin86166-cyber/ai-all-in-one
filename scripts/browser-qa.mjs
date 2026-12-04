import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';
import { createTestWorkspace, createOllamaFixture } from './test-workspace.mjs';

if (!process.env.AIHUB_CHROME) throw new Error('Set AIHUB_CHROME to the Chromium or Chrome executable');
const mock = await createOllamaFixture();
const ws = await createTestWorkspace({ ollamaPort: mock.port });
let browser;
try {
  let url = await ws.start();
  browser = await chromium.launch({
    executablePath: process.env.AIHUB_CHROME,
    args: process.env.AIHUB_CHROME_NO_SANDBOX === '1' ? ['--no-sandbox'] : [],
  });
  const context = await browser.newContext({ viewport: { width: 1365, height: 850 } });
  await context.route('**/*', route => {
    const host = new URL(route.request().url()).hostname;
    return host === '127.0.0.1' ? route.continue() : route.abort();
  });
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(url, { waitUntil: 'domcontentloaded' });
  await page.locator('.conversation-item.active').waitFor();
  await page.locator('.local-demo-banner').waitFor();
  await page.locator('#new-chat').click();
  await page.waitForFunction(() => document.querySelectorAll('.conversation-item').length === 2);
  const prompt = page.locator('#prompt-input');
  await prompt.fill('桌面測試：請整理筆記');
  await page.route('**/api/run', async route => {
    await route.fulfill({ status: 503, json: { error: '模擬送出失敗' } });
  });
  await page.locator('#send-message').click();
  await page.getByText('模擬送出失敗', { exact: true }).waitFor();
  assert.equal(await prompt.inputValue(), '桌面測試：請整理筆記');
  await page.unroute('**/api/run');
  await page.locator('#send-message').click();
  await page.locator('#messages').getByText('桌面測試：請整理筆記', { exact: true }).waitFor();
  await page.locator('.message-reply-body').getByText('本機流程示範', { exact: true }).waitFor();
  assert.equal(await prompt.inputValue(), '');
  assert.equal(await page.locator('#chat-network-popup').isVisible(), false);
  console.log('PASS desktop: new conversation, failed send preserves draft, retry, labeled response');

  await prompt.fill('桌面測試：停止任務');
  await page.locator('#send-message').click();
  await page.getByRole('button', { name: '停止任務' }).click();
  await page.getByText('任務已停止', { exact: true }).waitFor();
  await ws.stop();
  url = await ws.start();
  await page.goto(url, { waitUntil: 'domcontentloaded' });
  await page.getByText('任務已停止', { exact: true }).waitFor();
  await page.locator('#messages').getByText('桌面測試：請整理筆記', { exact: true }).waitFor();
  page.once('dialog', dialog => dialog.dismiss());
  await page.locator('.conversation-item.active button').click();
  await page.getByText('任務已停止', { exact: true }).waitFor();
  console.log('PASS desktop: cancellation and history across restart, dismiss deletion');

  await page.setViewportSize({ width: 390, height: 844 });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.locator('.local-demo-banner').waitFor();
  await prompt.fill('手機版面與送出測試');
  await page.locator('#send-message').click();
  await page.locator('#messages').getByText('手機版面與送出測試', { exact: true }).waitFor();
  const layout = await page.evaluate(() => {
    const send = document.querySelector('#send-message').getBoundingClientRect();
    const prompt = document.querySelector('#prompt-input').getBoundingClientRect();
    return { fits: send.right <= innerWidth && send.bottom <= innerHeight && prompt.width > 100 };
  });
  assert.equal(layout.fits, true);
  await page.locator('.conversation-item.active').count();
  await page.locator('#connect-ollama').click();
  await page.locator('#execution-mode').selectOption('qa:local');
  await page.getByText('Ollama 本機推論', { exact: true }).waitFor();
  await prompt.fill('Ollama 文件驗證');
  await page.locator('#send-message').click();
  await page.locator('.message-reply-body').getByText('本機模型測試回覆：Ollama 文件驗證', { exact: true }).waitFor();
  console.log('PASS browser: Ollama opt-in, model selector, local response via fixture');
  assert.deepEqual(errors, []);
  console.log('PASS mobile viewport 390×844: composer visible and sends');
} finally {
  await browser?.close();
  await ws.close();
  await mock.close();
}
