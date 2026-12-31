const $ = id=>document.getElementById(id);
let pathVersion=0;

export function pathExplorer({el,button,api,inspect},flow,key) {
  const panel=$('pathPanel'), body=$('pathBody'), board=$('flowBoard');
  const fn=flow.functions[key], filters=el('div','','filters');
  const outcome=el('select'), results=el('div');
  outcome.id='outcome';
  outcome.setAttribute('aria-label','按出口筛选');
  for (const [name,value] of [['全部出口',''],['返回','return'],['抛出异常','raise'],['自然结束','end']])
    outcome.add(new Option(name,value));
  results.id='pathResults';
  filters.append(outcome);
  const conditions=[];
  for (const step of fn.steps.filter(s=>s.kind==='branch')) {
    const select=el('select');
    select.setAttribute('aria-label',step.text);
    select.title=step.text;
    select.add(new Option('L'+step.line+' '+step.text,''));
    for (const [label,value] of [['成立','1'],['不成立','0']])
      select.add(new Option('L'+step.line+' '+label,value));
    filters.append(select);
    conditions.push([String(step.line),select]);
  }
  function highlight(path) {
    board.classList.toggle('tracing',!!path);
    const indices=path?.indices||[];
    board.querySelectorAll('.flowStep').forEach((card,i)=>card.classList.toggle('onPath',indices.includes(i)));
    board.querySelectorAll('.flowLink').forEach(link=>{
      const at=indices.indexOf(Number(link.dataset.from));
      link.classList.toggle('onPath',at>=0 && indices[at+1]===Number(link.dataset.to));
    });
  }
  async function update() {
    const seq=++pathVersion;
    const choices=Object.fromEntries(conditions.filter(([,s])=>s.value).map(([k,s])=>[k,s.value==='1']));
    highlight(null);
    results.replaceChildren(el('small','正在检查路径…'));
    const data=await api('paths',{key,choices,outcome:outcome.value});
    if (seq!==pathVersion) return;
    if (data.snapshot!==flow.snapshot) throw Error('索引已变化，请重新查询。');
    results.replaceChildren();
    for (const path of data.paths) {
      const turns=Object.entries(path.decisions).map(([k,v])=>'L'+k+(v?' 是':' 否')).join(' · ');
      const ending={return:'返回',raise:'异常',end:'结束',limit:'已截断'}[path.outcome];
      const b=button((turns?turns+' → ':'')+ending+(path.uncertain?' · 含未知块':''),'',()=>{
        highlight(path);
        for (const item of results.children) item.classList.toggle('picked',item===b);
        inspect(key,path.lines.at(-1));
      });
      b.append(el('small',path.lines.map(n=>'L'+n).join(' → ')));
      results.append(b);
    }
    if (!data.paths.length) results.append(el('small','当前范围内未找到满足条件的路径。'));
    if (data.truncated) results.append(el('small','已达搜索边界，未列出全部路径。'));
  }
  filters.onchange=update;
  body.replaceChildren(filters,results,el('small','静态候选路径，未求解表达式之间的约束。调用链可在任务上下文中查看。'));
  ++pathVersion;
  panel.ontoggle=()=>panel.open?update():highlight(null);
  if (panel.open) update();
}

