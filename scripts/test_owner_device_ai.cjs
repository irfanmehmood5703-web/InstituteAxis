'use strict';
// UI and native handoff simulation only; does not install or run a device model.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require(process.env.SCHOOLFLOW_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const browser = await chromium.launch({headless:true,...(process.env.SCHOOLFLOW_CHROMIUM_PATH ?
    {executablePath:process.env.SCHOOLFLOW_CHROMIUM_PATH,args:['--no-sandbox']} : {})});
  try {
    const page = await browser.newPage({viewport:{width:390,height:844}});
    const entry = fs.readFileSync(process.env.OWNER_UI_ENTRY_FILE || '/tmp/owner-ui-entry.txt','utf8').trim();
    await page.goto('http://localhost:5057'+entry);
    await page.locator('[name=email]').fill('owner@example.invalid');
    await page.locator('[name=password]').fill('Fictional-owner-2026-password');
    await page.getByRole('button',{name:'Sign in',exact:true}).click();
    await page.getByRole('link',{name:'Ask for a report',exact:true}).click();
    await page.getByRole('textbox',{name:'Your question'}).fill('daily activity');
    await page.getByRole('button',{name:'Ask',exact:true}).click();
    const pilot = page.locator('[data-owner-device-ai]');
    await pilot.waitFor({state:'attached'});
    assert.equal(await pilot.isVisible(),false,'ordinary phones keep their normal report view');
    await page.evaluate(() => {
      document.body.setAttribute('data-native-owner-ai','');
      window.prompt = (key, value) => {
        if (key !== 'schoolflow:owner-report-ai') throw Error('unrelated native bridge');
        const {ticket, question, labels} = JSON.parse(value);
        if (question !== 'daily activity' || labels.length < 2) throw Error('unexpected model payload');
        setTimeout(() => window.dispatchEvent(new CustomEvent('schoolflow:owner-report-ai-result',{detail:{ticket,choice:1}})),0);
        return 'started';
      };
    });
    await pilot.getByRole('button',{name:'Find a report with on-device AI'}).click();
    await pilot.getByText('Possible report or guide:',{exact:true}).waitFor();
    assert.equal(await pilot.getByRole('link').count(),1);
    assert.match(await pilot.getByRole('link').getAttribute('href'),/^\/(?:owner-app|workspace)\//);
    assert.match(page.url(),/\/owner-app\/reports\/ask/,'the model cannot navigate');
    await page.getByRole('textbox',{name:'Your question'}).fill('How much fee was collected today?');
    await page.getByRole('button',{name:'Ask',exact:true}).click();
    await page.getByRole('heading',{name:'Fee collection',exact:true}).waitFor();
    assert.equal(await pilot.count(),0,'a reliable report needs no model');
    console.log('PASS Android-size Owner UI: absent model, simulated selection, ordinary receipt report');
  } finally { await browser.close(); }
})().catch(error => { console.error(error);process.exitCode=1; });
