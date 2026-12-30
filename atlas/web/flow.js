import { pathExplorer } from './workspace.js';
const $ = id => document.getElementById(id);
const safe = text => text.replace(/[^\p{L}\p{N}_. /:@=!-]/gu,c=>'#'+c.codePointAt(0)+';');

function projection(fn, functions) {
  const rows = fn.steps.map(step => {
    const targets = step.calls.filter(c=>functions[c.target]);
    const single = targets.length === 1 ? functions[targets[0].target] : null;
    let text = step.text;
    if (step.direct && single && step.calls.length===1) {
      text = single.title;
      if (single.writes.length) text += ' · 写入 '+single.writes.join('、');
    }
    if (step.kind==='opaque') text += ' · 内部路径待核验';
    if (step.kind==='raise') text = text.replace(/^raise /,'抛出 ');
    if (step.kind==='return') text = text.replace(/^return\b/,'返回');
    return {...step,label:text,targets,rank:0};
  });
  if (rows.some(s=>s.kind==='branch' && s.next.includes(null))) {
    const exit = rows.length;
    for (const s of rows) s.next = s.next.map(i=>i??exit);
    rows.push({label:'函数结束',text:'隐式返回',kind:'exit',next:[],targets:[],rank:0});
  }
  for (const step of rows) {
    for (const dest of step.next) if (dest!==null)
      rows[dest].rank = Math.max(rows[dest].rank, step.rank+1);
  }
  return rows;
}

function chart(fn, rows) {
  const lines = ['flowchart TD'];
  rows.forEach((s,i)=>{
    const label = safe(s.label+(s.label!==s.text?' '+s.text:'')+' · '+fn.path+(s.line?' L'+s.line:''));
    lines.push('  s'+i+(s.kind==='branch'?'{"'+label+'"}':'["'+label+'"]'));
    s.next.forEach((dest,b)=>{
      if (dest!==null) lines.push('  s'+i+' -->'+(s.kind==='branch'?b?'|否|':'|是|':'')+' s'+dest);
    });
  });
  return lines.join('\n')+'\n';
}

function layout(rows, board, svg, el) {
  const levels = [];
  for (const step of rows) (levels[step.rank] ??= []).push(step);
  const width = Math.max(520, ...levels.map(l=>l.length*258));
  const height = levels.length*83;
  const layer = svg('svg',{width,height,'aria-hidden':true});
  const marker = svg('marker',{id:'point',markerWidth:7,markerHeight:7,refX:6,refY:3,orient:'auto'});
  marker.append(svg('path',{d:'M0 0 L6 3 L0 6 Z',fill:'#75929f'}));
  layer.append(marker);
  board.style.width = width+'px';
  board.style.height = height+'px';
  board.append(layer);
  for (const level of levels) {
    level.forEach((s,i)=>{
      s.x = width*(i+.5)/level.length;
      s.y = 8+s.rank*83;
    });
  }
  for (const step of rows) {
    step.next.forEach((dest,b)=>{
      if (dest===null) return;
      const end = rows[dest], x = step.x, y = step.y+50, mid = y+15;
      const side = end.x < width/2 ? 5 : width-5;
      const skip = end.rank>step.rank+1;
      const path = 'M'+x+' '+y+' V'+mid+(skip?' H'+side+' V'+(end.y-15):'')+' H'+end.x+' V'+(end.y-1);
      layer.append(svg('path',{class:'flowLink',d:path,'data-from':rows.indexOf(step),'data-to':dest,
        'marker-end':'url(#point)'}));
      if (step.kind==='branch') {
        const tag = el('span',b?'否':'是',b?'tag no':'tag yes');
        tag.style.left = (x+(skip?side:end.x))/2+'px';
        tag.style.top = mid+'px';
        board.append(tag);
      }
    });
  }
}

function providerInfo(models) {
  const state = {cache:'缓存',live:'在线',network:'连接失败',invalid:'响应无效',missing_key:'未配置',offline:'离线'};
  const grouped = new Map();
  for (const m of models) {
    const key = m.model.startsWith('deepseek')?'DeepSeek':'Qwen';
    if (!grouped.has(key)) grouped.set(key,new Set());
    grouped.get(key).add(state[m.state] || m.state);
  }
  if (models.every(m=>m.state==='offline')) return '本地静态分析';
  return [...grouped].map(([name,set])=>name+' '+[...set].join('/')).join('   ·   ');
}

