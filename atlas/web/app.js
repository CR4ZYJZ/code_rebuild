import { api, native } from './transport.js';
import { Draft, mermaid } from './draft.js';
import { contractView, editor, renderImpact, bindingLines } from './checks.js';
import { installLibrary, operation } from './library.js';
import { renderFlow } from './flow.js';
import { installWorkspace } from './workspace.js';
import { installEngineering } from './engineering.js';
import { installMap } from './map.js';
import { installMind } from './mind.js';
import { installExplorer } from './explorer.js';
import { installPanorama } from './panorama.js';
const $ = id => document.getElementById(id);
let graph, draft, selected, focus, zoom=1, timer, request=0, detailRequest=0;
let editingEdge, pendingFocus, preview = false;
let business;

function el(tag, text='', cls='') {
  const item = document.createElement(tag);
  item.textContent = text;
  item.className = cls;
  return item;
}
function button(text, id, click, cls) {
  const b = el('button', text, cls);
  if (id) b.id = id;
  b.onclick = click;
  return b;
}
function row(...children) {
  const r = el('div','','row');
  r.append(...children);
  return r;
}
function toast(message) {
  clearTimeout(timer);
  $('toast').textContent = message;
  $('toast').hidden = false;
  timer = setTimeout(() => $('toast').hidden = true, 3800);
}
$('backDesk').onclick=e=>{if(!discard())e.preventDefault();};
if(native)document.querySelector('#tools a[target]').hidden=true;
window.addEventListener('unhandledrejection', event => toast(event.reason.message));

