import {api,workspace,native,cancel} from './transport.js';
import {Board} from './board.js';
import {settings} from './settings.js';

const $=id=>document.getElementById(id);
const icons={
  shield:'M12 3L4 6v5q0 7 8 10 8-3 8-10V6z M9 12l2 2 4-5',
  info:'M12 3a9 9 0 1 0 .01 0 M12 11v6 M12 7v.6',
  folder:'M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z M3 10h18',
  down:'m6 9 6 6 6-6', forward:'m9 6 6 6-6 6', close:'m6 6 12 12 M18 6 6 18',
  layers:'m2 8 10-5 10 5-10 5z M2 12l10 5 10-5 M2 16l10 5 10-5',
  home:'m3 11 9-8 9 8 M5 9v12h5v-6h4v6h5V9',
  blocks:'M3 3h7v7H3z M14 14h7v7h-7z M3 14h7v7H3z M14 6.5h7 M17.5 3v7',
  search:'M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0Z M16 16l5 5',
  history:'M3 4v6h6 M3 10a9 9 0 1 1 1 7 M12 7v6l4 2',
  database:'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0v12a8 3 0 0 0 16 0V6 M4 12a8 3 0 0 0 16 0',
  grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  arrow:'M4 12h16m-7-7 7 7-7 7', menu:'M3 5h18 M3 12h18 M3 19h18',
  refresh:'M20 4v6h-6 M4 20v-6h6 M20 10A8 8 0 0 0 5 8 M4 14a8 8 0 0 0 15 2',
  panel:'M3 4h18v16H3z M14 4v16', unfold:'M3 7V3h4m10 0h4v4M3 17v4h4m10 0h4v-4 M8 12h8m-4-4v8',
  fit:'M3 9V3h6 M15 3h6v6 M3 15v6h6 M15 21h6v-6 M8 8h8v8H8z',
  code:'M7 6l-5 6 5 6m10-12 5 6-5 6 M14 4l-4 16',
  way:'M5 4h5v5H5z M14 15h5v5h-5z M10 6h7v9 M5 15h5v5H5z M7 9v6',
  branch:'M5 6a2 2 0 1 1 4 0 2 2 0 1 1-4 0M5 18a2 2 0 1 1 4 0 2 2 0 1 1-4 0M15 6a2 2 0 1 1 4 0 2 2 0 1 1-4 0 M7 8v8 M7 16q0-4 5-4t5-4',
  file:'M5 3h9l5 5v13H5z M13 3v6h6 M9 13h6 M9 17h4',
  back:'m10 5-7 7 7 7 M3 12h18', copy:'M8 8h12v13H8z M4 16V3h12'
};
function icon(name){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  svg.classList.add('ico');
  const path=document.createElementNS(svg.namespaceURI,'path');
  path.setAttribute('d',icons[name]);svg.append(path);return svg;
}
document.querySelectorAll('[data-ico]').forEach(e=>e.prepend(icon(e.dataset.ico)));
const el=(tag,text='',cls='')=>{
  const item=document.createElement(tag);
  item.className=cls;item.textContent=text;
  return item;
};
function button(text,click,cls='',id=''){
  const b=el('button',text,cls);
  if(id)b.id=id;
  b.onclick=click;return b;
}
function row(...items){
  const d=el('div','','row');d.append(...items);return d;
}
const sub=text=>el('h3',text);
const note=text=>el('p',text,'note');
const mono=text=>el('code',text);
let noticeTimer,filterTimer,pendingId,delay;
let state,overview,report,activeQuery,seq=0,request=0,treeSeq=0;
let layer,comparison,hasArchive=false;
let facet='module',scope='project',replay=true,lastMove,loading=false;
const board=new Board(inspect);
const context=()=>({replay,stamp:overview.layers.stamp});
const kinds={project:'项目',module:'模块',file:'文件',function:'函数',business:'职责'};
const num=n=>n.toLocaleString('en-US');
function toast(text){
  clearTimeout(noticeTimer);
  $('toast').textContent=text;$('toast').hidden=false;
  noticeTimer=setTimeout(()=>$('toast').hidden=true,4400);
}
window.addEventListener('unhandledrejection',event=>toast(event.reason.message));
window.addEventListener('atlas-progress',e=>{
  const {id,phase,count}=e.detail;
  pendingId=id;
  const names={scan:'正在扫描源目录',parse:'已读取 Python 文件',link:'正在解析调用关系',
    contracts:'正在核对函数契约',units:'正在更新函数索引',graph:'正在生成架构图',describe:'正在整理函数摘要',layers:'正在聚合语义层'};
  $('progress').textContent=(names[phase]||'正在分析')+(count?' · '+num(count):'');
  $('cancel').hidden=false;
});
$('cancel').onclick=()=>{cancel(pendingId);$('cancel').hidden=true;$('progress').textContent='正在取消…';};
async function busy(text,fn){
  if(loading)return;
  loading=true;
  const panes=[document.querySelector('main'),$('rail')];
  for(const pane of panes)pane.inert=true;
  $('progress').textContent=text;$('cancel').hidden=true;
  delay=setTimeout(()=>$('shade').hidden=false,180);
  try{return await fn();}
  finally{
    clearTimeout(delay);$('shade').hidden=true;loading=false;
    for(const pane of panes)pane.inert=false;
  }
}
function modal(title,...items){
  $('dialogTitle').textContent=title;
  $('dialogBody').replaceChildren(...items);
  if(!$('dialogs').open)$('dialogs').showModal();
}
$('closeDialog').onclick=()=>$('dialogs').close();

