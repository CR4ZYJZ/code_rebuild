import {contractView} from './checks.js';

const $ = id => document.getElementById(id);
const el = (tag,text='',id='') => {
  const node = document.createElement(tag);
  node.textContent = text;
  if (id) node.id = id;
  return node;
};
function btn(text,id,action) {
  const button = el('button',text,id);
  button.onclick = action;
  return button;
}
function input(id, hint) {
  const box = el('input','',id);
  box.placeholder = hint;
  box.setAttribute('aria-label',hint);
  return box;
}
function select(id, options) {
  const box = el('select','',id);
  for (const [value,text] of options) box.add(new Option(text,value));
  return box;
}
function group(...items) {
  const div = el('div');
  div.className = 'row';
  div.append(...items);
  return div;
}
function field(label, control) {
  const wrap = el('label',label);
  wrap.append(control);
  return wrap;
}
function modal(title) {
  const body = $('libraryBody');
  body.replaceChildren();
  $('libraryTitle').textContent = title;
  if (!$('library').open) $('library').showModal();
  return body;
}
function close() { $('library').close(); }

export function installLibrary(api, context) {
  $('libraryClose').onclick = close;
  $('registry').onclick = async()=>{
    const body = modal('节点契约注册中心');
    const search = input('registrySearch','查找函数、职责或路径');
    const list = el('section','','registryList');
    const detail = el('section','','registryDetail');
    const grid = el('div','','registryGrid');
    grid.append(list,detail);
    body.append(search,grid);
    const status = await api('status');
    const adapters = await api('templates');
    const fields=el('details','','fieldEditor');
    fields.className='contract';
    const kind=input('recordType','入参类型，如 Ticket');
    const key=input('fieldName','单个字段名');
    const type=input('fieldType','字段类型，如 str');
    const issue=el('p');
    fields.append(el('summary','字段适配器 · '+adapters.length),
      el('p','登记仅对当前快照有效，不执行字段访问。需人工核对字段存在性、空值、单位与敏感性。'),
      el('p',adapters.map(a=>a.template+' → '+a.output+' · '+(a.origin==='manual'?'人工登记':'样例声明')).join('\n')),
      group(kind,key,type),btn('登记适配器','registerField',async()=>{
        if (!context.discard()) return;
        try {
          await api('register_adapter',{snapshot:status.snapshot,epoch:status.epoch,kind:kind.value.trim(),
            field:key.value.trim(),output:type.value.trim()});
          close();
          await context.reload();
        } catch(e) {issue.textContent='请使用已登记的记录类型、未重复的简单字段名和类型名，或重新载入当前快照。';}
      }), issue);
    grid.before(fields);
    let seq=0, current;
    async function show(item) {
      current=item.id;
      const rows = await api('revisions',{key:item.id});
      if (current!==item.id) return;
      const box = contractView(item.contract);
      box.open = true;
      detail.replaceChildren(el('h3',item.id),el('p','修订 '+item.revision+' · '+item.source),box);
      if (item.contract.meaning) detail.append(el('p',item.contract.meaning));
      const missing = item.contract.inputs.filter(p=>!p.type).map(p=>[p.name,input('','类型，如 str')]);
      for (const [name,control] of missing) detail.append(field('补充入参 '+name,control));
      const output = input('','返回类型');
      if (!item.contract.output) detail.append(field('补充返回值',output));
      const meaning = input('','职责或业务别名');
      const msg = el('p');
      detail.append(field('业务说明',meaning),btn('登记新修订','register',async()=>{
        const inputs = Object.fromEntries(missing.filter(([,c])=>c.value.trim()).map(([n,c])=>[n,c.value.trim()]));
        if (!Object.keys(inputs).length && !output.value && !meaning.value.trim()) {
          msg.textContent='请填写缺失的类型或职责。'; return;
        }
        if (!context.discard()) return;
        try {
          await api('declare',{snapshot:status.snapshot,key:item.id,revision:item.revision,inputs,
            output:output.value.trim(),meaning:meaning.value.trim()});
          close();
          await context.reload();
        } catch (e) { msg.textContent=e.message; }
      }),msg,el('h3','修订记录'));
      for (const r of rows) {
        const version = el('details');
        version.append(el('summary','v'+r.revision+' · '+r.source+' · '+r.utc+' UTC'),
          el('p',r.contract.meaning || ''),contractView(r.contract));
        detail.append(version);
      }
    }
    async function page(offset=0) {
      const n=++seq;
      const result=await api('registry',{query:search.value,offset});
      if (n!==seq) return;
      list.replaceChildren(el('small',result.total+' 个函数'));
      for (const item of result.items) list.append(btn(item.id+' · v'+item.revision,'',()=>show(item)));
      if (offset) list.append(btn('上一页','',()=>page(offset-30)));
      if (result.total>offset+30) list.append(btn('下一页','',()=>page(offset+30)));
      if (result.items.length) await show(result.items[0]);
      else { current=null; detail.replaceChildren(el('p','未找到契约。')); }
    }
    search.oninput = ()=>page();
    await page();
  };
  $('versions').onclick = async()=>{
    const body=modal('草案版本');
    const draft=context.draft();
    const versions=await api('versions');
    const title=input('versionName','例如：工单审核 · 分离通知');
    title.maxLength=96;
    const save=btn('保存新版本','saveVersion',async()=>{
      if (!title.value.trim()) { tip.textContent='请先输入版本名称。';return; }
      save.disabled=true;
      try {
        const row=await api('save',{...draft.context(),state:draft.state(),title:title.value,parent:draft.parent});
        draft.parent=row.id;
        draft.saved=JSON.stringify(draft.events);
        $('versions').click();
      } catch(e) { tip.textContent=e.message; save.disabled=false; }
    });
    const tip = el('p');
    if (draft) body.append(el('p','当前基于 '+(draft.parent?'v'+draft.parent:'原图')+
      ' · '+draft.events.length+' 项操作。保存仅写入本项目的本机版本库。'),group(title,save));
    body.append(tip);
    if (!versions.length) { body.append(el('p','还没有保存的版本。')); return; }
    const options=versions.map(v=>[String(v.id),'v'+v.id+'　'+v.title+(v.stale?' · 已失效':'')]);
    const first=select('versionBase',[['0','原图'],...options]);
    const second=select('versionList',options);
    const changes=el('div','','versionDiff');
    const restore=btn('恢复到草案','restoreVersion',async()=>{
      if (!context.discard()) return;
      const view=await api('open',{version:Number(second.value)});
      close();
      await context.restore(view,Number(second.value));
    });
    let seq=0;
    async function diff() {
      const n=++seq;
      const row=versions.find(v=>v.id===Number(second.value));
      restore.disabled=row.stale;
      const delta=await api('compare',{first:Number(first.value),second:row.id});
      if(n!==seq) return;
      changes.replaceChildren(el('small',row.utc+' UTC · 基于 '+(row.parent?'v'+row.parent:'原图')+
        ' · 快照 '+row.snapshot.slice(0,10)),el('h3','新增或改变'),el('p',delta.added.join('\n')||'无'),
        el('h3','移除'),el('p',delta.removed.join('\n')||'无'));
      if (row.stale) changes.prepend(el('p','源码或契约已变化，只可比较旧记录。'));
    }
    second.onchange=()=>{first.value=String(versions.find(v=>v.id===Number(second.value)).parent);diff();};
    first.onchange=diff;
    body.append(field('查看版本',second),field('与以下版本对比',first),changes,restore);
    second.onchange();
  };
}