export function installWorkspace({el,button,api,inspect,selection,openFlow,toast}) {
  const dialog=$('desk'), body=$('deskBody');
  let generation=0;
  const open=title=>{
    $('deskTitle').textContent=title;
    body.replaceChildren();
    dialog.showModal();
    generation++;
  };
  $('deskClose').onclick=()=>dialog.close();
  $('projectTree').onclick=()=>{
    open('项目结构 · '+$('project').textContent);
    const search=el('input'), trail=el('div','','filters'), list=el('div'), pages=el('div','','filters');
    search.placeholder='筛选路径、功能或函数';
    search.maxLength=120;
    search.setAttribute('aria-label',search.placeholder);
    list.id='treeList';
    body.append(search,trail,list,pages);
    async function show(module='',feature='',offset=0) {
      const seq=++generation, limit=25;
      const data=await api('browse',{module,feature,offset,limit,query:search.value});
      if(seq!==generation) return;
      trail.replaceChildren(button('全部模块','',()=>show()));
      if(module) trail.append(el('span','›'),button(module,'',()=>show(module)));
      if(feature) trail.append(el('span','›'),el('strong',feature));
      list.replaceChildren();
      for(const row of data.items) {
        const b=data.level==='function' ? button(row.title,'',()=>{
          dialog.close();
          openFlow(row.id);
        }) : button(row.name,'',()=>module?show(module,row.name):show(row.name));
        b.append(el('small',row.id?row.id+' · L'+row.line:row.count+' 个函数　›'));
        list.append(b);
      }
      pages.replaceChildren(el('small',data.total?'第 '+(offset+1)+'–'+(offset+data.items.length)+' 项，共 '+data.total+' 项':'无匹配项'));
      if(offset) pages.append(button('上一页','',()=>show(module,feature,offset-limit)));
      if(offset+limit<data.total) pages.append(button('下一页','',()=>show(module,feature,offset+limit)));
    }
    search.oninput=()=>show();
    show();
  };

  $('taskContext').onclick=async()=>{
    open('任务上下文 · 本项目');
    const {focus,selected}=selection();
    const stage=el('div'), history=el('div'), notice=el('p','','hint');
    history.id='savedTasks';
    notice.textContent='平台 Agent 的本地任务记录。预算按字符计，备注不发送给模型。';
    body.append(notice,stage,el('h3','最近的检查点'),history);

    async function list() {
      const versions=await api('checkpoints');
      history.replaceChildren();
      for(const version of versions) {
        const b=button(version.title,'',async()=>{
          const saved=await api('resume',{version:version.id});
          if(!saved.stale) return edit(saved.root,saved.pin,saved);
          ++generation;
          stage.replaceChildren(el('h3','证据已变化，未恢复旧上下文'),el('p',saved.root),
            el('p',saved.note),button('基于当前入口重新取证','',()=>focus?edit(focus,''):toast('请先选择入口')));
        });
        b.append(el('small',version.root+' · '+version.created+' UTC'));
        history.append(b);
      }
      if(!versions.length) history.append(el('p','尚无检查点'));
    }

    async function edit(key,pinned='',saved=null) {
      const seq=++generation;
      const graph=await api('graph',{key,direction:'both',depth:3,limit:45});
      if(seq!==generation) return;
      const title=el('input'), note=el('textarea'), pin=el('select'), budget=el('select');
      const source=el('pre'), links=el('div','','filters'), count=el('p'), chain=el('div');
      pin.id='pin'; budget.id='budget'; count.id='contextUsed'; chain.id='contextChain';
      title.id='taskTitle';note.id='taskNote';
      title.value=saved?.title||$('query').value.slice(0,100)||key.slice(0,100);
      title.maxLength=100;note.maxLength=1200;
      note.value=saved?.note||'';
      note.placeholder='已核对的事实、疑问与下一步…';
      pin.add(new Option('自动选择上下游',''));
      for (const n of graph.nodes) if(n.id!==key) pin.add(new Option(n.id,n.id));
      if(pinned && pinned!==key && ![...pin.options].some(o=>o.value===pinned)) pin.add(new Option(pinned,pinned));
      pin.value=pinned===key?'':pinned;
      for(const size of [500,1500,3000,8000,16000]) budget.add(new Option(size+' 字符',size));
      budget.value=String(saved?.budget||3000);
      const action=button('保存检查点','taskSave',null,'primary');
      const label=(text,control)=>{
        const l=el('label',text);
        l.append(control);
        return l;
      };
      stage.replaceChildren(el('h3',saved?'已恢复 · '+key:'入口 · '+key),label('优先关联的函数',pin),
        label('上下文预算',budget),count,chain,links,source,label('任务名称',title),label('交接备注',note),action);
      let request=0;
      async function update(restored) {
        const id=++request;
        action.disabled=true;
        const args={key,pin:pin.value,budget:Number(budget.value)};
        const plan=restored||await api('context',args);
        if(id!==request || seq!==generation) return;
        count.textContent=plan.used+' / '+plan.budget+' 字符　载入 '+plan.items.length+' 个函数　省略 '+plan.omitted+
          '　工程记忆 '+plan.memory.length+' 条'+(plan.memory_omitted?'，预算未容纳 '+plan.memory_omitted+' 条':'')+
            '　校正 '+plan.reviews.length+' 组　Skill '+plan.skills.length+' 条'+(plan.truncated?' · 仅统计局部图':'');
        chain.replaceChildren();
        if(plan.route) {
          chain.append(el('strong',plan.route.found?'一条最短静态调用链':'8 跳、100 个节点内未找到正向调用链'));
          for(const edge of plan.route.edges) {
            chain.append(button(edge.source+' L'+edge.line+' → '+edge.target,'',()=>{
              dialog.close(); inspect(edge.source,edge.line);
            }));
            if(edge.condition) chain.append(el('small','条件　'+edge.condition));
            if(edge.uncertain) chain.append(el('small','控制块内的可达性待核验'));
          }
        }
        source.textContent=plan.text;
        links.replaceChildren(...plan.items.map(n=>{
          const b=button(n.id.split('::').at(-1),'',()=>{dialog.close();inspect(n.id,n.line);});
          b.title=n.reason+' · '+n.precision;
          return b;
        }));
        action.disabled=false;
        action.onclick=async()=>{
          action.disabled=true;
          try {
            await api('checkpoint',{...args,stamp:plan.stamp,title:title.value,note:note.value});
            await list();
            notice.textContent='已保存。切换会话后可从最近的检查点恢复。';
          } finally {action.disabled=false;}
        };
      }
      pin.onchange=budget.onchange=()=>update();
      await update(saved?.context);
    }
    if(focus) edit(focus,selected);
    else stage.append(el('p','选择函数后可新建任务，已有任务可直接恢复。'));
    await list();
  };
}
