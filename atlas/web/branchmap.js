const $=id=>document.getElementById(id);
const short=k=>k.split('::').at(-1);
const decision=new Set(['branch','case','except','while','for','async for']);
const risky=new Set(['可能异常','其他异常','可能抑制异常','捕获']);
const negatives=new Set(['不成立','不匹配','正常结束']);

export function branches({el,act,request}){
  const panel=$('branchDialog'),filter=$('branchFilter'),lanes=$('branchLanes'),code=$('branchCode');
  let result,key,target,stamp,token=0,version=0,record,observed;
  const file=$('branchRaw'),status=$('branchObserved');
  $('branchAttach').onclick=()=>file.click();
  file.onchange=async()=>{
    const f=file.files[0],id=version;file.value='';
    if(!f)return;
    try{
      if(f.size>8388608)throw Error('仅支持 8 MB 以内的 raw.json');
      const data=JSON.parse(await f.text());
      if(id!==version)return;
      if(data.entry===key&&data.snapshot===result.snapshot&&Array.isArray(data.rows)){
        record=data.rows;await compare();
        if(data.dropped)status.textContent+=' · 另丢弃 '+data.dropped;
        return;
      }
      const run=[data,...Object.values(data)].find(d=>d?.snapshot===result.snapshot&&d?.baseline?.rows);
      if(!run)throw Error('找不到当前源码快照的基线记录。');
      record=run.baseline.rows.map((r,i)=>({trace:r.trace,direct:r.direct,branches:r.branches,
        sites:run.baseline.sites?.[i],raised:r.exception!=null}));
      await compare();
    }catch(e){if(id===version){record=observed=null;status.textContent=e?.message||'轨迹不可用';await draw();}}
  };
  async function compare(){
    const id=version;
    const data=await request('correlate',{key,target:result.target,stamp,snapshot:result.snapshot,rows:record});
    if(id!==version)return;
    observed=new Map(data.paths.map(p=>[p.id,p.cases]));
    status.textContent='基线 '+data.total+' 例 · 未匹配 '+data.unmatched.length+' · 歧义 '+data.ambiguous.length+
      ' · 已观测路径 '+data.coverage.hit+'/'+data.coverage.enumerated+(data.coverage.bounded?'（截断）':'');
    await draw();
  }
  async function inspect(s,path,b){
    const seq=++token;
    for(const item of lanes.querySelectorAll('.brStep'))item.classList.toggle('brSelected',item===b);
    const data=await request('explore',{key:s.key,stamp});
    if(!panel.open||seq!==token)return;
    $('branchFunction').textContent=short(s.key);
    $('branchLocation').textContent=s.key.split('::')[0]+' · L'+s.line;
    code.replaceChildren();
    data.source.lines.forEach((text,i)=>{
      const num=i+data.source.start;
      code.append(el('div',String(num).padStart(4)+'  '+text,num===s.line?'brHot':''));
    });
    const current=code.querySelector('.brHot');
    code.scrollTop=current?current.offsetTop-code.clientHeight*.33:0;
    const reasons=$('branchFacts');
    reasons.replaceChildren(el('h4','本条路径的条件'));
    for(const c of path.conditions)reasons.append(el('p',short(c.key)+' L'+c.line+'　'+c.label+' · '+c.text));
    if(!path.conditions.length)reasons.append(el('p','当前范围内没有显式分支。'));
    if(path.unresolved)reasons.append(el('small',path.unresolved+' 个调用未解析，可能包含外部依赖。'));
    if(path.uncertain)reasons.append(el('p','存在推断的异常转移或未展开语句，请核对源码。','brCaution'));
  }
  async function draw(){
    token++;
    lanes.replaceChildren();code.replaceChildren();$('branchFacts').replaceChildren();
    $('branchFunction').textContent='';$('branchLocation').textContent='';
    const shown=result.paths.filter(p=>!filter.value||p.outcome===filter.value||
      filter.value==='caught'&&p.conditions.some(c=>c.label==='捕获'));
    $('branchCount').textContent='当前 '+shown.length+' / '+result.paths.length+' 条候选路径';
    $('branchNotice').textContent=(result.bounded?'已达到路径、深度或循环边界。':'')+
      '根据源码静态推断，条件可能无法同时满足。点击任一步骤核对原始行号。';
    if(!shown.length){lanes.append(el('p','当前范围未找到候选路径。'));return;}
    let first;
    for(const [i,p] of shown.entries()){
      const lane=el('section','','brLane');
      const tone=p.outcome==='raise'?'danger':p.uncertain?'caution':'normal';
      lane.dataset.tone=tone;
      const head=el('div','','brHead');
      head.append(el('b',String(result.paths.indexOf(p)+1).padStart(2,'0')+'　'+p.category),
        el('small',p.conditions.length+' 条条件'+(p.uncertain?' · 待核实':'')));
      lane.append(head);
      if(observed){
        const cases=observed.get(p.id)||[];
        const mark=el('div',cases.length?'轨迹吻合 · '+cases.length+' 例':'本次未观测','brActual');
        mark.title='基线用例序号 '+cases.join('、');lane.append(mark);
      }
      let caller='';
      for(const s of p.steps){
        if(caller!==s.key){lane.append(el('div',short(s.key),'brCaller'));caller=s.key;}
        const b=act('',()=>inspect(s,p,b),'brStep');
        if(decision.has(s.kind)||risky.has(s.label))b.classList.add('brDecision');
        const tag=el('small','L'+s.line+'　'+s.label,
            risky.has(s.label)?'brRisk':negatives.has(s.label)?'brFalse':'');
        b.append(tag,el('b',s.text));b.title=s.key+' L'+s.line+' · '+s.text;
        for(const guard of new Set(s.calls.map(c=>c.condition).filter(Boolean))){
          b.title+=' · '+guard;
          b.append(el('small','调用条件 · '+guard));
        }
        lane.append(b);
        if(!i&&(!first||s.kind==='raise'||s.label==='捕获'))first=[s,p,b];
      }
      const label={raise:'异常退出',return:'返回',target:short(result.target),end:'完成'};
      lane.append(el('div',label[p.outcome]||'待核实','brEnd'));
      lanes.append(lane);
    }
    lanes.scrollTo(0,0);
    if(first)await inspect(...first);
  }
  async function load(dest){
    const seq=++version;
    const data=await request('branches',{key,target:dest,stamp});
    if(!panel.open||seq!==version)return;
    result=data;observed=null;status.textContent='';
    $('branchTitle').textContent=short(key)+(dest?'　→　'+short(dest):'　·　入口控制流');
    $('branchMode').hidden=!target;
    $('branchMode').textContent=dest?'入口全部分支':'追踪到目标';
    $('branchCache').textContent='复用 '+data.cache.reused+' 段推理 · 新建 '+data.cache.built+' 段';
    const options={'':'所有分支',return:'返回',raise:'异常退出',caught:'异常捕获',target:'到达目标',end:'自然结束'};
    filter.replaceChildren(new Option(options[''],''));
    for(const value of Object.keys(options).slice(1)){
      if(data.paths.some(p=>p.outcome===value||value==='caught'&&p.conditions.some(c=>c.label==='捕获')))
        filter.add(new Option(options[value],value));
    }
    await draw();
    if(record)await compare();
  }
  $('branchClose').onclick=()=>panel.close();
  panel.onclose=()=>{token++;version++;};
  const run=fn=>async()=>{try{await fn();}catch(e){if(e)$('branchNotice').textContent=e.message;}};
  filter.onchange=run(draw);
  $('branchMode').onclick=run(()=>load(result.target?'':target));
  return async (source,dest,version)=>{
    key=source;target=dest;stamp=version;record=observed=null;status.textContent="";
    await loadBeforeOpening();
  };
  async function loadBeforeOpening(){
    panel.showModal();
    $('branchTitle').textContent=short(key);$('branchCache').textContent='';$('branchCount').textContent='';
    $('branchFunction').textContent='';$('branchLocation').textContent='';
    $('branchMode').hidden=true;filter.replaceChildren();
    lanes.replaceChildren();code.replaceChildren();$('branchFacts').replaceChildren();
    $('branchNotice').textContent='正在读取调用与分支证据…';
    try{await load(target);}catch(e){panel.close();throw e;}
  }
}
