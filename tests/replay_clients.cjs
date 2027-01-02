// Replay precomputed evidence only. No model endpoints, no target execution.
const {chromium}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const [models,traces]=process.argv.slice(2);
const hash=file=>createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const cases=[['tickets',8765,'review_ticket'],['django',8766,'Paginator.get_page'],
  ['pandas',8768,'read_csv'],['plot',8769,'plot']];
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.BROWSER_PATH});
  const report={browser:browser.version(),runs:[]};
  try{
    for(const [project,port,first] of cases){
      const origin='http://127.0.0.1:'+port;
      const page=await browser.newPage({viewport:{width:1620,height:980}});
      const $=selector=>page.locator(selector);
      page.setDefaultTimeout(90000);
      const errors=[];
      page.on('pageerror',err=>errors.push(err.message));
      page.on('response',r=>{if(r.status()>=400)errors.push(r.status()+' '+new URL(r.url()).pathname);});
      await page.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
      const packet=path.join(models,project+'.json');
      const trace=path.join(traces,project+'-trace.json');
      const entry=JSON.parse(fs.readFileSync(trace)).entry.split('::')[1];
      const {coverage}=JSON.parse(fs.readFileSync(path.join(traces,'summary.json')))[project];
      await page.goto(origin);
      await $('#panOpen').click();
      await $('#panIssues').filter({hasText:/[0-9]+/}).waitFor();
      await $('#panPacket').setInputFiles(packet);
      await $('#panMsg').filter({hasText:'已载入'}).waitFor();
      const primary=await $('.panInspect h3').textContent();
      assert.equal(primary,first,project);
      const query=await $('#panQuery').inputValue();
      const explanation=await $('.panRationale').textContent();
      assert.match(explanation,/模型检索词/);
      if(first!==entry){
        await $('#panQuery').fill(entry);
        await $('#panAsk button').click();
        await $('.panInspect h3').filter({hasText:entry}).waitFor();
        assert.equal(await $('.panInspect h3').textContent(),entry);
      }
      await $('#branchOpen').click();
      await $('.brLane').first().waitFor();
      await $('#branchRaw').setInputFiles(trace);
      await $('#branchObserved').filter({hasText:'已观测路径 '+coverage.hit+'/'+coverage.enumerated}).waitFor();
      const observed=await $('#branchObserved').textContent();
      await $('#branchClose').click();
      await $('#panEvolution').click();
      await $('#panDetail h3').filter({hasText:'观察时间线'}).waitFor();
      assert.deepEqual(errors,[]);
      report.runs.push({project,query,primary,entry,observed,packet:hash(packet),trace:hash(trace),errors});
      console.log(project,primary,observed);
      await page.close();
    }
    fs.mkdirSync('.local',{recursive:true});
    fs.writeFileSync('.local/replay-client.json',JSON.stringify(report,null,2)+'\n');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
