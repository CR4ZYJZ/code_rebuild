import { branches } from './branchmap.js';
import { sheetEditor } from './sheets.js';
const $=id=>document.getElementById(id);
const short=k=>k.split('::').at(-1);
const names={manual:'已校正',entry:'入口',residual:'剩余职责',shared:'共享',isolated:'独立',module:'模块',
  cycle:'循环依赖',coupling:'依赖集中',duplicate:'相同实现'};
const svg=(name,props)=>{
  const n=document.createElementNS('http://www.w3.org/2000/svg',name);
  for(const [k,v] of Object.entries(props))n.setAttribute(k,v);
  return n;
};

export function installPanorama({el,button,api,understand}){
  const panel=$('panorama'),board=$('panCanvas'),world=$('panWorld'),mini=$('panMini');
  const cards=$('panCards'),detail=$('panDetail'),scope=$('panScope'),query=$('panQuery');
  let view,expanded,stamp,serial=0,issues,online,source,anchor,active,offset,selected,bookMode;
  let width=0,height=0,scale=1,x=0,y=0,drag,boxes=[],ratio;
  let lens=false,only=false,packet;
  const decisions={new:'待判断',stale:'待复核',priority:'优先核查',accepted:'符合预期'};
  const direction=$('panDirection'),depth=$('panDepth'),selection=$('panSelection');
  const message=t=>{$('panMsg').hidden=!t;$('panMsg').textContent=t;};
  const request=async(route,args={})=>{
    const token=serial;
    const result=await api(route,args);
    if(token!==serial||!panel.open)throw null;
    return result;
  };
  const run=fn=>async event=>{
    const token=++serial;
    message('');
    try{await fn(event);}catch(error){if(error&&token===serial)message(error.message);}
  };
  const act=(label,fn,cls='',id='')=>button(label,id,run(fn),cls);
  function pages(host,start,total,limit,move){
    host.replaceChildren();
    if(total<=limit)return;
    const back=act('‹',()=>move(start-limit)),next=act('›',()=>move(start+limit));
    back.disabled=start===0;next.disabled=start+limit>=total;
    host.append(back,el('small',Math.floor(start/limit+1)+' / '+Math.ceil(total/limit)),next);
  }
  function overview(){
    const g=mini.getContext('2d');
    ratio=Math.min(156/width,108/height);
    mini.width=Math.ceil(width*ratio);mini.height=Math.ceil(height*ratio);
    g.fillStyle='#ffffff';g.fillRect(0,0,mini.width,mini.height);
    for(const b of boxes){
      g.fillStyle=b.active?'#188875':'#b3c5d9';
      g.fillRect(b.x*ratio,b.y*ratio,215*ratio,b.h*ratio);
    }
    g.fillStyle='#008d7517';g.strokeStyle='#128676';g.lineWidth=1.5;
    const area=[-x/scale*ratio,-y/scale*ratio,board.clientWidth/scale*ratio,board.clientHeight/scale*ratio];
    g.fillRect(...area);g.strokeRect(...area);
  }
  function transform(){
    world.style.transform='translate('+x+'px,'+y+'px) scale('+scale+')';
    $('panFit').textContent=Math.round(scale*100)+'%';
    overview();
  }
  function fit(){
    if(!width)return;
    scale=Math.max(.35,Math.min(1.2,(board.clientWidth-14)/width,(board.clientHeight-40)/height));
    const focus=world.querySelector('.panSelected');
    x=(board.clientWidth-width*scale)/2;y=(board.clientHeight-height*scale)/2;
    if(focus&&(x<0||y<0)){
      const b=focus.closest('.panModule');
      if(x<0)x=board.clientWidth/2-(b.offsetLeft+107)*scale;
      if(y<0)y=board.clientHeight/2-(b.offsetTop+focus.offsetTop+16)*scale;
    }
    transform();
  }
  function zoom(factor,a=board.clientWidth/2,b=board.clientHeight/2){
    const next=Math.max(.2,Math.min(3,scale*factor));
    x=a-(a-x)*next/scale;y=b-(b-y)*next/scale;scale=next;
    transform();
  }
  mini.onclick=e=>{
    x=board.clientWidth/2-e.offsetX/ratio*scale;
    y=board.clientHeight/2-e.offsetY/ratio*scale;transform();
  };
  board.onwheel=e=>{
    e.preventDefault();
    const b=board.getBoundingClientRect();
    zoom(e.deltaY>0?.88:1.14,e.clientX-b.left,e.clientY-b.top);
  };
  board.onpointerdown=e=>{
    if(e.target.closest('button,canvas,.panWire'))return;
    drag=[e.clientX-x,e.clientY-y];board.setPointerCapture(e.pointerId);
  };
  board.onpointermove=e=>{if(drag){x=e.clientX-drag[0];y=e.clientY-drag[1];transform();}};
  board.onlostpointercapture=()=>{drag=null;};
  $('panPlus').onclick=()=>zoom(1.22);$('panMinus').onclick=()=>zoom(.82);$('panFit').onclick=fit;
  new ResizeObserver(()=>{if(panel.open)fit();}).observe(board);

  async function refresh(stable=false){
    const args={stamp,focus:anchor||active,target:anchor&&active!==anchor?active:''};
    if(!args.focus)lens=false;
    if(!lens||!args.target||args.target!==view?.target||args.focus!==view?.focus)only=false;
    const data=lens?await request('focus',{...args,direction:direction.value,depth:Number(depth.value),only}):
      await request('panorama',{...args,expanded,offset});
    stamp=data.stamp;view=data;
    $('panLens').disabled=$('branchOpen').disabled=!args.focus;
    $('sheetOpen').disabled=!(data.nodes||data.modules).length;
    $('panLens').textContent=lens?'返回全景':'业务聚焦';
    $('panLens').classList.toggle('primary',lens);
    direction.hidden=depth.hidden=!lens||only;
    $('panPathOnly').hidden=!lens||!data.path.length;
    $('panPathOnly').textContent=only?'还原邻域':'只看路径';
    $('panPages').hidden=lens;
    $('panInfo').hidden=!lens;
    if(lens){
      const info=(only?'只看路径':short(args.focus)+' 的调用邻域')+'　·　'+data.nodes.length+' 个函数　·　'+
        data.boundary+' 处跨界调用'+(data.cycles.length?'　·　'+data.cycles.length+' 个环组':'')+
        (data.bounded?'　·　已达节点上限':'');
      $('panInfo').replaceChildren(el('span',info));
    }else{
      $('panCount').textContent=data.total+' 模块　'+data.functions.toLocaleString()+' 函数　'+data.calls.toLocaleString()+' 处调用';
      pages($('panPages'),offset,data.total,40,n=>{offset=n;return refresh();});
    }
    const route=$('panRoute');
    route.replaceChildren();route.hidden=!anchor;
    if(anchor){
      route.append(el('b',short(anchor)+(data.target?'　→　'+short(active):'')),
        el('small',!data.target?'选择另一个函数追踪下游':data.found?data.path.length+' 跳 · 静态路径':
          (data.route_limit??data.bounded)?'搜索已达边界':'范围内未找到路径'));
      for(const e of data.path){
        const step=act(short(e.source)+' L'+e.line,()=>inspect(e.source,e.line));
        step.title=e.condition+(e.uncertain?' · 待核实':'');
        route.append(step);
      }
      route.append(act('清除路径',async()=>{anchor='';await refresh();}));
    }
    draw(stable);
  }
  function draw(stable=false){
    const local=!!view.nodes,columns=Math.max(1,view.layout.length);
    const lane=new Map(view.layout.flatMap((keys,i)=>keys.map(k=>[k,i])));
    const rows=Array(columns).fill(30),points=new Map();
    world.replaceChildren();boxes=[];
    function port(id,left,top){
      points.set(id,{x:left,y:top});
    }
    function build(m){
      const col=lane.get(m.id),left=33+col*286,top=rows[col];
      const box=el('div','','panModule');
      box.style.left=left+'px';box.style.top=top+'px';
      let dy=0;
      function item(n){
        const fn=n.level==='function',module=n.level==='module';
        const row=el('div','',fn?'panFunction':module?'panHeading':'panFeature');
        if(n.id===active||n.id===anchor||view.path.some(e=>e.target===n.id))row.classList.add('panSelected');
        const open=async()=>{
          if(fn)return choose(n.id);
          if(module)return loadCard(n.id);
          if(n.leader)return choose(n.leader);
        };
        const b=act('',open,'panName');
        b.title=n.name;
        b.append(el('b',n.name));
        if(module)b.append(el('small',n.size+' 个函数 · '+n.total+' 组'));
        else b.append(el('small',fn?'L'+n.line:String(n.size)));
        row.append(b);
        if(!fn&&n.total){
          const fold=act(n.opened?'−':'+',async()=>{
            if(n.opened){
              delete expanded[n.id];
              if(module)for(const c of n.children)delete expanded[c.id];
              const contains=v=>v.id===active||v.id===anchor||view.path.some(e=>e.target===v.id)||v.children.some(contains);
              if(contains(n)){active='';anchor='';}
            }else expanded[n.id]=0;
            await refresh(true);
          },'panFold');
          fold.title=(n.opened?'折叠 ':'展开 ')+n.name;row.append(fold);
        }
        const h=module?65:36;
        row.style.height=h+'px';box.append(row);
        if(!n.opened)port(n.id,left,top+dy+h/2);
        dy+=h;
        for(const child of n.children)item(child);
        if(n.opened&&n.total>8){
          const nav=el('div','','panExtra'),pager=el('div','','panPager');
          nav.append(el('small','其余 '+n.hidden+' 函数'),pager);
          pages(pager,n.offset,n.total,8,start=>{expanded[n.id]=start;return refresh();});
          box.append(nav);port(n.id,left,top+dy+19);dy+=38;
        }
      }
      item(m);
      if(box.querySelector('.panSelected')||selected===m.id)box.classList.add('panMarked');
      rows[col]=top+dy+50;
      boxes.push({x:left,y:top,h:dy,active:box.classList.contains('panMarked')});
      world.append(box);
    }
    if(local){
      const byId=new Map(view.nodes.map(n=>[n.id,n])),cycles=new Set(view.cycles.flat());
      const high=Math.max(...view.layout.map(c=>c.length));
      const marked=new Set([active,view.focus,...view.path.map(e=>e.target)]);
      for(const [i,col] of view.layout.entries()){
        rows[i]+=(high-col.length)*62;
        for(const key of col){
          const n=byId.get(key),left=33+i*286,top=rows[i],isRoot=key===view.focus;
          const box=el('div','','panModule panUnit');
          const label=isRoot?'聚焦入口':key===view.target?'目标':cycles.has(key)?'循环调用':'函数';
          const b=act('',()=>choose(key),'panNode');
          b.title=n.id+' · '+n.label;
          b.append(el('small',label+'　·　L'+n.line),el('b',n.name),el('span',n.path));
          if(marked.has(key)){box.classList.add('panMarked');b.classList.add('panSelected');}
          if(isRoot)box.classList.add('panRoot');
          if(cycles.has(key))box.classList.add('panCycle');
          box.style.left=left+'px';box.style.top=top+'px';
          box.append(b);world.append(box);port(key,left,top+44);
          boxes.push({x:left,y:top,h:88,active:marked.has(key)});
          rows[i]+=124;
        }
      }
    }else{
      const byId=new Map(view.modules.map(n=>[n.id,n]));
      for(const id of view.layout.flat())build(byId.get(id)??{id:'other',name:'其他 '+view.hidden+' 个模块',level:'module',total:0,
        size:view.leaves.other.size,children:[]});
    }
    width=columns*286-3;height=Math.max(...rows);
    Object.assign(world.style,{width:width+'px',height:height+'px'});
    const layer=svg('svg',{width,height});
    const defs=svg('defs',{});layer.append(defs);
    for(const [name,color] of [['base','#7b93ae'],['chosen','#277a91'],['hot','#00a486']]){
      const tip=svg('marker',{id:'pan-'+name,markerWidth:7,markerHeight:7,refX:6,refY:3,orient:'auto'});
      tip.append(svg('path',{d:'M0 0 L6 3 L0 6 Z',fill:color}));defs.append(tip);
    }
    const priority=e=>e.highlight?2:[selected,active].some(k=>k===e.source||k===e.target)?1:0;
    const edges=[...view.edges].sort((a,b)=>priority(b)-priority(a)||b.count-a.count).slice(0,180);
    for(const e of edges.reverse()){
      const a=points.get(e.source),b=points.get(e.target);
      if(!a||!b)continue;
      const kind=priority(e),same=a.x===b.x,forward=a.x<b.x;
      const start=a.x+(forward||same?215:0),end=b.x+(forward?0:215);
      let d;
      if(e.source===e.target){
        d='M'+start+' '+(a.y-10)+' c42 -25 42 45 0 20';
      }else if(same||Math.abs(a.x-b.x)<300){
        const sign=forward||same?1:-1;
        d='M'+start+' '+a.y+' C'+(start+sign*40)+' '+a.y+' '+(same?end+40:end-sign*40)+' '+b.y+' '+end+' '+b.y;
      }else{
        const shift=forward?21:-21;
        d='M'+start+' '+a.y+' h'+shift+' V14 H'+(end-shift)+' V'+b.y+' H'+end;
      }
      const line=svg('path',{d,class:['panWire','panWire panNear','panWire panHot'][kind],
        'marker-end':'url(#pan-'+['base','chosen','hot'][kind]+')'});
      const title=svg('title',{}),site=e.sample;
      title.textContent=e.count+' 处调用 · '+site.source+' L'+site.line+' → '+site.target+' '+site.condition;
      line.append(title);
      line.onclick=run(()=>inspect(site.source,site.line));layer.append(line);
    }
    world.prepend(layer);
    $('panEdges').textContent='已绘 '+edges.length+' / '+view.edges.length+' 组连线'+
      (local?' · '+view.edges.reduce((s,e)=>s+e.count,0)+' 处调用':' · 折叠内部 '+view.internal+' 处');
    if(stable)transform();else fit();
  }

  async function inspect(key,line){
    const result=await request('explore',{key,stamp});
    const code=el('pre');code.id='panSource';
    const header=result.trail.at(-1);
    const box=el('div','','panInspect');
    const nav=el('div','','row');
    nav.append(act('设为起点',async()=>{anchor=active=key;await refresh();},'primary','panStart'),
      act('校正业务组',()=>{panel.close();understand(key);}));
    box.append(el('h3',header.name),el('small',header.path+' · L'+(line||header.line)),nav,code);
    result.source.lines.forEach((text,i)=>{
      const r=el('div',text||' '),num=i+result.source.start;r.dataset.line=num;
      if(num===(line||header.line))r.className='panCurrent';code.append(r);
    });
    detail.querySelector('.panInspect')?.remove();detail.prepend(box);
    code.scrollTop=code.querySelector('.panCurrent')?.offsetTop-code.clientHeight/3;
    detail.scrollTop=0;
  }
  async function choose(key,line){
    active=key;await refresh();await inspect(key,line);
  }
  async function loadCard(key,start=0){
    if(key==='other')return;
    const card=await request('knowledge_card',{key,offset:start,stamp});
    selected=key;
    detail.replaceChildren(el('small',names[card.kind]+' · '+card.size+' 个函数 · '+card.files+' 个文件','panMeta'),
      el('h2',card.label),el('p',card.summary));
    if(card.writes.length)detail.append(el('p','写入　'+card.writes.slice(0,8).join(' · ')));
    if(card.raises.length)detail.append(el('p','异常　'+card.raises.slice(0,8).join(' · ')));
    detail.append(el('h3','函数与证据'));
    for(const n of card.members){
      const b=act('',()=>choose(n.id),'panRow panMember');
      b.append(el('b',short(n.id)),el('small',n.id.split('::')[0]+' · L'+n.line));b.title=n.id;
      detail.append(b);
      if(n.claim.summary)detail.append(act('模型建议 L'+n.claim.line+' · '+n.claim.summary,()=>choose(n.id,n.claim.line),'panClaim'));
    }
    const pager=el('div','','panPager');pages(pager,start,card.size,20,i=>loadCard(key,i));detail.append(pager);
    if(card.neighbors.length)detail.append(el('h3','关联职责 · '+card.neighbors.length));
    for(const n of card.neighbors){
      const b=act((n.side==='out'?'→ ':'← ')+n.label+' · '+n.count,()=>loadCard(n.id),'panRow');
      b.title=n.sample.source+' L'+n.sample.line+' → '+n.sample.target;detail.append(b);
    }
    detail.scrollTop=0;
    if(view)draw(true);
  }
  async function diagnose(item){
    active=item.keys[0];anchor='';selected='';
    await refresh();
    detail.replaceChildren(el('small','本地 Agent · 建议待复核','panMeta'),el('h2',names[item.kind]),
      el('p',item.why),el('p',item.action,'panAdvice'),el('h3','源码证据'));
    for(const e of item.evidence)detail.append(act(e.id+' L'+e.line,()=>choose(e.id,e.line),'panRow'));
    for(const e of item.sites)detail.append(act(short(e.source)+' L'+e.line+' → '+short(e.target),
      ()=>inspect(e.source,e.line),'panRow'));
    if(item.count>12)detail.append(el('small','展示前 12 个关联函数。'));
    const note=el('input');note.id='panReason';note.placeholder='填写判断依据（必填）';note.maxLength=240;
    const controls=el('div','','panDecide');
    const decide=decision=>async()=>{
      if(!note.value.trim())return message('请先填写判断依据。');
      await request('diagnose',{stamp,issue:item.id,revision:item.revision,decision,reason:note.value.trim()});
      detail.replaceChildren(el('h3','已记录 · '+decisions[decision]),el('p',note.value));
      await list();
    };
    controls.append(note,act('优先核查',decide('priority')),act('符合预期',decide('accepted'),'','panAccept'),
      act('恢复待判断',decide('new')));
    detail.append(el('h3','本项目反馈 · '+decisions[item.state]),controls);
    for(const row of item.history)detail.append(el('p',(row.issue===item.id?'':'关联旧组 · ')+'v'+row.revision+' · '+decisions[row.decision]+' · '+row.reason),
      el('small',row.created+' UTC · '+row.actor));
    detail.scrollTop=0;
  }
  async function openHit(row){
    await loadCard(row.id);
    if(row.match)await choose(row.match);
    if(row.terms?.length||row.description){
      const why=el('div','','panRationale');
      why.append(el('small',short(row.match)+' 命中　'+row.terms.join(' · ')));
      if(row.description){
        why.append(el('p',row.description),el('small','概念相似度 '+row.similarity.toFixed(2)+' · '+row.why.join(' / ')));
        for(const line of row.lines)why.append(act('L'+line,()=>inspect(row.match,line),'panRow'));
      }
      if(row.rewrite){
        why.append(el('p',(row.translated?'模型检索词 · ':'沿用原问题 · ')+row.rewrite),el('small',row.dense==null?'该函数无向量记录':'向量余弦 '+row.dense.toFixed(3)));
        if(row.modelSummary)why.append(el('p','模型解释，待核对 · '+row.modelSummary));
      }
      for(const e of row.support)why.append(act(short(e.source)+' L'+e.line+' → '+short(e.target),
        ()=>inspect(e.source,e.line),'panRow'));
      detail.querySelector('.panInspect').after(why);
    }
  }
  async function list(start=0,locate=false,mode='local'){
    message(issues?'正在检查依赖和实现…':'正在读取项目知识…');
    bookMode=mode;
    const data=issues?await request('health',{stamp,kind:scope.value,offset:start}):
      await request('knowledge',{stamp,query:query.value,scope:scope.value,offset:start,mode,selection:selection.value,
        ...(selection.value==='deep'?{packet}:{})});
    message('');
    $('panResults').textContent=issues?'共 '+data.total+' 条建议 · 待复核 '+(data.states.stale||0):
      data.count+' 张知识卡 · '+(selection.value==='precise'&&query.value.trim()?'精选 '+data.total+' / '+data.candidates:'匹配 '+data.total)+
      (data.claims?' · '+data.claims+' 条模型证据':'');
    if(!issues&&selection.value==='hybrid'&&query.value.trim())
      $('panResults').textContent='混合 · '+data.total+' 张卡 / '+data.candidates+' 个函数'+(data.limited?' · 精排前 160':'')+
        (data.documents?' · 新建 '+data.documents+' 条摘要':'');
    if(data.cached)$('panResults').textContent+=' · 已复用';
    if(data.deep)$('panResults').textContent=data.deep==='fallback'?'问题未收录，使用本地混合检索 · '+data.total+' 张卡':
      '模型融合 · '+data.total+' 张卡 · '+data.scored+' 个向量分数'+(data.limited?' · 每路前 15':'');
    $('panVector').hidden=issues||!online||!data.vectorized||!!data.deep;
    cards.replaceChildren();
    for(const row of issues?data.items:data.hits){
      const b=act('',async()=>{
        if(issues)return diagnose(row);
        await openHit(row);
      },'panRow');
      b.append(el('small',names[row.kind]+(issues?'　·　'+decisions[row.state]:'　'+row.size+' 个函数')),
        el('b',issues?row.why:row.label),el('small',issues?row.action:row.why.slice(0,2).join(' · ')||row.summary));
      cards.append(b);
    }
    if(!data.total)cards.append(el('p','此范围没有匹配结果。'));
    pages($('panNav'),start,data.total,issues?12:15,n=>list(n,false,bookMode));
    if(!issues&&data.total&&(locate||!detail.children.length)){
      if(locate)await openHit(data.hits[0]);
      else await loadCard(data.hits[0].id);
    }else if(!issues&&locate&&!data.total){
      detail.replaceChildren(el('p','没有检索证据，可切换到全部匹配或更换关键词。'));
      await reset();
    }
    if(mode==='models'&&!data.records.some(r=>['live','cache'].includes(r.state)))message('向量服务不可用，正在展示本地检索结果。');
  }
  async function switchMode(audit){
    issues=audit;selection.hidden=issues;$('panImport').hidden=issues;
    $('panBook').classList.toggle('panOn',!issues);
    $('panIssues').classList.toggle('panOn',issues);
    $('panAsk').hidden=issues;$('panLearn').hidden=issues||!online;
    scope.replaceChildren();
    const opts=issues?{'':'全部建议',cycle:'循环依赖',coupling:'依赖集中',duplicate:'重复实现'}:{business:'业务职责',module:'项目模块'};
    for(const [k,v] of Object.entries(opts))scope.add(new Option(v,k));
    await list();
  }
  $('panBook').onclick=run(()=>switchMode(false));
  $('panIssues').onclick=run(()=>switchMode(true));
  scope.onchange=run(()=>list(0,!issues&&!!query.value.trim()));
  selection.onchange=run(()=>list(0,!!query.value.trim()));
  $('panLens').onclick=run(()=>{lens=!lens;return refresh();});
  $('panPathOnly').onclick=run(()=>{only=!only;return refresh();});
  direction.onchange=depth.onchange=run(()=>refresh());
  $('panAsk').onsubmit=run(e=>{e.preventDefault();return list(0,true);});
  $('panImport').onclick=()=>$('panPacket').click();
  $('panPacket').onchange=run(async()=>{
    const file=$('panPacket').files[0];$('panPacket').value='';
    if(!file)return;
    if(file.size>100000)return message('请选择单个项目的模型记录文件。');
    const next=JSON.parse(await file.text());
    await request('knowledge',{stamp,query:'',selection:'deep',packet:next});
    packet=next;
    selection.querySelector('[value=deep]').hidden=false;
    selection.value='deep';
    if(!packet.questions.some(row=>row.query===query.value))query.value=packet.questions[0]?.query||'';
    await list(0,true);
    message('已载入 '+packet.questions.length+' 个固定问题 · 本地回放，来源需自行核验');
  });
  $('panLearn').onclick=run(async()=>{
    if(!confirm('发送固定公开工单和模型摘要给 DeepSeek 和百炼，可能计费。不会发送人工校正。'))return;
    message('正在核对模型引用和向量…');
    const data=await request('knowledge_enrich',{stamp});
    await list();
    message(data.saved?'已保存 '+data.saved+' 条引用。'+(data.vectorized?'可使用向量查找。':'暂未获取向量。'):'未获得有效引用，本地知识仍可使用。');
  });
  $('panVector').onclick=run(()=>{
    if(query.value.trim()&&confirm('本次问题将发送至百炼，可能计费。请确认仅含公开信息。'))return list(0,true,'models');
  });
  async function reset(){
    lens=only=false;active=anchor=selected='';offset=0;expanded={};await refresh();
  }
  $('panCollapse').onclick=run(reset);
  async function init(){
    packet=undefined;selection.querySelector('[value=deep]').hidden=true;
    detail.replaceChildren();cards.replaceChildren();query.value='';stamp='';view=null;
    direction.value='both';depth.value='2';selection.value='hybrid';
    $('panIssues').textContent='架构检查';
    const status=await request('status');online=status.online;
    $('panProject').textContent=status.project;
    await reset();await switchMode(false);
    const current=stamp;
    api('health',{stamp:current}).then(report=>{
      if(panel.open&&current===stamp)$('panIssues').textContent='架构检查 '+report.total;
    }).catch(()=>{});
  }
  $('panOpen').onclick=run(()=>{panel.showModal();return init();});
  $('panClose').onclick=()=>panel.close();
  $('panReload').onclick=run(init);
  $('panEvolution').onclick=run(async()=>{
    const data=await request('evolution',{stamp});
    const text=data.previous?'从 '+data.previous.slice(0,10)+' 到 '+data.snapshot.slice(0,10):'已保存首个架构快照';
    detail.replaceChildren(el('h2','架构演化'),el('p',text),el('small',data.count+' 个函数 · 与上次查看时的快照对照'));
    if(data.warnings)detail.append(el('p','存在未解析的文件，请核对变化。'));
    detail.append(el('h3','观察时间线 · UTC'));
    for(const item of data.timeline)detail.append(el('p','#'+item.id+' · '+(item.created?.slice(0,19).replace('T',' ')||'早期记录')+
      ' · '+item.snapshot.slice(0,8)+' · '+item.count+' 函数','shMember'));
    detail.append(el('h3','可能受影响的调用者 · '+data.impact.total),
      el('small','沿同一版本的调用边回查三跳，最多显示 40 条。属于静态估计。'));
    for(const item of data.impact.items){
      const label=(item.graph==='current'?'当前':'上次')+' · '+item.path.map(short).join(' → ');
      const node=item.graph==='current'?act(label,()=>choose(item.path[0]),'panRow'):el('p',label,'shMember');
      node.title=item.path.join(' → ');detail.append(node);
    }
    for(const [key,title] of Object.entries({added:'新增函数',changed:'实现或契约变化',redirected:'调用指向变化',removed:'移除函数',edges_in:'新增调用点',edges_out:'移除调用点'})){
      const changes=data[key];
      detail.append(el('h3',title+'　'+changes.total));
      for(const item of changes.items){
        const edge=Array.isArray(item),id=edge?item[0]:item;
        const msg=edge?id+' L'+item[3]+' → '+item[1]:item;
        detail.append(['removed','edges_out'].includes(key)?el('p',msg,'shMember'):act(msg,()=>choose(id,edge?item[3]:undefined),'panRow'));
      }
      if(changes.total>40)detail.append(el('small','仅列前 40 项'));
    }
  });
  const showPaths=branches({el,act,request});
  const edit=sheetEditor({el,api,review:proposal=>{panel.close();understand(proposal.entry,proposal);}});
  $('branchOpen').onclick=run(()=>showPaths(view.focus,view.target,stamp));
  $('sheetOpen').onclick=run(()=>edit((view.nodes||view.modules).map(n=>n.id),stamp,view.focus));
  panel.onclose=()=>{serial++;};
}
