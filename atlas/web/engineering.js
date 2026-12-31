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

  async function showSync(initial=''){
    const id=open('副本同步');
    const entries=await api('sync_jobs');
    if(id!==token) return;
    if(!entries.length) return body.append(el('p','请先从跨模块与沙箱生成一份功能包。'));
    const jobs=ui('select','syncJob'), view=el('div');
    for(const item of entries) jobs.add(new Option(item.job+' · v'+item.revision,item.job));
    if(initial) jobs.value=initial;
    const refresh=action('重新读取副本','syncRefresh',()=>showSync(jobs.value));
    jobs.onchange=()=>showSync(jobs.value);
    body.append(row(jobs,refresh),view);
    const data=await api('sync_scan',{job:jobs.value});
    if(id!==token) return;
    const {job,stamp,nodes,changed}=data;
    view.append(el('h3',data.module+' · v'+data.revision+' · '+Object.keys(nodes).length+' 个函数'+
      (data.blocked.length?' · 已阻断':data.dirty?' · 有待确认改动':' · 已同步')));
    view.firstChild.id='syncStatus';
    if(data.business){
      const title=ui('div','syncBusiness','record'),edge=data.boundary;
      title.append(el('b',data.business.label+' · 校正 v'+data.business.version));
      if(data.parts)title.append(el('p',data.packages.length+' 个分包 · '+data.crossings.length+' 处跨包调用'));
      if(edge)title.append(el('p',edge.internal.length+' 内部调用 · '+edge.outside.length+' 跨界调用 · '+edge.unresolved.length+' 未解析'));
      if(changed.length)for(const d of changed)title.append(el('small',d.key+' · '+d.fields.join(' / ')));
      view.append(title);
    }
    if(data.blocked.length) return warn(data.blocked.join(' / '));
    const left=ui('div','syncGraph'),right=el('div'),details=el('div');
    const choice=ui('select','syncNode');
    const changes=new Map(changed.map(d=>[d.key,d]));
    for(const key of Object.keys(nodes)) choice.add(new Option((changes.has(key)?'● ':'')+key,key));
    choice.value=changed[0]?.key||(nodes[data.key]?data.key:choice.options[0].value);
    const linkPanel=ui('div','linkReview');
    let sequence=0;
    const review=async(source,call,existing)=>{
      const request=++sequence;
      const args={job,stamp,source,order:call.order,action:existing?'remove':'insert'};
      const plan=await api('link_preview',args);
      if(request!==sequence||id!==token) return;
      if(plan.blocked.length) return warn(plan.blocked[0].reason);
      const node=plan.selected;
      const chain=el('div','','linkChain');
      chain.append(el('b',source.split('::')[1]),el('span','↓ '+(node.condition||'原调用路径')),
        el('b',node.name,existing?'removing':'adding'),el('span','↓ 原样传参'),el('b',node.target.split('::')[1]));
      const diff=el('details'),text=el('pre',plan.diff);
      diff.append(el('summary','相对原项目的完整代码差异'),text);
      const operations=row(action('生成新副本','linkApply',async()=>{
        const next=await api('link_apply',{...args,preview:plan.stamp});
        if(id===token) await showSync(next.job);
      },'primary'),button('取消','',()=>show()));
      linkPanel.replaceChildren(el('h3',existing?'拔除转发节点':'插入转发节点'),chain,
        el('p',node.binding.map(b=>b.port+' ← '+(b.selected||b.status)).join(' · ')||'无需绑定'),
        el('p',node.warnings.join(' '),'problem'),diff,operations);
      right.hidden=true;
      linkPanel.hidden=false;
    };
    const show=()=>{
      ++sequence;
      right.hidden=false;
      linkPanel.hidden=true;
      linkPanel.replaceChildren();
      const key=choice.value, n=nodes[key], diff=changes.get(key);
      const source=el('details');
      source.append(el('summary','查看实现 · L'+n.line),el('pre',n.source));
      details.replaceChildren(el('code',data.mapping[key]),el('h3','下游调用 · 语法顺序'));
      if(!n.calls.length) details.append(el('small','未发现调用'));
      for(const call of n.calls){
        const args=call.arguments.map(a=>(a.keyword?a.keyword+'=':a.spread?'**':'')+a.text).join(', ');
        const title='↳ '+call.order+'  '+(call.target||call.expression)+'('+args+')'+(call.target?'':' · 未解析');
        const line=nodes[call.target]?button(title,'',()=>{choice.value=call.target;show();}):el('small',title);
        line.className='syncEdge';
        if(call.condition) line.title=call.condition;
        const block=el('div','','linkRow');
        block.append(line);
        const existing=data.links.find(e=>e.source===key&&e.order===call.order);
        if(!data.business && !data.dirty && nodes[call.target] && key!==call.target){
          block.append(action(existing?'拔除':'插入','link'+call.order,()=>review(key,call,existing)));
        }
        details.append(block);
        if(existing) details.append(el('small','经 '+existing.name));
      }
      details.append(source);
      if(diff){
        const old=el('details');
        old.append(el('summary','上次同步的实现和调用'),el('pre',diff.before.source),
          el('p',diff.before.calls.map(c=>c.expression).join(' → ')));
        details.append(old);
      }
    };
    left.append(el('h3','候选调用图'),choice,details);
    choice.onchange=show;
    show();
    right.append(el('h3',data.dirty?'代码 → 候选图':'候选图 → 新副本'));
    if(data.dirty){
      const labels={calls:'调用',source:'源码',raises:'异常',output:'返回',body:'实现',writes:'写入'};
      for(const change of changed){
        const n=nodes[change.key];
        right.append(button(change.key+' · '+change.fields.map(k=>labels[k]).join(' / '),'',()=>{
          choice.value=change.key;show();
        }));
        for(const k of ['writes','raises','output']) if(change.fields.includes(k))
          right.append(el('p',labels[k]+' '+JSON.stringify(change.before[k])+' → '+JSON.stringify(n[k])));
      }
      right.append(el('p','仅更新此副本的候选图。行为仍待验证，原项目及生成时契约保持不变。'),
        action('确认同步到候选图','syncAccept',async()=>{
          await api('sync_accept',{job,stamp});
          if(id===token) await showSync(job);
        },'primary'));
    }else{
      const input=ui('input','syncName'), patch=el('div');
      input.placeholder='新功能模块名，如 ticket_audit';
      input.maxLength=40;
      const layout=ui('select','syncLayout');
      layout.add(new Option('保持定义顺序','keep'));
      if(data.business)layout.add(new Option('按入口和调用层级整理函数定义','flow'));
      layout.hidden=!data.business;
      input.oninput=layout.onchange=()=>patch.replaceChildren();
      const plan=action('预览改名','syncPlan',async()=>{
        const args={job,stamp,module:input.value.trim(),layout:layout.value};
        const preview=await api('sync_plan',args);
        if(id!==token||args.module!==input.value.trim()||args.layout!==layout.value) return;
        if(preview.blocked.length) return warn(preview.blocked[0].reason);
        const diff=el('pre',preview.diff);diff.id='syncPatch';
        patch.replaceChildren(diff,action('生成新版本','syncApply',async()=>{
          const next=await api('sync_apply',{...args,preview:preview.stamp});
          if(id===token) await showSync(next.job);
        },'primary'));
      });
      right.append(el('p','更改功能包名，保留已同步的函数实现。生成新目录，原副本仍可查阅。'),input,layout,plan,patch);
    }
    const changesPanel=el('div');
    changesPanel.append(right,linkPanel);
    view.append(cols(left,changesPanel),el('p',data.business?'已校正的业务包只接受实现语法树未变的编辑。行为仍需另行核验。':data.links.length?
      '当前副本含转发节点，已锁定实现。先拔除全部转发节点再编辑源码。':
      '可在本机编辑 handler.py 后重新读取。插入只转发选中的原调用，生成独立副本，行为待验证。','hint'));
  }
  $('syncCenter').onclick=()=>showSync();

  async function skills(){
    const id=open('工程 Skill · 只读核验');
    const items=await api('skills');
    if(id!==token) return;
    body.append(el('p','平台根据转发节点的操作记录整理核验步骤。正反检查只验证参数绑定。启用后进入当前项目的任务上下文，不执行脚本。','hint'));
    if(!items.length) body.append(el('p','在副本同步中插入转发节点并生成副本后，草案会出现在这里。'));
    const labels={pending:'待审核',enabled:'已启用',retired:'已撤回',rejected:'已拒绝'};
    for(const item of items){
      const box=el('section','','record');
      const controls=row();
      const add=(label,name)=>controls.append(action(label,'',async()=>{
        await api('skill_decide',{version:item.id,stamp:item.stamp,action:name});
        if(id===token) await skills();
      }));
      box.append(row(el('b',item.node+' · v'+item.revision),el('span',labels[item.state],'pill')),
        el('p',item.steps.join('。')));
      for(const proof of item.checks) box.append(el('small','第 '+proof.order+' 处 → '+proof.target+
        ' · '+(proof.missing&&proof.accepted?'正反检查通过':'证据不足')+' · '+proof.job));
      if(item.stale) box.append(el('p','源版本已变化','problem'));
      if(!item.stale&&item.tested){
        if(item.state==='pending') add('启用','enable');
        if(item.state==='retired') add('恢复','restore');
      }
      if(item.state==='pending') add('拒绝','reject');
      if(item.state==='enabled') add('撤回','withdraw');
      box.append(controls);
      body.append(box);
    }
  }
  $('skillCenter').onclick=skills;

  async function exchange(){
    const key=selection().selected||selection().focus;
    if(!key)return toast('请先选择接收核验规则的函数。');
    const id=open('共享核验 · 本机项目间复用');
    const items=await api('skills'),entries=await api('exchange',{key});
    if(id!==token)return;
    const left=el('div'),right=el('div');
    body.append(el('p','仅发布固定核验规则。源码、函数名、记忆和对话留在原项目。采纳后仅在所选函数的任务上下文中显示。来源撤回或版本变化后需重新确认。'),cols(left,right));
    left.append(el('h3','当前项目已启用的经验'));
    right.append(el('h3','可采纳至 '+key));
    const reload=async(route,params)=>{
      await api(route,params);
      if(id===token)await exchange();
    };
    for(const skill of items.filter(s=>s.state==='enabled'&&s.tested&&!s.stale)){
      const live=entries.find(e=>e.local===skill.id),card=el('div','','record');
      card.append(el('b',skill.node+' · v'+skill.revision),el('p',live?live.steps.join('。'):
        '实参绑定、调用与副作用、回滚指纹'+(skill.checks.some(c=>c.guarded)?'、条件分支':'')));
      if(!live)card.append(action('发布通用规则',left.querySelector('button')?'':'publishRule',
        ()=>reload('share',{version:skill.id,stamp:skill.stamp})));
      left.append(card);
    }
    for(const entry of entries){
      const target=entry.mine?left:right,card=el('div','','record');
      const op=entry.mine?'revoke':entry.adopted?'drop':'adopt';
      card.append(el('b','共享版本 #'+entry.id),el('p',entry.steps.join('。')),
        action({revoke:'撤回共享',drop:'取消采纳',adopt:'采纳到此函数'}[op],
          entry.mine&&!$('revokeRule')?'revokeRule':'',
          ()=>reload('adoption',{key,version:entry.id,stamp:entry.stamp,action:op})));
      target.append(card);
    }
    if(left.childElementCount===1)left.append(el('p','请先在工程 Skill 中审核启用。'));
    if(right.childElementCount===1)right.append(el('p','同一工程记忆目录中暂无其他项目发布的规则。'));
  }
  $('exchangeCenter').onclick=exchange;

  $('boundaryCenter').onclick=async()=>{
    const id=open('从问题发现业务边界');
    const form=ui('div','boundaryForm'),query=ui('input','boundaryQuestion'),result=el('div');
    query.value=$('query').value;
    query.placeholder='描述要理解或提取的流程';
    query.maxLength=300;
    const status=await api('status');
    if(token!==id)return;
    let revision=0;
    query.oninput=()=>{revision++;result.replaceChildren()};
    const find=action('发现边界','boundarySearch',async()=>{
      const q=query.value.trim(),version=++revision;
      const valid=()=>id===token&&version===revision;
      result.replaceChildren(el('p','正在检索函数并核对调用方…'));
      const data=await api('discover',{query:q});
      if(!valid())return;
      const {members,edges,key,stamp}=data;
      if(!key)return result.replaceChildren(el('p','未找到有源码证据的入口，请补充业务词或标识符。'));
      const graph=ui('div','boundaryGraph'),info=ui('div','boundaryInfo');
      const count=new Set(members.map(m=>m.id.split('::')[0])).size;
      result.replaceChildren(row(el('h3',key),el('span',count+' 文件 · '+members.length+' 函数 · '+edges.length+' 调用','pill')),
        cols(graph,info));
      graph.append(el('h3','候选范围 · 点击函数查看源码'));
      for(const m of members){
        const item=button(m.id.split('::')[1]+'　L'+m.line,'',()=>visit(m.id,m.line),'boundaryNode depth'+m.depth);
        item.append(el('small',m.id.split('::')[0]+' · '+m.reason));
        if(m.external_callers.length)item.append(el('small','外部调用方 · '+m.external_callers.join('、')));
        for(const e of edges.filter(e=>e.source===m.id)){
          const target=e.target.split('::')[1];
          item.append(el('small','L'+e.line+' → '+target+(e.condition?' · '+e.condition:'')));
        }
        graph.append(item);
      }
      if(data.truncated)info.append(el('p','搜索已触及预算，仅展示局部范围。','problem'));
      const section=(title,lines)=>{
        const box=el('details');
        box.append(el('summary',title+' · '+lines.length));
        for(const text of lines)box.append(el('p',text));
        info.append(box);
      };
      info.append(el('h3','边界核对'));
      section('其他入口候选',data.alternatives.slice(1).map(h=>h.id+' · '+h.reasons.slice(0,3).join('、')));
      section('保留的外部调用',data.outside.map(e=>e.source+' L'+e.line+' → '+e.target+' · '+e.reason));
      section('未解析调用',data.unresolved.map(e=>e.source+' L'+e.line+' → '+e.symbol));
      const model=ui('select','boundaryMode'),details=el('div');
      model.add(new Option('本地提取 · 当前边界','local'));
      if(status.online)model.add(new Option('DeepSeek · 公开工单','tickets'));
      model.onchange=()=>details.replaceChildren();
      const preview=action('预览隔离方案','boundaryPreview',async()=>{
        const provider=model.value;
        details.replaceChildren(el('p','正在检查调用图与源文件…'));
        const view=await api('boundary_plan',{query:q,stamp,provider});
        if(!valid()||provider!==model.value)return;
        const plan=view.plan;
        if(!plan)return details.replaceChildren(el('p','请求未产生有效方案 · '+view.mode,'problem'));
        details.replaceChildren(el('p',view.reason));
        const scope=view.team[0].data,team=ui('div','boundaryTeam','record');
        team.append(el('b','架构分析 → 隔离提取'),
          el('p',scope.modules+' 个模块 · '+scope.groups.length+' 个业务分组 · '+scope.shared.length+' 个共享函数'),
          el('small','快照 '+scope.snapshot.slice(0,10)+'　交接 '+view.team[1].digest.slice(0,10)+'　行为核验与复审待完成'));
        if(scope.external.length)team.append(el('p','仍有外部调用方　'+scope.external.join('、')));
        details.append(team);
        if(plan.blocked.length){
          for(const issue of plan.blocked)details.append(el('p',issue.id+' · '+issue.reason,'problem'));
          return;
        }
        const diff=ui('pre','boundaryDiff');diff.textContent=plan.diff;
        details.append(el('p','提取 '+plan.keys.length+' / '+members.length+' · 仅完成静态检查'),
          diff,action('确认生成隔离副本','boundaryCreate',async()=>{
            const {keys,module,stamp}=plan;
            const job=await api('sandbox_create',{key,keys,module,stamp});
            if(valid())await showSync(job.job);
          },'primary'));
      },'primary');
      info.append(el('p',status.online?'选择模型将发送问题和本次公开工单候选函数，请勿填写私密信息。':'当前工作台仅在本机生成方案。'),
        model,preview,details);
    },'primary');
    query.onkeydown=e=>{if(e.key==='Enter')find.click()};
    form.append(query,find);
    body.append(form,el('p','使用中文词义、代码标识与调用关系。跨类共享依赖留在原位，同类复用与外部调用方请人工核对。'),result);
  };

  $('agentCenter').onclick=async()=>{
    const key=selection().selected||selection().focus;
    if(!key)return toast('请先选择要重构的函数。');
    const id=open('重构 Agent · 功能提取');
    const status=await api('status');
    if(id!==token)return;
    const goal=ui('textarea','agentGoal'),result=el('div'),model=ui('select','agentModel');
    model.add(new Option('本地 · 仅所选入口','local'));
    const reviews=await api('curations');
    if(id!==token)return;
    if(reviews.groups.some(g=>g.active&&g.entry===key))model.add(new Option('本地 · 沿用已确认的业务组','reviewed'));
    if(status.online)model.add(new Option('DeepSeek · 公开工单','tickets'));
    goal.value='按功能提取入口与相关调用，保持接口、控制流和原有行为。请列出需要验证的分支。';
    goal.maxLength=400;
    const update=()=>{goal.disabled=model.value!=='tickets';result.replaceChildren()};
    model.onchange=update;goal.oninput=()=>result.replaceChildren();update();
    const propose=action('生成方案','agentPlan',async()=>{
      const provider=model.value,question=goal.value;
      result.replaceChildren(el('p','正在核对调用图和源文件…'));
      const view=await api('refactor',{key,goal:question,provider});
      if(id!==token||provider!==model.value||question!==goal.value)return;
      const plan=view.plan;
      if(!plan)return result.replaceChildren(el('p','未生成方案 · '+view.mode+'。可改用本地模式。','problem'));
      const left=el('div'),right=el('div'),links=ui('div','agentLinks');
      result.replaceChildren(el('h3',({live:'模型实测',cache:'本地缓存',local:'本地规则',reviewed:'人工校正'})[view.mode]+' · '+plan.module),
        el('p',view.reason),cols(left,right));
      left.append(el('h3','调用图 · '+plan.keys.length+' 个选中函数'),links);
      for(const k of plan.keys){
        const item=button(k,'',()=>visit(k),'traceNode inTrace');
        for(const edge of view.edges.filter(e=>e.source===k)){
          item.append(el('small','L'+edge.line+' → '+edge.target+(plan.keys.includes(edge.target)?'':' · 保留外部依赖')));
        }
        links.append(item);
      }
      left.append(el('h3','待核验'));
      view.checks.forEach(c=>left.append(el('p','• '+c)));
      for(const b of plan.blocked)right.append(el('p',b.id+' · '+b.reason,'problem'));
      if(plan.blocked.length)return;
      const patch=ui('pre','agentPatch');patch.textContent=plan.diff;
      right.append(el('h3','变更预览 · '+plan.changed.length+' 个文件'),patch,
        el('p','静态检查通过。行为尚未验证，原项目保持只读。'),
        action('确认生成隔离副本','agentCreate',async()=>{
          const {keys,module,stamp}=plan;
          const created=view.review?await api('reviewed_create',{...view.review,preview:stamp}):
            await api('sandbox_create',{key,keys,module,stamp});
          if(id===token)await showSync(created.job);
        },'primary'));
    },'primary');
    body.append(el('b',key),el('p',status.online?'选择 DeepSeek 会发送本次目标与至多 12 个公开工单函数，请勿填写私密数据。':'本地模式默认只提取所选函数。已确认的业务入口可选整组提取。'),
      goal,row(model,propose),result);
  };

  $('proofCenter').onclick=()=>{
    const id=open('行为核验');
    const file=ui('input','proofFile'),result=ui('div','proofResult'),side=ui('select','proofSide');
    const project=ui('select','proofProject');
      const run=ui('select','proofRun');
      run.add(new Option('完整提取','primary'));
      run.add(new Option('冻结依赖 · 重新规划','rehearsal'));
      run.hidden=true;
    project.add(new Option('工单审核','tickets'));
    project.add(new Option('Django 分页','django'));
    project.hidden=side.hidden=true;
    side.add(new Option('基线 → 插入后','candidate'));
    side.add(new Option('基线 → 拔除后','removed'));
    file.type='file';file.accept='.json';
    body.append(el('p','选择对照试验的 raw.json，读取相同输入的两份执行记录。数据仅传给本机工作台，不执行代码。'),
      file,project,run,side,result);
    let current=0;
    file.onchange=()=>{run.hidden=project.hidden=side.hidden=true;run.value='primary';side.value='candidate';project.value='tickets';compare();};
    project.onchange=()=>{run.hidden=true;run.value='primary';compare()};
    run.onchange=()=>compare();
    side.onchange=()=>compare();
    async function compare(){
      const serial=++current, target=side.value;
      result.replaceChildren();alert.hidden=true;
      const selected=file.files[0];
      if(!selected) return;
      if(selected.size>4194304) return warn('请使用 4 MB 以内的报告。');
      try {
        const raw=await selected.text();
        const parsed=JSON.parse(raw);
        const group=parsed.tickets&&parsed.django?project.value:'';
        const rawProject=group?parsed[group]:parsed;
        const retry=run.value==='rehearsal';
        const flow=retry?rawProject.rehearsal:rawProject.cycle;
        const data=retry?flow.attempts.at(-1).observations:rawProject;
        const report=await api('compare_observations',{raw,side:target,project:group,run:run.value});
        const {cases,baseline}=data;
        if(id!==token||file.files[0]!==selected||serial!==current) return;
        side.hidden=!data.removed;
        project.hidden=!group;
        run.hidden=!(group==='tickets'&&rawProject.rehearsal);
        if(group&&!retry)result.append(el('p','方案来源 · '+data.mode+'　提取函数 '+data.selected.length+' 个'));
        if(flow){
          const steps=ui('div','proofSteps','record');
          const status={partial:'部分完成',matched:'范围内核验完成',blocked:'已阻止',different:'存在差异',unverified:'证据不足'};
          steps.append(el('b','闭环记录 · '+(status[flow.status]||'待核对')));
          for(const step of flow.attempts){
            steps.append(el('p','第 '+step.number+' 轮 · '+step.keys.length+' 个函数 · '+step.reason));
            if(step.retained?.length)steps.append(el('small','留在原位　'+step.retained.join('、')));
          }
          result.append(steps);
          if(flow.handoffs){
            const team=ui('div','proofTeam','record');
            const names={architecture:'架构分析',extraction:'隔离提取',verification:'行为核验',review:'独立复审'};
            team.append(el('b','本地角色交接 · 档案记录'));
            for(const r of flow.handoffs){
              const d=r.data;
              const detail=r.role==='architecture'?d.modules+' 个模块':r.role==='extraction'?d.keys.length+' 个函数':
                r.role==='verification'?'观测 '+d.observations.slice(0,10):status[d.status];
              team.append(el('p',names[r.role]+'　'+detail+'　'+r.digest.slice(0,10)));
            }
            team.append(el('small','此处展示文件中的交接信息。完整性及范围请用离线复核命令检查。'));
            result.append(team);
          }
        }
        const labels={matched:'观测一致',different:'存在差异',unverified:'证据不完整'};
        result.append(row(el('h3',labels[report.status]),el('span','逐例一致 '+report.matched+' / '+report.total,'pill')));
        if(report.issues.length) return result.append(el('p',report.issues.join(' · '),'problem'));
        if(report.api_changed) result.append(el('p','接口记录发生变化','problem'));
        if(data.suites){
          for(const key of ['baseline',target]){
            const suite=data.suites[key], rows=suite.rows;
            const skipped=rows.filter(r=>r[1]==='skipped').length;
            const success=rows.filter(r=>r[1]==='ok').length;
            const ok=suite.ok&&suite.unchanged&&suite.exit===0&&success+skipped===suite.ran;
            result.append(el('p',(key==='baseline'?'基线':'对照')+'项目测试 · '+success+' 通过 · '+
              skipped+' 跳过'+(ok?'':' · 检查未通过'),ok?'hint':'problem'));
          }
          if(data[target].forwarding)
            result.append(el('p','转发节点实际调用 '+data[target].forwarding.flat().length+' 次','hint'));
        }
        if(report.coverage){
          const c=report.coverage,box=ui('div','proofCoverage','record');
          box.append(el('b','跨包直接调用 · 基线覆盖 '+c.observed+' / '+c.expected+' 对'));
          box.append(el('p',c.status==='covered'?'已对照调用顺序和次数':c.status==='different'?'两侧记录不一致':'还有未触发的调用'));
          for(const p of c.pairs)box.append(el('small',p.source+' → '+p.target+' · '+p.hits+' 次'));
          result.append(box);
        }
        const list=ui('div','proofList'),detail=ui('div','proofDetail');
        const diffs=new Map(report.differences.map(d=>[d.case,d.fields]));
        const show=i=>{
          const name=cases[i][0];
          detail.replaceChildren(el('h3',name),el('p','输入参数及预期值　'+report.inputs[i]));
          for(const [title,run,key] of [['基线',baseline,'baseline'],[target==='removed'?'拔除后':'候选',data[target],target]]){
            const entry=el('details');
            entry.open=true;
            entry.append(el('summary',title+' · '+run.rows[i].trace.length+' 次调用'),
              el('pre',report.display[key][i]));
            detail.append(entry);
          }
        };
        cases.forEach(([name],i)=>{
          const fields=diffs.get(name);
          list.append(button(name+' · '+(fields?fields.join(' / '):'一致'),'',()=>show(i),fields?'problem':''));
        });
        show(Math.max(0,cases.findIndex(([n])=>diffs.has(n))));
        result.append(cols(list,detail),el('p','此视图比较所选记录，未认证其来源。请用命令行校验档案、源版本和副本指纹。','hint'));
      }catch(e){warn('无法比较记录，请检查输入用例和两组观测。');}
    };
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
        result.append(button('打开候选图','openSync',()=>showSync(created.job),'primary'));
      },'primary');
      result.append(mapping,patch,row(create,button('导出差异','',()=>download('change.diff',plan.diff))));
    },'primary');
    right.append(el('h3','保留原入口，提取功能模块'),count,row(name,preview),
      el('small','复制已索引的 Python 文件，为选中实现生成独立功能包和节点清单。原项目保持只读。'),result);
    body.append(el('p',key+'　·　'+data.modules.length+' 个模块　'+data.links.length+' 处调用'+(data.truncated?' · 已截断':''),'hint'),cols(left,right));
    redraw();
  };
  return showSync;
}
