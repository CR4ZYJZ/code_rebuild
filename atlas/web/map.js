const $=id=>document.getElementById(id);
const levels={module:'模块',feature:'功能组',function:'函数',business:'业务单元'};
const modes={group:'模块依赖',business:'业务归属',entries:'全部入口',shared:'多调用方函数',cycles:'递归与循环',isolated:'未连接函数',flow:'业务链路'};
const basis={entry:'单一入口',shared:'多入口共享',isolated:'无解析调用'};
const label=id=>id.split('::').at(-1);
const svg=(tag,attrs={})=>{
  const item=document.createElementNS('http://www.w3.org/2000/svg',tag);
  for(const [k,v] of Object.entries(attrs))item.setAttribute(k,v);
  return item;
};

export function layout(data,step=141){
  const points=new Map(),depth=new Map(data.nodes.map(n=>[n.id,n.depth||0]));
  if(data.mode!=='flow'){
    for(let i=0;i<data.nodes.length;i++){
      for(const e of data.edges)if(!e.cycle)
        depth.set(e.target,Math.max(depth.get(e.target),Math.min(4,1+depth.get(e.source))));
    }
  }
  let stacks=[];
  for(const n of data.nodes)(stacks[depth.get(n.id)]??=[]).push(n);
  stacks=stacks.filter(Boolean);
  if(stacks.length===1&&data.nodes.length>3){
    stacks=[];
    const cols=Math.min(4,Math.ceil(Math.sqrt(data.nodes.length)));
    data.nodes.forEach((n,i)=>(stacks[i%cols]??=[]).push(n));
  }
  const h=Math.max(1,...stacks.map(c=>c.length))*step+40;
  stacks.forEach((col,i)=>col.forEach((n,j)=>{
    points.set(n.id,{x:33+i*301,y:Math.round(h/2+(j-(col.length-1)/2)*step-54)});
  }));
  return {points,width:Math.max(310,stacks.length*301-15),height:h};
}

export function connect(board,geometry,data,selected){
  const layer=svg('svg',{width:geometry.width,height:geometry.height});
  const defs=svg('defs');
  const colors={base:'#b1c5d6',focus:'#118473',cycle:'#be7829'};
  for(const [id,color] of Object.entries(colors)){
    const tip=svg('marker',{id:'tip-'+id,markerWidth:7,markerHeight:7,refX:6,refY:3,orient:'auto'});
    tip.append(svg('path',{d:'M0 0 L6 3 L0 6 Z',fill:color}));defs.append(tip);
  }
  layer.append(defs);
  const active=e=>e.source===selected||e.target===selected;
  for(const e of [...data.edges].sort((a,b)=>active(a)-active(b))){
    const a=geometry.points.get(e.source),b=geometry.points.get(e.target);
    const kind=e.cycle?'cycle':active(e)?'focus':'base',color=colors[kind];
    let path,cx,cy;
    if(a===b){
      path='M'+(a.x+180)+' '+a.y+' c0 -36 68 -36 68 18 q0 25 -26 25';
      cx=a.x+236;cy=a.y;
    }else if(a.x===b.x){
      const sign=a.y<b.y?1:-1;
      const x=a.x+(sign>0?220:0),y=a.y+54,z=b.y+54;
      path='M'+x+' '+y+' C'+(x+38*sign)+' '+y+' '+(x+38*sign)+' '+z+' '+x+' '+z;
      cx=x+28*sign;cy=(y+z)/2;
    }else{
      const backwards=a.x>b.x;
      const x=a.x+(backwards?0:220),y=a.y+(backwards?74:43),u=b.x+(backwards?220:0),v=b.y+(backwards?74:43);
      cx=(x+u)/2;cy=(y+v)/2;
      path='M'+x+' '+y+' C'+cx+' '+y+' '+cx+' '+v+' '+u+' '+v;
    }
    layer.append(svg('path',{d:path,fill:'none',stroke:color,'stroke-width':active(e)?2.4:1.35,
      opacity:active(e)?1:data.edges.length>15?.23:.72,'marker-end':'url(#tip-'+kind+')'}));
    if(e.count>1&&(active(e)||data.edges.length<12)){
      const t=svg('text',{x:cx,y:cy+4,'font-size':12,'text-anchor':'middle',fill:color});
      t.textContent=e.count;
      layer.append(svg('circle',{cx,cy,r:12,fill:'white',stroke:color}),t);
    }
  }
  board.querySelector('svg')?.remove();
  board.prepend(layer);
}

function mermaid(data){
  const ids=new Map(data.nodes.map((n,i)=>[n.id,'n'+i]));
  const clean=s=>s.replace(/[^\p{L}\p{N} ._]/gu,c=>'#'+c.codePointAt(0)+';');
  return ['flowchart LR','  %% '+data.snapshot+' · '+data.nodes.length+'/'+data.total,
    ...data.nodes.map(n=>'  '+ids.get(n.id)+'["'+clean(n.name)+'"]'),
    ...data.edges.map(e=>'  '+ids.get(e.source)+' -->|'+e.count+'| '+ids.get(e.target))].join('\n')+'\n';
}

