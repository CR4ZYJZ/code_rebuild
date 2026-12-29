import {bindingLines, impactLines} from './checks.js';
// Drafts operate on a snapshot of the visible subgraph only.
function clean(value) {
  return String(value).replace(/[^\p{L}\p{N}_. /:@-]/gu, '_');
}

export function mermaid(graph, modules) {
  const ids = new Map(graph.nodes.map((n,i) => [n.id, 'n'+i]));
  const lines = ['flowchart LR'];
  for (const n of graph.nodes) {
    const group = modules ? modules.get(n.id) : n.path;
    lines.push('  '+ids.get(n.id)+'["'+clean(n.qual)+' · '+clean(group || n.path)+(n.adapter?'':' L'+n.line)+'"]');
  }
  for (const e of graph.edges) {
    const caption = e.added ? '草案新增' : '序' + e.order + ' L' + e.line + (e.condition ? ' 条件' : '');
    lines.push('  '+ids.get(e.source)+(e.condition ? ' -.->' : ' -->')+'|'+caption+'| '+ids.get(e.target));
  }
  return lines.join('\n')+'\n';
}

function cycles(groups, links) {
  const adj = new Map([...groups].map(group => [group, []]));
  for (const [a,b] of links) adj.get(a).push(b);
  const path = [], seen = new Set(), found = [];
  function visit(key) {
    if (path.includes(key)) {
      found.push([...path.slice(path.indexOf(key)), key].join(' → '));
    } else if (!seen.has(key)) {
      seen.add(key);
      path.push(key);
      adj.get(key).forEach(visit);
      path.pop();
    }
  }
  for (const key of adj.keys()) visit(key);
  return found;
}

export class Draft {
  constructor(graph) {
    this.base = graph;
    this.reset();
  }

  reset() {
    this.graph = this.base;
    this.original = new Map(this.graph.nodes.map(n => [n.id, n.path.replace(/\.py$/, '')]));
    this.modules = new Map(this.original);
    this.edges = [...this.graph.edges];
    this.events = [];
    this.edits = [];
    this.parent = 0;
    this.saved = '[]';
    this.impact = null;
  }

  state() {
    const {nodes,direction,depth} = this.base;
    return {key:nodes[0].id,direction,depth,events:this.events};
  }

  context() {
    return {snapshot:this.base.snapshot,epoch:this.base.epoch};
  }

  restore(view) {
    this.events = view.events;
    this.edits = view.edits;
    this.graph = {...this.base,nodes:[...this.base.nodes,...view.extra],edges:[...this.base.edges,...view.baseline]};
    this.original = new Map(this.graph.nodes.map(n=>[n.id,n.path.replace(/\.py$/,'')]));
    this.modules = new Map([...this.original,...Object.entries(view.moves)]);
    const refs = new Map(this.graph.edges.map(e=>[JSON.stringify([e.source,e.target,e.order]),e]));
    const checks = new Map();
    this.edges = view.edges.map(e=>{
      if (!e.added) return refs.get(JSON.stringify([e.source,e.target,e.order]));
      const tag = JSON.stringify(e.check);
      if (!checks.has(tag)) checks.set(tag,e.check);
      return {...e,check:checks.get(tag)};
    });
  }

  visual() {
    const nodes = this.graph.nodes.map(n=>({...n})), edges = [];
    const adapted = new Set(this.edges.filter(e=>e.adapter).map(e=>e.target));
    for(const node of nodes) {
      if(adapted.has(node.id) && node.level===1) node.level=2;
    }
    for (const [i,e] of this.edges.entries()) {
      if (!e.adapter) { edges.push(e);continue; }
      const id = '@adapter/'+i;
      const level=Math.max(1,nodes.find(n=>n.id===e.target).level-1);
      nodes.push({id,level,qual:e.adapter.label,doc:'字段适配器',path:'适配器',adapter:e.adapter});
      edges.push({...e,target:id,link:e},{...e,source:id,condition:'',link:e});
    }
    return {nodes,edges};
  }

  delta() {
    return {snapshot:this.graph.snapshot,
      moves:Object.fromEntries([...this.modules].filter(([id,name]) => this.original.get(id)!==name)),
      removed:this.graph.edges.filter(e=>!this.edges.includes(e)).map(e=>[e.source,e.target,e.order]),
      added:this.edges.filter(e=>e.added).map(e=>[e.source,e.target])};
  }