function dashboard(data){
  if(overview?.layers.snapshot!==data.layers.snapshot)hasArchive=false;
  if(data.layers.questions)hasArchive=true;
  overview=data;
  $('modeName').textContent=data.private?'私密只读':data.consultations?'可选云咨询':'本地离线';
  $('classic').hidden=$('tab-move').hidden=data.private;
  $('modeOpen').classList.toggle('cloud',data.consultations);
  const st=data.stats, layers=data.layers;
  $('projectName').textContent=data.project;
  $('projectName').title=data.project;
  $('projectStats').textContent=num(st.files)+' 文件 · '+num(st.nodes)+' 函数';
  $('snapshot').replaceChildren(icon('branch'),document.createTextNode(st.snapshot.slice(0,10)));
  $('cacheStats').textContent='索引 '+num(layers.built)+' 项更新 · '+num(layers.reused)+' 项复用';
  $('warningCount').textContent=layers.warnings?String(layers.warnings):'';
  $('evidenceMode').textContent=layers.model?'已存模型证据 · '+layers.model+' 个函数':'静态语义索引';
}
async function open(action='workspace',project=''){
  $('dialogs').close();
  return busy('正在准备本地索引…',async()=>{
    const next=await workspace(action,project);
    if(native&&!next)return;
    state=next;
    if(state?.notice)toast(state.notice);
    await reload();
  });
}
async function reload(refresh=false){
  ++request;++seq;++treeSeq;
  $('submit').disabled=false;activeQuery=null;
  clearTimeout(filterTimer);
  if(refresh)await api('refresh');
  scope='project';facet='module';lastMove=null;comparison=null;layer=null;
  $('question').value='';
  $('filter').value='';
  $('move').replaceChildren();
  $('classic').href='/index.html';
  dashboard(await api('desk',{replay}));
  document.title=(overview.private?'私密只读':overview.project)+' · Code Atlas';
  const history=await api('questions',{replay});
  await browse();
  const last=history[0]?.request;
  if(last)await ask(last);
  else if(overview.sample)await ask({query:'工单审核流程'});
  else if(overview.entries.length)await ask({key:overview.entries[0].id});
  else render(null);
  if(refresh)toast('更新完成 · 重新解析 '+overview.stats.parsed+' 文件，复用 '+overview.stats.reused+' 文件');
}
$('projects').onclick=()=>{
  const items=[];
  if(native){
    items.push(button('选择本机 Python 项目…',()=>open('pick'),'primary','chooseFolder'),
      button('打开工单样例',()=>open('sample'),'secondary','openSample'));
    if(state?.recent.length){
      items.push(sub('最近项目'));
      for(const p of state.recent){
        const item=button(p.name+' · '+p.id.slice(0,6),()=>open('recent',p.id),'grow flat');
        const forget=button('移除',async()=>{
          state=await workspace('forget',p.id);$('projects').click();
        },'muted');
        items.push(row(item,forget));
      }
      items.push(note('移除只会清除本机最近项目记录，目录和索引仍保留。'));
    }
  }else{
    items.push(note('Python 启动方式在启动时确定工程目录。可在新终端为另一个项目单独启动。'),
      mono('python -m atlas.desktop "项目目录"'),note('Windows 便携版支持在窗口内选择和切换本地项目。'));
  }
  modal('打开项目',...items);
};
$('refreshDesk').onclick=()=>busy('正在对比文件与调用关系…',()=>reload(true));
$('privacyOpen').onclick=$('modeOpen').onclick=()=>settings({
  el,button,row,sub,note,mono,modal,toast,ask,report,overview,context:context(),
  current:()=>report,dialog:$('dialogs')
});
$('historyOpen').onclick=async()=>{
  const entries=await api('questions',{replay});
  const items=entries.map(h=>{
    const q=h.request;
    const b=button(q.query||q.key,()=>{$('dialogs').close();ask(q);},'history');
    b.append(el('small',h.created+' UTC · '+q.depth+' 跳'));
    return b;
  });
  if(entries.length){
    items.push(button('清除本项目提问历史',async()=>{
      if(!confirm('将清除本项目所有本地提问和缓存的回答，是否继续？'))return;
      await api('clear_questions');$('dialogs').close();toast('提问历史已清除');
    },'danger'));
  }
  modal(overview.private?'本次提问历史':'本机提问历史',
    note(overview.private?'切换目录或关闭私密窗口后清空。':'只展示本项目当前源码、校正和证据版本下的记录。'),...items);
};
$('reportOpen').onclick=$('evidenceMode').onclick=()=>{
  const l=overview.layers;
  const items=[mono(overview.stats.snapshot),sub('当前索引')];
  for(const [k,text] of Object.entries(kinds)){
    items.push(row(el('strong',text,'grow'),mono(num(l.counts[k])+' · '+num(l.rebuilt[k])+' 更新')));
  }
  items.push(note('已确认职责 '+overview.active+' 项，待复核 '+l.pending+' 项。'),
    sub('离线证据'),note('仅复用快照匹配且校验完整的已存摘要、问题改写和向量相似度。本次未调用外部模型。'),
    note('当前覆盖 '+l.model+' 个函数、'+l.questions+' 个已存问题。'));
  if(['missing','damaged'].includes(l.archive))items.push(note('归档缺失或校验失败，当前只用本地静态索引。'));
  items.push(button(replay?'停用归档回放':'启用匹配的归档',()=>{
    $('dialogs').close();switchEvidence(false);
  },'secondary','toggleReplay'));
  if(l.warnings){
    items.push(sub('解析告警 · '+l.warnings));
    for(const w of overview.stats.warnings)items.push(mono(w.path+' · '+w.message));
    if(l.warnings>50)items.push(note('仅显示前 50 条。完整记录见工作台。'));
  }
  modal('索引与证据',...items);
};

