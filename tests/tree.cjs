const assert=require('node:assert/strict'),{chromium}=require('playwright');
const {spawn}=require('child_process'),fs=require('fs'),os=require('os'),path=require('path');
(async()=>{
 const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'trees-'));
 const server=spawn(process.env.PYTHON||'python',['-m','examples.dispatch_demo.studio','--port','0','--database',path.join(tmp,'db.sqlite')]);
 let browser;
 try{
  const url=await new Promise((ok,fail)=>{
    server.stdout.once('data',d=>ok(d.toString().trim()));
    server.once('exit',()=>fail(Error('studio exited')));
  });
  browser=await chromium.launch({executablePath:process.env.BROWSER_PATH});
  const p=await browser.newPage({viewport:{width:1510,height:970}});
  p.setDefaultTimeout(6500);
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  await p.goto(url+'/tree');
  const click=id=>p.locator('#'+id).click();
  const state=s=>p.waitForFunction(t=>document.querySelector('#phase')?.dataset.state===t,s);
  await click('node-0-1');
  await click('fold');
  assert.equal(await p.locator('#node-0-1-0').count(),0);
  await click('fold');
  await click('addGroup');
  await p.locator('#node-0-2').dragTo(p.locator('#node-0-1-2'));
  await p.locator('#node-0-1-2-1').waitFor();
  await click('node-0-1-2-0');
  await p.locator('#value').fill('5');
  await click('setLeaf');
  await click('node-0-1-0');
  await click('faultHere');
  await click('launch');
  await state('ready');
  await click('play');
  await state('paused');
  await p.reload();
  await state('paused');
  await click('node-0-1-0');
  await click('retry');
  await state('ready');
  await click('play');
  await state('completed');
  assert.equal(await p.locator('#output').textContent(),'24');
  if(process.env.TREE_SCREEN)await p.screenshot({path:process.env.TREE_SCREEN});
  await click('backFrame');
  await state('history');
  await click('resumeLive');
  await state('completed');
  await click('fork');
  await state('draft');
  await click('node-0-1-2');
  await click('remove');
  await click('undo');
  await p.locator('#node-0-1-2').waitFor();
  await click('node-0-1-2-1');
  await p.locator('#value').fill('19');
  await click('setLeaf');
  await click('faultHere');
  await p.locator('#runs button').first().click();
  await state('completed');
  await click('returnDraft');
  await state('draft');
  assert.equal(await p.locator('#node-0-1-2-1.fault').count(),1);
  await click('undo');
  assert.match(await p.locator('#node-0-1-2-1 em').textContent(),/^4$/);
  await p.setViewportSize({width:390,height:844});
  assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),390);
  assert.deepEqual(errors,[]);
  console.log('PASS recursive editor · collapse · drag · edit · restart · retry · history · fork · mobile');
 }finally{
  if(browser)await browser.close();
  if(server.exitCode===null&&server.signalCode===null){
    const stopped=new Promise(ok=>server.once('exit',ok));server.kill();await stopped;
  }
  fs.rmSync(tmp,{recursive:true,force:true,maxRetries:4});
 }
})().catch(e=>{console.error(e);process.exitCode=1});
