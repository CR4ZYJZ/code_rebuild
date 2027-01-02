// Offline end-to-end tests for the source client. Use a fresh cache, never the user's history.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

async function run() {
  const parent = fs.mkdtempSync(path.join(os.tmpdir(), 'atlas-window-'));
  const cache = path.join(parent, 'cache');
  const out = 'output/playwright';
  fs.mkdirSync(out,{recursive:true});
  const file = 'examples/tickets/review.py', before = fs.readFileSync(file);
  const server = spawn(process.env.PYTHON || 'python', ['-B','-m','atlas.desktop','--cache',cache],
    {stdio:['ignore','pipe','inherit']});
  let browser, page;
  try {
    const url = await new Promise((resolve,reject) => {
      server.stdout.once('data', s => resolve(String(s).trim()));
      server.once('exit', () => reject(Error('Cannot start client')));
    });
    browser = await chromium.launch({executablePath:process.env.BROWSER_PATH || undefined});
    page = await browser.newPage({viewport:{width:1480,height:910},locale:'zh-CN'});
    const $ = selector => page.locator(selector);
    const errors = [];
    page.setDefaultTimeout(9500);
    page.on('pageerror',e => errors.push(e.message));
    page.on('console',m=>{if(m.type()==='error')errors.push(m.text().slice(0,180));});
    await page.route('**/*', r => {
      if (new URL(r.request().url()).origin === new URL(url).origin) return r.continue();
      errors.push('Nonlocal request'); return r.abort();
    });
    assert.equal((await page.goto(url)).status(),200);
    await $('#sourceName').filter({hasText:'review_ticket'}).waitFor();
    assert.equal(await $('.fn').count(),8);
    assert.equal(await $('.site').count(),8);
    assert.match(await $('#question').inputValue(),/工单审核流程/);
    await page.screenshot({path:out+'/desktop.png'});
    await $('#privacyOpen').click({timeout:2000});
    await $('#dialogBody').filter({hasText:'未运行目标项目'}).waitFor();
    assert.equal(await $('#advicePreview').count(),0);
    assert(await $('#dialogBody').getByText('DEEPSEEK_API_KEY',{exact:true}).isVisible());
    await page.screenshot({path:out+'/desktop-privacy.png'});
    await $('#closeDialog').click();
    for (const [width,height] of [[1200,740],[1010,680],[1680,960]]) {
      await page.setViewportSize({width,height});
      await $('#fit').click();
      assert.equal(await page.locator('body').evaluate(e=>e.scrollWidth<=e.clientWidth),true);
      assert(parseInt(await $('#scale').textContent())>=80, 'compact cards stay legible');
      const canvas=await $('#board').boundingBox();
      for(const b of await $('.fn').all()){
        const r=await b.boundingBox();
        assert(r.x>=canvas.x-1 && r.y>=canvas.y-1 && r.x+r.width<=canvas.x+canvas.width+1 &&
          r.y+r.height<=canvas.y+canvas.height+1, 'graph fits');
      }
      if(width===1010)await page.screenshot({path:out+'/desktop-compact.png'});
    }
    assert.equal(await $('#branches').evaluate(e=>e.scrollWidth<=e.clientWidth),true,'ticket outcomes fit');
    await $('.site[data-line="10"]').click();
    await $('#code .hit').filter({hasText:'approve_ticket'}).waitFor();
    await $('#branches button').first().click();
    await $('#code .hit').filter({hasText:'approve_ticket'}).waitFor();
    await $('.fn[data-key="actions.py::approve_ticket"] .fold').click();
    assert.equal(await $('.fn').count(),8,'join still reachable from rejection');
    await $('.fn[data-key="actions.py::reject_ticket"] .fold').click();
    assert.equal(await $('.fn').count(),7);
    await $('#expandAll').click();
    await $('.fn[data-key="access.py::check_permission"] .fold').click();
    assert.equal(await $('.fn').count(),7);
    await $('.fn[data-key="access.py::check_permission"] .fold').click();
    assert.equal(await $('.fn').count(),8);
    await $('#tab-reason').click();
    await $('#reason').filter({hasText:'校验源码'}).waitFor();
    await $('#compareEvidence').click();
    await $('#comparison').filter({hasText:'首位一致'}).waitFor();
    assert.equal(await $('#comparison .candidate').count(),2);
    await $('#compareEvidence').click();
    await $('#evidenceMode').filter({hasText:'已存模型证据'}).waitFor();
    await $('#comparison').filter({hasText:'首位一致'}).waitFor();
    await $('#layerInfo').click();
    await $('#dialogBody').filter({hasText:'8 个函数'}).waitFor();
    await $('#closeDialog').click();
    await page.screenshot({path:out+'/desktop-reason.png'});
    await $('#facet-business').click();
    await $('#tree .leaf').first().click();
    await $('#tree .leaf[data-key="actions.py::notify"]').click();
    await $('#sourceName').filter({hasText:'notify'}).waitFor();
    await $('#facet-module').click();
    await $('#tree .leaf').filter({hasText:'access.py'}).first().click();
    await $('#tree .leaf').filter({hasText:'access.py'}).first().click();
    await $('#tree .leaf[data-key="access.py::read_roles"]').waitFor();
    await $('#layerInfo').click();
    await $('#dialogBody').filter({hasText:'2 个函数'}).waitFor();
    await $('#jumpEntry').click();
    await $('#sourceName').filter({hasText:'check_permission'}).waitFor();
    await $('#scopeHome').click();
    async function ask(q){
      await $('#question').fill(q);
      await $('#submit').click();
      await $('#flowTitle').filter({hasText:q}).waitFor();
    }
    await ask('read_roles');
    await $('#sourceName').filter({hasText:'read_roles'}).waitFor();
    await $('#traceIn').click();
    await $('#flowStats').filter({hasText:'3 个函数'}).waitFor();
    await ask('review_ticket → read_roles');
    assert.equal(await $('.site.route').count(),2);
    await ask('火星深海地质');
    await $('#empty').filter({hasText:'证据'}).waitFor();
    await $('#historyOpen').click();
    await $('#dialogs button').filter({hasText:'工单审核流程'}).first().click();
    await $('#sourceName').filter({hasText:'review_ticket'}).waitFor();
    await $('#reportOpen').click();
    await $('#toggleReplay').click();
    await $('#evidenceMode').filter({hasText:'静态语义索引'}).waitFor();
    await $('#sourceName').filter({hasText:'review_ticket'}).waitFor();
    await $('#facet-business').click();
    await $('#tree .leaf').first().click();
    await $('#scope').filter({hasText:'工单审核流程'}).waitFor();
    await $('#tab-move').click();
    await $('#reviewLabel').fill('审核与外联');
    await $('#reviewWhy').fill('核对三份工单模块的调用关系');
    // A response to old selections must not be confirmable once the form has changed.
    let captured,release;
    const entered=new Promise(done=>captured=done);
    const allow=new Promise(done=>release=done);
    const pending=page.waitForResponse(r=>r.url().endsWith('/api/curation_preview'));
    await page.route('**/api/curation_preview',async route=>{
      const response=await route.fetch();
      captured();await allow;
      await route.fulfill({response});
    },{times:1});
    await $('#reviewPlan').click();
    await entered;
    await $('#reviewWhy').fill('已修改核验理由');
    release();
    await (await pending).finished();
    await page.evaluate(()=>new Promise(ok=>requestAnimationFrame(()=>requestAnimationFrame(ok))));
    assert.equal(await $('#approveGroup').count(),0,'stale review must not appear');
    await $('#reviewPlan').click();
    await $('#approveGroup').click();
    await $('#createCopy').waitFor();
    assert.match(await $('#scope').textContent(),/审核与外联/);
    await page.screenshot({path:out+'/desktop-relocate.png'});
    await $('#createCopy').click();
    await $('#move').filter({hasText:'隔离副本已生成'}).waitFor();
    await $('#runGuide').click({timeout:2000});
    assert.equal(await $('#copyRehearsal').isDisabled(),true);
    await $('#runtimeImage').fill('sha256:'+'a'.repeat(64));
    assert.equal(await $('#copyRehearsal').isEnabled(),true);
    const cmd=await $('#prepareCommand').textContent();
    assert.match(cmd,/atlas\.rehearsal/);
    assert.doesNotMatch(cmd,/--approve/);
    await $('#closeDialog').click();
    assert.equal(fs.readdirSync(path.join(cache,'sandboxes')).length,1);
    assert.deepEqual(fs.readFileSync(file),before);
    await $('#refreshDesk').click();
    await $('#sourceName').filter({hasText:'review_ticket'}).waitFor();
    await $('#classic').click();
    await $('#project').filter({hasText:'tickets'}).waitFor();
    await $('#backDesk').click();
    await $('#sourceName').filter({hasText:'review_ticket'}).waitFor();
    // Exercise the real board with a short route, a longer join, and a cycle.
    const joins=await page.evaluate(async()=>{
      const {Board}=await import('/board.js');
      const board=new Board(()=>{});
      return ['out','in','both'].map(direction=>{
        const nodes=['root','A','B','C','X','Y'].map((id,i)=>({
          id,level:[0,1,1,2,2,3][i],line:i+1,path:'fixture.py',title:id,name:id
        }));
        const edges=[['root','A'],['root','B'],['A','X'],['B','C'],['C','X'],['X','Y'],['Y','X']]
          .map(([a,b],order)=>{
            const reverse=direction==='in'||(direction==='both'&&[1,3,4].includes(order));
            return {order,source:reverse?b:a,target:reverse?a:b,line:order+10,condition:order===4?'flag':''};
          });
        if(direction==='both')edges.pop(); // Y requires a direction change after folding A.
        board.show({key:'root',direction,nodes,edges,path:[]});
        const fold=id=>document.querySelector('.fn[data-key="'+id+'"] .fold').click();
        fold('A');
        const visible=Array.from(document.querySelectorAll('.fn'),n=>n.dataset.key).sort();
        const lines=Array.from(document.querySelectorAll('.site'),n=>Number(n.dataset.line)).sort();
        const x=id=>board.positions.get(id)?.x;
        const moved=direction==='out'?x('X')>x('C'):x('X')<x('C');
        const branches=document.querySelectorAll('#branches button').length;
        fold('B');
        const hidden=!board.positions.has('X');
        document.getElementById('expandAll').click();
        return {visible,lines,moved,branches,hidden,restored:board.positions.size};
      });
    });
    for(const [index,join] of joins.entries()){
      assert.deepEqual(join.visible,index===2?['A','B','C','X','root']:['A','B','C','X','Y','root']);
      // In "both", A→X still appears on the upstream path root←B←C←X←A.
      // Y remains hidden because reaching it here would switch direction at X.
      assert.deepEqual(join.lines,index===2?[10,11,12,13,14]:[10,11,13,14,15,16]);
      assert(join.moved && join.hidden && join.branches===1 && join.restored===6);
    }
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({browser:browser.version(),functions:8,edges:8,windows:4,unequalJoins:joins.length,
      selection:true,fold:true,history:true,route:true,scope:true,isolated:1,sourceUnchanged:true,errors}));
  } catch (e) {
    if (page) {
      await page.screenshot({path:out+'/last-error.png'});
      console.error((await page.locator('body').innerText()).slice(-370));
    }
    throw e;
  } finally {
    if (browser) await browser.close();
    server.kill();
  }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
