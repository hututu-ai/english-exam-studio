const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { pathToFileURL } = require('node:url');

async function checkDictionary(page, lessonUrl, exportFile) {
  const requests = [];
  const errors = [];
  const delayed = new Map();
  let offline = false;
  page.on('pageerror', error => errors.push(error.message));
  await page.route(/^https:\/\//, async route => {
    const url = new URL(route.request().url());
    const term = decodeURIComponent(url.pathname.split('/').pop());
    requests.push({term, host: url.hostname});
    assert.equal(route.request().method(), 'GET');
    assert.equal(url.search, '');
    if (offline) return route.abort();
    if (term === 'unknownword' && url.hostname === 'en.wiktionary.org') return route.fulfill({status: 404, body: ''});
    if (delayed.has(term)) await delayed.get(term);
    const definitions = [{definition: 'Test definition for ' + term}];
    const entry = {partOfSpeech: 'noun', definitions};
    return route.fulfill({json: url.hostname === 'en.wiktionary.org' ? {en: [entry]} : [{meanings: [entry]}]});
  });
  await page.goto(lessonUrl);
  await page.waitForFunction(() => window.__lessonReady);
  assert.equal(requests.length, 0, 'opening a lesson must not contact a dictionary');
  const quick = word => page.evaluate(w => showQuick(w, {left: 30, top: 50, bottom: 80}), word);
  const waitFor = (id, text) => page.waitForFunction(([id, value]) => document.getElementById(id)?.textContent.includes(value), [id, text]);

  let release;
  delayed.set('repair', new Promise(resolve => {release = resolve}));
  await quick('repair');
  await waitFor('quickBody', '本篇');
  await page.locator('[data-action="quickFull"]').click();
  await waitFor('dictResult', '离线');
  release();
  await waitFor('onlineResult', 'Test definition for repair');
  assert.equal(requests.filter(r => r.term === 'repair').length, 1, 'quick-to-full should share the pending lookup');
  await page.locator('[data-close="dictDialog"]').click();

  await quick('unknownword');
  await waitFor('quickOnlineResult', 'Test definition for unknownword');
  await quick('unknownword');
  await waitFor('quickOnlineResult', 'Test definition for unknownword');
  assert.deepEqual(requests.filter(r => r.term === 'unknownword').map(r => r.host), ['en.wiktionary.org','api.dictionaryapi.dev']);
  let unblock;
  delayed.set('obsolete', new Promise(resolve => {unblock = resolve}));
  const oldRequested = page.waitForRequest(request => request.url().endsWith('/obsolete'));
  await quick('obsolete');
  await oldRequested;
  await quick('newword');
  await waitFor('quickOnlineResult', 'Test definition for newword');
  unblock();
  assert.doesNotMatch(await page.locator('#quickOnlineResult').textContent(), /obsolete/);
  await page.locator('[data-action="closeQuick"]').click();

  // Both single clicks and the text-selection menu use the same online preference.
  await page.evaluate(() => {
    const s = sections.get('A'), p = s.paragraphs[0], phrase = 'repair corner';
    v10OpenSelection({sid: s.id, pid: p.id, start: p.text.indexOf(phrase), end: p.text.indexOf(phrase)+phrase.length, quote: phrase});
  });
  await waitFor('selectionOnlineResult', 'Test definition for repair corner');
  await page.locator('[data-v10="closeSelection"]').click();
  const beforeSentence = requests.length;
  await page.evaluate(() => lookup('This selection contains more than six separate words',false));
  assert.equal(await page.locator('#onlineLookup').isDisabled(), true);
  assert.equal(requests.length, beforeSentence);
  offline = true;
  await page.locator('#dictSearchInput').fill('library');
  await page.locator('#dictSearchForm button').click();
  await waitFor('dictResult', '离线');
  await waitFor('onlineResult', '暂未连通');
  offline = false;
  await page.locator('#onlineLookup').click();
  await waitFor('onlineResult', 'Test definition for library');
  const auto = page.locator('#dictDialog [data-online-auto]');
  await auto.uncheck();
  const count = requests.length;
  await page.reload();
  await quick('teacher');
  assert.equal(requests.length, count, 'disabled automatic lookup must survive reload');
  await page.locator('[data-action="quickFull"]').click();
  assert.equal(await auto.isChecked(), false);
  assert.equal(requests.length, count);
  await page.locator('#onlineLookup').click();
  await waitFor('onlineResult', 'Test definition for teacher');
  const beforeExport = requests.length;
  await page.locator('[data-close="dictDialog"]').click();
  const download = page.waitForEvent('download');
  await page.evaluate(() => exportPortableLesson());
  const exported = await download;
  await exported.saveAs(exportFile);
  await page.goto(pathToFileURL(exportFile).href);
  await page.waitForFunction(() => window.__lessonReady);
  await quick('portable');
  await page.locator('[data-action="quickFull"]').click();
  assert.equal(await auto.isChecked(), false);
  assert.equal(requests.length, beforeExport);
  assert.deepEqual(errors, []);
}

module.exports = {checkDictionary};
if (require.main === module) {
  (async () => {
    const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
    const browser = await chromium.launch({headless:true,...(process.env.CHROMIUM_PATH ? {executablePath:process.env.CHROMIUM_PATH} : {})});
    const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'classroom-dictionary-'));
    try {
      const input = path.resolve(process.argv[2] || 'work/browser-output');
      const url = pathToFileURL(fs.statSync(input).isDirectory() ? path.join(input,'index.html') : input).href;
      await checkDictionary(await browser.newPage(), url, path.join(temp,'lesson.html'));
      console.log('Dictionary lookup, provider fallback, offline and portable preferences passed.');
    } finally {
      await browser.close();
      fs.rmSync(temp, {recursive:true,force:true});
    }
  })().catch(error => { console.error(error); process.exitCode = 1 });
}
