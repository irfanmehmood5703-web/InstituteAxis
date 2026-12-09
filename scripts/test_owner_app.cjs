'use strict';
const {chromium}=require(process.env.SCHOOLFLOW_PLAYWRIGHT_MODULE||'playwright');
const fs=require('fs');
const output=process.env.OWNER_UI_OUTPUT||'/tmp/owner-app-ui';let activePage;
(async()=>{
 const browser=await chromium.launch({headless:true,...(process.env.SCHOOLFLOW_CHROMIUM_PATH?{executablePath:process.env.SCHOOLFLOW_CHROMIUM_PATH,args:['--no-sandbox']}: {})});
 fs.mkdirSync(output,{recursive:true});const entry=fs.readFileSync(process.env.OWNER_UI_ENTRY_FILE||'/tmp/owner-ui-entry.txt','utf8').trim();
 for(const width of [390,1280]){
  const context=await browser.newContext({viewport:{width,height:844}});const page=await context.newPage();activePage=page;const errors=[];console.log('Owner UI '+width+'px: signing in');page.on('pageerror',e=>errors.push(String(e)));
  await page.goto('http://localhost:5057'+entry);await page.locator('input[name=email]').fill('owner@example.invalid');await page.locator('input[name=password]').fill('Fictional-owner-2026-password');await page.getByRole('button',{name:'Show password',exact:true}).click();if(await page.locator('input[name=password]').getAttribute('type')!=='text')throw Error('Owner password reveal failed');await page.getByRole('button',{name:'Hide password',exact:true}).click();if(await page.locator('input[name=password]').getAttribute('type')!=='password')throw Error('Owner password masking failed');await page.getByRole('button',{name:'Sign in',exact:true}).click();await page.waitForURL('**/owner-app');
  const check=async label=>{if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1))throw Error(label+' overflow '+width);if(errors.length)throw Error(errors.join('\n'));};
  const dashboard = page.getByRole('region',{name:'Overview'});
  const metrics = dashboard.locator('.brief-card');
  if (await metrics.count() !== 4) throw Error('Dashboard should show four linked key metrics');
  const bounds = await metrics.evaluateAll(cards => cards.map(card => {
   const r = card.getBoundingClientRect();
   return {top:r.top,height:r.height,width:r.width,left:r.left,right:r.right};
  }));
  if (bounds.some(box => box.left < 0 || box.right > width || Math.abs(box.width-bounds[0].width)>1)) {
   throw Error('Dashboard metrics should fit the viewport without a carousel');
  }
  if (width === 390 && (bounds[0].top !== bounds[1].top || bounds[0].height !== bounds[1].height || bounds[2].top <= bounds[0].top)) {
   throw Error('Mobile key metrics should align in two columns');
  }
  if (!(await page.getByRole('link',{name:'Ask for a report',exact:true}).isVisible())) throw Error('Report shortcut is missing');
  await check('home');await page.screenshot({path:`${output}/home-${width}.png`});
  await page.getByRole('link',{name:'Ask AI',exact:true}).click();
  const workspace = page.frameLocator('iframe[data-tool-frame]');
  const guide = workspace.getByRole('dialog',{name:'AI Assistant'});
  await guide.waitFor({state:'visible',timeout:5000});
  await guide.getByRole('button',{name:'Close assistant'}).click();
  await workspace.getByRole('button',{name:'Open AI Assistant',exact:true}).click();
  await guide.getByRole('button',{name:'Fee plan kaise banate hain?',exact:true}).click();
  await guide.getByText('InstituteAxis · Guide',{exact:true}).waitFor();
  await guide.getByRole('button',{name:'Chat history',exact:true}).click();
  await guide.getByRole('button',{name:'Fee plan kaise banate hain?',exact:true}).last().waitFor();
  await guide.getByText('Your recent chats',{exact:true}).waitFor();
  await guide.getByRole('button',{name:'Close assistant'}).click();
  await page.getByRole('link',{name:'← Dashboard',exact:true}).click();
  await check('assistant guide');
  await page.locator('[data-open="campus-dialog"]').click();await page.getByRole('radio',{name:'North',exact:true}).check();await page.getByRole('button',{name:'Show campus figures'}).click();await page.waitForURL('**/owner-app?campus=North&month=*');await check('campus');
  await page.locator('.bottom-nav').getByRole('link',{name:'Reports',exact:true}).click();await page.waitForURL('**/owner-app/reports?*');await check('reports');await page.screenshot({path:`${output}/reports-${width}.png`});
  await page.getByRole('navigation',{name:'Report categories'}).getByRole('link',{name:'Finance',exact:true}).click();
  if (await page.locator('.report-group').count() !== 1) throw Error('Report category filter should show only Finance');
  await page.getByRole('textbox',{name:'Search reports'}).fill('unmatched report query');
  await page.getByRole('button',{name:'Search',exact:true}).click();
  await page.getByRole('heading',{name:'No matching reports',exact:true}).waitFor();
  await page.getByRole('link',{name:'Clear filters',exact:true}).click();
  await page.addInitScript(() => {
   window.SpeechRecognition = class {
    start() {
     setTimeout(() => {
      this.onresult({results:[[{transcript:this.lang === 'en-PK' ? 'How many fees collected today?' : 'آج کتنی فیس وصول ہوئی؟'}]]});
      this.onend();
     },0);
    }
   };
  });
  await page.getByRole('link',{name:'Ask for a report',exact:true}).click();
  if (width === 390) await page.setViewportSize({width:320,height:844});
  async function checkVoiceRow() {
   const language=await page.getByRole('combobox',{name:'Voice language'}).boundingBox();
   const speak=await page.getByRole('button',{name:'Speak',exact:true}).boundingBox();
   const layout=await page.evaluate(()=>({width:innerWidth,full:document.documentElement.scrollWidth}));
   if (!language || !speak || Math.abs(language.y-speak.y)>1 || Math.abs(language.height-speak.height)>1 ||
       speak.x<language.x+language.width || speak.x+speak.width>layout.width || language.height<44 ||
       layout.full>layout.width+1) throw Error('Voice language and Speak must remain aligned at '+layout.width+'px');
  }
  await checkVoiceRow();
  const questionField = await page.getByRole('textbox',{name:'Your question'}).boundingBox();
  const askButton = await page.getByRole('button',{name:'Ask',exact:true}).boundingBox();
  if (!questionField || !askButton || questionField.width < 200) {
   throw Error('The report question field is too narrow to type in');
  }
  if (width === 390) {
   if (askButton.y < questionField.y + questionField.height || Math.abs(askButton.width - questionField.width) > 1) {
    throw Error('The mobile Ask button should sit below the full-width question field');
   }
   const headerPosition = await page.locator('.owner-header').evaluate(header => getComputedStyle(header).position);
   if (headerPosition !== 'static') throw Error('The mobile header should scroll away from the report question');
   await check('report form at 320px');
   await page.setViewportSize({width:360,height:844});
   await checkVoiceRow();
   await page.setViewportSize({width,height:844});
   await checkVoiceRow();
  }
  await page.getByRole('button',{name:'How many admissions this month?',exact:true}).click();
  await page.getByRole('heading',{name:'New admissions',exact:true}).waitFor();
  const question = page.getByRole('textbox',{name:'Your question'});
  const voiceLanguage = page.getByRole('combobox',{name:'Voice language'});
  const speak = page.getByRole('button',{name:'Speak',exact:true});
  await voiceLanguage.selectOption('en-PK');
  await speak.click();
  await page.getByRole('heading',{name:'Fee collection',exact:true}).waitFor();
  if (await question.inputValue() !== 'How many fees collected today?') throw Error('English speech question was lost');
  await page.evaluate(() => {
   document.body.setAttribute('data-native-report-dictation','');
   let speechAttempts = 0;
   window.prompt = (message, language) => {
    if (message !== 'schoolflow:report-dictation' || language !== 'ur-PK') throw Error('Unexpected native dictation request');
    const detail = speechAttempts++ ? 'اج کوئی فیس ائی ہے' : '';
    setTimeout(() => window.dispatchEvent(new CustomEvent('schoolflow:report-dictation-result',{detail})),0);
    return 'started';
   };
  });
  await voiceLanguage.selectOption('ur-PK');
  await speak.click();
  await page.getByText('No speech was captured.',{exact:false}).waitFor();
  await checkVoiceRow();
  if (await question.inputValue() !== 'How many fees collected today?') throw Error('Cancelled speech changed the existing question');
  await speak.click();
  const answer = page.locator('.report-answer');
  await page.locator('.report-answer[dir=rtl]').waitFor();
  await checkVoiceRow();
  await page.locator('.report-question').screenshot({path:`${output}/voice-layout-${width}.png`});
  await page.evaluate(() => {
   const now = Date.now;
   Date.now = () => now() + 61000;
   window.dispatchEvent(new Event('schoolflow:resume'));
   Date.now = now;
  });
  if (await question.inputValue() !== 'اج کوئی فیس ائی ہے' || !(await answer.innerText()).includes('1,000.25')) {
   throw Error('Urdu speech should automatically load the selected campus report');
  }
  if (!(await answer.evaluate(result => document.querySelector('[data-report-dictation]')
      .compareDocumentPosition(result) & Node.DOCUMENT_POSITION_FOLLOWING))) {
   throw Error('The answer should appear beneath the voice controls');
  }
  for(const phrase of ['آج کتنی فیس آئی ہے؟','آج کتنی فیس اکٹھی ہوئی ہے؟','آج جو ہے وہ فیس آئی ہے یا نہیں؟']) {
   await page.evaluate(detail => {
    window.prompt=(message, language) => {
     if(message!=='schoolflow:report-dictation'||language!=='ur-PK')throw Error('Wrong speech mode');
     setTimeout(()=>window.dispatchEvent(new CustomEvent('schoolflow:report-dictation-result',{detail})),0);
     return 'started';
    };
   },phrase);
   const report=page.waitForResponse(r=>r.request().method()==='GET' &&
    new URL(r.url()).searchParams.get('report')==='fee-received' && r.ok());
   await speak.click();
   await report;
   await answer.waitFor({state:'visible'});
   if(await question.inputValue()!==phrase || !(await answer.innerText()).includes('1,000.25')) {
    throw Error('Fee collection must be identical across Urdu rephrasing: '+phrase);
   }
  }
  await check('report answer');
  await page.getByRole('link',{name:'تفصیلی رپورٹ کھولیں'}).click();
  await page.waitForURL('**/workspace/reports/fees/daily-fees?*campus=North*');
  await page.goBack();
  await page.locator('.report-answer').waitFor();
  await question.fill('اج کتنے بچے پریزنٹ تھے');
  await page.getByRole('button',{name:'Ask',exact:true}).click();
  await page.getByRole('heading',{name:'طلبہ کی حاضری',exact:true}).waitFor();
  if (!(await page.locator('.report-answer').textContent()).includes('حاضر')) {
   throw Error('Mixed-language attendance should show the selected campus counts');
  }
  await question.fill('How many admissions this month?');
  await page.getByRole('button',{name:'Ask',exact:true}).click();
  await page.getByRole('heading',{name:'New admissions',exact:true}).waitFor();
  await page.getByRole('button',{name:'How do I import students?',exact:true}).click();
  await page.locator('.report-guide').getByRole('heading',{name:'School Migration Center',exact:true}).waitFor();
  if (!(await page.getByRole('link',{name:'Open full guide',exact:true}).getAttribute('href')).endsWith('/how-to/school-migration')) {
   throw Error('The Help Center answer must link to its source');
  }
  await check('Help Center answer');
  await question.fill('Show me the trial balance for this month');
  await page.getByRole('button',{name:'Ask',exact:true}).click();
  const reportPreview = page.locator('.report-inline-preview');
  await reportPreview.waitFor();
  const previewUrl = new URL(await reportPreview.getAttribute('src'), page.url());
  if (!previewUrl.pathname.endsWith('/trial') || previewUrl.searchParams.get('campus') !== 'North') {
   throw Error('Embedded report did not keep the selected campus');
  }
  await page.frameLocator('.report-inline-preview').getByRole('heading',{name:'Trial Balance',exact:true}).first().waitFor();
  await check('inline Trial Balance');

  await page.locator('.bottom-nav').getByRole('link',{name:'Reports',exact:true}).click();
  if(await page.getByRole('button',{name:'Favourite: Active Students',exact:true}).getAttribute('aria-pressed')!=='true')await page.getByRole('button',{name:'Favourite: Active Students',exact:true}).click();await page.waitForLoadState('networkidle');if(await page.getByRole('button',{name:'Favourite: Active Students',exact:true}).getAttribute('aria-pressed')!=='true')throw Error('favourite was not saved');
  if(await page.getByRole('button',{name:'Pin to Home: Active Students',exact:true}).getAttribute('aria-pressed')!=='true')await page.getByRole('button',{name:'Pin to Home: Active Students',exact:true}).click();await page.waitForLoadState('networkidle');await page.reload();if(await page.getByRole('button',{name:'Pin to Home: Active Students',exact:true}).getAttribute('aria-pressed')!=='true')throw Error('pin lost after refresh');
  await page.getByRole('button',{name:'Favourites',exact:true}).click();if(!(await page.locator('[data-favourite=yes]').count()))throw Error('no saved favourite');await page.getByRole('button',{name:'Show all reports',exact:true}).click();
  await page.locator('.bottom-nav').getByRole('link',{name:'Approvals',exact:true}).click();await page.waitForURL('**/owner-app/approvals?*');await page.getByRole('link',{name:'Employees',exact:true}).click();await page.locator('.segmented').getByRole('link',{name:/Approved/}).click();await check('approval filters');await page.screenshot({path:`${output}/approvals-${width}.png`});
  await page.locator('.bottom-nav').getByRole('link',{name:'Connect',exact:true}).click();await page.waitForURL('**/owner-app/connect?*');await check('connect');await page.screenshot({path:`${output}/connect-${width}.png`});
  await page.getByRole('link',{name:/Reminders & To-dos/}).click();await page.locator('input[name=text]').fill('Fictional browser follow-up');await page.getByRole('button',{name:'Add reminder',exact:true}).click();await page.waitForLoadState('networkidle');if(!(await page.textContent('body')).includes('Fictional browser follow-up'))throw Error('reminder missing');
  await page.getByRole('link',{name:'Notifications',exact:true}).click();await page.waitForLoadState('networkidle');await check('notifications');await Promise.all([page.waitForNavigation({waitUntil:'networkidle'}),page.getByRole('button',{name:'Mark displayed as read'}).click()]);
  await page.getByRole('link',{name:'Profile and settings'}).click();await page.getByRole('link',{name:'Users & Privileges',exact:true}).click();const frame=page.frameLocator('iframe');await frame.locator('body').waitFor();if(await frame.locator('.app-header').isVisible())throw Error('desktop navigation visible in detail');await check('detail');
  console.log(`PASS Owner ${width}px: real login, campus switch, saved pin/favourite, approval filters, reminders, notifications and compact detail`);await context.close();
 }
 await browser.close();
})().catch(async e=>{console.error(e);if(activePage&&!activePage.isClosed()){try{await activePage.screenshot({path:output+'/failure.png'});fs.writeFileSync(output+'/failure.html',await activePage.content());}catch{}}process.exit(1)});