  summary() {
    const changes = [], groups = new Map(), links = new Map();
    for (const [id, mod] of this.modules) {
      if (!groups.has(mod)) groups.set(mod, []);
      groups.get(mod).push(id);
      if (this.original.get(id) !== mod) changes.push('移动 '+id+' → '+mod);
    }
    for (const e of this.graph.edges) {
      if (!this.edges.includes(e)) changes.push('移除 '+e.source+' → '+e.target+' L'+e.line+' #'+e.order);
    }
    const repeats = new Set(), pairs = new Set();
    for (const e of this.edges) {
      const pair = e.source+' → '+e.target;
      if (pairs.has(pair)) repeats.add(pair);
      pairs.add(pair);
      if (e.added) changes.push('新增 '+e.source+' → '+e.target+'（需核验业务语义）');
      if (e.via && e.origin) changes.push('插入 '+e.via+' 的关联依据 · '+e.origin.source+
        (e.origin.line ? ' L'+e.origin.line : ' 草案边')+' → '+e.origin.target);
      const a = this.modules.get(e.source), b = this.modules.get(e.target);
      if (a !== b) links.set(JSON.stringify([a,b]), [a,b]);
    }
    const deps = [...links.values()];
    for (const s of this.edits) {
      changes.push((s.action==='replace'?'替换':'拔除')+' · '+(s.scope==='all'?'全部调用方':'当前调用点')+
        ' · '+s.source+' L'+s.line+' → '+s.target+(s.next?' · 拟连接 '+s.next:''));
      if(s.adapter) changes.push('适配器 '+s.adapter.label+' v'+s.adapter.version+' · '+s.adapter.source+' → '+s.adapter.port);
      changes.push(...s.notes);
    }
    return {groups, changes:[...new Set(changes)], repeats:[...repeats], deps: deps.map(pair => pair.join(' → ')),
      loops: cycles(groups.keys(), deps),
      recursion: cycles(this.modules.keys(), this.edges.map(e => [e.source, e.target]))};
  }

  report() {
    const {groups, changes, deps, loops, recursion, repeats} = this.summary();
    const block = rows => rows.length ? rows.map(line => '    '+line.replace(/[\r\n]/g,' ')).join('\n') : '无';
    const g = this.graph;
    const direction = {out:'下游',in:'上游',both:'双向'}[g.direction];
    const unresolved = g.nodes.flatMap(n => [
      ...n.unresolved.map(c => n.id+' L'+c.line+' #'+c.order+' · '+c.expression+
        (c.condition ? ' · '+c.condition : '')),
      ...(n.omitted ? [n.id+' 另有 '+n.omitted+' 处省略，请在工作台核验'] : [])
    ]);
    const edges = g.edges.map(e => e.source+' L'+e.line+' #'+e.order+' → '+e.target+
      '    '+(e.condition || '未提取到显式条件'));
    return [
      '# 局部重构草案', '基于静态语法，未运行或修改目标。调用次序不保证执行顺序。',
      '契约登记序号 '+g.epoch+' · 版本依据 '+(this.parent?'v'+this.parent:'原图')+' · '+this.events.length+' 项草案操作。范围可能包含操作涉及的画布外节点。',
      '源码快照 `'+g.snapshot+'`'+(g.truncated ? '。视图已截断。' : '。范围限于当前视图。'),
      '范围为'+direction+' '+g.depth+' 跳，原图共 '+g.nodes.length+' 个节点、'+g.edges.length+' 处调用。'+
        '箭头从调用方指向被调方。虚线表示提取到了条件，序号是函数内的语法次序，L 后为源码行。',
      '## 拟保留入口', block([g.nodes[0].id]),
      '## 原图', '```mermaid\n'+mermaid(g)+'```',
      '## 原函数签名', block(g.nodes.map(n => n.path+' L'+n.line+' · '+n.signature)),
      '## 节点契约 v1', block(g.nodes.map(n => n.id+' · '+(n.contract.profile || '静态提取')+
        ' · '+n.contract.inputs.map(p => p.name+' '+(p.type || '?')+(p.required?' 必填':' 可选')).join(', ')+
        ' → '+(n.contract.output || '?')+' · 写入线索 '+(n.contract.writes.join(', ') || '未检出'))),
      '## 参数绑定与兼容性', block(bindingLines(this.edges)),
      '## 影响分析', block(impactLines(this.impact)),
      '## 未解析调用', block(unresolved),
      '## 功能分组', block([...groups].map(([name, ids]) => name+' · '+ids.join(', '))),
      '## 模块依赖', block(deps), '## 模块环路示例', block(loops),
      '## 函数环路示例', block(recursion), '## 相对源码的变更', block(changes),
      '## 多处调用同一目标', block(repeats),
      '## 原调用依据', block(edges), '## 拟议关系', '```mermaid\n'+mermaid(this.visual(), this.modules)+'```',
      '## 人工核验', '增删边可能改变行为，移动函数可能影响导入和共享状态。图外调用、动态分派与副作用需要单独检查。',
      '- [ ] 对照原入口与参数契约、返回值及异常。\n- [ ] 回归每个分支、重试路径和外部副作用。\n- [ ] 核对依赖、环路和目标 Agent 原有审核策略。'
    ].join('\n\n')+'\n';
  }
}
