const $=id=>document.getElementById(id);
const outcomes={end:'自然结束',return:'返回',raise:'抛出异常',unknown:'未确认',limit:'截断'};
const titles={decision:'设计决策',constraint:'约束',lesson:'工程经验',risk:'风险',freeze:'冻结迁移'};
const states={pending:'待确认',confirmed:'已确认',archived:'已归档'};

function exportFlow(data) {
  const clean=text=>text.replace(/[^\p{L}\p{N}_ .]/gu,c=>'#'+c.codePointAt(0)+';');
  const lines=['flowchart TD'];
  for (const node of data.nodes) {
    lines.push('  n'+node.id+'["L'+node.line+' '+clean(node.text)+'"]');
    for (const edge of node.links) {
      const end=typeof edge.to==='string'?'done_'+edge.to+'["'+outcomes[edge.to]+'"]':'n'+edge.to;
      lines.push('  n'+node.id+' -->|'+clean(edge.label)+'| '+end);
    }
  }
  return lines.join('\n')+'\n';
}

export function installEngineering({el,button,api,toast,download,selection,jump}) {
  const panel=$('lab'), body=$('labBody'), alert=$('labAlert');
  let token=0;
  const ui=(tag,id,cls='')=>{const n=el(tag,'',cls);n.id=id;return n;};
  const open=title=>{
    $('labTitle').textContent=title;
    alert.hidden=true;
    body.replaceChildren();
    panel.showModal();
    return ++token;
  };
  const visit=(key,line)=>{panel.close();jump(key,line);};
  const warn=text=>{alert.textContent=text;alert.hidden=false;};
  const action=(title,id,handler,style='')=>button(title,id,async event=>{
    const b=event.currentTarget;
    b.disabled=true;
    alert.hidden=true;
    try {await handler();}
    catch(e) {warn(e.message);}
    finally {b.disabled=false;}
  },style);
  const row=(...items)=>{const r=el('div','','filters');r.append(...items);return r;};
  const cols=(a,b)=>{const box=el('div','','labGrid');box.append(a,b);return box;};
  $('labClose').onclick=()=>panel.close();
  panel.onclose=()=>++token;

  $('deepFlow').onclick=async()=>{
    const key=selection().selected||selection().focus;
    if(!key) return toast('请先选择源码函数。');
    const id=open('控制流细图');
    const data=await api('structured',{key});
    if(id!==token) return;
    const select=ui('select','traceSelect');
    select.setAttribute('aria-label','候选路径');
    data.paths.forEach((p,i)=>select.add(new Option('路径 '+(i+1)+' · '+outcomes[p.outcome]+' · '+p.lines.length+' 步',i)));
    const steps=ui('div','traceSteps'), all=ui('div','traceGraph');
    const show=()=>{
      const path=data.paths[Number(select.value)];
      steps.replaceChildren(el('h3','路径逐步核验'));
      if(!path) steps.append(el('p','未在预算内找到终止路径，查看右侧邻接关系。'));
      path?.nodes.forEach((n,i)=>{
        const node=data.nodes[n];
        const b=button('L'+node.line+'　'+node.text,'',()=>visit(key,node.line),'traceStep');
        b.append(el('small','↓ '+path.labels[i]));
        steps.append(b);
      });
      all.replaceChildren(el('h3','控制节点与后继'));
      for(const item of data.nodes) {
        const r=el('div','','traceNode'+(path?.nodes.includes(item.id)?' inTrace':''));
        r.id='trace-'+item.id;
        r.append(button('#'+item.id+' · L'+item.line+'　'+item.text,'',()=>visit(key,item.line)));
        for(const dest of item.links) {
          const ending=typeof dest.to==='string';
          r.append(ending?el('small',dest.label+' → '+outcomes[dest.to]):
            button(dest.label+' → #'+dest.to,'',()=>$('trace-'+dest.to).scrollIntoView({block:'center'}),'linkStep'));
        }
        for(const c of item.calls) if(c.target) r.append(button('函数　'+c.expression,'',()=>visit(c.target),'linkStep'));
        all.append(r);
      }
    };
    select.onchange=show;
    body.append(el('h3',key),row(select,button('导出完整细图','',()=>download('control.mmd',exportFlow(data)))),
      el('p','静态候选路径，异常匹配和上下文管理器的抑制行为需核验。'+
          (data.bounded?'已限制循环或分支展开。':'')+(data.truncated?'已达节点上限。':''),'hint'),cols(steps,all));
    show();
  };

  $('memoryCenter').onclick=()=>{
    const id=open('工程记忆 · 当前项目');
    const chosen=selection().selected||selection().focus;
    let root=chosen,parent=0,searchSeq=0;
    const scope=el('strong',chosen||'请先在图上选择函数');
    const form=el('div'), listing=el('div'), kind=ui('select','memoryKind'), text=ui('textarea','memoryText');
    const rows=ui('div','memoryRows'), query=ui('input','memoryQuery');
    for(const [value,label] of Object.entries(titles)) kind.add(new Option(label,value));
    kind.setAttribute('aria-label','记忆类型');
    text.placeholder='记录决策、约束、依据或待验证的经验…';
    text.maxLength=1200;
    query.placeholder='按内容或函数搜索';
    query.maxLength=120;
    function reset(){
      parent=0;root=chosen;text.value='';scope.textContent=root||'请先选择函数';
    }
    async function load(offset=0) {
      const seq=++searchSeq;
      const entries=await api('memories',{query:query.value,offset});
      if(seq!==searchSeq||id!==token) return;
      rows.replaceChildren();
      if(!entries.length) rows.append(el('small','没有匹配的工程记忆。'));
      for(const m of entries) {
        const box=el('section','','record'), actions=row();
        const update=async name=>{await api('decide',{version:m.id,action:name});reset();await load();};
        if(m.state==='pending'&&!m.stale) actions.append(action('确认','',()=>update('confirm'),'primary'));
        if(m.state==='confirmed') actions.append(button('修订','',()=>{
          parent=m.id;root=m.node;scope.textContent='修订 #'+parent+' · '+root;kind.value=m.kind;text.value=m.body;text.focus();
        }));
        if(m.state!=='archived') actions.append(action('归档','',()=>update('archive')));
        const history=el('div');
        actions.append(action('节点历史','',async()=>{
          const revisions=await api('timeline',{version:m.id});
          history.replaceChildren(...revisions.map(r=>el('small','#'+r.id+' '+r.created+' UTC · '+states[r.state]+'　'+r.body)));
        }));
        if(!m.stale) actions.append(button('核对源码','',()=>visit(m.node)));
        box.append(row(el('b',titles[m.kind]),el('span',states[m.state],'pill'),
          el('small','#'+m.id+' · '+(m.source==='review'?'核验备注':'手工')+(m.replaces?' · 拟取代 #'+m.replaces:''))),
          el('small',m.node),el('p',m.body));
        if(m.stale) box.append(el('small','证据已过期，需重新核验。冻结仍有效，直至归档或修订。','problem'));
        box.append(actions,history);
        rows.append(box);
      }
      if(offset) rows.append(button('上一页','',()=>load(offset-50)));
      if(entries.length===50) rows.append(button('下一页','',()=>load(offset+50)));
    }
    const save=action('保存候选','memoryPropose',async()=>{
      if(!root||!text.value.trim()) return warn('请先选择函数并填写内容。');
      await api('propose',{key:root,text:text.value.trim(),kind:kind.value,parent});
      reset();query.value='';await load();
    },'primary');
    query.oninput=()=>load();
    form.append(el('h3','关联函数'),scope,kind,text,row(save,button('取消修订','',reset)),
      el('p','确认后参与本地任务上下文。冻结迁移会阻止该函数进入重构副本的拆分清单。备注不发送给模型。','hint'));
    listing.append(query,rows);
    body.append(cols(form,listing));
    load();
  };

  $('domainLab').onclick=async()=>{
    const {focus,selected,draft}=selection();
    const key=selected||focus;
    if(!key) return toast('请先在流程图或调用图选择函数。');
    const id=open('跨模块聚合与重构沙箱');
    const data=await api('domain',{key,limit:75});
    if(id!==token) return;
    const left=el('div'),right=el('div'), list=ui('div','domainNodes'), filters=el('div','','filters');
    const result=ui('div','sandboxResult'), name=ui('input','sandboxName'), count=el('strong');
    const boxes=new Map();
    name.value='feature';
    name.maxLength=40;
    name.setAttribute('aria-label','功能模块名');
    const keys=()=>[...boxes].filter(([,b])=>b.checked).map(([k])=>k);
    let revision=0;
    const redraw=()=>{
      ++revision;
      count.textContent='已选择 '+keys().length+' / '+boxes.size+' 个函数';
      result.replaceChildren(el('p','预览后可生成 Python 基线与重构副本、节点映射及差异。请单独执行获准的对照测试。','hint'));
    };
    const choose=ids=>{for(const [k,b] of boxes) b.checked=ids.includes(k);redraw();};
    for(const m of data.modules) {
      const group=el('details');
      group.open=data.modules.length<=6||m.path===key.split('::')[0];
      group.append(el('summary',m.path+' · '+m.members.length));
      for(const n of m.members) {
        const b=el('input');b.type='checkbox';b.checked=n.id===key;
        boxes.set(n.id,b);
        b.onchange=redraw;
        const label=el('label');
        label.append(b,el('strong',n.title),el('small',n.id.split('::')[1]+' · L'+n.line),
          el('small',n.reasons.join(' / ')));
        group.append(label);
      }
      list.append(group);
    }
    for(const b of data.bundles) {
      const pick=button(b.label+' · '+b.members.length,'',()=>choose(b.members));
      pick.title=b.files.join('、');
      filters.append(pick);
    }
    const suggestions=el('details');
    suggestions.append(el('summary','同词项候选 · 不作为调用边　'+data.suggestions.length));
    for(const n of data.suggestions) suggestions.append(button(n.id+' · '+n.shared.join('、'),'',()=>visit(n.id)));
    const fromDraft=action('载入移动草案','',async()=>{
      if(!draft) return warn('尚无草案。');
      const selection=await api('sandbox_draft',{...draft.context(),state:draft.state()});
      if(!selection.keys.every(k=>boxes.has(k))) return warn('请以草案入口打开沙箱，当前图未包含全部移动节点。');
      name.value=selection.module;
      choose(selection.keys);
    });
    left.append(el('h3','按业务线索选择函数'),filters,row(button('全部选择','selectAllNodes',()=>choose([...boxes.keys()])),
      button('清空','',()=>choose([])),fromDraft),list,suggestions);
    name.oninput=redraw;
    const preview=action('预览拆分差异','sandboxPreview',async()=>{
      const args={key,keys:keys(),module:name.value.trim()};
      if(!args.keys.length||args.keys.length>24) return warn('每次请选择 1 至 24 个函数。');
      if(!/^[a-z][a-z0-9_]{0,39}$/.test(args.module)) return warn('请用小写字母开头的英文模块名，可包含数字和下划线。');
      const rev=revision;
      const plan=await api('sandbox_preview',args);
      if(rev!==revision||id!==token) return;
      result.replaceChildren();
      if(plan.blocked.length) {
        result.append(el('h3','无法自动拆分'));
        for(const issue of plan.blocked) result.append(el('p',issue.id+' · '+issue.reason,'problem'));
        return;
      }
      const mapping=el('details'),patch=ui('pre','sandboxPatch');
      mapping.append(el('summary','节点与依赖映射 · '+plan.keys.length));
      for(const [k,v] of Object.entries(plan.mapping)) mapping.append(el('p',k+' → '+v),
          el('small','依赖　'+(plan.dependencies[k].join('、')||'无')));
      patch.textContent=plan.diff;
      const create=action('生成隔离副本','sandboxCreate',async()=>{
        const created=await api('sandbox_create',{...args,stamp:plan.stamp});
        if(id!==token) return;
        const folder=ui('code','sandboxFolder');folder.textContent=created.directory;
        result.replaceChildren(el('h3','副本已生成 · 未执行'),folder,el('p','baseline 为基线，candidate 为重构副本。对照 change.diff 与 manifest.json 核验。'));
      },'primary');
      result.append(mapping,patch,row(create,button('导出差异','',()=>download('change.diff',plan.diff))));
    },'primary');
    right.append(el('h3','保留原入口，提取功能模块'),count,row(name,preview),
      el('small','仅处理选中的实现。独立目录仅含已索引的 Python 文件，不覆盖原工程。'),result);
    body.append(el('p',key+'　·　'+data.modules.length+' 个模块　'+data.links.length+' 处调用'+(data.truncated?' · 已截断':''),'hint'),cols(left,right));
    redraw();
  };
}
