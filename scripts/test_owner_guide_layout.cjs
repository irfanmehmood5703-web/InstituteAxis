'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require(process.env.SCHOOLFLOW_PLAYWRIGHT_MODULE || 'playwright');

const base = process.env.OWNER_UI_ORIGIN || 'http://localhost:5057';
const entry = fs.readFileSync(process.env.OWNER_UI_ENTRY_FILE || '/tmp/owner-ui-entry.txt', 'utf8').trim();

(async () => {
  const executablePath = process.env.SCHOOLFLOW_CHROMIUM_PATH;
  const browser = await chromium.launch({headless: true, ...(executablePath ? {executablePath, args: ['--no-sandbox']} : {})});
  try {
    for (const viewport of [{width: 390, height: 820}, {width: 320, height: 512}]) {
      const context = await browser.newContext({viewport, isMobile: true, hasTouch: true, deviceScaleFactor: 1});
      const page = await context.newPage();
      await page.addInitScript(() => {
        window.SpeechRecognition = class {
          start() { setTimeout(() => { this.onresult({results: [[{transcript: 'Fictional test query'}]]}); this.onend(); }, 0); }
          stop() { this.onend(); }
        };
      });
      await page.goto(base + entry);
      await page.locator('input[name=email]').fill('owner@example.invalid');
      await page.locator('input[name=password]').fill('Fictional-owner-2026-password');
      await page.getByRole('button', {name: 'Sign in', exact: true}).click();
      await page.waitForURL('**/owner-app');
      await page.getByRole('link', {name: 'Ask AI', exact: true}).click();

      const frame = page.frameLocator('iframe[data-tool-frame]');
      const modal = frame.getByRole('dialog', {name: 'AI Assistant'});
      const stream = modal.getByRole('log', {name: 'Assistant conversation'});
      const close = modal.getByRole('button', {name: 'Close assistant'});
      await close.click();
      await modal.waitFor({state: 'hidden'});
      await frame.getByRole('button', {name: 'Open AI Assistant', exact: true}).click();
      // Tap hit testing is intentional: the earlier Owner navbar could intercept
      // this control even while its DOM node was visible.
      await modal.getByRole('button', {name: 'Dictate question'}).click();
      await modal.locator('#assistant-question').evaluate(el => new Promise((resolve, reject) => {
        let tries = 0;
        const poll = setInterval(() => {
          if (el.value.includes('Fictional test query')) { clearInterval(poll); resolve(); }
          else if (++tries > 50) { clearInterval(poll); reject(Error('Mock transcript not entered after tapping the mic')); }
        }, 25);
      }));
      await modal.getByRole('button', {name: 'Student counts', exact: true}).click();

      await modal.getByText(/Saved student counts in your permitted campuses/).waitFor();
      const [iframe, transcript, composer, nav] = await Promise.all([
        page.locator('iframe[data-tool-frame]').boundingBox(), stream.boundingBox(),
        modal.locator('[data-chat-form]').boundingBox(), page.locator('.bottom-nav').boundingBox(),
      ]);
      assert.ok(iframe.y >= 0 && iframe.y + iframe.height < nav.y, 'Assistant iframe must not run under Owner navigation');
      assert.ok(transcript.height >= 100 && transcript.y >= iframe.y && transcript.y + transcript.height < composer.y,
        'A usable transcript must stay inside the iframe, above the question composer');
      assert.ok(composer.y + composer.height <= nav.y, 'Composer must be fully visible without scrolling the page');

      // The real fixture response above verifies the entry point and authorized
      // action. Lengthen the next fixture reply to model a long report.
      await page.route('**/workspace/assistant/ask', async route => {
        const response = await route.fetch();
        const payload = await response.json();
        payload.answer.body = Array.from({length: 45}, (_, i) => `Test report row ${i + 1}`).join('\n');
        await route.fulfill({response, json: payload});
      });
      await modal.getByRole('button', {name: 'This month’s fees', exact: true}).click();
      const long = stream.locator('.assistant-bubble:not(.mine)').last();
      await long.getByText(/Test report row 45/).waitFor();
      const measure = await stream.evaluate(el => {
        const item = [...el.querySelectorAll('.assistant-bubble:not(.mine)')].at(-1);
        const itemTop = item.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop;
        el.scrollTop = itemTop;
        const start = item.getBoundingClientRect().top;
        const top = el.getBoundingClientRect().top;
        el.scrollTop = el.scrollHeight;
        return {hasIndependentScroll: getComputedStyle(el).overflowY === 'auto' && el.scrollHeight > el.clientHeight,
          firstReachable: Math.abs(start - top) < 2,
          lastReachable: item.getBoundingClientRect().bottom <= el.getBoundingClientRect().bottom};
      });
      assert.deepEqual(measure, {hasIndependentScroll: true, firstReachable: true, lastReachable: true});
      assert.equal(await page.evaluate(() => scrollY), 0, 'Reading a reply must not move the Owner page');
      await close.click();
      await modal.waitFor({state: 'hidden'});
      console.log(`PASS Owner Guide assistant layout at ${viewport.width}×${viewport.height}`);
      await context.close();
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