export function renderFlow(result, {el,button,svg,inspect,download,api}) {
  const {flow,answer,models} = result;
  const {functions, groups, root, entities} = flow;
  const chain = [root];
  const board = $('flowBoard'), members = $('members');
  $('modelState').textContent = providerInfo(models);
  $('flowWarning').textContent = flow.truncated?'已达展示上限，部分步骤未展开':'静态推断';
  const box = $('answer');
  box.replaceChildren();
  box.hidden = !answer;
  if (answer) {
    const summary = el('p');
    summary.append(el('strong',answer.source==='DeepSeek'?'AI 归纳 · 待核验　':'按源码行排列　'),answer.text);
    const refs = el('div','','refs');
    let last;
    for (const {id,line} of answer.citations) {
      const path = id.split('::')[0];
      if (last!==path) refs.append(el('small',path));
      last = path;
      const ref = button('L'+line,'',()=>inspect(id,line));
      ref.dataset.line = line;
      ref.title = id+' L'+line;
      refs.append(ref);
    }
    box.append(summary,refs);
  }
  function drill(key) {
    const at = chain.indexOf(key);
    if (at===-1) chain.push(key);
    else chain.splice(at+1);
    members.hidden = true;
    for (const b of $('groups').children) b.classList.remove('picked');
    render();
    inspect(key,functions[key].line);
  }
  const bar = $('groups');
  bar.replaceChildren(el('small','功能组'));
  members.hidden = true;
  function group(label,keys) {
    const tab = button(label+' '+keys.length,'',()=>{
      const hide = tab.classList.contains('picked');
      for (const b of bar.children) b.classList.remove('picked');
      members.hidden = hide;
      if (hide) return;
      tab.classList.add('picked');
      members.replaceChildren();
      for (const key of keys) {
        const fn = functions[key];
        const link = button(fn.title+' · '+fn.name,'',()=>drill(key));
        link.append(el('small',fn.semantics?.summary || fn.path+' L'+fn.line));
        members.append(link);
      }
    });
    return tab;
  }
  for (const item of groups) bar.append(group(item.label,item.members));
  const topics = Object.entries(entities).filter(([,keys])=>keys.length>1);
  if (topics.length) {
    const list = el('select');
    list.setAttribute('aria-label','按业务实体关联');
    list.add(new Option('关联实体',''));
    for (const [name,keys] of topics) list.add(new Option(name+' · '+keys.length,name));
    list.onchange = ()=>{
      if (list.value) {
        group(list.value,entities[list.value]).click();
        list.value = '';
      }
    };
    bar.append(list);
  }

  function render() {
    const key = chain.at(-1), fn = functions[key];
    const trail = $('trail');
    trail.replaceChildren();
    chain.forEach((id,i)=>{
      if (i>0) trail.append(el('span','›'));
      trail.append(button(functions[id].title,'',()=>drill(id)));
    });
    const source = button(fn.path+' L'+fn.line,'',()=>inspect(key,fn.line),'file');
    source.title = fn.name;
    trail.append(source);
    if (key!==root && fn.semantics) trail.append(el('small','AI 归纳 · '+fn.semantics.summary,'explain'));
    const rows = projection(fn,functions);
    result.exportFlow = ()=>download('flow.mmd',chart(fn,rows));
    board.replaceChildren();
    layout(rows,board,svg,el);
    if (!rows.length) board.append(el('p','无可展示的执行语句'));
    for (const step of rows) {
      const card = el('div','','flowStep '+step.kind);
      card.style.left = step.x+'px';
      card.style.top = step.y+'px';
      card.dataset.line = step.line || '';
      const select = ()=>{
        for (const item of board.querySelectorAll('.picked')) item.classList.remove('picked');
        card.classList.add('picked');
        inspect(key,step.line);
      };
      const icon = {branch:'◇',raise:'!',return:'↵',limit:'…',opaque:'?',exit:'∎'}[step.kind] || 'ƒ';
      const jump = button('','',select,'location');
      jump.append(el('b',icon),el('span',step.label),el('small',step.line?'L'+step.line:''));
      jump.title = step.text;
      if (!step.line) jump.disabled = true;
      card.append(jump);
      if (step.targets.length===1) {
        const to = step.targets[0].target;
        const expand = button(chain.includes(to)?'↩':'＋','',()=>drill(to),'expand');
        expand.dataset.open = to;
        expand.title = '展开 '+to;
        expand.setAttribute('aria-label',expand.title);
        card.append(expand);
      } else if (step.targets.length>1) {
        card.append(button('＋'+step.targets.length,'',()=>{
          members.hidden = false;
          members.replaceChildren(...step.targets.map(c=>button(c.target+' · L'+c.line,'',()=>drill(c.target))));
        },'expand'));
      }
      board.append(card);
    }
    $('viewport').scrollTo(0,0);
    pathExplorer({el,button,api,inspect},flow,key);
  }
  render();
}
