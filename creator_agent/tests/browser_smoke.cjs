// Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
// SPDX-License-Identifier: Apache-2.0
// Opt-in live UI test: reads Studio status/gallery; rejects every generation approval.
// PLAYWRIGHT_MODULE=/absolute/path/to/playwright node tests/browser_smoke.cjs
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const path = require('node:path');
const assert = require('node:assert/strict');
(async () => {
  const browser = await chromium.launch({headless: true, executablePath: '/usr/bin/google-chrome'});
  const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
  page.setDefaultTimeout(180000);
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto('http://127.0.0.1:8710/');
  await page.waitForFunction(() => document.querySelector('#connection').textContent.includes('接続済み'));
  await page.locator('#new-chat').click();
  await page.waitForFunction(() => document.querySelector('#title').textContent === '何をつくりましょう？');
  await page.locator('#message').fill('接続テストです。list_mediaで最近の画像を2件だけ取得して見せてください。生成や変更はしないでください。');
  await page.locator('#send').click();
  await page.waitForFunction(() => document.querySelector('.tool_result'), {timeout: 180000});
  await page.waitForFunction(() => document.querySelector('#state').textContent === '待機中', {timeout: 180000});
  const imgs = page.locator('.asset img');
  const count = await imgs.count();
  if (count) await page.waitForFunction(() => [...document.querySelectorAll('.asset img')].every(i => i.complete && i.naturalWidth > 0));
  await page.screenshot({path: path.resolve('data/ui-gallery.png'), fullPage: true});
  console.log('Gallery images rendered:', count);
  await page.locator('#message').fill('承認機能の接続テストです。generate_imageでprompt="A red apple on a white table", width=512, height=512, steps=2を指定して生成を提案してください。画面に承認を表示してください。私はあとで拒否するので、承認されない限り実行しないでください。');
  await page.locator('#send').click();
  await page.waitForSelector('.approval', {timeout: 180000});
  assert.match(await page.locator('.approval').innerText(), /generate_image/);
  await page.screenshot({path: path.resolve('data/ui-approval.png'), fullPage: true});
  await page.getByRole('button', {name: '実行しない', exact: true}).click();
  await page.waitForFunction(() => document.querySelector('#state').textContent === '待機中');
  assert.equal(await page.locator('.approval').count(), 0);
  assert.equal(await page.locator('.tool_start').filter({hasText: 'generate_image'}).count(), 0);
  await page.reload();
  await page.waitForFunction(() => document.querySelector('#timeline').textContent.includes('実行を拒否しました'));
  await page.setViewportSize({width: 390, height: 844});
  await page.screenshot({path: path.resolve('data/ui-mobile.png'), fullPage: true});
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  assert.deepEqual(errors, []);
  console.log('Approval rejected, no generation call, history restored, mobile layout OK.');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
