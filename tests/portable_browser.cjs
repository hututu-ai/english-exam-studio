async function openToolbar(p,id){const menu=p.locator('#'+id);if(await menu.count()&&!await menu.evaluate(e=>e.open))await menu.locator(':scope > summary').click()}
async function openSection(page,group,section){
 await page.locator(`[data-group="${group}"] .chapter-group-toggle`).click();
 await page.locator(`#chapterMenuFloat [data-nav="${section}"]`).click();
}
async function openLocationEditor(page){
 const card=page.locator('#q-36');
 if(!await card.locator('.analysis').isVisible())await card.locator('[data-action="answer"]').click();
 await card.locator('.question-secondary > summary').click();
 await card.locator('[data-v10="editQuestion"]').click();
 return page.locator('#v10QForm');
}
const teacherEvidence='Mia, a retired engineer, showed students how to repair a loose chair leg.';
const teacherClue='The corner opens every Saturday morning.';
async function checkTeacherLocations(page){
 const card=page.locator('#q-36');
 await card.locator('[data-action="locateQ"]').click();
 assert.equal(await page.locator('#S-p1 mark').innerText(),teacherEvidence);
 const clues=card.locator('[data-action="showClues"]');
 if(await clues.getAttribute('aria-pressed')!=='true')await clues.click();
 assert.match(await page.locator('#S-p2 .clue').innerText(),new RegExp('^'+teacherClue.replace('.','\\.')));
 assert.ok(await card.locator('.option .clue').count());
 assert.equal(await page.evaluate(()=>qmap.get('36').q.answer_status), 'sample');
}
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('fs'),path=require('path'),assert=require('assert');
(async()=>{let b;try{b=await chromium.launch({headless:true,...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{})});const ctx=await b.newContext({acceptDownloads:true});const p=await ctx.newPage();const errs=[];p.on('pageerror',e=>errs.push(e.message));const url='file://'+path.resolve(process.argv[2]||'output','index.html');await p.goto(url);await p.waitForTimeout(500);console.log('errors',errs);assert.deepEqual(errs,[]);
await p.route('https://api.dictionaryapi.dev/**',r=>r.fulfill({json:[{word:'unlistedword',meanings:[{partOfSpeech:'noun',definitions:[{definition:'A controlled dictionary test.'}]}]}]}));
await p.route('https://en.wiktionary.org/**',r=>r.fulfill({status:404,body:'not found'}));
await p.evaluate(()=>showQuick('unlistedword',{left:40,top:100,bottom:120},document.querySelector('.source-text')));await p.waitForFunction(()=>document.querySelector('#quickOnlineResult')?.textContent.includes('A controlled dictionary test.'));await p.locator('[data-action=closeQuick]').click();
await p.locator('#transcript-L1 > summary').click();await p.locator('[data-edit-blanks]').click();await p.locator('.blank-token:not(.is-blank)').first().click();await p.locator('#saveTeacherBlanks').click();assert.equal(await p.evaluate(()=>sections.get('L1').blanks.length),2);
await p.reload();assert.equal(await p.evaluate(()=>sections.get('L1').blanks.length),2);
assert(await p.evaluate(()=>{try{checkedTeacherBlanks(sections.get('L1'),[{paragraph_id:'L1-p1',start:9999,end:10000,quote:'x'}]);return false}catch{return true}}));
await p.evaluate(()=>{saveSession();const record=JSON.parse(localStorage.getItem(saveKey));applyTeacherBlanks({L1:[]});restoreRecord(record)});assert.equal(await p.evaluate(()=>sections.get('L1').blanks.length),2);

await openSection(p,'seven','S');
const form=await openLocationEditor(p);
const evidence=form.locator('[data-evidence-locations] .v10-location');
await evidence.locator('[data-location-paragraph]').selectOption('S-p1');
await evidence.locator('[data-location-quote]').fill('A sentence which is not in this passage.');
await form.locator('[type="submit"]').click();
assert.match(await form.locator('[role="alert"]').innerText(),/逐字出现/);
await evidence.locator('summary').click();
await evidence.locator('[data-location-preview]').evaluate((textarea,quote)=>{
 const index=textarea.value.indexOf(quote);
 textarea.focus();
 textarea.setSelectionRange(index,index+quote.length);
},teacherEvidence);
await evidence.locator('[data-use-location-selection]').click();
assert.equal(await evidence.locator('[data-location-quote]').inputValue(),teacherEvidence);
const clue=form.locator('[data-clue-locations] .v10-location');
await clue.locator('[data-location-paragraph]').selectOption('S-p2');
await clue.locator('[data-location-quote]').fill(teacherClue);
await form.locator('[data-add-evidence]').click();
await evidence.last().locator('[data-location-paragraph]').selectOption('S-p2');
await evidence.last().locator('[data-location-quote]').fill(teacherClue);
await form.locator('[type="submit"]').click();
assert.ok(await form.isHidden());
await checkTeacherLocations(p);
await p.locator('#q-36 [data-action="evidence"]').click();
assert.equal(await p.locator('#S-p2 mark').innerText(),teacherClue+'1');
await p.reload();
await checkTeacherLocations(p);
const revision=await p.evaluate(()=>JSON.parse(localStorage.getItem(saveKey)));
const restore=await openLocationEditor(p);
await restore.locator('[data-v10="restoreQuestion"]').click();
assert.notEqual(await p.evaluate(()=>qmap.get('36').q.evidence[0].quote),teacherEvidence);
await p.evaluate(record=>restoreRecord(record),revision);
await checkTeacherLocations(p);
await openSection(p,'listening','L1');

await openToolbar(p,'displaySettings');await p.getByRole('slider',{name:'正文字号'}).press('End');
await p.reload();assert.equal(await p.locator('#fontSizeRange').inputValue(),'56');
const listeningSizes=await p.evaluate(()=>['.listening-view .stem','.listening-view .option','.listen-transcript .ptext'].map(selector=>parseFloat(getComputedStyle(document.querySelector(selector)).fontSize)));
assert(listeningSizes.every(size=>size>=50),JSON.stringify(listeningSizes));
await p.evaluate(()=>lookup('corner',false));
const definition=p.locator('#dictResult .dict-meaning p').first();
const definitionSize=await definition.evaluate(el=>parseFloat(getComputedStyle(el).fontSize));
assert.equal(definitionSize,56);
await p.locator('#dictEnlarge').click();
assert(await definition.evaluate(el=>parseFloat(getComputedStyle(el).fontSize))>definitionSize);
await p.locator('#dictDialog [data-close]').click();
await p.locator('#quickAnswers').click();
assert.equal(await p.locator('.answer-tile .answer-value').first().evaluate(el=>getComputedStyle(el).fontSize),'56px');
await p.locator('#quickAnswersDialog [data-close]').click();

await openToolbar(p,'displaySettings');await p.locator('#fontFamilySelect').selectOption('times');assert.equal(await p.locator('body').getAttribute('data-lesson-font'),'times');await p.locator('#audio-L1').evaluate(audio=>{audio.muted=true});await p.locator('[data-action=playListening][data-sid=L1]').click();await p.waitForFunction(()=>document.querySelector('#audio-L1').currentTime>0,undefined,{timeout:8000});await p.locator('.listen-play').first().click();
const dl=p.waitForEvent('download');await openToolbar(p,'lessonMore');await p.locator('#exportPortableLesson').click();const d=await dl;const dest=path.resolve(process.argv[2]||'output','..','standalone.html');await d.saveAs(dest);
const isolated=await b.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});const phone=await isolated.newPage();phone.on('pageerror',e=>errs.push(e.message));await phone.goto('file://'+dest);assert.equal(await phone.evaluate(()=>sections.get('L1').blanks.length),2);assert.equal(await phone.locator('#fontFamilySelect').inputValue(),'times');assert.equal(await phone.locator('#fontSizeRange').inputValue(),'56');await phone.locator('#audio-L1').evaluate(audio=>{audio.muted=true});await phone.locator('[data-action=playListening][data-sid=L1]').tap();await phone.waitForFunction(()=>document.querySelector('#audio-L1').currentTime>0,undefined,{timeout:8000});assert(await phone.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth));await openToolbar(phone,'displaySettings');await phone.locator('#boardMode').tap();assert(await phone.locator('body').evaluate(e=>e.classList.contains('touch-board')));
assert.equal(await phone.locator('#fontSizeRange').inputValue(),'56');
await openSection(phone,'seven','S');
await checkTeacherLocations(phone);
await openSection(phone,'listening','L1');
assert(await phone.locator('#section-L1 .stem').first().evaluate(el=>parseFloat(getComputedStyle(el).fontSize)>=50),'whiteboard mode must honor the selected projection size');
assert.deepEqual(errs,[]);
for(const size of [{width:390,height:844},{width:820,height:1180},{width:1920,height:1080}]){
 await phone.setViewportSize(size);
 assert(await phone.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth));
 assert(await phone.locator('#projectSource').isVisible());
 assert.equal(await phone.locator('#section-L1 .listen-content').evaluate(el=>getComputedStyle(el).display),'block');
 assert.equal(await phone.locator('#questions-L1').evaluate(el=>getComputedStyle(el).overflowY),'visible');
}
await phone.locator('#projectSource').tap();
await phone.waitForFunction(()=>{const transcript=document.querySelector('#transcript-L1');const top=transcript.getBoundingClientRect().top;return transcript.open&&top>=0&&top<180});
await phone.locator('#projectQuestions').tap();
await phone.waitForFunction(()=>{const top=document.querySelector('#questions-L1').getBoundingClientRect().top;return top>=0&&top<230});
await phone.screenshot({path:path.resolve(process.argv[2]||'output','projection-listening.png')});
await phone.locator('[data-group="reading"] .chapter-group-toggle').tap();
await phone.locator('#chapterMenuFloat [data-nav="A"]').tap();
assert.equal(await phone.locator('#section-A .workspace-main').evaluate(el=>getComputedStyle(el).display),'block');
await phone.locator('#projectQuestions').tap();
await phone.waitForFunction(()=>{const top=document.querySelector('#section-A .teaching-tabs').getBoundingClientRect().top;return top>=0&&top<180});
await phone.locator('#section-A [data-action="answer"][data-qid="21"]').tap();
assert(await phone.locator('#q-21 .analysis-panel').first().isVisible());
await phone.screenshot({path:path.resolve(process.argv[2]||'output','projection-reading.png')});
await openToolbar(phone,'displaySettings');
const sizeSlider=phone.getByRole('slider',{name:'正文字号'});
await sizeSlider.press('Home');
for(let i=18;i<28;i++)await sizeSlider.press('ArrowRight');
assert.equal(await sizeSlider.inputValue(),'28');
assert.equal(await phone.locator('#section-A .workspace-main').evaluate(el=>getComputedStyle(el).display),'grid');
assert(await phone.locator('#projectSource').isHidden());
assert.deepEqual(errs,[]);
console.log('PASS blank edit/reload/export; offline audio; projection reflow and jumps; regular split layout restored');}finally{if(b)await b.close()}})().catch(e=>{console.error(e);process.exit(1)});
