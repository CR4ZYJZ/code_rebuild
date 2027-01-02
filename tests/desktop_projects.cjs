// Exercise the shipped Python runtime through the shared offline UI, in declared order.
// Arguments: extracted CodeAtlas directory, pinned desktop run, new local output directory.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {createHash}=require('node:crypto');
const [app,cohort,out]=process.argv.slice(2).map(p=>path.resolve(p));
const read=p=>JSON.parse(fs.readFileSync(p,'utf8'));
const digest=p=>createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const root=path.resolve('.local',path.basename(cohort));
const release=read(path.join(app,'build.json'));
const manifest=read(path.join(cohort,'manifest.json'));
const source=read(path.join(cohort,'raw.json'));
const latest=read(path.join(cohort,'summary.json'));
const python=path.join(app,'runtime/python.exe');

async function start(project){
  const env={PYTHONHOME:'unavailable',PYTHONPATH:'unavailable',PATH:path.join(process.env.SystemRoot,'System32')};
  for(const k of ['USERPROFILE','SYSTEMROOT','WINDIR','TEMP','TMP'])env[k]=process.env[k];
  const dir=path.join(root,project,'source');
  const server=spawn(python,['-I','-B','-u','-X','utf8','-m','atlas.desktop',dir,
    '--port','0','--cache',path.join(out,'caches',project)],{env,windowsHide:true,cwd:out,stdio:['ignore','pipe','inherit']});
  try{
    const url=await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(Error('Server startup timed out')),720000);
      server.stdout.once('data',buf=>{clearTimeout(timer);resolve(buf.toString().trim());});
      server.once('exit',()=>{clearTimeout(timer);reject(Error('Source server stopped'));});
    });
    return {url,server};
  }catch(error){server.kill();throw error;}
}

async function trial(browser,project){
  const t=Date.now();
  const index=source[project];
  const question=index.rows[0].query;
  const {url,server}=await start(project);
  const msStart=Date.now()-t;
  let page;
  try{
    page=await browser.newPage({viewport:{width:1480,height:910},locale:'zh-CN'});
    page.setDefaultTimeout(720000);
    const errors=[];
    const $=s=>page.locator(s);
    page.on('pageerror',e=>errors.push(e.message));
    page.on('console',e=>{if(e.type()==='error')errors.push(e.text().slice(0,130));});
    await page.route('**/*',r=>{
      if(new URL(r.request().url()).origin===new URL(url).origin)return r.continue();
      errors.push('Nonlocal request');return r.abort();
    });
    const ready=page.waitForResponse(r=>r.url().endsWith('/api/desk'));
    await page.goto(url);
    const overview=await (await ready).json();
    assert.equal(overview.stats.snapshot,index.snapshot);
    assert.equal(overview.layers.model,latest[project].model);
    await $('#sourceName').waitFor();
    const msReady=Date.now()-t;
    await $('#question').fill(question);
    const answer=page.waitForResponse(r=>r.url().endsWith('/api/investigate'));
    const citation=page.waitForResponse(r=>r.url().endsWith('/api/citation'));
    await $('#submit').click();
    const report=await (await answer).json();
    const {card,contract}=await (await citation).json();
    assert.equal(report.query,question);
    assert.equal(report.key,card.id);
    assert.equal(report.nodes[0].line,card.line);
    await $('#sourceName').filter({hasText:card.label}).waitFor();
    await $('#fit').click();
    assert.equal(await $('.fn').count(),report.nodes.length);
    assert.equal(await $('.site').count(),report.edges.length);
    assert.equal(await page.locator('body').evaluate(e=>e.scrollWidth<=e.clientWidth),true);
    const image=path.join(out,project+'.png');
    await page.screenshot({path:image});
    const extra={};
    if(project==='pandas'){
      assert.equal(card.line,880);
      extra.stubs=contract.overloads.map(o=>o.line);
      assert.deepEqual(extra.stubs,[631,690,750,810]);
      assert.equal(contract.decorated,true);
      assert(report.edges.some(e=>e.source===card.id&&e.target.endsWith('::_read')&&e.line===1026));
      await $('#overloads summary').click();
      assert.equal(await $('#overloads code').count(),4);
      await $('#source .risk').filter({hasText:'装饰器'}).waitFor();
      extra.concreteCalls=report.edges.filter(e=>e.source===card.id).map(e=>[e.target,e.line]);
    }
    const branch=report.edges[0];
    if(branch){
      const next=page.waitForResponse(r=>r.url().endsWith('/api/citation'));
      await page.locator('.site').first().press('Enter');
      const evidence=await (await next).json();
      const line=Number(await page.locator('.site').first().getAttribute('data-line'));
      const lines=evidence.lines.map(l=>l.line);
      assert(report.edges.some(e=>e.source===evidence.card.id&&line===e.line&&lines.includes(e.line)));
    }
    await $('#tab-reason').click();
    await $('#reason').filter({hasText:'校验源码'}).waitFor();
    if(project==='django'){
      await $('#compareEvidence').click();
      await $('#comparison').filter({hasText:'首位不同'}).waitFor();
      extra.comparison=await $('#comparison .candidate code').allTextContents();
      assert.deepEqual(extra.comparison,[index.rows[0].expected,report.key]);
    }
    await $('#facet-business').click();
    await $('#breadcrumbs small').filter({hasText:'全部职责'}).waitFor();
    assert.deepEqual(errors,[]);
    return {project,msStart,msReady,functions:overview.stats.nodes,files:overview.stats.files,
      calls:overview.stats.edges,model:overview.layers.model,snapshot:index.snapshot,query:question,
      selected:report.key,line:card.line,firstMatchesReference:report.key===index.rows[0].expected,
      nodes:report.nodes.length,edges:report.edges.length,verified:report.verified,
      sameAsDevelopment:report.key===index.rows[0].replay.key,screenshot:digest(image),...extra,errors};
  }finally{
    if(page)await page.close();
    if(server.exitCode===null){const closed=once(server,'exit');server.kill();await closed;}
  }
}

async function run(){
  assert.equal(manifest.kind,'desktop');
  assert.equal(release.trial,false);
  assert.deepEqual(manifest.order,['tickets','django','pandas','plot']);
  fs.mkdirSync(out);
  const browser=await chromium.launch({executablePath:process.env.BROWSER_PATH || undefined});
  const check={archive:release.source,rankingRef:manifest.revision,browser:browser.version(),start:new Date(),rows:[]};
  try{
    for (const p of manifest.order){
      console.log('Starting',p,new Date().toISOString());
      const r=await trial(browser,p);
      check.rows.push(r);
      console.log(JSON.stringify(r));
    }
  }finally{
    check.end=new Date();
    fs.writeFileSync(path.join(out,'ui.json'),JSON.stringify(check,null,2)+'\n');
    await browser.close();
  }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
