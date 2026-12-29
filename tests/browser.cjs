// Optional smoke test. Run from the checkout root with Playwright available.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {chromium} = require('playwright');

async function run() {
  const cache = fs.mkdtempSync(path.join(os.tmpdir(), 'atlas-test-'));
  const src = 'examples/tickets/review.py';
  const original = fs.readFileSync(src);
  const server = spawn(process.env.PYTHON || 'python',
    ['-m', 'atlas', '--port', '0', '--cache', cache], {stdio: ['ignore','pipe','inherit']});
  let browser;
  try {
    const url = await new Promise((resolve, reject) => {
      server.stdout.once('data', chunk => resolve(chunk.toString().trim()));
      server.once('error', reject);
      server.once('exit', () => reject(Error('Cannot start workbench')));
    });
    browser = await chromium.launch({executablePath: process.env.BROWSER_PATH || undefined});
    const page = await browser.newPage({viewport: {width: 1500, height: 910}});
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    page.setDefaultTimeout(6000);
    const $ = sel => page.locator(sel);
    await page.goto(url);
    await $('#signature').waitFor();
    assert.match(await $('#contract').textContent(), /Ticket/);
    assert.match(await $('#contract').textContent(), /PermissionError/);
    assert.match(await $('#signature').textContent(), /review_ticket/);
    assert.equal(await $('.node').count(), 8);
    assert.equal(await $('.edge').count(), 8);
    await $('#registry').click();
    await $('#registrySearch').fill('set_status');
    await $('#registryList button').filter({hasText:'set_status'}).click();
    await $('#registryDetail').getByText(/Ticket/).first().waitFor();
    await $('#libraryClose').click();
    if (process.env.ATLAS_SCREEN) await page.screenshot({path: process.env.ATLAS_SCREEN});
    await $('.edge[data-line="10"]').click();
    await $('.marked').waitFor();
    assert.match(await $('.marked').textContent(), /approve_ticket/);
    await $('#note').fill('对照了通过分支');
    await $('#verify').click();
    await page.getByText('已核验', {exact:true}).first().waitFor();
    await page.reload();
    await $('#note').waitFor();
    assert.equal(await $('#note').inputValue(), '对照了通过分支');
    await $('#depth').selectOption('1');
    await page.waitForFunction(() => document.querySelectorAll('.node').length === 6);
    await $('#plan').click();
    await $('.edge[data-line="10"]').click();
    await $('#via').selectOption("actions.py::notify");
    await $('#insertStatus[data-status="review"]').waitFor();
    await $('#insertCheck select[data-port="target.ticket"]').selectOption('result');
    await $('#insertStatus[data-status="blocked"]').waitFor();
    assert.ok(await $('#insert').isDisabled());
    assert.match(await $('#insertCheck').textContent(), /类型冲突/);
    if (process.env.ATLAS_CONFLICT) await page.screenshot({path: process.env.ATLAS_CONFLICT});
    await $('#insertCheck select[data-port="target.ticket"]').selectOption('arg.0');
    await $('#insertStatus[data-status="review"]').waitFor();
    await $('#insert').click();
    await $('#impactSummary').waitFor();
    assert.match(await $('#impactSummary').textContent(), /ticket.outbox/);
    await $('#impactSummary > summary').click();
    assert.match(await $('#impactSummary').textContent(), /set_status/);
    assert.equal(await $('.edge').count(), 5);
    await $('#preview').click();
    assert.equal(await $('.edge').count(), 6);
    assert.equal(await $('.edge.proposed').count(), 2);
    await page.getByText(/同一目标有多处调用/).waitFor();
    if (process.env.ATLAS_PREVIEW) {
      await $('#toast').waitFor({state:'hidden'});
      await page.screenshot({path: process.env.ATLAS_PREVIEW});
    }
    await $('#preview').click();
    assert.equal(await $('.edge').count(), 5);
    await $('#module').fill('audit');
    await $('#move').click();
    await $('.remove').first().click();
    await $('#operationStatus[data-status=blocked]').waitFor();
    assert.ok(await $('#applyOperation').isDisabled());
    await $('#libraryClose').click();
    await page.getByText('新增调用与参数映射').click();
    await page.getByLabel('调用方',{exact:true}).selectOption('actions.py::reject_ticket');
    await page.getByLabel('被调函数',{exact:true}).selectOption('actions.py::notify');
    await $('#add').click();
    await $('#impactSummary').waitFor();
    const download = async sel => {
      const pending = page.waitForEvent('download');
      await $(sel).click();
      return fs.readFileSync(await (await pending).path(), 'utf8');
    };
    const report = await download('#report');
    for(const term of ['audit', '移除', '新增', 'flowchart LR', '副作用', '下游', '1 跳',
      'PermissionError', '未解析调用', '插入', 'notify(ticket)', '原图', '参数绑定', '影响分析',
      'ticket.outbox', 'target.ticket', 'set_status']) assert.ok(report.includes(term),term);
    assert.equal(report.match(/flowchart LR/g).length,2);
    if (process.env.ATLAS_REPORT) fs.writeFileSync(process.env.ATLAS_REPORT,report);
    assert.equal(await $('.edge').count(), 5);
    assert.match(await download('#mermaid'), /approve_ticket/);
    page.on('dialog', dialog => dialog.accept());
    await $('#reset').click();
    await $('.edge[data-line="10"]').click();
    await $('#replaceNode').click();
    await $('#replacement').selectOption('actions.py::set_status');
    await $('#operationStatus[data-status=blocked]').waitFor();
    await $('#template').selectOption("ticket.status");
    await $('#adapterSource').selectOption("input.ticket");
    await $('#adapterPort').selectOption('status');
    await $('#operationStatus[data-status=review]').waitFor();
    await $('#applyOperation').click();
    await $('#impactSummary').waitFor();
    await $('#preview').click();
    await $('.node.adapter').waitFor();
    if (process.env.ATLAS_ADAPTER) {
      await $('#toast').waitFor({state:'hidden'});
      await page.screenshot({path:process.env.ATLAS_ADAPTER});
    }
    await $('#versions').click();
    await $('#versionName').fill('工单适配草案');
    await $('#saveVersion').click();
    await $('#versionList option[value="1"]').waitFor({state:'attached'});
    await page.reload();
    await $('#signature').waitFor();
    await $('#versions').click();
    await $('#versionList').selectOption('1');
    await $('#restoreVersion').click();
    await $('.node.adapter').waitFor();
    assert.match(await download('#report'),/ticket.status/);
    await $('#undo').click();
    await $('.node.adapter').waitFor({state:'detached'});
    assert.equal(await $('.edge').count(),5);
    await $('#reset').click();
    await $('.edge[data-line="10"]').click();
    await $('#unplugNode').click();
    await $('#operationStatus[data-status=review]').waitFor();
    await $('#applyOperation').click();
    await $('#impactSummary').waitFor();
    assert.match(await download('#report'),/approved/);
    await $('#inspect').click();
    await $('.node').filter({hasText:'approve_ticket'}).click();
    await page.waitForFunction(() => document.querySelector('#signature')?.textContent.startsWith('approve_ticket'));
    const requests = [];
    await page.route('**/api/graph', async route => {
      const {key,direction} = route.request().postDataJSON();
      requests.push([key,direction]);
      if (requests.length === 1) await new Promise(resolve => setTimeout(resolve,300));
      await route.continue();
    });
    const incoming = page.waitForResponse(r => r.url().endsWith('/api/graph')
      && r.request().postDataJSON().direction === 'in');
    const outgoing = page.waitForResponse(r => r.url().endsWith('/api/graph')
      && r.request().postDataJSON().direction === 'out');
    await $('#refocus').click();
    await $('#direction').selectOption('in');
    await Promise.all([incoming, outgoing]);
    assert.deepEqual(requests.slice(-2),[['actions.py::approve_ticket','out'],['actions.py::approve_ticket','in']]);
    await page.waitForFunction(() => document.querySelector('#focus').textContent === 'approve_ticket'
      && document.querySelector('#graph').textContent.includes('review_ticket'));
    await $('#query').fill('海洋气压预测');
    await $('#query').press('Enter');
    await $('#empty').waitFor();
    assert.equal(await $('.node').count(), 0);
    await $('#mode').selectOption('graph');
    await $('#query').fill('发件箱');
    await $('#query').press('Enter');
    await $('.hit').filter({hasText:'上游'}).first().waitFor();
    await $('#registry').click();
    await $('#fieldEditor summary').click();
    await $('#recordType').fill('Ticket');
    await $('#fieldName').fill('priority');
    await $('#fieldType').fill('str');
    await $('#registerField').click();
    await $('#library').waitFor({state:'hidden'});
    await $('#registry').click();
    await $('#fieldEditor summary').click();
    await $('#fieldEditor').getByText(/Ticket.priority/).waitFor();
    await $('#libraryClose').click();
    assert.deepEqual(fs.readFileSync(src), original);
    assert.deepEqual(errors, []);
    console.log('PASS · browser smoke ·', browser.version());
  } finally {
    if (browser) await browser.close();
    if (server.exitCode === null && !server.signalCode && server.pid) {
      const done = once(server, 'exit');
      server.kill();
      await done;
    }
    fs.rmSync(cache, {recursive:true, force:true});
  }
}
run().catch(e => { console.error(e); process.exitCode = 1; });