async function browse(next=scope,offset=0){
  const n=++treeSeq,q=$('filter').value.trim();
  const data=await api('layers',{...context(),key:next,facet,query:q,offset});
  if(n!==treeSeq)return;
  scope=next;layer=data;
  for(const k of ['module','business'])$('facet-'+k).classList.toggle('on',k===facet);
  $('scope').hidden=scope==='project';
  $('scope').textContent='范围 · '+data.current.label+' ×';
  $('scope').title='解除提问范围 · '+data.current.label;
  const nav=$('breadcrumbs'),tree=$('tree');
  nav.replaceChildren();
  if(scope!=='project'){
    const up=button(data.current.label,()=>selectLayer(data.current.parent),'up');
    up.prepend(icon('back'));up.title=data.trail.map(t=>t.label).join(' / ');nav.append(up);
  }else nav.append(el('small',q?'匹配的函数':facet==='module'?'全部模块':'全部职责'));
  nav.append(el('small',num(data.total)));
  if(!offset)tree.replaceChildren();else tree.lastElementChild?.remove();
  if(!data.total)tree.append(el('p',q?'没有匹配的函数':'此层暂无函数','quiet'));
  for(const item of data.items){
    const fn=item.kind==='function';
    const label=item.kind==='file'?item.label.split('/').pop():item.label;
    const b=button('',()=>fn?ask({key:item.id}):selectLayer(item.id),'leaf');
    b.dataset.key=item.id;
    b.title=[item.label,item.path||'',item.summary].filter(Boolean).join('\n');
    const glyph=fn?el('i','ƒ'):icon(item.kind==='business'?'blocks':item.kind==='file'?'file':'folder');
    b.append(glyph,el('span',label,'grow'),el('small',fn?'L'+item.line:num(item.size)));
    if(!fn)b.append(icon('forward'));
    if(item.basis==='manual')b.classList.add('manual');
    tree.append(b);
  }
  if(offset+data.items.length<data.total)
    tree.append(button('加载更多',()=>browse(scope,offset+data.items.length),'loadMore'));
}
$('layerInfo').onclick=()=>{
  if(!layer)return;
  const c=layer.current;
  const lines=[sub(kinds[c.kind]+' · '+c.label),note(c.summary),
    note(num(c.size)+' 个函数 · '+num(c.internal)+' 处内部调用 · '+num(c.incoming)+' 处传入 · '+num(c.outgoing)+' 处传出'),
    note('项目外或未解析 '+num(c.unresolved)+' 处。'+(c.basis==='manual'?'该职责由人工确认。':''))];
  if(c.entry){
    lines.push(button('追踪入口 · '+c.entry.split('::').at(-1),()=>{
      $('dialogs').close();ask({key:c.entry});
    },'primary','jumpEntry'));
  }
  if(c.topics.length){
    const topics=el('div','','topics');
    for(const term of c.topics)topics.append(button(term,()=>{
      $('dialogs').close();$('filter').value=term;browse();
    }));
    lines.push(sub('在本层查找主题'),topics);
  }
  if(c.writes.length)lines.push(sub('可能写入'),mono(c.writes.join(' · ')));
  const entries=c.kind==='project'?overview.entries:c.lines;
  if(entries.length){
    lines.push(sub('代表函数'));
    for(const entry of entries){
      const b=button(entry.id,()=>{$('dialogs').close();ask({key:entry.id});},'candidate');
      if(entry.title)b.append(note(entry.title));
      else b.append(el('small','L'+entry.line));
      lines.push(b);
    }
  }
  modal('层级摘要',...lines);
};
function selectLayer(key){
  $('filter').value='';
  return browse(key);
}
for(const k of ['module','business'])$('facet-'+k).onclick=()=>{facet=k;selectLayer('project');};
$('scope').onclick=$('scopeHome').onclick=()=>selectLayer('project');
$('filter').oninput=()=>{clearTimeout(filterTimer);filterTimer=setTimeout(()=>browse(),190);};
$('openRail').onclick=()=>document.body.classList.toggle('showRail');
$('closeRail').onclick=()=>document.body.classList.remove('showRail');
$('openPanel').onclick=()=>document.body.classList.toggle('hidePanel');