export function installMap({el,button,api,download,jump,understand}){
  const dialog=$('mapPanel'),board=$('mapScene'),stage=$('mapStage'),info=$('mapInspect');
  let state,request=0,selection=0,zoom=1,geometry;
  function warn(text){
    $('mapAlert').hidden=false;$('mapAlert').textContent=text;
  }
  function scale(ratio){
    zoom=Math.min(1.6,Math.max(.3,ratio));
    board.style.transform='scale('+zoom+')';
    Object.assign($('mapSizer').style,{width:Math.ceil(geometry.width*zoom)+'px',height:Math.ceil(geometry.height*zoom)+'px'});
  }
  function fit(){
    if(geometry)scale(Math.min(1,(stage.clientWidth-8)/geometry.width,(stage.clientHeight-8)/geometry.height));
  }
  $('mapMinus').onclick=()=>{if(geometry)scale(zoom/1.2)};
  $('mapFit').onclick=fit;
  $('mapPlus').onclick=()=>{if(geometry)scale(zoom*1.2)};
  $('mapClose').onclick=()=>dialog.close();
  dialog.onclose=()=>{request++;selection++};
  $('mapOpen').onclick=()=>{dialog.showModal();load('group','','',0,true)};
  $('mapMermaid').onclick=()=>state&&download('architecture.mmd',mermaid(state));
  $('mapExport').onclick=async()=>{
    if(!state)return;
    try{
      const data=await api('architecture_export',{stamp:state.stamp});
      download('architecture.json',JSON.stringify(data,null,2));
    }catch(e){warn(e.message)}
  };
  $('mapFilter').onsubmit=e=>{e.preventDefault();if(state)load(state.mode,state.scope,$('mapQuery').value.trim())};
  async function source(key,line){
    const serial=++selection;
    try{
      const n=await api('architecture_source',{key,stamp:state.stamp});
      if(serial!==selection||!dialog.open)return;
      dialog.close();jump(key,line,n);
    }catch{if(serial===selection)warn('无法核对当前行号，请重新打开架构图后再定位。')}
  }
  async function inspect(id,offset=0){
    const serial=++selection;
    for(const item of board.querySelectorAll('.mapCard'))item.classList.toggle('picked',item.dataset.id===id);
    connect(board,geometry,state,id);
    info.replaceChildren(el('small','读取调用证据…'));
    try{
      const n=await api('architecture_detail',{key:id,stamp:state.stamp,offset});
      if(serial!==selection)return;
      const isFn=n.level==='function';
      const tags=el('div','','mapTags'),actions=el('div','','mapActions'),sites=el('div');
      sites.id='mapSites';
      info.scrollTop=0;
      info.replaceChildren(el('small',levels[n.level]+' · '+(isFn?'源码定义':'按结构推断')),el('h2',n.name));
      if(n.path)info.append(el('small',n.path+(isFn?' · L'+n.line:'')));
      if(n.basis)info.append(el('small',basis[n.basis]+' · '+n.files+' 个文件 · '+n.size+' 个函数'));
      if(n.title!==n.name)info.append(el('p',n.title));
      for(const c of n.concepts||[])tags.append(el('span',c));
      info.append(tags,el('p',n.incoming+' 上游　'+n.outgoing+' 下游　'+n.unresolved+' 未解析','mapNote'));
      if(n.cycle)info.append(el('p','循环涉及 '+n.cycle_members.length+' 个节点','mapNote mapRisk'));
      if(n.writes.length)info.append(el('p','写入线索　'+n.writes.join('、')));
      if(isFn)actions.append(button('查看源码','mapSource',()=>source(id,n.line),'primary'));
      else if(n.children)actions.append(button(n.level==='module'?'展开功能组':'展开函数','mapDive',()=>load(n.basis?'business':'group',id),'primary'));
      if(isFn)actions.append(button('业务归属','mapOwner',()=>load('business',n.business)));
      if(n.leader)actions.append(button('追踪业务链','mapFollow',()=>load('flow',n.leader)));
      if(n.leader)actions.append(button('理解与校正','mapUnderstand',()=>{dialog.close();understand(n.leader)}));
      info.append(actions);
      if(n.ownership){
        const why=el('details');why.id='mapWhy';
        why.append(el('summary','归属依据 · '+basis[n.ownership.basis]));
        if(!n.ownership.examples.length)why.append(el('p','没有解析出的关联调用。请另行排查动态调用和外部入口。'));
        for(const path of n.ownership.examples){
          why.append(button(label(path.entry)+' · '+path.hops+' 跳','',()=>load('flow',path.entry)));
          for(const e of path.sites)why.append(button(label(e.source)+' L'+e.line+' #'+e.order+' → '+label(e.target),
            '',()=>source(e.source,e.line)));
          if(path.hops>path.sites.length)why.append(el('small','仅列出前 12 跳'));
        }
        info.append(why);
      }
      if(n.unbound.length){
        const pending=el('details');
        pending.append(el('summary','未解析调用 · 至多展示 30 处'));
        for(const u of n.unbound)pending.append(button('L'+u.line+'　'+u.expression,'',()=>source(id,u.line)));
        info.append(pending);
      }
      info.append(el('h3','调用证据 · '+n.total+' 处'),sites);
      for(const site of n.sites){
        const b=button(label(site.source)+' → '+label(site.target),'',()=>source(site.source,site.line));
        b.append(el('small',site.source.split('::')[0]+'　L'+site.line+' #'+site.order+' · '+({out:'调用',in:'被调用',internal:'内部'})[site.relation],'mapLine'));
        if(site.condition)b.append(el('small',site.condition));
        sites.append(b);
      }
      if(!n.sites.length)info.append(el('p','当前解析结果中没有关联调用点。'));
      if(offset)info.append(button('上一页','',()=>inspect(id,offset-30)));
      if(offset+n.sites.length<n.total)info.append(button('下一页','',()=>inspect(id,offset+30)));
    }catch(e){if(serial===selection)warn(e.message)}
  }
  async function load(mode,scope='',query='',offset=0,fresh=false){
    const serial=++request;
    selection++;
    $('mapQuery').value=query;
    $('mapAlert').hidden=true;
    $('mapStage').dataset.level='';
    board.replaceChildren(el('p','正在汇总全项目调用证据…'));
    info.replaceChildren();
    try{
      const data=await api('architecture',{mode,scope,query,offset,stamp:fresh?'':state?.stamp||''});
      if(serial!==request)return;
      state=data;
      const s=data.stats,crumbs=$('mapCrumbs'),entries=$('mapEntries'),filters=$('mapModes'),pages=$('mapPage');
      $('mapStats').textContent=[s.files+' 文件',s.modules+' 模块',s.features+' 功能组',s.functions+' 函数',s.calls+' 调用点',s.unresolved+' 未解析'].join('　');
      if(s.warnings)warn('当前项目有 '+s.warnings+' 个解析提示，架构可能不完整。');
      filters.replaceChildren();entries.replaceChildren();pages.replaceChildren();
      for(const [key,count] of Object.entries({group:s.modules,business:s.business,entries:s.entries,shared:s.shared,cycles:s.cycles,isolated:s.isolated})){
        const b=button(modes[key],key==='group'?'mapHome':'',()=>load(key),mode===key?'picked':'');
        b.append(el('span',count));filters.append(b);
      }
      for(const entry of data.entries){
        const b=button(entry.title.slice(0,53),'',()=>load('flow',entry.id),scope===entry.id?'picked':'');
        b.append(el('small',label(entry.id)),el('small',entry.files+' 文件 · '+entry.size+(entry.bounded?'+':'')+' 函数'));
        b.title=entry.id;entries.append(b);
      }
      if(!data.entries.length)entries.append(el('small','未发现有下游的入口。'));
      if(s.entries>data.entries.length)entries.append(button('浏览全部入口','',()=>load('entries')));
      crumbs.replaceChildren(button('项目','',()=>load('group')));
      for(const parent of data.breadcrumbs)crumbs.append('›',button(parent.name,'',()=>load(mode,parent.id)));
      crumbs.append('›',el('b',mode==='group'?levels[data.level]:mode==='flow'?label(scope):modes[mode]));
      if(offset)pages.append(button('上一页','',()=>load(mode,scope,query,offset-12)));
      if(offset+data.nodes.length<data.total)pages.append(button('下一页','',()=>load(mode,scope,query,offset+12)));
      $('mapCount').textContent=(data.total?offset+1+'–'+(offset+data.nodes.length):0)+' / '+data.total+
        (data.bounded?' · 达到链路预算':'')+'　箭头指向被调方，橙色表示环';
      geometry=layout(data);
      board.replaceChildren();
      Object.assign(board.style,{width:geometry.width+'px',height:geometry.height+'px'});
      for(const n of data.nodes){
        const point=geometry.points.get(n.id),b=button('','',()=>inspect(n.id),'mapCard'+(n.cycle?' cyclic':''));
        b.dataset.id=n.id;b.title=n.name+' · '+n.title;
        const hint=n.basis?basis[n.basis]+' · '+n.files+' 文件':n.depth!=null?(n.depth?'第 '+n.depth+' 跳':mode==='flow'?'追踪起点':'业务入口'):levels[n.level];
        b.append(el('strong',hint+(n.cycle?' · 有环':'')+(n.incoming>1?' · 多上游':'')),el('b',n.name),
          el('small',n.level==='function'?n.path+' · L'+n.line:n.title),
          el('small',(n.level==='function'?'':n.size+' 函数 · ')+n.incoming+' 上游 · '+n.outgoing+' 下游'));
        b.style.left=point.x+'px';b.style.top=point.y+'px';board.append(b);
      }
      stage.dataset.level=data.level;
      fit();if(zoom<.78)scale(.78);
      stage.scrollTop=stage.scrollLeft=0;
      if(data.nodes.length)await inspect(data.nodes[0].id);
      else board.append(el('p','当前视角没有匹配节点。'));
    }catch(e){if(serial===request)warn(e.message)}
  }
}
