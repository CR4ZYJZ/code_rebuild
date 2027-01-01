import {layout,connect} from './map.js';

const $=id=>document.getElementById(id);
const short=k=>k.split('::').at(-1);
const kind={manual:'人工确认',entry:'入口推断',shared:'多入口共享',isolated:'未连接',residual:'待归组',implicit:'装饰器线索'};

export function installMind({el,button,api,download,showSync,focus}){
  const panel=$('mind'),sheet=$('mindSheet'),paper=$('mindContents'),alert=$('mindAlert');
  const name=$('mindName'),reason=$('mindReason'),root=$('mindRoot'),board=$('mindNodes');
  let catalog,area,selected=new Set(),serial=0,detail=0,geometry,scene,mode='all';
  const message=t=>{alert.textContent=t;alert.hidden=!t};
  const fail=e=>{
    if(sheet.open)paper.prepend(el('p',e.message,'mindWarn'));
    else message(e.message);
  };
  const safe=fn=>async(...args)=>{try{await fn(...args)}catch(e){fail(e)}};
  const act=(label,id,fn,cls)=>button(label,id,safe(fn),cls);
  const form=(id,fn)=>$(id).onsubmit=e=>{e.preventDefault();safe(fn)()};
  const show=title=>{
    paper.replaceChildren(el('h2',title));
    if(!sheet.open)sheet.showModal();
    sheet.scrollTop=0;
  };
  $('mindDismiss').onclick=()=>sheet.close();
  $('mindClose').onclick=()=>panel.close();
  panel.onclose=()=>{serial++;detail++};
  sheet.onclose=()=>{detail++};

  async function source(key,line){
    const seq=++detail;
    const n=await api('architecture_source',{key,stamp:area.map});
    if(seq!==detail||!panel.open)return;
    show(n.qual);
    paper.append(el('p',n.path+' · L'+line));
    const code=el('pre');
    n.source.split('\n').forEach((s,i)=>{
      const row=el('div',(i+n.start)+'   '+s);
      if(i+n.start===line)row.className='marked';
      code.append(row);
    });
    paper.append(code);
    code.querySelector('.marked')?.scrollIntoView({block:'nearest'});
  }
  function evidence(k){
    const n=area.functions.find(f=>f.id===k),view=$('mindEvidence');
    connect(board,geometry,scene,k);
    view.replaceChildren(act(n.path+' · L'+n.line+' ↗','mindSource',()=>source(k,n.line)),
      el('b',n.name+' · '+n.title),el('small',kind[n.kind]+' / '+n.owner+'　'+n.unresolved+' 处未解析调用'));
    if(n.writes.length)view.append(el('p','写入　'+n.writes.join('、')));
    if(n.raises.length)view.append(el('p','异常　'+n.raises.join('、')));
    if(n.callers.length)view.append(el('p','范围外的调用方　'+n.callers.join('、'),'mindWarn'));
    for(const e of area.edges.filter(e=>e.source===k||e.target===k)){
      view.append(act('L'+e.line+' #'+e.order+'　'+short(e.source)+' → '+short(e.target)+(e.condition?'　· '+e.condition:''),
        '',()=>source(e.source,e.line),'mindSite'));
    }
    view.scrollTop=0;
  }
  function update(entry=root.value){
    root.replaceChildren();
    for(const k of selected)root.add(new Option(short(k)+' · '+k.split('::')[0],k));
    if(selected.has(entry))root.value=entry;
    $('mindSelected').textContent='校正选区 · '+selected.size+' 个函数';
    $('mindPreview').disabled=!selected.size||selected.size>64;
    for(const b of board.querySelectorAll('button'))b.setAttribute('aria-pressed',selected.has(b.dataset.id));
    const saved=$('mindSaved');
    saved.replaceChildren();
    const g=area.group;
    if(g.kind==='manual'&&name.value===g.label&&root.value===g.entry&&area.manual.length===selected.size&&area.manual.every(k=>selected.has(k))){
      const field=el('input');field.id='mindModule';field.maxLength=40;field.placeholder='英文模块名，如 billing';
      saved.append(el('h3','已确认 · v'+g.version),
        act('导出名称模板','mindShare',()=>share(g)));
      if(g.size>24||area.outside_budget.length){
        saved.append(el('p','隔离提取限 24 个函数，须在入口双向 3 跳、75 个节点内。请先拆分或调整入口。'+
          (area.outside_budget.length?' 超出范围　'+area.outside_budget.join('、'):''),'mindWarn'));
      }else{
        const parts=el('div');parts.id='mindParts';
        const split=act('按职责分包','mindSplit',()=>{
          if(parts.childElementCount){
            parts.replaceChildren();split.textContent='按职责分包';return;
          }
          split.textContent='取消分包';
          const keys=[g.entry,...area.manual.filter(k=>k!==g.entry)];
          parts.append(el('small','同一源目录内的同名职责进入同一包。请核对每个函数，至少保留两个不同包名。'));
          for(const k of keys){
            const input=el('input'),label=el('label',short(k));
            label.title=k;
            input.value=k===g.entry?'entry':'support';
            input.maxLength=30;input.dataset.key=k;
            label.append(input);parts.append(label);
          }
        });
        split.hidden=g.size<2;
        saved.append(field,split,parts,act('预览隔离提取','mindPackage',()=>{
          const rows=[...parts.querySelectorAll('input')];
          const layout=rows.length?Object.fromEntries(rows.map(n=>[n.dataset.key,n.value.trim()])):null;
          return packagePlan(g,field.value.trim(),layout);
        }));
      }
    }
  }
  function choose(g){
    selected=new Set(g.keys);name.value=g.label;update(g.entry);
    const claims=$('mindModel');claims.replaceChildren();
    for(const c of g.claims||[])claims.append(act(short(c.id)+' L'+c.line+' · '+c.summary,'',()=>source(c.id,c.line)));
  }
  function offer(g){
    const b=act(g.label+' · '+g.keys.length,'',async()=>{
      if(g.keys.some(k=>!area.functions.some(n=>n.id===k))){
        await areaFor({key:area.key,pinned:g.keys},g.entry);
        if(!g.keys.every(k=>area.functions.some(n=>n.id===k)))return;
      }
      choose(g);
    });
    b.append(el('small',g.why));return b;
  }
  function draw(){
    const data=area,st=$('mindBoard');
    scene={mode:'flow',nodes:data.functions.map(n=>({...n,depth:n.depth??1})),edges:data.edges.map(e=>({...e,count:1}))};
    geometry=layout(scene,119);
    const scale=Math.max(.67,Math.min(1,(st.clientWidth-12)/geometry.width,(st.clientHeight-8)/geometry.height));
    Object.assign($('mindSizer').style,{width:Math.ceil(geometry.width*scale)+'px',height:Math.ceil(geometry.height*scale)+'px'});
    board.replaceChildren();
    Object.assign(board.style,{width:geometry.width+'px',height:geometry.height+'px',transform:'scale('+scale+')'});
    for(const n of data.functions){
      const pos=geometry.points.get(n.id),b=button('','',()=>{
        if(selected.has(n.id))selected.delete(n.id);else selected.add(n.id);
        update();evidence(n.id);
      },'capNode');
      b.dataset.id=n.id;b.dataset.extra=n.depth===null;
      b.title=n.id+' · '+n.title;
      b.append(el('small',n.depth===null?'补充函数':!n.depth?'分析起点':n.shared?'多入口共享':'第 '+n.depth+' 跳'),
               el('b',n.name),el('span',n.title),el('small',n.path+' · L'+n.line));
      Object.assign(b.style,{left:pos.x+'px',top:pos.y+'px'});
      board.append(b);
    }
    st.scrollTop=st.scrollLeft=0;
    $('mindHeader').replaceChildren(el('b',data.group.label),el('small',data.files+' 文件 · '+data.functions.length+
      ' 函数 · '+data.edges.length+' 调用点'+(data.bounded?' · 已达调用预算':'')+
      (data.omitted?' · 另有 '+data.omitted+' 个分组成员未选中':'')+'　'+data.writes.slice(0,4).join('、')));
    $('mindProposals').replaceChildren(...data.suggestions.map(offer));
    $('mindSuggest').hidden=!catalog.model;
    $('mindHits').replaceChildren();
    $('mindModel').replaceChildren();
  }
  function alternatives(data,question){
    const box=$('mindCandidates'),links=$('mindChoices');
    box.hidden=!data.candidates.length;
    box.open=false;
    links.replaceChildren();
    $('mindUseQuestion').disabled=!question||question.length>60;
    $('mindUseQuestion').onclick=()=>{
      name.value=question;
      update();
      name.focus();
      message('已填入本次问题，核对入口和选区后再保存。');
    };
    for(const [i,candidate] of data.candidates.entries()){
      const b=act((i+1)+'　'+candidate.qual,'',()=>areaFor({key:candidate.id},'',true));
      b.dataset.key=candidate.id;
      b.append(el('small',candidate.id.split('::')[0]+' · L'+candidate.line+' · '+candidate.calls+' 个下游'),
        el('small',candidate.reasons.slice(0,3).join('、')||'静态关联'));
      links.append(b);
    }
  }
  async function areaFor(params,extra='',switching=false){
    const seq=++serial;
    detail++;
    message('');
    const data=await api('understand',{...params,stamp:catalog.stamp});
    if(seq!==serial||!panel.open)return;
    if(!switching&&!extra)alternatives(data,params.query);
    if(!data.key)return message('没有定位到入口，当前选区未变。');
    for(const item of $('mindChoices').children)item.setAttribute('aria-current',String(item.dataset.key===data.key));
    area=data;
    draw();
    if(extra){
      selected.add(extra);update();evidence(extra);
    }else{
      reason.value='';
      choose(data.by_group?{keys:data.selection,label:data.group.label.slice(0,60),entry:data.group.entry}:data.suggestions[0]);
      evidence(data.key);
    }
    for(const b of $('mindGroups').children)b.classList.toggle('isHere',b.dataset.group===data.group.id);
  }
  async function browse(offset=0,key='',fresh=false){
    const seq=++serial;
    const data=await api('business_catalog',{offset,mode,query:$('mindQuery').value.trim(),stamp:fresh?'':catalog?.stamp||''});
    if(seq!==serial||!panel.open)return;
    catalog=data;
    const c=data.counts,choices=$('mindMode'),rows=$('mindGroups'),pages=$('mindPages');
    choices.replaceChildren(new Option('校正后分组 · '+c.all,'all'),new Option('人工确认 · '+c.manual,'manual'),
      new Option('隐式入口线索 · '+c.implicit,'implicit'));
    choices.value=mode;
    $('mindStats').textContent='v'+data.revision+'　'+c.manual+' 已确认　'+data.pending+' 待复核　'+data.crossing+' 跨组调用';
    $('mindHistory').textContent='校正历史'+(data.pending?' · '+data.pending+' 待复核':'');
    rows.replaceChildren();pages.replaceChildren();
    for(const g of data.groups){
      const b=act(g.label,'',()=>areaFor(g.kind==='implicit'?{key:g.entry}:{group:g.id}));
      b.dataset.group=g.id;
      b.append(el('small',kind[g.kind]+' · '+g.size+' 函数 · '+g.files+' 文件'),
        el('small',short(g.entry)+(g.line?' L'+g.line:'')));
      b.title=g.entry;rows.append(b);
    }
    if(!data.total)rows.append(el('small','没有匹配分组'));
    if(offset)pages.append(act('上一页','',()=>browse(offset-18)));
    pages.append(el('small',data.total+' 组'));
    if(offset+data.groups.length<data.total)pages.append(act('下一页','',()=>browse(offset+18)));
    if(key||(!area&&data.groups.length))await areaFor({key:key||data.groups[0].entry});
  }
  function summary(g){
    const block=el('div','','mindRecord');
    block.append(el('b',g.label+' · '+g.keys.length+' 函数'),el('p','入口　'+g.entry));
    for(const key of g.keys)block.append(el('small',key));
    return block;
  }
  $('mindNetwork').onclick=safe(async()=>{
    if(!area)return;
    const seq=++detail;
    const data=await api('business_neighborhood',{key:area.key,stamp:catalog.stamp});
    if(seq!==detail||!panel.open)return;
    show('校正后的分组关系');
    paper.append(el('p','点击分组展开。箭头表示调用，橙色表示循环。'+(data.omitted?'另有 '+data.omitted+' 个关联组未展开。':'')));
    const holder=el('div'),map=el('div'),geometry=layout(data);
    map.id='mindNetworkGraph';
    holder.style.overflow='auto';
    holder.style.maxHeight='52dvh';
    Object.assign(map.style,{position:'relative',width:geometry.width+'px',height:geometry.height+'px'});
    for(const n of data.nodes){
      const point=geometry.points.get(n.id),b=act('','',()=>{
        sheet.close();return areaFor({group:n.id});
      },'capNode');
      b.title=n.label;
      b.setAttribute('aria-pressed',n.id===data.focus);
      b.append(el('small',kind[n.kind]),el('b',n.label),el('span',n.size+' 个函数 · '+n.internal+' 处内部调用'));
      Object.assign(b.style,{left:point.x+'px',top:point.y+'px'});
      map.append(b);
    }
    connect(map,geometry,data,data.focus);holder.append(map);paper.append(holder);
    if(!data.edges.length)paper.append(el('small','该组没有解析到跨组调用。'));
    for(const e of data.edges){
      const c=e.sample;
      paper.append(act(e.count+' 处 · 示例　'+short(c.source)+' L'+c.line+' #'+c.order+' → '+short(c.target),
        '',()=>source(c.source,c.line),'mindSite'));
    }
    const focus=geometry.points.get(data.focus);
    holder.scrollLeft=focus.x-holder.clientWidth/2+110;
    holder.scrollTop=focus.y-holder.clientHeight/2+54;
  });
  async function review(args){
    const seq=++detail;
    const plan=await api('curation_preview',{...args,stamp:catalog.stamp});
    if(seq!==detail||!panel.open)return;
    show('核对校正 · v'+plan.revision);
    paper.append(el('p',plan.input.reason),el('h3','原人工分组'));
    if(!plan.before.length)paper.append(el('small','从自动分组中选取，原始调用图保持不变。'));
    paper.append(...plan.before.map(summary),el('h3','确认后的人工分组'),...plan.after.map(summary));
    if(!plan.after.length)paper.append(el('small','撤销校正后恢复为自动推断。'));
    const commit=act('确认并保存','mindCommit',async()=>{
      commit.disabled=true;
      const next=await api('curation_apply',{...plan.input,preview:plan.preview});
      sheet.close();mode='all';$('mindQuery').value='';
      if(!panel.open)return;
      area=null;
      await browse(0,plan.input.entry||'',true);
      message('已记录校正 v'+next.revision+'，原始代码与调用关系未改动。');
    },'primary');
    paper.append(commit);
  }
  async function history(offset=0){
    const seq=++detail;
    const data=await api('curations',{offset});
    if(seq!==detail||!panel.open)return;
    show('校正历史 · v'+data.revision);
    if(data.stamp!==catalog.stamp)return paper.append(el('p','版本已变化，请重新打开业务理解。'));
    paper.append(el('h3','当前分组'));
    if(!data.groups.length)paper.append(el('p','无人工校正。'));
    for(const g of data.groups){
      const part=summary(g),note=el('input');
      note.placeholder='复核或撤销原因';note.maxLength=300;
      const decision=action=>review({action,group:g.id,reason:note.value.trim()});
      part.append(el('p',g.active?'沿用中':'待复核 · '+(g.changes.join('、')||'存在解析错误'),g.active?'':'mindWarn'),note);
      if(!g.active)part.append(act('按当前证据确认','',()=>decision('renew')));
      part.append(act('撤销校正','',()=>decision('retire')));
      paper.append(part);
    }
    paper.append(el('h3','操作记录'));
    for(const r of data.history){
      const part=el('div','','mindRecord');
      part.append(el('b','v'+r.revision+' · '+({assign:'分组',retire:'撤销',renew:'复核',share:'分享'})[r.action]+'　'+r.reason),
        el('small',r.created+' UTC · '+r.actor+' · '+r.snapshot.slice(0,10)));
      if(r.removed.length)part.append(el('small','覆盖组号　'+r.removed.join('、')));
      for(const g of r.updated)part.append(el('small','#'+g.id+' '+g.label+'　'+g.keys.join('、')));
      paper.append(part);
    }
    if(offset)paper.append(act('上一页','',()=>history(offset-20)));
    if(offset+20<data.revision)paper.append(act('下一页','',()=>history(offset+20)));
  }
  function share(g){
    const args={group:Number(g.id.split('-')[1]),stamp:catalog.stamp};
    show('手动分享名称');
    paper.append(el('p','仅下载名称「'+g.label+'」。请先确认该名称适合分享。不会导出成员、备注、路径或源码。'),
      act('下载名称模板','mindDownload',async()=>{
        const template=await api('curation_template',args);
        download('business-name.json',JSON.stringify(template));
        sheet.close();
        await browse(0,g.entry,true);
      },'primary'));
  }
  $('mindImport').onchange=safe(async()=>{
    const input=$('mindImport'),file=input.files[0];
    if(!file)return;
    input.value='';
    if(file.size>1024)throw Error('请选择有效的业务名称模板。');
    const g=JSON.parse(await file.text());
    if(g?.format!=='business-name/1'||typeof g.label!=='string'||!g.label.trim()||g.label.length>60)
      throw Error('请选择有效的业务名称模板。');
    name.value=g.label;update();message('已填入名称。请核对本项目的成员和入口，确认前不会生效。');
  });
  async function packagePlan(group,module,parts){
    if(!/^[a-z][a-z0-9_]{0,39}$/.test(module))return message('请输入小写英文模块名，可包含数字和下划线。');
    const args={group:Number(group.id.split('-')[1]),stamp:catalog.stamp,module};
    if(parts){
      const names=Object.values(parts);
      if(names.some(n=>!/^[a-z][a-z0-9_]{0,29}$/.test(n))||new Set(names).size<2)
        return message('请分配至少两个职责，包名以小写字母开头，仅含小写字母、数字与下划线。');
      args.parts=parts;
    }
    const seq=++detail;
    const plan=await api('reviewed_plan',args);
    if(seq!==detail||!panel.open)return;
    show('隔离重构 · '+group.label);
    if(plan.blocked.length)return paper.append(...plan.blocked.map(r=>el('p',r.id+' · '+r.reason)));
    const make=act('确认生成隔离副本','mindMake',async()=>{
      make.disabled=true;
      const job=await api('reviewed_create',{...args,preview:plan.stamp});
      if(!sheet.open)return;
      sheet.close();panel.close();await showSync(job.job);
    },'primary');
    if(plan.parts){
      paper.append(el('h3',plan.packages.length+' 个分包 · '+plan.crossings.length+' 处跨包调用'));
      paper.append(el('b','建议核验顺序 · 先依赖后调用方'));
      plan.migration.stages.forEach((stage,i)=>paper.append(el('p','第 '+(i+1)+' 批　'+stage.join('、'))));
      for(const loop of plan.migration.cycles)paper.append(el('p','循环依赖，请联合核验　'+loop.join(' ↔ '),'mindWarn'));
      paper.append(el('small','核验每条跨包调用的调用方、目标和次数，再对照接口、返回值、异常和状态变化。'));
      for(const k of plan.keys)paper.append(el('p',k+' → '+plan.mapping[k]));
      for(const e of plan.crossings)paper.append(el('small',e.source_package+' → '+e.target_package+' · '+short(e.source)+' → '+short(e.target)));
    }
    paper.append(el('p',plan.keys.length+' 个函数 · 保留原入口 · 未运行行为验证'),make,el('pre',plan.diff));
  }
  $('mindSuggest').onclick=safe(async()=>{
    const seq=++detail;
    message('正在读取公开工单的模型建议…');
    const result=await api('architecture_suggest',{stamp:catalog.stamp});
    if(seq!==detail||!panel.open)return;
    message(result.suggestions.length?'模型建议仅供选择，请核对函数证据。':'模型暂不可用，本地推断仍可使用。');
    $('mindProposals').append(...result.suggestions.map(offer));
    $('mindSuggest').hidden=true;
  });
  $('mindHistory').onclick=safe(()=>history());
  $('mindExport').onclick=safe(async()=>download('reviewed.json',JSON.stringify(await api('business_export',{stamp:catalog.stamp}),null,2)));
  $('mindMode').onchange=safe(()=>{mode=$('mindMode').value;return browse()});
  $('mindPreview').onclick=safe(()=>{
    if(!name.value.trim()||!reason.value.trim())return message('请填写业务名称和校正依据。');
    return review({action:'assign',label:name.value.trim(),reason:reason.value.trim(),keys:[...selected],entry:root.value});
  });
  name.oninput=root.onchange=()=>update();
  form('mindFilter',()=>browse());
  form('mindAsk',()=>areaFor({query:$('mindQuestion').value.trim()}));
  form('mindAdd',async()=>{
    if(!area)return;
    const seq=++detail;
    const hits=await api('search',{query:$('mindFind').value.trim(),mode:'bilingual',k:8});
    if(seq!==detail||!panel.open)return;
    $('mindHits').replaceChildren(...hits.map(h=>act('+ '+h.id,'',()=>areaFor({key:area.key,pinned:[...new Set([...selected,h.id])]},h.id))));
    if(!hits.length)message('没有匹配的函数。');
  });
  const open=safe(async (key,proposal)=>{
    panel.showModal();area=null;catalog=null;mode='all';message('');
    $('mindCandidates').hidden=true;
    for(const k of ['mindGroups','mindNodes','mindHeader','mindEvidence','mindProposals','mindSaved','mindModel','mindHits','mindRoot'])$(k).replaceChildren();
    for(const k of ['mindQuery','mindQuestion','mindReason','mindName','mindFind'])$(k).value='';
    $('mindPreview').disabled=$('mindHistory').disabled=$('mindExport').disabled=true;
    $('mindSuggest').hidden=true;
    await browse(0,key,true);
    if(proposal&&panel.open){
      if(proposal.stamp!==catalog.stamp)return message('证据已变化，请重新打开画布。');
      await areaFor({key,pinned:proposal.keys});
      if(panel.open&&proposal.keys.every(k=>area.functions.some(n=>n.id===k)))choose(proposal);
    }
    $('mindHistory').disabled=$('mindExport').disabled=!catalog;
  });
  $('mindOpen').onclick=()=>open(focus()||'');
  return open;
}
