import {layout,connect} from './map.js';
const $=id=>document.getElementById(id);
const kind={module:'模块',feature:'功能',function:'函数'};
const labels={condition:'条件',except:'捕获异常',raise:'抛出异常',return:'返回',write:'写入',
  parameter:'同名参数调用',mutation:'可能写入',decorator:'装饰器'};
const short=k=>k.split('::').at(-1);

export function installExplorer({el,button,api,understand,navigate}){
  const panel=$('explorer'),canvas=$('xpCanvas'),world=$('xpWorld'),question=$('xpQuestion');
  const inspector=$('xpInspector'),tree=$('xpTree'),answers=$('xpAnswers');
  const msg=text=>{ $('xpMessage').textContent=text; $('xpMessage').hidden=!text; };
  const act=(text,fn,cls='',id='')=>button(text,id,fn,cls);
  let serial=0,history=[],pos=-1,stamp='',scale=1,x=0,y=0,w=0,h=0,drag=null;
  function transform(){
    world.style.transform='translate('+x+'px,'+y+'px) scale('+scale+')';
    $('xpFit').textContent=Math.round(scale*100)+'%';
  }
  function fit(){
    scale=Math.min(1.22,(canvas.clientWidth-32)/w,(canvas.clientHeight-62)/h);
    scale=Math.max(.32,scale);
    x=(canvas.clientWidth-w*scale)/2; y=(canvas.clientHeight-32-h*scale)/2;transform();
  }
  function zoom(multiplier,a=canvas.clientWidth/2,b=canvas.clientHeight/2){
    const next=Math.min(2.6,Math.max(.32,scale*multiplier));
    x=a-(a-x)*next/scale; y=b-(b-y)*next/scale; scale=next;transform();
  }
  $('xpFit').onclick=fit;
  $('xpPlus').onclick=()=>zoom(1.2);
  $('xpMinus').onclick=()=>zoom(1/1.2);
  canvas.onwheel=e=>{
    e.preventDefault();
    const r=canvas.getBoundingClientRect();
    zoom(e.deltaY>0?.9:1.1,e.clientX-r.left,e.clientY-r.top);
  };
  canvas.onpointerdown=e=>{
    if(e.target.closest('button'))return;
    drag=[e.clientX-x,e.clientY-y];canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove=e=>{ if(drag){x=e.clientX-drag[0];y=e.clientY-drag[1];transform();} };
  canvas.onlostpointercapture=()=>{drag=null;};
  canvas.onkeydown=e=>{
    if(['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key)){
      e.preventDefault();
      x+=e.key==='ArrowLeft'?50:e.key==='ArrowRight'?-50:0;
      y+=e.key==='ArrowUp'?50:e.key==='ArrowDown'?-50:0;transform();
    }
  };
  new ResizeObserver(()=>{if(panel.open&&w)fit()}).observe(canvas);
  function tab(results){
    answers.hidden=!results; $('xpIndex').hidden=results;
    $('xpBrowse').classList.toggle('picked',!results);
    $('xpResults').classList.toggle('picked',results);
    if(history[pos])history[pos].results=results;
  }
  $('xpBrowse').onclick=()=>tab(false);
  $('xpResults').onclick=()=>tab(true);
  const go=(key,extra={})=>show({key,...extra});
  function cite(key,line){
    const state=history[pos],r=state.answer;
    if(!r||!(key===r.key||r.paths.some(p=>p.target===key))){
      return show({key,line,compute:true,results:true});
    }
    return show({...state,key,line,offset:0,find:'',child_offset:0});
  }
  function pages(host,offset,total,limit,move){
    host.replaceChildren();
    if(total<=limit)return;
    const prev=act('‹',()=>move(offset-limit)),next=act('›',()=>move(offset+limit));
    prev.disabled=offset===0;next.disabled=offset+limit>=total;
    host.append(prev,el('small',(1+offset/limit)+' / '+Math.ceil(total/limit)),next);
  }
  function directory(data,s){
    $('xpFilter').firstElementChild.value=s.find||'';
    $('xpFilter').onsubmit=e=>{
      e.preventDefault();
      show({...s,find:e.target.firstElementChild.value,child_offset:0,results:false});
    };
    tree.replaceChildren(el('small',data.child_total+' 项 · '+(data.trail.at(-1)?.name||'全部模块'),'xpKicker'));
    for(const n of data.children){
      const b=act('',()=>go(n.id),'xpRow');
      b.append(el('b',n.name),el('small',n.level==='function'?n.path+' · L'+n.line:
        n.size+' 个函数 · '+n.outgoing+' 个下游'));
      if(n.id===s.key)b.classList.add('chosen');
      tree.append(b);
    }
    pages($('xpTreePages'),data.child_offset,data.child_total,24,o=>show({...s,child_offset:o,results:false}));
  }
  function responses(s){
    const result=s.answer;
    answers.replaceChildren();
    if(!result)return answers.append(el('p','输入业务问题或选择一个函数，查看可核对的调用路径。'));
    if(s.model?.text){
      answers.append(el('h3',s.model.source+' · 建议'),el('p',s.model.text));
      for(const row of s.model.citations)answers.append(act(short(row.id)+' L'+row.line,()=>cite(row.id,row.line),'xpRow'));
    }
    if(result.candidates.length){
      answers.append(el('small','候选入口 · '+s.query,'xpKicker'));
      for(const hit of result.candidates){
        const b=act('',()=>show({key:hit.id,query:s.query,results:true,compute:true}),'xpRow');
        b.classList.toggle('chosen',hit.id===result.key);
        b.append(el('b',hit.qual),el('small',hit.id.split('::')[0]+' · L'+hit.line),
          el('small',hit.reasons.slice(0,4).join(' · ')));
        answers.append(b);
      }
    }
    if(!result.key)return answers.append(el('p','未找到有依据的入口。请补充对象或函数名。'));
    const paths=el('div');paths.id='xpPaths';
    answers.append(el('h3','调用路径 · '+result.paths.length),paths);
    if(!result.paths.length)paths.append(el('small','没有可展开的静态路径。'));
    for(const path of result.paths){
      const b=act('',()=>cite(path.target,0),'xpRow');
      const steps=path.sites;
      b.append(el('b',steps.map(a=>short(a.target)).join(' → ')),
        el('small',steps.map(a=>short(a.source)+' L'+a.line+(a.uncertain?' · 控制流待确认':'')).join(' / ')));
      const conditions=steps.map(a=>a.condition).filter(Boolean);
      if(conditions.length)b.append(el('small',conditions.join(' ∧ ')));
      paths.append(b);
    }
    answers.append(el('p',result.unresolved+' 处调用未解析'+(result.bounded?' · 已达展示边界':'')));
    for(const [title,list] of [['判断和结果',result.facts],['待核实线索',result.hints]]){
      if(!list.length)continue;
      answers.append(el('h3',title));
      for(const item of list){
        const b=act('',()=>cite(item.id,item.line),'xpRow');
        b.append(el('b',labels[item.kind]+' · '+short(item.id)+' L'+item.line),el('small',item.text));
        answers.append(b);
      }
    }
  }
  function network(s){
    const r=s.answer;
    const nodes=[{id:r.key,depth:0},...r.paths.map(p=>({id:p.target,depth:p.sites.length}))];
    const view={mode:'flow',nodes,edges:r.edges};
    const geometry=layout(view);
    w=geometry.width;h=geometry.height;
    $('xpViewTitle').textContent=nodes.length+' 个函数 · '+r.edges.length+' 处调用'+(r.bounded?' · 局部':'');
    Object.assign(world.style,{width:w+'px',height:h+'px'});
    connect(world,geometry,view,s.key);
    for(const {id,depth} of nodes){
      const point=geometry.points.get(id);
      const selected=s.key===id;
      const b=act('',()=>cite(id,0),'xpTile xpHop '+(selected?'xpSelected':depth?'xpOut':'xpIn'));
      Object.assign(b.style,{left:point.x+'px',top:point.y+'px'});
      const incoming=r.edges.filter(e=>e.target===id);
      b.append(el('small',depth?depth+' 跳 · '+incoming.length+' 处调用':'问题入口'),
        el('b',short(id)),el('small',id.split('::')[0]),
        el('small',incoming.some(e=>e.uncertain)?'控制流待核实':incoming.find(e=>e.condition)?.condition||''));
      b.title=[id,...incoming.map(e=>short(e.source)+' L'+e.line+' '+e.condition)].join('\n');
      world.append(b);
    }
    fit();
  }
  function scene(data,s){
    const center=data.trail.at(-1);
    world.replaceChildren();$('xpPages').replaceChildren();
    const multi=$('xpNetwork');
    multi.hidden=!s.answer?.key;
    multi.textContent=s.network?'返回邻域':'展开多跳图';
    multi.onclick=()=>show({...s,network:!s.network});
    if(s.network&&s.answer?.key)return network(s);
    $('xpViewTitle').textContent=center?'上游 '+data.incoming.total+'　 /　下游 '+data.outgoing.total:'项目概览';
    if(!center){w=400;h=100;world.append(el('p','当前目录没有可显示的模块。'));return;}
    pages($('xpPages'),data.offset,Math.max(data.incoming.total,data.outgoing.total),data.limit,
      offset=>show({...s,offset}));
    const left=data.incoming.items,right=data.outgoing.items;
    const dx=296,dy=99,cw=204,ch=76,cx=left.length?dx:0;
    w=cx+cw+(right.length?dx:0);
    h=Math.max(left.length,right.length,1)*dy;
    Object.assign(world.style,{width:w+'px',height:h+'px'});
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('width',w);svg.setAttribute('height',h);world.append(svg);
    function place(node,x,y){
      Object.assign(node.style,{left:x+'px',top:y+'px'});
      return node;
    }
    function tile(n,cls){
      const open=()=>n.level==='function'?show({key:n.id,compute:true,results:true}):go(n.id);
      const b=act('',open,'xpTile '+cls);
      b.title=n.name+' · '+n.path;
      b.append(el('small',kind[n.level]+(n.cycle?' · 环':'')),el('b',n.name),
        el('small',n.line?n.path+' · L'+n.line:n.size+' 个函数 · '+n.files+' 个文件'));
      return b;
    }
    world.append(place(tile(center,'xpSelected'),cx,(h-ch)/2));
    for(const [rows,isLeft] of [[left,true],[right,false]]){
      const side=el('div');side.id=isLeft?'xpLeft':'xpRight';world.append(side);
      rows.forEach(({node,count,sample},i)=>{
        const cy=h/2+(i-(rows.length-1)/2)*dy;
        side.append(place(tile(node,isLeft?'xpIn':'xpOut'),isLeft?0:cx+dx,cy-ch/2));
        const a=isLeft?cw:cx+cw, b=isLeft?cx:cx+dx;
        const start=isLeft?cy:h/2, end=isLeft?h/2:cy;
        const line=document.createElementNS(svg.namespaceURI,'path');
        const from=start===end?start:start+(end>start?1:-1)*Math.min(26,Math.abs(end-start)*.1);
        line.setAttribute('d','M'+a+' '+start+' C'+(a+48)+' '+from+' '+(b-48)+' '+end+' '+b+' '+end+
          ' m-7 -4 l7 4 -7 4');
        svg.append(line);
        const tag=act(count>1?'×'+count:'L'+sample.line,()=>cite(sample.source,sample.line),'xpLine');
        tag.title=short(sample.source)+' L'+sample.line+' → '+short(sample.target)+' '+sample.condition+
          (count>1?' · 点击看首个调用点':'');
        side.append(place(tag,isLeft?a+20:b-20,cy));
      });
    }
    fit();
  }
  function detail(data,s){
    const n=data.trail.at(-1);
    inspector.replaceChildren();
    if(!n)return;
    inspector.append(el('small',kind[n.level]+'  /  '+(n.cycle?'存在循环':'结构详情'),'xpKicker'),el('h2',n.name));
    if(!data.source){
      inspector.append(el('p',n.size+' 个函数 · '+data.internal+' 个内部调用 · '+n.unresolved+' 处未解析'));
      if(n.concepts.length)inspector.append(el('p',n.concepts.join('　·　')));
      if(n.size)inspector.append(act('进入'+kind[n.level]+' →',()=>go(n.id),'primary'));
      if(n.leader)inspector.append(el('h3','代表函数'),act(n.leader,()=>show({key:n.leader,compute:true,results:true}),'xpRow'));
      inspector.append(el('h3','邻近调用点'));
      for(const r of [...data.incoming.items,...data.outgoing.items]){
        const site=r.sample;
        inspector.append(act(short(site.source)+' L'+site.line+' → '+short(site.target),
          ()=>cite(site.source,site.line),'xpRow'));
      }
      return;
    }
    const g=data.group;
    inspector.append(el('p',n.path+' · L'+n.line),el('p',(g.kind==='manual'?'已确认':'推断归属')+' · '+g.label,'xpTag'));
    const actions=el('div','','row');
    actions.append(act('查看流程',()=>{panel.close();navigate(n.id);},'primary'),
      act('校正业务组',()=>{panel.close();understand(n.id);},'','xpCalibrate'));
    inspector.append(actions);
    if(n.writes.length)inspector.append(el('p','写入 · '+n.writes.join(' / ')));
    if(data.source.raises.length)inspector.append(el('p','异常 · '+data.source.raises.join(' / ')));
    const pre=el('pre');pre.id='xpCode';
    data.source.lines.forEach((text,i)=>{
      const line=data.source.start+i,row=el('div',text||' ');
      row.dataset.line=line;
      if(line===(s.line||n.line))row.className='current';
      pre.append(row);
    });
    inspector.append(el('h3','源代码 · 只读'),pre);
    const current=pre.querySelector('.current');
    if(current)pre.scrollTop=current.offsetTop-pre.clientHeight/3;
    if(data.source.unbound.length){
      inspector.append(el('h3','未解析调用 · '+n.unresolved));
      for(const call of data.source.unbound)inspector.append(act(call.expression+' L'+call.line,()=>cite(n.id,call.line),'xpRow'));
    }
  }
  async function show(options,position=null){
    const id=++serial,s={...options};
    msg('正在读取架构…');
    try{
      if(s.compute){
        s.answer=await api('explain',{key:s.key||'',query:s.query||'',stamp});
        if(id!==serial)return;
        s.key=s.answer.key||'';delete s.compute;
      }
      const args={key:s.key||'',stamp:s.answer?.stamp||stamp,offset:s.offset||0,find:s.find||'',child_offset:s.child_offset||0};
      const data=await api('explore',args);
      if(id!==serial)return;
      const active=!data.key&&data.children.length?
        await api('explore',{key:data.children[0].id,stamp:data.stamp,offset:args.offset}):data;
      const dir=data.source?await api('explore',{key:data.trail.at(-2).id,stamp:data.stamp,find:args.find,child_offset:args.child_offset}):data;
      if(id!==serial)return;
      stamp=data.stamp;
      if(position===null){
        history.splice(pos+1);history.push(s);if(history.length>40)history.shift();
        pos=history.length-1;
      }else pos=position;
      $('xpBack').disabled=pos===0;$('xpNext').disabled=pos>=history.length-1;
      $('xpTrail').replaceChildren(act($('project').textContent||'项目',()=>go('')),
        ...data.trail.map(n=>act('›　'+n.name,()=>go(n.id))));
      $('xpStats').textContent=data.stats.modules+' 模块　'+data.stats.functions.toLocaleString()+' 函数　'+data.pending+' 待复核';
      msg('');question.value=s.query||'';
      directory(dir,s);responses(s);tab(!!s.results);scene(active,s);detail(active,s);
      inspector.scrollTop=0;
      if(!s.line)answers.scrollTop=0;
      if(!data.key&&!s.answer?.key&&s.query)msg('未匹配到业务入口。画布保留项目概览。');
    }catch(e){if(id===serial)msg(e.message);}
  }
  $('xpBack').onclick=()=>show(history[pos-1],pos-1);
  $('xpNext').onclick=()=>show(history[pos+1],pos+1);
  $('xpAsk').onsubmit=e=>{e.preventDefault();show({query:question.value.trim(),compute:true,results:true})};
  $('xpModel').onclick=async()=>{
    const query=question.value.trim();
    if(!query||!confirm('向 DeepSeek 和百炼提交公开工单及本次问题，可能计费。请确认问题不含私密信息。'))return;
    const id=++serial;msg('正在核对公开工单的模型回答…');
    try{
      const data=await api('ask',{query});
      if(id!==serial)return;
      await show({query,key:data.hits[0]?.id||'',compute:true,results:true,model:data.answer});
    }catch(e){if(id===serial)msg(e.message);}
  };
  async function start(){
    history=[];pos=-1;stamp='';
    $('xpModel').hidden=true;
    const id=++serial;
    const status=await api('status');
    if(id!==serial)return;
    $('xpModel').hidden=!status.online;
    await go('');
  }
  $('xpReset').onclick=start;
  $('exploreOpen').onclick=()=>{panel.showModal();start();};
  $('xpClose').onclick=()=>panel.close();
  panel.onclose=()=>{++serial;};
}