async function switchEvidence(compare){
  const previous=report,params=activeQuery;
  await busy('切换本机索引证据并复核同一问题…',async()=>{
    const next=await api('desk',{replay:!replay});
    replay=!replay;
    dashboard(next);
    await browse();
    if(!params){render(null);return;}
    await ask(params);
    if(compare&&previous&&report){
      comparison=replay?{agent:previous,replay:report}:{agent:report,replay:previous};
      panel('reason');
    }
  });
}
async function ask(args){
  if(!args?.query&&!args?.key)return;
  const n=++request;++seq;
  const params={direction:'auto',depth:4,budget:24,...args};
  $('submit').disabled=true;
  document.body.classList.remove('showRail');
  try{
    const data=await api('investigate',{...context(),...params});
    if(n!==request)return;
    activeQuery=params;
    $('question').value=params.query||params.key||'';
    $('direction').value=params.direction;
    $('depth').value=String(params.depth);
    lastMove=null;
    $('move').replaceChildren();
    render(data);
    if(data.key)await inspect(data.key);
  }finally{
    if(n===request)$('submit').disabled=false;
  }
}
$('queryForm').onsubmit=e=>{
  e.preventDefault();
  const query=$('question').value.trim();
  if(!query){$('question').focus();return;}
  ask({query,scope,direction:$('direction').value,depth:Number($('depth').value)});
};
for(const id of ['direction','depth'])$(id).onchange=()=>{
  if(activeQuery)ask({...activeQuery,direction:$('direction').value,depth:Number($('depth').value)});
};
window.addEventListener('keydown',e=>{
  if(e.ctrlKey&&e.key.toLowerCase()==='k'){
    e.preventDefault();$('question').focus();$('question').select();
  }
  if(e.key==='Escape')document.body.classList.remove('showRail');
});
function render(data){
  ++seq;report=data;comparison=null;
  $('flowTitle').textContent=data?.query||data?.key?.split('::').at(-1)||'项目调用图';
  const stats=$('flowStats');
  stats.replaceChildren();
  if(data){
    stats.append(el('span',data.nodes.length+' 个函数　'+data.edges.length+' 处调用　'+data.branches.length+' 个条件调用'));
    if(data.limits.length||data.status==='no_path')stats.append(button(data.status==='no_path'?'未找到路径':'局部结果',()=>panel('reason'),'notice'));
    else if(data.risks.length)stats.append(button('待核验 '+data.risks.length,()=>panel('reason'),'notice'));
    if(data.cached)stats.append(el('span','已复用','cached'));
  }else stats.textContent='等待选择入口';
  board.show(data);
  $('source').replaceChildren(note(data?.summary||'请选择有 Python 源码的项目。'));
  $('reason').replaceChildren();$('move').replaceChildren();
  panel(data?.key?'source':'reason');
}

