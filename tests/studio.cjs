const assert=require('node:assert/strict'),{chromium}=require('playwright');
const {spawn}=require('child_process'),fs=require('fs'),os=require('os'),path=require('path');
(async()=>{
 const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'studio-'));
 const server=spawn(process.env.PYTHON||'python',['-m','examples.dispatch_demo.studio','--port','0','--database',path.join(tmp,'db.sqlite')]);
 let browser;
 try{
  const url=await new Promise((resolve,reject)=>{
    server.stdout.once('data',d=>resolve(d.toString().trim()));
    server.once('exit',()=>reject(Error('studio exited')));
  });
  browser=await chromium.launch({executablePath:process.env.BROWSER_PATH});
  const p=await browser.newPage({viewport:{width:1480,height:930}});
  p.setDefaultTimeout(6000);
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  await p.goto(url);
  const click=s=>p.locator(s).click();
  const state=s=>p.waitForFunction(t=>document.querySelector('#status')?.dataset.state===t,s);
  await p.locator('#fault').check();
  await click('#start');
  await click('#edge-sum');
  await click('#add-coupon');
  await click('#node-shipping');
  await click('#swap-express');
  await click('#node-express');
  await click('#remove');
  await click('#edge-coupon');
  await click('#add-shipping');
  await p.locator('#node-shipping').waitFor();
  await click('#pythonOpen');
  await p.locator('#pythonDialog').waitFor();
  const code=await p.locator('#pythonText').inputValue();
  assert.match(code,/coupon/);
  await p.locator('#pythonText').fill(code.replace('shipping','express'));
  await click('#pythonRead');
  await p.locator('#pythonApply').waitFor();
  if(process.env.CODE_SCREEN)await p.screenshot({path:process.env.CODE_SCREEN});
  await click('#pythonApply');
  await p.locator('#node-express').waitFor();
  await click('#node-express');
  await click('#swap-shipping');
  await click('#play');
  await state('failed');
  await p.reload();
  await state('failed');
  await click('#retry');
  await click('#play');
  await state('waiting');
  if(process.env.STUDIO_SCREEN) await p.screenshot({path:process.env.STUDIO_SCREEN});
  await p.locator('#role').selectOption('reviewer');
  await click('#approve');
  await p.locator('#role').selectOption('operator');
  await click('#play');
  await state('completed');
  assert.equal(await p.locator('#total').textContent(),'¥308.00');
  await p.locator('#role').selectOption('publisher');
  await click('#publish');
  await p.waitForFunction(()=>document.querySelector('#version').textContent.includes('2'));
  await p.setViewportSize({width:390,height:844});
  assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),390);
  assert.deepEqual(errors,[]);
  console.log('PASS studio · graph editing · recovery · review · publication · mobile');
 }finally{
   if(browser)await browser.close();
   if(server.exitCode===null&&server.signalCode===null){
     const stopped=new Promise(ok=>server.once('exit',ok));server.kill();await stopped;
   }
   fs.rmSync(tmp,{recursive:true,force:true,maxRetries:4});
 }
})().catch(e=>{console.error(e);process.exitCode=1});