function download(file, data) {
  const link = el('a');
  link.href = URL.createObjectURL(new Blob([data], {type:'text/plain;charset=utf-8'}));
  link.download = file;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function showPlan(on) {
  if (on) {
    ++detailRequest;
    displayFlow(false);
    if (draft && !draft.modules.has(selected)) selected = focus;
  }
  if (!on) {
    preview = false;
    editingEdge = null;
  }
  $('inspect').classList.toggle('active', !on);
  $('plan').classList.toggle('active', on);
  $('evidence').hidden = on;
  $('draft').hidden = !on;
  if (on) drawDraft();
  else draw();
}

function drawDraft() {
  const pane = $('draft');
  pane.replaceChildren();
  if (!draft) return pane.append(el('p','先选择一条链路。'));
  const key = selected;
  const label = id => draft.graph.nodes.find(n => n.id === id).qual;
  const input = el('input');
  input.id = 'module';
  input.value = draft.modules.get(key);
  input.maxLength = 80;
  input.setAttribute('aria-label','模块名');
  const redraw = () => { editingEdge = null; drawDraft(); };
  async function commit(event) {
    const before=draft, saved=draft.events;
    const state={...draft.state(),events:event.kind==='undo'?draft.events.slice(0,-1):[...draft.events,event]};
    const view=await api('replay',{...draft.context(),state});
    if (draft!==before || draft.events!==saved) throw Error('草案已发生变化，请重试。');
    draft.restore(view);
    if (!draft.modules.has(selected)) selected=focus;
    redraw();
  }
  const impact = el('details','','contract');
  pane.append(row(button(preview?'返回原图':'预览草案','preview',()=>{
    preview = !preview;
    redraw();
  },'primary'), el('strong',preview?'草案预览 · 不执行':'当前显示原图')),
    el('p',(draft.parent?'基于 v'+draft.parent+' · ':'')+draft.events.length+' 项操作。点击连线调整节点，可在「草案版本」中保存。','hint'),impact);
  if (draft.events.length) pane.append(button('撤销上一步','undo',()=>commit({kind:'undo'})));
  if (editingEdge && draft.edges.includes(editingEdge) && !editingEdge.origin) {
    const edge = editingEdge;
    const via = choices('拟插入的函数',key);
    via.id = 'via';
    for (const option of via.options) option.disabled = [edge.source,edge.target].includes(option.value);
    const possible = [...via.options].find(opt => !opt.disabled);
    via.value = possible?.value || '';
    const heading = label(edge.source)+' → '+label(edge.target)+(edge.added?' · 草案':' · L'+edge.line);
    pane.append(el('h3',heading));
    if (!edge.added) pane.append(row(
      button('替换节点','replaceNode',()=>operation(api,draft,edge,'replace',commit)),
      button('拔除与重连','unplugNode',()=>operation(api,draft,edge,'remove',commit))));
    if (edge.condition) pane.append(el('p','原条件 · '+edge.condition));
    if (possible) {
      const contract = el('p');
      const box = el('div','','check');
      box.id = 'insertCheck';
      const insert = button('在此插入','insert',null,'primary');
      pane.append(via,contract,box,insert);
      const update = editor(api,box,insert,()=>({source:edge.source,target:edge.target,
        order:edge.order || 0,via:via.value,snapshot:graph.snapshot}),async(check,bindings)=>{
        await commit({kind:'insert',index:draft.edges.indexOf(edge),via:via.value,bindings});
        toast('已拆分草案中的调用关系，请预览并核对风险');
      });
      via.onchange = () => {
        const fn = draft.graph.nodes.find(n => n.id === via.value);
        contract.textContent = fn.signature+' → '+(fn.contract.output || '未知');
        update();
      };
      via.onchange();
    } else pane.append(el('p','当前视图没有第三个节点，请扩大范围。'));
  }
  pane.append(el('h3', '模块归属 · '+label(key)), row(input, button('移动','move',()=>{
      const value = input.value.trim();
      if (!value) return toast('请填写模块名称');
      return commit({kind:'move',key,module:value});
    })));
  function choices(name, value) {
    const select = el('select');
    select.setAttribute('aria-label', name);
    for (const n of draft.graph.nodes) select.add(new Option(n.id,n.id));
    select.value = value;
    return select;
  }
  const from = choices('调用方',key);
  const to = choices('被调函数',graph.nodes.find(n => n.id !== key)?.id || key);
  const add = button('＋ 新增调用','add',null);
  const box = el('div','','check');
  box.id = 'addCheck';
  const addForm = el('details','','contract');
  addForm.append(el('summary','新增调用与参数映射'),from,to,box,add);
  pane.append(el('h3','编排调用关系'),addForm);
  from.onchange = to.onchange = editor(api,box,add,()=>({
    source:from.value,target:to.value,snapshot:graph.snapshot}),(check,bindings)=>{
    if (draft.edges.some(e => e.source === from.value && e.target === to.value)) return toast('已存在此关系');
    return commit({kind:'add',source:from.value,target:to.value,bindings});
  });
  addForm.ontoggle = () => { if (addForm.open) from.onchange(); };
  for (const [i,edge] of draft.edges.entries()) {
    const item = el('code', label(edge.source)+' → '+label(edge.target)+(edge.added ? ' 新增' : ' L'+edge.line));
    item.title = edge.source+' → '+edge.target+' '+(edge.condition || '');
    if (edge.origin) {
      pane.append(row(item,el('small','关联操作 · 整体撤销')));
      continue;
    }
    pane.append(row(item, button('插入','',()=>{editingEdge=edge;drawDraft();pane.scrollTop=0;},'split'),
      button('移除','',()=>edge.added?commit({kind:'drop',index:i}):operation(api,draft,edge,'remove',commit),'remove')));
  }
  const {changes, deps, loops, recursion, groups, repeats} = draft.summary();
  const checked = bindingLines(draft.edges);
  if (checked.length) {
    const summary = el('details','','contract');
    summary.append(el('summary','参数绑定与风险'),el('p',checked.join('\n')));
    pane.append(summary);
  }
  if (repeats.length) pane.append(el('p','同一目标有多处调用，请核对重复副作用。\n'+repeats.join('\n'),'hint'));
  for (const [heading,lines] of [['拟保留入口',[focus]],['功能分组',[...groups].map(([name,ids]) =>
    name+' · '+ids.map(label).join('、'))],['跨模块依赖',deps],['环路示例',[...loops,...recursion]],
    ['相对源码的变更',changes]]) {
    pane.append(el('h3',heading),el('p',lines.join('\n') || '无'));
  }
  const report = button('导出 Markdown','report',()=>download('refactor.md', draft.report()),'primary');
  pane.append(el('p','请逐项回归返回值、异常、条件分支及副作用。删除或新增调用可能改变行为。','hint'),
    row(report,
      button('重置','reset',()=>{draft.reset(); selected=focus; preview=false; redraw();})));
  renderImpact(api,draft,impact,report);
  draw();
}

async function inspect(key, line, evidence) {
  const seq = ++detailRequest;
  const n = evidence || await api('detail',{key});
  if (seq !== detailRequest || (!$('draft').hidden && !draft?.modules.has(key))) return;
  selected = key;
  for (const node of document.querySelectorAll('.node')) node.classList.toggle('selected',node.dataset.id === key);
  const pane = $('evidence');
  pane.replaceChildren();
  const title = el('h3',n.signature);
  title.id = 'signature';
  const address = el('p',n.path+'　L'+n.start+'–'+n.end);
  const source = el('pre');
  n.source.split('\n').forEach((s,i) => {
    const ln = el('div','','sourceLine');
    ln.append(el('span',i+n.start),document.createTextNode(s));
    if (line === i+n.start) ln.classList.add('marked');
    source.append(ln);
  });
  pane.append(title,address,button('以此为入口','refocus',()=>navigate(key)),contractView(n.contract),source);
  const state = el('span',{pending:'待核验',verified:'已核验',question:'有疑问',stale:'需复核'}[n.review.state],'badge');
  const heading = el('h3','人工核验');
  heading.append(state);
  const note = el('textarea');
  note.id = 'note';
  note.placeholder = '记录依据或待确认的问题…';
  note.value = n.review.note;
  note.maxLength = 2000;
  const buttons = row();
  for (const [label,value,id] of [['确认核验','verified','verify'],['标记疑问','question','question'],['待核验','pending','pending']]) {
    buttons.append(button(label,id,async()=>{
      await api('review',{key,stamp:n.stamp,note:note.value,state:value});
      if (key === selected) await inspect(key,line);
      toast('核验记录已保存到本机');
    },id==='verify'?'primary':''));
  }
  pane.append(heading,note,buttons,el('h3','调用证据 · '+n.calls.length));
  for (const call of n.calls) {
    const unresolved = n.unresolved.some(c => c.order === call.order);
    const text = '#'+call.order+'　'+call.expression+'  ·  L'+call.line+(unresolved ? '　待确认' : '');
    const b = button(text,'',()=>inspect(key,call.line),'site');
    if (call.condition) b.append(el('small',call.condition));
    pane.append(b);
  }
  if (!n.calls.length) pane.append(el('p','未发现函数内调用。'));
  if (!$('draft').hidden) drawDraft();
  if (line) pane.querySelector('.marked')?.scrollIntoView({block:'nearest'});
  else pane.scrollTop = 0;
}

function svg(tag, attrs={}, value='') {
  const item = document.createElementNS('http://www.w3.org/2000/svg',tag);
  Object.entries(attrs).forEach(([k,v]) => item.setAttribute(k,v));
  item.textContent = value;
  return item;
}
function clickable(node, fn) {
  node.setAttribute('tabindex',0);
  node.setAttribute('role','button');
  node.onclick = fn;
  node.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') {e.preventDefault();fn();} };
}
function draw() {
  if (!graph) return;
  const canvas = $('graph');
  const {edges,nodes} = preview ? draft.visual() : graph;
  $('guide').textContent = preview ? '草案预览 · 绿色 ＋ 为拟新增调用，节点布局沿用原图。' :
    $('draft').hidden ? '数字为函数内语法次序，点击连线定位调用行。' : '原图 · 点击连线可在草案中插入已有函数。';
  $('focus').textContent = (preview?'草案 · ':'')+graph.nodes[0].qual;
  const limits = graph.limits.map(k=>k==='nodes'?'节点':'调用').join('、');
  $('bounds').textContent = nodes.length+' 节点　'+edges.length+' 关系'+(limits?' · 已达'+limits+'上限':'');
  $('mermaid').textContent = preview?'↓ 导出草案图':'↓ 导出 Mermaid';
  if (!$('workflow').hidden) {
    $('focus').textContent = business.flow.functions[focus].title;
    $('mermaid').textContent = '↓ 导出流程图';
  }
  const sizes = new Map(), coords = new Map(), counts = new Map();
  for (const n of nodes) sizes.set(n.level,(sizes.get(n.level)||0)+1);
  const width = sizes.size * 238 - 12, height = Math.max(...sizes.values()) * 102 + 74;
  const fit = Math.min($('paper').clientWidth/width,$('paper').clientHeight/height);
  const scale = Math.min(1.25, Math.max(.72,fit)) * zoom;
  canvas.setAttribute('viewBox','0 0 '+width+' '+height);
  canvas.setAttribute('width',width*scale);
  canvas.setAttribute('height',height*scale);
  canvas.replaceChildren();
  const marker = svg('marker',{id:'arrow',markerWidth:7,markerHeight:7,refX:6,refY:3,orient:'auto'});
  marker.append(svg('path',{d:'M0 0 L6 3 L0 6 Z',fill:'#73869f'}));
  canvas.append(marker);
  for (const n of nodes) {
    const pos = counts.get(n.level)||0;
    counts.set(n.level,pos+1);
    const column = $('direction').value === 'in' ? sizes.size-1-n.level : n.level;
    coords.set(n.id,{x:column*238+106,y:height*(pos+1)/(sizes.get(n.level)+1)});
  }
  const used = new Map();
  for (const e of edges) {
    const a = coords.get(e.source), b = coords.get(e.target);
    const sign = Math.sign(b.x-a.x) || 1;
    const x = a.x+sign*83, end = b.x-sign*83;
    const mid = (x+end)/2, y = (a.y+b.y)/2;
    const variant = (e.condition?' guard':'')+(e.added?' proposed':'')+(e===editingEdge?' editing':'');
    const group = svg('g',{class:'edge'+variant,'data-line':e.line||''});
    const pair = [a.x,a.y,b.x,b.y].join('/');
    const offset = (used.get(pair)||0)*34;
    used.set(pair,(used.get(pair)||0)+1);
    let path = 'M'+x+' '+a.y+' C'+mid+' '+(a.y+offset)+' '+mid+' '+(b.y+offset)+' '+end+' '+b.y;
    let cx = mid, cy = y+offset*.75;
    if (a===b) {
      path = 'M'+(a.x-28)+' '+(a.y-33)+' c-38 -48 94 -48 56 0';
      cx=a.x; cy=a.y-69;
    } else if (a.x === b.x) {
      path = 'M'+x+' '+a.y+' c26 0 26 '+(b.y-a.y)+' 0 '+(b.y-a.y);
      cx=x+18;
    }
    group.append(svg('title',{},e.added?'拟新增 '+e.source+' → '+e.target:e.expression+' · L'+e.line+' '+e.condition),
      svg('path',{d:path,'marker-end':'url(#arrow)',class:'stroke'}),
      svg('path',{d:path,class:'target'}),svg('circle',{cx,cy,r:10}),svg('text',{x:cx,y:cy+4},e.added?'+':e.order));
    clickable(group,()=>{
      if ($('draft').hidden) return inspect(e.source,e.line);
      if (!draft.edges.includes(e.link||e)) return toast('这处调用已被移除，可在草案预览中查看新关系');
      if (e.origin) return toast('这条边属于已检查的操作。请整体撤销后再调整。');
      editingEdge=e.link||e;
      drawDraft();
      $('draft').scrollTop=0;
    });
    canvas.append(group);
  }
  const clip = (s,max) => s.length > max ? s.slice(0,max-1)+'…' : s;
  for (const n of nodes) {
    const {x,y} = coords.get(n.id);
    const node = svg('g', {class:'node'+(n.id===selected?' selected':''),transform:'translate('+x+' '+y+')','data-id':n.id});
    const label = (n.doc.split('\n')[0] || n.path.split('/').pop());
    if(n.adapter) node.classList.add('adapter');
    node.append(svg('title',{},n.adapter?n.adapter.label:n.id+' L'+n.line),svg('rect',{x:-83,y:-33,width:166,height:66,rx:10}),
      svg('text',{x:-70,y:-7,class:'business'},clip(label,10)),
      svg('text',{x:-70,y:16,class:'symbol'},clip(n.qual,20)));
    clickable(node,()=>n.adapter?toast(n.adapter.label+' · '+n.adapter.input+' → '+n.adapter.output+' · 仅草案'):inspect(n.id));
    canvas.append(node);
  }
}

function discard() {
  return !draft || draft.saved===JSON.stringify(draft.events) || confirm('更换视图会清除未保存的草案修改，是否继续？');
}
function displayFlow(on) {
  $('views').hidden = !graph;
  $('workflow').hidden = !on;
  for (const name of ['graphTools','paper','graphLegend']) $(name).hidden = on;
  $('callTab').classList.toggle('chosenView', !on);
  $('flowTab').classList.toggle('chosenView', on);
  $('viewName').textContent = on ? '业务流程　/　'+graph.nodes[0].qual : '工作区　/　静态调用图';
  if (on) {
    showPlan(false);
    renderFlow(business, {el, button, svg, inspect, download, api});
  } else {
    $('modelState').textContent = '';
    draw();
  }
}
$('callTab').onclick = () => {
  displayFlow(false);
  if (!graph.nodes.some(n => n.id===selected)) inspect(focus);
};
$('flowTab').onclick = async() => {
  if (!business) {
    const current = graph;
    const flow = await api('flow',{key:focus});
    if (graph!==current) return;
    if (flow.snapshot!==graph.snapshot) return toast('索引已更新，请重新查询');
    business = {flow, models:[]};
  }
  displayFlow(true);
};

async function navigate(key, approved=false, result=null) {
  if (!approved && !discard()) return false;
  const before = draft?.events;
  const seq = ++request;
  pendingFocus = key;
  const direction = $('direction').value, depth = Number($('depth').value);
  let next;
  try {
    next = await api('graph',{key, direction, depth});
  } finally {
    if (seq === request) pendingFocus = null;
  }
  if (seq !== request) return;
  if (before !== draft?.events) return toast('查询期间有修改，已保留当前草案');
  if (result && result.flow.snapshot!==next.snapshot) return toast('索引已更新，请重新查询');
  graph = {...next, direction, depth};
  business = result;
  focus = selected = key;
  draft = new Draft(graph);
  zoom = 1;
  $('empty').hidden = true;
  $('mermaid').disabled = false;
  for (const b of $('hits').children) b.classList.toggle('chosen', b.dataset.id === key);
  displayFlow(!!business);
  if (!business) showPlan(false);
  await inspect(key);
  return true;
}

async function search(approved=false) {
  if (!approved && !discard()) return;
  const before = draft?.events;
  pendingFocus = null;
  const seq = ++request;
  const query = $('query').value.trim(), mode = $('mode').value;
  $('count').textContent = '正在检索源码与调用关系…';
  const result = query && mode==='business' ? await api('ask',{query}) : null;
  const hits = result ? result.hits : await api('search',{query,mode:mode==='business'?'hybrid':mode,k:12});
  if (seq !== request) return;
  if (before !== draft?.events) {
    $('count').textContent = '匹配候选　'+$('hits').children.length;
    return toast('查询期间有修改，已保留当前草案');
  }
  $('count').textContent = '匹配候选　'+hits.length;
  $('hits').replaceChildren();
  for (const hit of hits) {
    const b = button(hit.qual,'',async()=>{
      if (await navigate(hit.id) && hit.evidence.length) await inspect(hit.id,hit.evidence[0]);
    },'hit');
    b.dataset.id = hit.id;
    b.append(el('small',hit.id.split('::')[0]+' · L'+hit.line),el('small',hit.reasons.join(' / ')));
    if (hit.trace) b.append(el('small','调用行 '+hit.trace.lines.map(l=>'L'+l).join(' → ')));
    $('hits').append(b);
  }
  if (hits.length) return navigate(hits[0].id,true,result);
  clearView('没有匹配结果，试试函数名或其他关键词。');
}
function clearView(message) {
  ++request;
  pendingFocus = null;
  ++detailRequest;
  focus = selected = graph = draft = null;
  business = null;
  displayFlow(false);
  $('empty').hidden = false;
  $('empty').textContent = message;
  $('graph').replaceChildren();
  $('graph').setAttribute('width',0);
  $('graph').setAttribute('height',0);
  $('mermaid').disabled = true;
  $('focus').textContent = '选择入口函数';
  $('bounds').textContent = '';
  $('evidence').replaceChildren(el('p','请选择其他函数。'));
  showPlan(false);
}
async function load(refresh=false) {
  if (refresh && !discard()) return;
  if (refresh) {
    clearView('已清空上次结果，请点击查询。');
    $('hits').replaceChildren();
    $('count').textContent = '候选函数';
  }
  const stats = await api(refresh?'refresh':'status');
  $('modelNotice').textContent = stats.online ? '联网问答 · 问题将发往 DeepSeek 和百炼，请勿输入敏感信息。' : '本地分析 · 优先复用已缓存的模型结果';
  $('project').textContent = stats.project;
  $('stats').textContent = stats.files+' 文件　'+stats.nodes+' 函数　'+stats.edges+' 调用';
  $('delta').textContent = '语义索引　更新 '+stats.semantic.built+' · 复用 '+stats.semantic.reused+' · 移除 '+stats.semantic.deleted;
  $('warnings').hidden = !stats.warnings.length;
  $('warnings').lastElementChild.textContent = stats.warnings.map(w=>w.path+' · '+w.message).join('\n');
  if (refresh) toast('重解析 '+stats.parsed+' 个文件，复用 '+stats.reused+' 个');
  if (!refresh && location.hash.startsWith('#focus=')) {
    await navigate(decodeURIComponent(location.hash.slice(7)),true);
  } else if (!refresh && stats.project === 'tickets' && !$('query').value) {
    $('query').value = '工单审核流程';
    await search(true);
  }
}
$('refresh').onclick = ()=>load(true);
$('search').onsubmit = e=>{e.preventDefault();search();};
$('mode').onchange = ()=>{if ($('mode').value!=='business') search();};
$('inspect').onclick = ()=>showPlan(false);
$('plan').onclick = ()=>showPlan(true);
$('mermaid').onclick = ()=>!$('workflow').hidden ? business.exportFlow() :
  preview ? download('draft.mmd',mermaid(draft.visual(),draft.modules))
  : download('calls.mmd',mermaid(graph));
for (const name of ['direction','depth']) {
  $(name).onchange = async()=>{
    if (!graph && !pendingFocus) return;
    if (!pendingFocus && !discard()) { $(name).value = graph[name]; return; }
    await navigate(pendingFocus || focus,true);
  };
}
$('plus').onclick=()=>{zoom=Math.min(3,zoom*1.2);draw();};
$('minus').onclick=()=>{zoom=Math.max(.25,zoom/1.2);draw();};
$('fit').onclick=()=>{zoom=1;draw();};
window.addEventListener('resize',draw);
$('close').onclick = ()=>$('history').close();
$('log').onclick = async()=>{
  const rows = await api('history');
  const body = $('history').lastElementChild;
  body.replaceChildren();
  for (const r of rows) {
    body.append(el('h3',r.id),el('small',r.utc+' UTC · '+r.state+' · '+r.snapshot.slice(0,12)),el('p',r.note));
  }
  if (!rows.length) body.append(el('p','还没有核验记录。'));
  $('history').showModal();
};
installLibrary(api,{
  draft:()=>draft,discard,
  reload:async()=>{if (focus) await navigate(focus,true);toast('已登记新契约修订');},
  restore:async(view,version)=>{
    $('direction').value=view.direction;
    $('depth').value=view.depth;
    if (!await navigate(view.key,true)) return;
    draft.restore(view);
    draft.parent=version;
    draft.saved=JSON.stringify(draft.events);
    preview=true;
    showPlan(true);
  }
});
const showSync=installEngineering({el,button,api,toast,download,selection:()=>({focus,selected,draft}),
  jump:async(key,line)=>{showPlan(false);await inspect(key,line);}});
const understand=installMind({el,button,api,download,showSync,focus:()=>focus});
installPanorama({el,button,api,understand});
installExplorer({el,button,api,understand,
  navigate:async key=>{ if(await navigate(key)) $('flowTab').click(); }});
installMap({el,button,api,download,understand,jump:(key,line,n)=>{showPlan(false);return inspect(key,line,n);}});
installWorkspace({el,button,api,inspect,toast,selection:()=>({focus,selected}),
  openFlow:async key=>{
    if (await navigate(key)) $('flowTab').click();
  }});
load();