export async function operation(api, draft, edge, action, commit) {
  const replace=action==='replace';
  const body=modal(replace?'替换节点':'拔除与重连');
  const scope=select('scope',[['site','当前调用点'],['all','全部已解析调用方']]);
  const filter=input('candidateSearch','从整个项目搜索替代函数');
  const target=select('replacement',[]);
  const template=select('template',[['','直接绑定'],...draft.graph.templates.map(t=>[
    t.template,t.label+' · '+t.input+' → '+t.output])]);
  const port=select('adapterPort',[]);
  const source=select('adapterSource',[]);
  const options=el('div');
  const output=el('div','','operationReport');
  const apply=btn('应用到草案','applyOperation',async()=>{
    if (!approved || apply.disabled) return;
    apply.disabled=true;
    try { await commit({kind:'plan',...approved}); close(); }
    catch(e) { output.append(el('p','操作冲突或调用点已经改变，请重新核对草案。')); }
  });
  apply.disabled=true;
  body.append(el('h3',edge.source+' L'+edge.line+' → '+edge.target),field('作用范围',scope));
  if(replace) {
    options.append(field('数据来源',source),field('适配目标参数',port));
    body.append(filter,field('替换为',target),field('适配器',template),options);
  }
  body.append(output,apply);
  let approved, items=[], seq=0;
  function pending() {
    approved=null; apply.disabled=true;
    output.replaceChildren(el('p','正在逐处核对契约…'));
    return ++seq;
  }
  async function check() {
    const n=pending();
    options.hidden=!template.value;
    const params={action,source:edge.source,target:edge.target,order:edge.order,scope:scope.value};
    if (replace) {
      if(!target.value) {output.textContent='请选择其他函数。';return;}
      params.replacement=target.value;
      if (template.value) {
        if(!port.value || !source.value) {output.textContent='缺少适配器目标或数据来源。';return;}
        params.adapter={template:template.value,source:source.value,port:port.value};
      }
    }
    let result;
    try { result=await api('plan',{...draft.context(),...params}); }
    catch(e) { if (seq===n) output.textContent='无法检查。请核对快照及范围，全部调用方最多支持 100 个调用点。';return; }
    if(seq!==n) return;
    const status=el('strong',result.status==='blocked'?'存在冲突 · 未应用':'保留为待核验草案','operationStatus');
    status.dataset.status=result.status;
    status.className='verdict';
    output.replaceChildren(status,el('small','共 '+result.sites.length+' 处调用，任何一处冲突都会阻止本次整体操作。'));
    for (const site of result.sites) {
      const section=el('section');
      section.append(el('h3',site.source+' L'+site.line+' · '+(site.status==='blocked'?'冲突':'待核验')));
      if(site.condition) section.append(el('p','条件 · '+site.condition));
      if(site.next) section.append(el('p','拟连接 · '+site.next));
      for(const b of site.check?.bindings || []) {
        section.append(el('p',b.port+' ('+(b.expected||'?')+') ← '+
          (site.check.choices[b.selected]?.label || (b.status==='default'?'默认值':'未绑定'))));
      }
      section.append(el('p',site.notes.join('\n')));
      output.append(section);
    }
    approved=params;
    apply.disabled=result.status==='blocked';
  }
  function refreshPorts(){
    const node=items.find(x=>x.id===target.value);
    port.replaceChildren();
    for(const p of node?.contract.inputs || []) port.add(new Option(p.name+' · '+(p.type||'?'),p.name));
    check();
  }
  async function candidates(){
    const n=pending();
    const list=await api('registry',{query:filter.value});
    if(n!==seq) return;
    items=list.items.filter(x=>x.id!==edge.target);
    target.replaceChildren();
    for(const item of items) target.add(new Option(item.id,item.id));
    refreshPorts();
  }
  for(const p of draft.graph.nodes.find(v=>v.id===edge.source).contract.inputs)
    source.add(new Option('调用方 · '+p.name+' · '+(p.type||'?'),'input.'+p.name));
  for(const [i,a] of (edge.arguments || []).entries()) if(!a.spread)
    source.add(new Option('原实参 · '+a.text,'arg.'+i));
  filter.oninput=candidates;
  target.onchange=refreshPorts;
  template.onchange=scope.onchange=port.onchange=source.onchange=check;
  if (replace) await candidates(); else await check();
}
