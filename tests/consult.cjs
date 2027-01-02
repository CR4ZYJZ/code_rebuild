const {chromium}=require('playwright');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const assert=require('node:assert/strict');

async function main(){
  const cache=fs.mkdtempSync(path.join(os.tmpdir(),'atlas-consult-test-'));
  const server=spawn(process.env.PYTHON||'python',['-B','-m','tests.consult_host','--cache',cache,'--allow-models'],
    {windowsHide:true,stdio:['ignore','pipe','inherit']});
  let browser;
  try{
    const url=await new Promise((ok,fail)=>{
      server.stdout.once('data',s=>ok(new URL(String(s).trim())));
      server.once('exit',()=>fail(Error('Test process exited')));
    });
    assert.equal(url.hash.length,56);
    browser=await chromium.launch({executablePath:process.env.BROWSER_PATH||undefined});
    const page=await browser.newPage({viewport:{width:1480,height:890},locale:'zh-CN'});
    page.setDefaultTimeout(9000);
    const $=s=>page.locator(s);
    const errors=[];
    let sent=0;
    page.on('pageerror',e=>errors.push(e.message));
    page.on('console',e=>{if(e.type()==='error')errors.push(e.text().slice(0,100));});
    await page.route('**/*',r=>{
      const u=new URL(r.request().url());
      if(u.origin!==url.origin){errors.push('Nonlocal request');return r.abort();}
      if(u.pathname==='/api/advice_send')sent++;
      return r.continue();
    });
    await page.goto(url.href);
    await $('#sourceName').filter({hasText:'review_ticket'}).waitFor();
    assert.equal(new URL(page.url()).hash,'');
    await $('#modeOpen').filter({hasText:'可选云咨询'}).click();
    await $('#adviceProvider').selectOption('embedding');
    await $('#adviceScope').selectOption('docs');
    await $('#advicePreview').click();
    await $('#advicePayload').filter({hasText:'text-embedding-v4'}).waitFor();
    assert.doesNotMatch(await $('#dialogBody').innerText(),/test-placeholder-only|def review_ticket/);
    await $('#adviceBudget').fill('2');
    await $('#authorizeAdvice').click();
    await $('#revoke-embedding').waitFor();
    assert.equal(sent,0);
    assert.equal(await $('#adviceProvider').inputValue(),'embedding');
    assert.equal(await $('#adviceScope').inputValue(),'docs');
    await $('#advicePreview').click();
    await $('#sendAdvice').waitFor();
    await $('#adviceScope').selectOption('names');
    assert.equal(await $('#sendAdvice').count(),0);
    await $('#advicePreview').click();
    await $('#sendAdvice').click();
    await $('#adviceResult').filter({hasText:'剩余 1 次'}).waitFor();
    assert.equal(sent,1);
    await $('#adviceProvider').selectOption('chat');
    await $('#advicePreview').click();
    await $('#authorizeAdvice').click();
    await $('#revoke-chat').waitFor();
    await $('#advicePreview').click();
    await $('#sendAdvice').click();
    await $('#adviceResult').filter({hasText:'<mark>untrusted reply</mark>'}).waitFor();
    assert.equal(await $('#adviceResult mark').count(),0);
    assert.equal(sent,2);
    await $('#advicePreview').click();
    await $('#authorizeAdvice').waitFor();
    assert.equal(await $('#sendAdvice').count(),0);
    page.once('dialog',d=>d.accept());
    await $('#revoke-embedding').click();
    await $('#revoke-embedding').waitFor({state:'detached'});
    await $('#adviceProvider').waitFor();
    await $('#closeDialog').click();
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({browser:browser.version(),consultation:'local test doubles only',
      explicitGrants:2,simulatedRequests:sent,remoteRequests:0,scope:true,revocation:true,errors}));
  } finally {
    if(browser)await browser.close();
    if(server.exitCode===null){const stopped=once(server,'exit');server.kill();await stopped;}
  }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