function panel(name){
  for(const k of ['source','reason','move']){
    $(k).hidden=k!==name;
    $('tab-'+k).classList.toggle('on',k===name);
  }
  if(name==='reason')reason();
  if(name==='move'&&!$('move').hasChildNodes())move();
}
for(const k of ['source','reason','move'])$('tab-'+k).onclick=()=>panel(k);
const syntax=/(#.*$|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\b(?:False|True|None|raise|return|if|else|elif|def|class|import|from|as|for|in|yield|async|await|try|except|with|pass|and|or|not|is)\b|\b\d+\b|[a-zA-Z_]\w*(?=\())/g;
function highlight(line,selected){
  const container=el('span','',selected?'codeRow hit':'codeRow');
  container.append(el('span',String(line.line),'ln'));
  const content=el('span','','lineText');
  line.text.split(syntax).forEach((text,i)=>{
    if(!text)return;
    const kind=i%2===0?'':text[0]==='#'?'comment':/^["']/.test(text)?'string':/^\d/.test(text)?'digit':
      /^(?:False|True|None|raise|return|if|else|elif|def|class|import|from|as|for|in|yield|async|await|try|except|with|pass|and|or|not|is)$/.test(text)?'keyword':'call';
    content.append(el('span',text,kind));
  });
  container.append(content);
  return container;
}
async function copy(value){
  try{await navigator.clipboard.writeText(value);toast('已复制');}
  catch{
    const text=el('textarea');text.readOnly=true;text.value=value;
    modal('复制内容',text);text.select();
  }
}
async function inspect(key,line=0,edge=null){
  const n=++seq;
  const data=await api('citation',{...context(),key,line});
  if(n!==seq)return;
  document.body.classList.remove('showRail');
  const c=data.card;
  const source=$('source');
  panel('source');
  board.select(key,edge);
  $('classic').href='/index.html#focus='+encodeURIComponent(key);
  document.querySelectorAll('#tree .leaf').forEach(b=>b.classList.toggle('here',key===b.dataset.key));
  const path=button(c.path+' · L'+(line||c.line),()=>copy(c.path+':'+(line||c.line)),'path');
  path.title='复制源码位置';
  path.prepend(icon('file'));path.append(icon('copy'));
  const name=el('h2',c.label);name.id='sourceName';
  const label=el('span',report?.key===key?'追踪入口':'函数','badge');
  const detail=el('div','','summary');
  detail.append(row(label,el('span',c.basis==='manual'?'已校正职责':'静态解析','subtle')),
    name,path,note(c.title));
  if(edge)detail.append(el('div','L'+edge.line+' → '+edge.target.split('::').at(-1)+
      (edge.condition?' · '+edge.condition:''),'condition'));
  if(data.contract.overloads?.length){
    const declarations=el('details');declarations.id='overloads';
    declarations.append(el('summary',data.contract.overloads.length+' 处重载声明 · 实现 L'+c.line));
    for(const d of data.contract.overloads){
      declarations.append(mono('L'+d.line+'  '+d.signature));
    }
    detail.append(declarations);
  }
  if(data.contract.decorated)detail.append(el('p','含装饰器，请核验实际调用行为。','risk'));
  const actions=row(button('追溯上游',()=>ask({key,direction:'in'}),'secondary','traceIn'),
      button('展开下游',()=>ask({key,direction:'out'}),'primary','traceOut'));
  detail.append(actions);
  const code=el('pre');code.id='code';code.tabIndex=0;
  code.append(...data.lines.map(l=>highlight(l,l.line===(line||c.line))));
  const block=el('div','','codeBlock');
  const head=row(el('strong','Python','grow'),button('复制片段',()=>copy(data.lines.map(l=>l.text).join('\n'))));
  block.append(head,code);
  if(data.previous||data.more){
    const nav=row();
    if(data.previous)nav.append(button('上段源码',()=>inspect(key,Math.max(data.start,data.lines[0].line-60))));
    if(data.more)nav.append(button('下段源码',()=>inspect(key,Math.min(data.end,data.lines.at(-1).line+30))));
    block.append(nav);
  }
  const facts=el('div','','facts');
  facts.append(sub('静态摘要'),note(c.summary));
  if(c.model){
    facts.append(sub('已存模型摘要'),note(c.model));
    if(data.contract.overloads?.length)facts.append(note('归档按函数名关联，可能只覆盖重载声明。'));
  }
  if(c.writes.length)facts.append(sub('可能写入'),mono(c.writes.join(' · ')));
  if(data.contract.raises?.length)facts.append(sub('异常'),mono(data.contract.raises.join(' · ')));
  if(data.edges.length){
    facts.append(sub('直接调用关系 · '+data.bindings));
    for(const e of data.edges){
      const outgoing=e.source===key;
      const other=(outgoing?e.target:e.source).split('::').at(-1);
      const b=button((outgoing?'→ ':'← ')+other,()=>inspect(e.source,e.line,e),'listItem');
      b.title=e.source+' → '+e.target+' '+e.condition;
      b.append(el('small','L'+e.line));facts.append(b);
    }
    if(data.bindings>data.edges.length)facts.append(note('仅展示前 300 个调用点。'));
  }
  if(data.unresolved.length){
    facts.append(sub('项目外或未解析'));
    for(const u of data.unresolved)facts.append(button('L'+u.line+' · '+u.expression,
      ()=>inspect(key,u.line),'listItem'));
  }
  source.replaceChildren(detail,block,facts);
  source.scrollTop=0;
  const hit=code.querySelector('.hit');
  if(hit)code.scrollTop=Math.max(0,hit.offsetTop-code.clientHeight*.32);
}
function reason(){
  const area=$('reason');
  area.replaceChildren();
  if(!report){area.append(note('没有可分析的函数，请检查解析提示。'));return;}
  area.append(sub('本地 Agent'),note(report.summary));
  if(overview.consultations&&report.query&&report.candidates.length){
    area.append(button('预览可选模型咨询',()=>$('privacyOpen').click(),'secondary wide'));
  }
  if(hasArchive&&report.query){
    area.append(button(replay?'与纯本地检索对照':'与已存模型证据对照',()=>switchEvidence(true),
      'secondary wide','compareEvidence'));
    if(comparison){
      const box=el('section');box.id='comparison';
      const {agent,replay:fusion}=comparison;
      const same=agent.key===fusion.key;
      box.append(sub(same?(agent.key?'首位一致':'两种方式均无匹配'):'首位不同 · 请人工核验'),
        note('当前图采用'+(replay?'归档回放':'纯本地检索')+'。点击下方函数可从指定入口重新追踪。'));
      for(const [name,r] of [['纯本地',agent],['归档回放',fusion]]){
        const b=button(name,()=>ask({key:r.key}),'candidate');
        b.disabled=!r.key;
        b.append(mono(r.key||'无匹配'));
        if(r.rewrite)b.append(note('历史改写 · '+r.rewrite));
        box.append(b);
      }
      area.append(box);
    }
  }
  const list=el('ol','','steps');
  for(const step of report.steps){
    const item=el('li');
    item.append(el('strong',step.name),note(step.detail));list.append(item);
  }
  area.append(list);
  if(report.risks.length)area.append(sub('需要人工核验'),...report.risks.map(s=>el('p',s,'risk')));
  if(report.intent==='path')area.append(sub('调用路径'),...report.path.map(e=>button(
      e.source.split('::').at(-1)+' · L'+e.line+' → '+e.target.split('::').at(-1),
      ()=>inspect(e.source,e.line,e),'listItem')));
  for(const [title,items] of [['候选入口',report.candidates],['候选终点',report.endpoints]]){
    if(!items.length)continue;
    area.append(sub(title));
    for(const hit of items){
      const b=button(hit.id.split('::').at(-1),()=>ask(title==='候选终点'?{key:report.key,target:hit.id}:{key:hit.id}),'candidate');
      b.append(el('small',hit.path+' · L'+hit.line),note(hit.why.join('　')));
      area.append(b);
    }
  }
  if(report.limits.length||report.pool>160){
    area.append(button('扩大至 64 个函数、8 跳',()=>ask({...activeQuery,depth:8,budget:64}),'secondary'));
  }
  area.append(note('以上为静态可达性。条件分支、外部依赖和真实执行顺序需要结合测试核验。'));
}
function isolationGuide(job){
  const area=el('div','','settings');
  const image=el('input');image.id='runtimeImage';
  image.placeholder='sha256:…';image.autocomplete='off';image.maxLength=71;
  image.setAttribute('aria-label','本机 Linux 镜像 ID');
  const command=mono('请先填写本机镜像 ID');command.id='prepareCommand';
  const copyCommand=button('复制预览命令',()=>copy(command.textContent),'secondary wide','copyRehearsal');
  copyCommand.disabled=true;
  const root=native?'解压后的便携包目录':'Code Atlas 源码根目录';
  const python=native?'.\\runtime\\python.exe -I -B -X utf8':'python -B';
  image.oninput=()=>{
    const id=image.value;
    const valid=/^sha256:[0-9a-f]{64}$/.test(id)&&!/[\r\n\u2018\u2019\u201a\u201b]/.test(job.directory);
    copyCommand.disabled=!valid;
    command.textContent=valid?python+" -m atlas.rehearsal '"+job.directory.replaceAll("'","''")+"' --image "+id:
      '需要完整的本地镜像 ID 和可引用的副本路径';
  };
  area.append(note('先准备可信的本机 Linux Python 镜像与依赖。仅运行 unittest 自动发现的测试。'),
    sub('1　预览环境与两份副本'),note('从 '+root+' 打开 PowerShell。可用 docker image ls --no-trunc 查看本地镜像 ID。'),
    image,command,copyCommand,
    note('如需附加离线 wheel，预览和确认命令都应添加 --wheels 并指定仅含可信 wheel 的目录。'),
    sub('2　核对后再运行'),note('检查预览中的文件摘要、镜像和依赖数量。在同一命令末尾追加 --approve 和返回的 approval 值，才会启动两个无网络的临时容器。'),
    el('p','不会挂载原项目或拉取镜像。无测试、依赖缺失或引擎不可用均不能验证行为。仅在可信隔离环境运行。','risk'));
  modal('隔离运行 · 尚未执行',area);
}
function field(id,text,value,limit,placeholder=''){
  const label=el('label',text,'field'),input=el('input');
  input.id=id;input.value=value;input.maxLength=limit;input.placeholder=placeholder;
  label.append(input);return label;
}
const role=n=>(n.path.split('/').pop().slice(0,-3).toLowerCase().replace(/[^a-z0-9_]/g,'_')
  .replace(/^[^a-z]+/,'').slice(0,30)||'core');
async function move(){
  const area=$('move'),r=report;
  if(!r?.key){area.append(note('请先选择有源码证据的入口函数。'));return;}
  if(overview.layers.warnings){area.append(note('存在未解析文件，请先处理解析告警。'));return;}
  const picker=el('div','','picker');
  const selected=[];
  const choose=nodes=>{
    selected.length=0;picker.replaceChildren();
    for(const [pos,n] of nodes.entries()){
      const check=el('input');check.type='checkbox';check.checked=pos<24;
      const label=el('label',n.name,'grow');label.title=n.id;label.prepend(check);
      const part=el('input');part.maxLength=30;part.value=role(n);
      part.setAttribute('aria-label',n.name+' 目标分包');
      picker.append(row(label,part));selected.push({key:n.id,check,part});
    }
  };
  choose(r.nodes);
  const preview=el('section','','preview');
  const form=el('div');
  let revision=0;
  function invalidate(){revision++;preview.replaceChildren();}
  const go=button('预览职责校正',async()=>{
    invalidate();
    const rev=revision;
    const choices=selected.filter(s=>s.check.checked);
    if(!choices.length||choices.length>24){toast('请选择 1 至 24 个函数');return;}
    const parts=Object.fromEntries(choices.map(s=>[s.key,s.part.value.trim()]));
    const module=$('moduleName').value.trim();
    if(!/^[a-z][a-z0-9_]{0,39}$/.test(module)||Object.values(parts).some(p=>!/^[a-z][a-z0-9_]{0,29}$/.test(p))){
      toast('包名请用小写英文开头，后接小写字母、数字或下划线');return;
    }
    const keys=Object.keys(parts);
    if(lastMove){
      if(keys.length!==lastMove.keys.length||lastMove.keys.some(k=>!keys.includes(k))){
        toast('已确认职责的成员固定，要重新选取请先重置');return;
      }
      return plan(lastMove.id,module,parts);
    }
    const input={action:'assign',label:$('reviewLabel').value.trim(),reason:$('reviewWhy').value.trim(),
      stamp:overview.layers.review,keys,entry:keys.includes(r.key)?r.key:keys[0]};
    if(!input.label||!input.reason){toast('请填写职责名称和本次校正理由');return;}
    const proof=await api('curation_preview',input);
    if(report!==r||revision!==rev)return;
    const confirmGroup=button('确认校正并预览迁移',async()=>{
      if(report!==r||revision!==rev||loading)return;
      invalidate();
      const group=await busy('正在保存本机校正记录…',async()=>{
        const change=await api('curation_apply',{...proof.input,preview:proof.preview});
        const saved=change.groups.find(g=>g.id===proof.revision);
        if(report!==r)return;
        lock(saved);
        dashboard(await api('desk',{replay}));
        facet='business';
        await selectLayer('manual-'+saved.id);
        return saved;
      });
      if(group&&report===r)await plan(group.id,module,parts);
    },'primary wide','approveGroup');
    preview.replaceChildren(sub('待确认的本地校正'),note('将 '+keys.length+' 个函数归入「'+input.label+'」。入口为 '+input.entry+'。'),
      note('校正理由 · '+proof.input.reason),
      note(proof.before.length?'将调整已有职责 '+proof.before.map(g=>g.label).join('、'):'无重叠的人工职责。'),
      note('确认后会记录校正与理由，原项目文件保持不变。'),confirmGroup);
    preview.scrollIntoView({block:'nearest'});
  },'primary wide','reviewPlan');
  function lock(group){
    lastMove=group;
    $('reviewLabel').value=group.label;$('reviewLabel').disabled=true;
    $('reviewWhy').parentElement.hidden=true;
    for(const item of selected){
      item.check.checked=group.keys.includes(item.key);
      item.check.disabled=true;
    }
    go.textContent='重新预览迁移';
    reset.hidden=false;
  }
  const reset=button('重新选取职责',()=>{invalidate();lastMove=null;area.replaceChildren();move();},'muted');
  reset.hidden=true;
  const approved=el('div');
  form.append(field('reviewLabel','职责名称',r.nodes[0].title.slice(0,60),60),
    field('reviewWhy','校正理由','',300,'记录到本机审计历史'),
    field('moduleName','目标包名','workflow',40),sub('选择函数并分配子包'),picker,go,reset);
  form.oninput=invalidate;
  area.append(sub('跨模块迁移'),note('仅生成隔离副本。原入口和签名保留，依赖在调用时从原模块取值。'),approved,form,preview);
  if(overview.active){
    const data=await api('curations');
    if(report!==r)return;
    for(const g of data.groups.filter(g=>g.active&&g.keys.includes(r.key)&&g.keys.length<=24)){
      approved.append(button('沿用已确认职责 · '+g.label,()=>{
        choose(g.keys.map(id=>({id,name:id.split('::').at(-1),path:id.split('::')[0]})));
        invalidate();lock(g);
      },'secondary wide'));
    }
  }
  async function plan(group,module,parts){
    const rev=++revision;
    const args={group,module,parts,stamp:overview.layers.review};
    await busy('正在校验包边界、调用与语法往返…',async()=>{
      const p=await api('relocate_plan',args);
      if(report!==r||rev!==revision)return;
      preview.replaceChildren(sub('迁移预览'));
      if(p.blocked.length){
        for(const b of p.blocked)preview.append(el('p',b.id+' · '+b.reason,'risk'));
      }else{
        const d=p.relocation;
        const diff=button('查看完整差异',()=>modal('隔离副本差异',el('pre',p.diff,'diff')),'secondary wide');
        preview.append(note(d.base+' 下的 '+p.packages.length+' 个包 · '+d.moved+' 个函数跨目录 · '+p.crossings.length+' 处跨包调用'),
          ...p.packages.map(s=>mono(s)),sub('依赖注入 · '+d.ports.length));
        for(const port of d.ports.slice(0,8))preview.append(mono(port.source.split('::').at(-1)+' ← '+port.symbol));
        if(d.ports.length>8)preview.append(note('更多依赖见完整差异中的 node.json。'));
        const create=button('生成隔离副本',()=>busy('正在复制和核对文件摘要…',async()=>{
          const job=await api('relocate_create',{...args,preview:p.stamp});
          preview.replaceChildren(sub('隔离副本已生成'),mono(job.directory),
            note('baseline 与 candidate 均为 Python 源文件副本。未运行目标代码，行为仍待核验。'),
            button('准备隔离测试',()=>isolationGuide(job),'secondary wide','runGuide'),
            button('复制副本目录',()=>copy(job.directory),'secondary wide'),diff);
          preview.scrollIntoView({block:'nearest'});
        }),'primary wide','createCopy');
        preview.append(diff,create);
      }
      preview.scrollIntoView({block:'nearest'});
    });
  }
}
open().catch(e=>{
  $('flowStats').textContent='项目加载失败';
  $('empty').textContent=e.message;$('empty').hidden=false;
  toast(e.message);
});
