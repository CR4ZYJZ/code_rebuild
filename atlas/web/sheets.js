const $=id=>document.getElementById(id);
const svg=(tag,attrs)=>{
  const n=document.createElementNS('http://www.w3.org/2000/svg',tag);
  for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
  return n;
};
const clamp=(v,lo,hi)=>Math.min(hi,Math.max(lo,v));
const W=206,H=84;

export function sheetEditor({el,api,review}){
  const panel=$('sheetDialog'),viewport=$('sheetViewport'),plane=$('sheetPlane');
  const field=$('sheetName'),notice=$('sheetNotice');
  let sheet,keys,focus,state,base,selected,units,undo,redo,drag,scale,width,height,saving,session=0;
  const message=s=>{notice.textContent=s;};
  function initial(){
    const positions={};
    let col=0;
    for(const lane of sheet.layout){
      for(let i=0;i<lane.length;i+=7){
        const group=lane.slice(i,i+7);
        group.forEach((k,j)=>{positions[k]=[45+col*274,48+j*122];});
        col++;
      }
    }
    return {positions,groups:[]};
  }
  const dirty=()=>base!==JSON.stringify(state);
  const chosen=()=>units.filter(u=>selected.has(u.id));
  const members=()=>chosen().flatMap(u=>u.keys);
  function history(old){
    if(JSON.stringify(state)===old)return;
    undo.push(old);if(undo.length>60)undo.shift();redo=[];
  }
  function apply(fn){
    const before=JSON.stringify(state);fn();history(before);draw();
  }
  function restore(from,to){
    if(!from.length)return;
    to.push(JSON.stringify(state));state=JSON.parse(from.pop());selected.clear();field.value='';draw();
  }
  function details(){
    const rows=chosen(),ids=members(),current=new Set(ids);
    const incoming=sheet.edges.filter(e=>current.has(e.target)&&!current.has(e.source));
    const outgoing=sheet.edges.filter(e=>current.has(e.source)&&!current.has(e.target));
    const summary=$('sheetDetails');
    $('sheetSelected').textContent=ids.length+' 个'+(sheet.level==='function'?'函数':'模块');
    $('sheetGroup').disabled=rows.length<2;
    $('sheetSplit').disabled=!rows.some(u=>u.keys.length>1);
    $('sheetAlign').disabled=rows.length<2;
    $('sheetReview').hidden=sheet.level!=='function';
    $('sheetReview').disabled=!ids.length;
    $('shAssign').disabled=!ids.length||saving;
    $('shPreview').disabled=dirty()||!sheet.revision||sheet.stale||saving;
    $('shRead').hidden=!sheet.job||dirty();
    $('shMove').hidden=!sheet.parents[$('shApproval').value];
    $('shMove').disabled=$('shPreview').disabled;
    const assigned=new Set(ids.map(k=>state.parts?.[k]||'未分配'));
    $('shHint').textContent=(ids.length?'选区 · '+[...assigned].join('、')+'。':'')+
      (sheet.approved.length?'分配后保存草稿，再核对已确认组。':'请先确认业务组并显示全部成员。');
    $('sheetUndo').disabled=!undo.length;$('sheetRedo').disabled=!redo.length;
    $('sheetSave').disabled=saving||!dirty();
    const inside=sheet.edges.filter(e=>current.has(e.target)&&current.has(e.source))
      .reduce((n,e)=>n+e.count,0)+sheet.nodes.reduce((n,u)=>n+(current.has(u.id)?u.internal:0),0);
    summary.replaceChildren(el('p',inside+' 处内部调用 · '+incoming.length+' 组传入 · '+outgoing.length+' 组传出'));
    for(const key of ids)summary.append(el('div',key.includes('::')?key:sheet.nodes.find(n=>n.id===key).name,'shMember'));
    if(ids.length)summary.append(el('h4','当前图内的边界调用'));
    for(const e of [...incoming,...outgoing].slice(0,18)){
      const site=e.sample;
      summary.append(el('p',site.source+' L'+site.line+' → '+site.target+'　× '+e.count,'shSite'));
    }
    if(!ids.length)summary.append(el('p','框选或按住 Shift 点击多个节点，即可组合或整理。组合只改变图的显示。'));
    message('v'+sheet.revision+' · '+(dirty()?'有未保存修改':'已同步')+' · '+sheet.outside+' 处视图外调用');
  }
  function visible(){
    const grouped=new Map();
    for(const g of state.groups)for(const k of g.keys)grouped.set(k,g);
    const byId=new Map();
    for(const n of sheet.nodes){
      const group=grouped.get(n.id);
      const u=group||{keys:[n.id],name:n.name};
      const id=u.keys[0],pos=state.positions[id];
      if(!byId.has(id))byId.set(id,{id,keys:u.keys,name:u.name,x:pos[0],y:pos[1],size:0,inside:0});
      byId.get(id).size+=n.size;byId.get(id).inside+=n.internal;
    }
    const links=new Map();
    for(const e of sheet.edges){
      const a=grouped.get(e.source)?.keys[0]||e.source,b=grouped.get(e.target)?.keys[0]||e.target;
      if(a===b){byId.get(a).inside+=e.count;continue;}
      const pair=JSON.stringify([a,b]);
      if(!links.has(pair))links.set(pair,{a:byId.get(a),b:byId.get(b),count:0});
      links.get(pair).count+=e.count;
    }
    units=[...byId.values()];
    return [...links.values()];
  }
  function scaleTo(value){
    scale=clamp(value,.2,2);
    plane.style.transform='scale('+scale+')';
    $('sheetFit').textContent=Math.round(scale*100)+'%';
  }
  function fit(){
    scaleTo(Math.min(1.15,(viewport.clientWidth-8)/width,(viewport.clientHeight-8)/height));
    viewport.scrollTo(0,0);
  }
  function draw(light=false){
    const links=visible();
    width=Math.max(...units.map(n=>n.x))+W+50;height=Math.max(...units.map(n=>n.y))+H+48;
    Object.assign(plane.style,{width:width+'px',height:height+'px'});
    const canvas=svg('svg',{width,height});
    const marker=svg('marker',{id:'shTip',markerWidth:7,markerHeight:7,refX:6,refY:3,orient:'auto'});
    marker.append(svg('path',{d:'M0 0 L6 3 L0 6 Z',fill:'#367f90'}));canvas.append(marker);
    plane.replaceChildren(canvas);
    for(const {a,b,count} of links){
      const forward=b.x>=a.x;
      const x=a.x+(forward?W:0),end=b.x+(forward?0:W),y=a.y+H/2,z=b.y+H/2;
      const bend=forward?42:-42;
      let d='M'+x+' '+y+' C'+(x+bend)+' '+y+' '+(end-bend)+' '+z+' '+end+' '+z;
      if(Math.abs(b.x-a.x)<W){
        const right=Math.max(a.x,b.x)+W+38;
        d='M'+(a.x+W)+' '+y+' C'+right+' '+y+' '+right+' '+z+' '+(b.x+W)+' '+z;
      }
      const wire=svg('path',{d,fill:'none',stroke:'#568e9e','stroke-width':1.8,'marker-end':'url(#shTip)'});
      const title=svg('title',{});title.textContent=a.name+' → '+b.name+'　'+count+' 处';
      wire.append(title);canvas.append(wire);
    }
    for(const u of units){
      const card=el('button','','shCard');
      card.style.left=u.x+'px';card.style.top=u.y+'px';card.dataset.key=u.id;
      card.setAttribute('aria-pressed',String(selected.has(u.id)));
      const grouped=u.keys.length>1;
      card.classList.toggle('shGroup',grouped);
      card.title=u.name+' · '+u.keys.join('、');
      const parts=[...new Set(u.keys.map(k=>state.parts?.[k]||''))];
      const label=parts.length>1?'多项职责':parts[0]?'包 · '+parts[0]:'';
      card.append(el('small',label||(grouped?'组合 · '+u.keys.length+' 个节点':sheet.level==='function'?'函数':'模块')),
        el('b',u.name),el('span',u.size+' 个函数　·　'+u.inside+' 处内部调用'));
      card.onclick=e=>{if(!e.detail){pick(u.id,e.shiftKey);draw();}};
      plane.append(card);
    }
    if(!light)details();
  }
  function pick(id,add){
    if(!add)selected.clear();
    if(add&&selected.has(id))selected.delete(id);else selected.add(id);
    const group=state.groups.find(g=>g.keys[0]===id);
    if(!add)field.value=group?.name||'';
  }
  function point(e){
    const rect=plane.getBoundingClientRect();
    return [(e.clientX-rect.left)/scale,(e.clientY-rect.top)/scale];
  }
  viewport.onpointerdown=e=>{
    if(e.button!==0||saving)return;
    const card=e.target.closest('.shCard'),[x,y]=point(e);
    viewport.setPointerCapture(e.pointerId);
    drag={x,y,id:e.pointerId,old:JSON.stringify(state),prior:new Set(selected),extra:e.shiftKey};
    if(card){
      const id=card.dataset.key;
      if(!selected.has(id)||e.shiftKey)pick(id,e.shiftKey);
      else drag.single=id;
      drag.keys=members();drag.original=JSON.parse(drag.old).positions;draw();
    }else{
      drag.box=el('div','','shBox');plane.append(drag.box);
    }
  };
  viewport.onpointermove=e=>{
    if(!drag||drag.id!==e.pointerId)return;
    const [x,y]=point(e),dx=x-drag.x,dy=y-drag.y;
    if(!drag.moved&&Math.abs(dx)+Math.abs(dy)<4)return;
    drag.moved=true;
    if(drag.box){
      const l=Math.min(x,drag.x),t=Math.min(y,drag.y);
      Object.assign(drag.box.style,{left:l+'px',top:t+'px',width:Math.abs(dx)+'px',height:Math.abs(dy)+'px'});
      selected=new Set(drag.extra?drag.prior:[]);
      for(const u of units)if(u.x+W>=l&&u.x<=l+Math.abs(dx)&&u.y+H>=t&&u.y<=t+Math.abs(dy))selected.add(u.id);
      for(const c of plane.querySelectorAll('.shCard'))c.setAttribute('aria-pressed',String(selected.has(c.dataset.key)));
    }else{
      for(const k of drag.keys){
        const [a,b]=drag.original[k];state.positions[k]=[clamp(Math.round(a+dx),0,20000),clamp(Math.round(b+dy),0,20000)];
      }
      draw(true);
    }
  };
  viewport.onpointerup=e=>{
    if(!drag||drag.id!==e.pointerId)return;
    if(!drag.moved&&drag.single)pick(drag.single,false);
    if(!drag.moved&&drag.box&&!drag.extra)selected.clear();
    history(drag.old);drag=null;draw();
  };
  viewport.onlostpointercapture=()=>{if(drag){state=JSON.parse(drag.old);selected=drag.prior;drag=null;draw();}};
  $('sheetGroup').onclick=()=>{
    const name=field.value.trim(),ids=members();
    if(!name)return message('请先填写组合名称');
    apply(()=>{
      state.groups=state.groups.filter(g=>!selected.has(g.keys[0]));
      state.groups.push({name,keys:ids});selected=new Set([ids[0]]);
    });
  };
  $('sheetSplit').onclick=()=>apply(()=>{
    const ids=members();state.groups=state.groups.filter(g=>!selected.has(g.keys[0]));
    selected=new Set(ids);field.value="";
  });
  $('sheetAlign').onclick=()=>apply(()=>{
    const list=chosen(),x=Math.min(...list.map(n=>n.x)),y=Math.min(...list.map(n=>n.y));
    list.forEach((u,i)=>{
      for(const k of u.keys){
        const xy=state.positions[k];
        state.positions[k]=[clamp(x+250*Math.floor(i/5)+xy[0]-u.x,0,20000),clamp(y+116*(i%5)+xy[1]-u.y,0,20000)];
      }
    });
  });
  $('sheetReset').onclick=()=>{apply(()=>{state.positions=initial().positions;});fit();};
  $('sheetUndo').onclick=()=>restore(undo,redo);
  $('sheetRedo').onclick=()=>restore(redo,undo);
  $('sheetMinus').onclick=()=>scaleTo(scale/1.2);$('sheetPlus').onclick=()=>scaleTo(scale*1.2);$('sheetFit').onclick=fit;
  $('sheetSave').onclick=async()=>{
    const id=session,snapshot=JSON.stringify(state);
    saving=true;$('sheetSave').disabled=true;
    try{
      const result=await api('save_sheet',{keys,stamp:sheet.stamp,drawing:state,revision:sheet.revision});
      if(session!==id)return;
      sheet.revision=result.revision;sheet.stale=false;sheet.job='';sheet.jobs={};base=snapshot;details();
      message('已保存 v'+sheet.revision+(dirty()?'，仍有后续修改':''));
    }catch(e){if(session===id)message(e.message);}
    finally{if(session===id){
      const previous=notice.textContent;saving=false;details();message(previous);
    }}
  };
  $('shAssign').onclick=()=>{
    const value=$('shPart').value.trim(),ids=members();
    if(!/^[a-z][a-z0-9_]{0,29}$/.test(value))return message('职责名使用小写字母开头，可含数字和下划线。');
    apply(()=>{state.parts||={};for(const k of ids)state.parts[k]=value;});
  };
  const check=$('shDialog'),paper=$('shReviewBody'),confirmBtn=$('shConfirm'),feedback=$('shFeedback');
  let busy=false;
  function show(title,status){
    $('shTitle').textContent=title;$('shState').textContent=status;paper.replaceChildren();feedback.textContent='';
    confirmBtn.hidden=true;
    if(!check.open)check.showModal();
  }
  const safely=fn=>async()=>{
    if(busy)return;
    busy=true;confirmBtn.disabled=true;
    try{await fn();}catch(e){feedback.textContent=e?.message||'核验失败，请重新打开画布。';}
    finally{busy=false;confirmBtn.disabled=false;}
  };
  $('shDone').onclick=()=>{if(!busy)check.close();};
  check.oncancel=e=>{if(busy)e.preventDefault();};
  function confirmAction(label,fn){
    confirmBtn.textContent=label;confirmBtn.hidden=false;confirmBtn.onclick=safely(fn);
  }
  function mapping(data){
    for(const [key,dest] of Object.entries(data.mapping)){
      const line=el('div','','shMapping');
      line.append(el('b',key),el('span',data.parts?.[key]||''),el('code',dest));paper.append(line);
    }
  }
  async function read(){
    const job=sheet.job;
    show('副本回读',job);
    const data=await api('sync_scan',{job});
    $('shState').textContent='v'+data.revision+'　'+(data.blocked.length?'同步受阻':data.dirty?'有变化待核验':'与登记图一致');
    mapping(data);
    for(const change of data.changed){
      paper.append(el('h3',change.key+' · '+change.fields.join(' / ')),
        el('p','登记版本'),el('pre',change.before.source),el('p','副本当前版本'),el('pre',data.nodes[change.key].source));
    }
    for(const reason of data.blocked)paper.append(el('p',reason,'brCaution'));
    feedback.textContent='仅接受符合契约且实现语法树未变的编辑。同步更新副本登记，原工程保持只读。';
    if(data.dirty&&!data.blocked.length)confirmAction('同步到副本图',async()=>{
      await api('sync_accept',{job,stamp:data.stamp});await read();
    });
  }
  $('shApproval').onchange=()=>{sheet.job=sheet.jobs[$('shApproval').value]||'';details();};
  $('shRead').onclick=safely(read);
  $('shMove').onclick=safely(()=>preview(true));
  $('shPreview').onclick=safely(()=>preview(false));
  async function preview(inherit){
    const group=Number($('shApproval').value),module=$('shModule').value.trim();
    const approved=sheet.approved.find(g=>g.id===group);
    if(dirty()||!approved)return message('请先保存草稿并选择已确认业务组。');
    const parts=approved.keys.map(k=>state.parts?.[k]);
    if(parts.some(p=>!p)||new Set(parts).size<2)return message('请为组内每个函数分配职责，至少两个不同的包。');
    if(!/^[a-z][a-z0-9_]{0,39}$/.test(module))return message('请填写小写字母开头的模块前缀。');
    const args={keys,revision:sheet.revision,group,module,stamp:sheet.stamp,parent:inherit?sheet.parents[group]:''};
    show('隔离分包预览',approved.label+' · 草稿 v'+sheet.revision);
    const plan=await api('sheet_plan',args);
    if(inherit)paper.append(el('h3','继承 '+args.parent+' · v'+plan.origin.revision+' · 迁移 '+plan.moves.length+' 个函数'),
      el('p',plan.moves.join('、')),el('small','保留已确认的实现。原副本保留，可从图码同步记录查看。'));
    else if(sheet.parents[group])paper.append(el('p','从原项目创建，不继承先前副本中的人工编辑。','brCaution'));
    mapping(plan);
    for(const b of plan.blocked)paper.append(el('p',b.id+'　'+b.reason,'brCaution'));
    if(plan.blocked.length)return;
    paper.append(el('h3','源文件差异'),el('pre',plan.diff));
    feedback.textContent=plan.packages.length+' 个包 · '+plan.crossings.length+' 处跨包调用 · 只生成隔离副本，不运行代码';
    confirmAction('确认生成副本',async()=>{
      const created=await api('sheet_create',{...args,preview:plan.preview});
      sheet.parents[group]=sheet.jobs[group]=sheet.job=created.job;details();await read();
      paper.prepend(el('p','副本目录 · '+created.directory));
    });
  }
  $('sheetReview').onclick=()=>{
    const ids=members(),entry=ids.includes(focus)?focus:ids[0];
    if(!entry||saving)return;
    if(dirty())return message('请先保存布局，再带入业务校正。');
    panel.close();review({entry,keys:ids,label:field.value.trim()||entry.split('::')[1],stamp:sheet.stamp});
  };
  panel.onkeydown=e=>{
    if(e.target.tagName==='INPUT'||drag)return;
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){
      e.preventDefault();if(e.shiftKey)restore(redo,undo);else restore(undo,redo);
    }
  };
  const leave=()=>{
    if(saving){message('正在保存，请稍候再关闭。');return false;}
    return !dirty()||confirm('放弃未保存的画布修改？');
  };
  panel.oncancel=e=>{if(!leave())e.preventDefault();};
  panel.onclose=()=>{session++;drag=null;};
  $('sheetClose').onclick=()=>{if(leave())panel.close();};
  return async(ids,stamp,entry)=>{
    const id=++session;
    const data=await api('sheet',{keys:ids,stamp});
    if(session!==id||!$('panorama').open)return;
    sheet=data;keys=ids;focus=entry;selected=new Set();undo=[];redo=[];saving=false;field.value='';
    state=data.drawing||initial();base=JSON.stringify(state);
    $('shPhysical').hidden=sheet.level!=='function';
    $('shReviewed').hidden=!sheet.approved.length;
    $('shApproval').replaceChildren(...sheet.approved.map(g=>new Option(g.label+' · '+g.keys.length+' 个函数',g.id)));
    $('shPart').value='';$('shModule').value='feature';
    $('sheetTitle').textContent=(sheet.level==='function'?'函数邻域':'项目模块')+'　·　'+sheet.nodes.length+' 个节点';
    panel.showModal();draw();fit();
    if(data.stale)message('旧稿证据已变化，请按当前架构重新核对。');
  };
}
